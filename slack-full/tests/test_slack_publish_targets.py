"""Publish target discovery (gp-i5hmqd).

``look_up_binding`` reads GET /extmsg/publish-targets:

* exactly one target is used;
* more than one is refused with the conversations listed (never a pick);
* none is the same "no binding" outcome as ever;
* only an HTTP 404 (a gc that predates the endpoint) falls back to the legacy
  /extmsg/bindings lookup, which must behave exactly as it did before.

Everything here is offline: ``urlopen`` is stubbed, no gc API, Slack or bot
token is reached.
"""

from __future__ import annotations

import argparse
import io
import json
import pathlib
import sys
import types
import urllib.error
import urllib.parse
from typing import Any

import pytest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

_MODULES = ("slack_intake_common", "slack_chat_publish",
            "slack_chat_upload", "slack_chat_reply_current")


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("GC_CITY_NAME", "test-city")
    monkeypatch.setenv("GC_CITY_PATH", str(tmp_path))
    monkeypatch.setenv("GC_API_BASE_URL", "http://127.0.0.1:8372")
    monkeypatch.setenv("SLACK_WORKSPACE_ID", "T0TESTWS")
    monkeypatch.delenv("GC_SLACK_ADAPTER_ENV", raising=False)


@pytest.fixture
def mods():
    """Fresh imports, so every caller module shares this test's ``common``."""
    for name in _MODULES:
        sys.modules.pop(name, None)
    import slack_intake_common
    import slack_chat_publish
    import slack_chat_upload
    import slack_chat_reply_current
    return types.SimpleNamespace(
        common=slack_intake_common, publish=slack_chat_publish,
        upload=slack_chat_upload, reply=slack_chat_reply_current)


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def serve(monkeypatch, common, responses):
    """Answer successive urlopen calls; an int is an HTTP error status."""
    calls = []

    def urlopen(request, timeout):
        calls.append(request.full_url)
        response = responses[len(calls) - 1]
        if isinstance(response, int):
            raise urllib.error.HTTPError(
                request.full_url, response, "error", {}, io.BytesIO(b"error"))
        if isinstance(response, Exception):
            raise response
        return Response(response)

    monkeypatch.setattr(common.urllib.request, "urlopen", urlopen)
    return calls


def target(conversation_id, route="group", kind="room"):
    """One PublishTarget as gc serializes it: capitalized target fields around
    a ConversationRef whose own keys are snake_case (the shape callers read)."""
    return {
        "Conversation": {"scope_id": "test-city", "provider": "slack",
                         "account_id": "T0TESTWS",
                         "conversation_id": conversation_id, "kind": kind},
        "Route": route, "BindingID": "", "GroupID": "", "ParticipantID": "",
        "Handle": "", "SessionID": "seat",
    }


def targets(*items):
    return {"items": list(items), "total": len(items)}


# --- exactly one target -----------------------------------------------------

@pytest.mark.parametrize("route,conversation_id,kind", [
    ("group", "CROOM", "room"), ("binding", "DDIRECT", "dm")])
def test_single_target_is_used(monkeypatch, mods, route, conversation_id, kind):
    item = target(conversation_id, route, kind)
    calls = serve(monkeypatch, mods.common, [targets(item)])
    assert mods.common.look_up_binding("rig/seat + alias") == item["Conversation"]
    assert len(calls) == 1
    parsed = urllib.parse.urlparse(calls[0])
    assert parsed.path == "/v0/city/test-city/extmsg/publish-targets"
    assert urllib.parse.parse_qs(parsed.query) == {"session_id": ["rig/seat + alias"]}


def test_single_target_reaches_the_publish_and_upload_envelope(monkeypatch, mods):
    item = target("CROOM")
    expected = {"scope_id": "test-city", "provider": "slack",
                "account_id": "T0TESTWS", "conversation_id": "CROOM", "kind": "room"}
    for module in (mods.publish, mods.upload):
        serve(monkeypatch, mods.common, [targets(item)])
        assert module._resolve_conversation("seat") == expected


# --- more than one target: refuse, list, never pick -------------------------

MULTI = targets(target("CAAA", "group", "room"),
                target("DBBB", "binding", "dm"),
                target("CCCC", "group", "room"))


def test_multiple_targets_refuse_and_list_every_conversation(monkeypatch, mods):
    calls = serve(monkeypatch, mods.common, [MULTI])
    with pytest.raises(SystemExit) as refused:
        mods.common.look_up_binding("seat")
    message = str(refused.value)
    assert "3 publish targets" in message
    assert "refusing to pick one" in message
    assert "--conversation-id" in message
    for line in ("CAAA (kind=room, route=group)", "DBBB (kind=dm, route=binding)",
                 "CCCC (kind=room, route=group)"):
        assert line in message
    assert len(calls) == 1  # no retry, no fallback, no second lookup


@pytest.mark.parametrize("caller", ["publish", "upload"])
def test_publish_and_upload_refuse_multiple_targets(monkeypatch, mods, caller):
    serve(monkeypatch, mods.common, [MULTI])
    with pytest.raises(SystemExit) as refused:
        getattr(mods, caller)._resolve_conversation("seat")
    assert "refusing to pick one" in str(refused.value)
    assert "CAAA" in str(refused.value) and "CCCC" in str(refused.value)


# --- no targets: the same outcome as today ----------------------------------

@pytest.mark.parametrize("items", [[], None])
def test_empty_targets_do_not_fall_back(monkeypatch, mods, items):
    calls = serve(monkeypatch, mods.common, [{"items": items, "total": 0}])
    assert mods.common.look_up_binding("seat") is None
    assert len(calls) == 1


@pytest.mark.parametrize("caller", ["publish", "upload"])
def test_no_target_is_todays_no_binding_error(monkeypatch, mods, caller):
    serve(monkeypatch, mods.common, [targets()])
    with pytest.raises(SystemExit) as refused:
        getattr(mods, caller)._resolve_conversation("seat")
    assert str(refused.value) == (
        "session 'seat' has no active extmsg binding; "
        "run `gc slack bind-dm` or `gc slack bind-room` first")


# --- failures other than 404 never fall back --------------------------------

@pytest.mark.parametrize("failure", [
    400, 401, 403, 500, 502, 503,
    urllib.error.URLError("network down"), TimeoutError("stalled")])
def test_failure_does_not_fall_back(monkeypatch, mods, failure):
    calls = serve(monkeypatch, mods.common, [failure])
    with pytest.raises(mods.common.GCAPIError):
        mods.common.look_up_binding("seat")
    assert len(calls) == 1


# --- HTTP 404: the legacy lookup, exactly as before -------------------------

def original_look_up_binding(common, session_id):
    """The lookup as it stood at the live pin 1da4c07a, verbatim."""
    res = common.gc_get(f"/extmsg/bindings?session_id={session_id}")
    items = res.get("items", [])
    for entry in reversed(items):
        if entry.get("Status") == "active":
            return entry.get("Conversation") or {}
    return None


def run(fn, *args):
    try:
        return ("value", fn(*args))
    except BaseException as exc:  # noqa: BLE001 - compare outcomes, whatever they are
        return ("raised", type(exc), str(exc))


LEGACY_BODIES = [
    {"items": [{"Status": "active", "Conversation": {"conversation_id": "OLD"}},
               {"Status": "closed", "Conversation": {"conversation_id": "GONE"}},
               {"Status": "active", "Conversation": {"conversation_id": "NEW"}},
               {"Status": "closed", "Conversation": {}}]},
    {"items": [{"Status": "closed", "Conversation": {"conversation_id": "GONE"}}]},
    {"items": [{"Status": "active"}]},
    {"items": []},
    {"items": None},
    {},
    500,
    urllib.error.URLError("network down"),
]


@pytest.mark.parametrize("session_id", ["seat", "rig/seat + alias", "gc-123"])
@pytest.mark.parametrize("body", LEGACY_BODIES, ids=lambda b: repr(b)[:40])
def test_404_path_is_todays_behavior(monkeypatch, mods, session_id, body):
    reference_calls = serve(monkeypatch, mods.common, [body])
    expected = run(original_look_up_binding, mods.common, session_id)

    calls = serve(monkeypatch, mods.common, [404, body])
    actual = run(mods.common.look_up_binding, session_id)

    assert actual == expected
    assert len(calls) == 2
    assert calls[0].startswith(
        "http://127.0.0.1:8372/v0/city/test-city/extmsg/publish-targets?")
    # The legacy request is today's, byte for byte (session id not re-encoded).
    assert calls[1] == reference_calls[0]
    assert calls[1] == (
        f"http://127.0.0.1:8372/v0/city/test-city/extmsg/bindings"
        f"?session_id={session_id}")


def test_404_with_more_than_one_active_binding_is_not_refused(monkeypatch, mods):
    """Rule 1 covers publish-targets results only: today's most-recent pick
    stays on a gc that has no publish-targets."""
    serve(monkeypatch, mods.common, [404, {"items": [
        {"Status": "active", "Conversation": {"conversation_id": "FIRST"}},
        {"Status": "active", "Conversation": {"conversation_id": "LAST"}}]}])
    assert mods.common.look_up_binding("seat") == {"conversation_id": "LAST"}


# --- reply-current keeps its order, publish-targets is the last fallback ----

def make_args(conversation_id=""):
    return argparse.Namespace(conversation_id=conversation_id, kind=None)


def stub_resolution(monkeypatch, mods, *, inbound=None, binding="unset"):
    order = []

    def find_latest_inbound(session_id):
        order.append("inbound")
        return inbound

    monkeypatch.setattr(mods.common, "find_latest_inbound_for_session",
                        find_latest_inbound)
    if binding != "unset":
        def look_up(session_id):
            order.append("publish-targets")
            return binding
        monkeypatch.setattr(mods.common, "look_up_binding", look_up)
    return order


def test_reply_current_explicit_conversation_id_wins(monkeypatch, mods):
    order = stub_resolution(monkeypatch, mods, inbound={
        "payload": {"conversation_id": "CINBOUND"}}, binding={"conversation_id": "CB"})
    calls = serve(monkeypatch, mods.common, [])
    conv = mods.reply._resolve_conversation(make_args("CEXPLICIT"), "seat")
    assert conv["conversation_id"] == "CEXPLICIT"
    assert order == [] and calls == []


def test_reply_current_explicit_conversation_id_bypasses_the_refusal(monkeypatch, mods):
    """With several targets, --conversation-id is the way through: the
    publish-targets lookup is never even made."""
    stub_resolution(monkeypatch, mods, inbound=None)
    calls = serve(monkeypatch, mods.common, [MULTI])
    conv = mods.reply._resolve_conversation(make_args("CAAA"), "seat")
    assert conv["conversation_id"] == "CAAA"
    assert calls == []


def test_reply_current_latest_inbound_beats_publish_targets(monkeypatch, mods):
    order = stub_resolution(monkeypatch, mods, inbound={
        "payload": {"conversation_id": "CINBOUND"}}, binding={"conversation_id": "CB"})
    conv = mods.reply._resolve_conversation(make_args(), "seat")
    assert conv["conversation_id"] == "CINBOUND"
    assert order == ["inbound"]


def test_reply_current_publish_targets_is_the_last_fallback(monkeypatch, mods):
    order = stub_resolution(monkeypatch, mods, inbound=None, binding={
        "conversation_id": "CB", "kind": "room"})
    conv = mods.reply._resolve_conversation(make_args(), "seat")
    assert conv["conversation_id"] == "CB" and conv["kind"] == "room"
    assert order == ["inbound", "publish-targets"]


def test_reply_current_single_target_through_the_real_lookup(monkeypatch, mods):
    stub_resolution(monkeypatch, mods, inbound=None)
    calls = serve(monkeypatch, mods.common, [targets(target("CROOM"))])
    conv = mods.reply._resolve_conversation(make_args(), "seat")
    assert conv == {"scope_id": "test-city", "provider": "slack",
                    "account_id": "T0TESTWS", "conversation_id": "CROOM",
                    "kind": "room"}
    assert len(calls) == 1


def test_reply_current_multiple_targets_refuse_after_inbound_finds_nothing(monkeypatch, mods):
    order = stub_resolution(monkeypatch, mods, inbound=None)
    serve(monkeypatch, mods.common, [MULTI])
    with pytest.raises(SystemExit) as refused:
        mods.reply._resolve_conversation(make_args(), "seat")
    assert "refusing to pick one" in str(refused.value)
    assert "DBBB" in str(refused.value)
    assert order == ["inbound"]


def test_reply_current_no_target_is_todays_error(monkeypatch, mods):
    stub_resolution(monkeypatch, mods, inbound=None)
    serve(monkeypatch, mods.common, [targets()])
    with pytest.raises(SystemExit) as refused:
        mods.reply._resolve_conversation(make_args(), "seat")
    assert str(refused.value) == (
        "no inbound event and no binding found for this session; "
        "pass --conversation-id explicitly")


def test_reply_current_404_fallback_resolves_as_before(monkeypatch, mods):
    stub_resolution(monkeypatch, mods, inbound=None)
    serve(monkeypatch, mods.common, [404, {"items": [
        {"Status": "active", "Conversation": {
            "scope_id": "test-city", "provider": "slack", "account_id": "T0TESTWS",
            "conversation_id": "CLEGACY", "kind": "room"}}]}])
    conv = mods.reply._resolve_conversation(make_args(), "seat")
    assert conv["conversation_id"] == "CLEGACY" and conv["kind"] == "room"
