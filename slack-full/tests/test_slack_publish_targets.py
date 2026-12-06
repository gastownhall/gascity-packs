"""Publish target discovery and temporary old-gc compatibility."""

import io
import json
import pathlib
import sys
import urllib.error
import urllib.parse

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import slack_intake_common as common


@pytest.fixture(autouse=True)
def city(monkeypatch):
    monkeypatch.setenv("GC_CITY_NAME", "test-city")
    monkeypatch.setenv("GC_API_BASE_URL", "http://127.0.0.1:8372")


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def serve(monkeypatch, responses):
    calls = []

    def urlopen(request, timeout):
        calls.append(request.full_url)
        response = responses[len(calls) - 1]
        if isinstance(response, int):
            raise urllib.error.HTTPError(request.full_url, response, "error", {}, io.BytesIO(b"error"))
        if isinstance(response, Exception):
            raise response
        return Response(response)

    monkeypatch.setattr(common.urllib.request, "urlopen", urlopen)
    return calls


def target(conversation_id, route):
    return {"Conversation": {"ConversationID": conversation_id, "Kind": "room" if route == "group" else "dm"},
            "Route": route, "BindingID": "", "GroupID": "", "ParticipantID": "",
            "Handle": "", "SessionID": "seat"}


@pytest.mark.parametrize("route,conversation_id", [("group", "room-member"), ("binding", "direct")])
def test_publish_target(monkeypatch, route, conversation_id):
    item = target(conversation_id, route)
    calls = serve(monkeypatch, [{"items": [item], "total": 1}])
    assert common.look_up_binding("rig/seat + alias") == item["Conversation"]
    assert len(calls) == 1
    parsed = urllib.parse.urlparse(calls[0])
    assert parsed.path.endswith("/extmsg/publish-targets")
    assert urllib.parse.parse_qs(parsed.query) == {"session_id": ["rig/seat + alias"]}


def test_404_falls_back_to_most_recent_active_binding(monkeypatch):
    conversation = {"ConversationID": "legacy"}
    calls = serve(monkeypatch, [404, {"items": [{"Status": "active", "Conversation": conversation},
                                                   {"Status": "closed", "Conversation": {}}]}])
    assert common.look_up_binding("seat") == conversation
    assert len(calls) == 2
    assert urllib.parse.urlparse(calls[1]).path.endswith("/extmsg/bindings")


@pytest.mark.parametrize("items", [[], None])
def test_empty_targets_do_not_fall_back(monkeypatch, items):
    calls = serve(monkeypatch, [{"items": items, "total": 0}])
    assert common.look_up_binding("seat") is None
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [500, urllib.error.URLError("network down")])
def test_failure_does_not_fall_back(monkeypatch, failure):
    calls = serve(monkeypatch, [failure])
    with pytest.raises(common.GCAPIError):
        common.look_up_binding("seat")
    assert len(calls) == 1
