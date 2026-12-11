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
import re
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
    assert "re-run this command with --conversation-id <id>" in message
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


# --- explicit --conversation-id on publish and upload (ruling #3) -----------
#
# The flag is the way through the multi-target refusal. It must name one of the
# session's publish targets (on a 404 gc: one of its active /bindings
# conversations) or it is refused with the allowed ones listed. gc's send check
# stays the real authority; this is fail-closed UX.

def lookup(common, conversation_id):
    return common.look_up_binding("seat", conversation_id=conversation_id)


def test_flag_picks_one_among_several_targets(monkeypatch, mods):
    calls = serve(monkeypatch, mods.common, [MULTI])
    assert lookup(mods.common, "DBBB") == MULTI["items"][1]["Conversation"]
    assert len(calls) == 1
    serve(monkeypatch, mods.common, [MULTI])
    assert lookup(mods.common, "CCCC") == MULTI["items"][2]["Conversation"]


def test_flag_names_the_only_target(monkeypatch, mods):
    serve(monkeypatch, mods.common, [targets(target("CROOM"))])
    assert lookup(mods.common, "CROOM") == target("CROOM")["Conversation"]


@pytest.mark.parametrize("body", [MULTI, targets(target("CAAA")), targets()],
                         ids=["several", "one", "none"])
def test_flag_naming_a_non_target_refuses_and_lists_the_allowed(monkeypatch, mods, body):
    calls = serve(monkeypatch, mods.common, [body])
    with pytest.raises(SystemExit) as refused:
        lookup(mods.common, "CNOPE")
    message = str(refused.value)
    assert "--conversation-id 'CNOPE' is not a publish target of session 'seat'" in message
    for item in body["items"]:
        conv = item["Conversation"]
        assert f"{conv['conversation_id']} (kind={conv['kind']}, route={item['Route']})" in message
    if not body["items"]:
        assert "(none)" in message
    assert len(calls) == 1  # validated against the one listing, nothing else


@pytest.mark.parametrize("wrong", ["caaa", "CAA", "CAAAX", " ", "C"])
def test_flag_must_match_exactly(monkeypatch, mods, wrong):
    serve(monkeypatch, mods.common, [targets(target("CAAA"))])
    if not wrong.strip():
        # whitespace only is no flag at all: the one target is simply used
        assert lookup(mods.common, wrong) == target("CAAA")["Conversation"]
        return
    with pytest.raises(SystemExit):
        lookup(mods.common, wrong)


def test_flag_value_is_stripped(monkeypatch, mods):
    serve(monkeypatch, mods.common, [MULTI])
    assert lookup(mods.common, "  DBBB \n") == MULTI["items"][1]["Conversation"]


@pytest.mark.parametrize("failure", [403, 500, urllib.error.URLError("network down")])
def test_flag_does_not_make_a_failure_fall_back(monkeypatch, mods, failure):
    calls = serve(monkeypatch, mods.common, [failure])
    with pytest.raises(mods.common.GCAPIError):
        lookup(mods.common, "CAAA")
    assert len(calls) == 1


# On a gc that 404s publish-targets the allowed set is its active bindings.

def binding(conversation_id, status="active", kind="room"):
    return {"Status": status, "Conversation": {
        "scope_id": "test-city", "provider": "slack", "account_id": "T0TESTWS",
        "conversation_id": conversation_id, "kind": kind}}


LEGACY = {"items": [binding("DDM", kind="dm"), binding("CGONE", "closed"),
                    binding("CROOM")]}


@pytest.mark.parametrize("wanted", ["DDM", "CROOM"])
def test_404_flag_picks_among_all_active_bindings(monkeypatch, mods, wanted):
    """Not only the most recent one: the DM is picked although CROOM is newer."""
    calls = serve(monkeypatch, mods.common, [404, LEGACY])
    assert lookup(mods.common, wanted)["conversation_id"] == wanted
    assert len(calls) == 2
    assert calls[1] == ("http://127.0.0.1:8372/v0/city/test-city/extmsg/bindings"
                        "?session_id=seat")


def test_404_flag_refuses_a_closed_or_unknown_binding_and_lists_active_ones(monkeypatch, mods):
    for wanted in ("CGONE", "CNOPE"):
        serve(monkeypatch, mods.common, [404, LEGACY])
        with pytest.raises(SystemExit) as refused:
            lookup(mods.common, wanted)
        message = str(refused.value)
        assert f"--conversation-id {wanted!r} is not a publish target" in message
        assert "CROOM (kind=room)" in message and "DDM (kind=dm)" in message
        assert "CGONE (" not in message.replace(f"--conversation-id {wanted!r}", "")


def test_404_flag_with_no_active_binding_refuses(monkeypatch, mods):
    serve(monkeypatch, mods.common, [404, {"items": [binding("CGONE", "closed")]}])
    with pytest.raises(SystemExit) as refused:
        lookup(mods.common, "CGONE")
    assert "(none)" in str(refused.value)


def test_404_without_the_flag_is_still_todays_pick(monkeypatch, mods):
    serve(monkeypatch, mods.common, [404, LEGACY])
    assert mods.common.look_up_binding("seat") == binding("CROOM")["Conversation"]


# publish and upload: same flag, same help text, same behaviour -------------

def route(monkeypatch, common, listing):
    """Serve publish-targets and record what gc is asked to send."""
    sent = []

    def fake_request(method, url, body=None, *, csrf=True, timeout=30.0):
        if method == "GET" and "/extmsg/publish-targets" in url:
            return listing
        sent.append((method, url.rsplit("/", 1)[-1], body))
        return {"Receipt": {"Delivered": True, "MessageID": "1.1", "FileID": "F1"}}

    monkeypatch.setattr(common, "_request", fake_request)
    return sent


def run_publish(mods, *flag):
    return mods.publish.main(["--session", "seat", "--body", "hi", *flag])


def run_upload(mods, tmp_path, *flag):
    f = tmp_path / "report.txt"
    f.write_text("payload", encoding="utf-8")
    return mods.upload.main(["--file", str(f), "--session", "seat", *flag])


CALLERS = [
    pytest.param(lambda mods, tmp_path, *f: run_publish(mods, *f), "outbound", id="publish"),
    pytest.param(lambda mods, tmp_path, *f: run_upload(mods, tmp_path, *f), "outbound-file", id="upload"),
]


@pytest.mark.parametrize("run,endpoint", CALLERS)
def test_flag_publishes_into_the_chosen_target(monkeypatch, mods, tmp_path, capsys, run, endpoint):
    sent = route(monkeypatch, mods.common, MULTI)
    assert run(mods, tmp_path, "--conversation-id", "DBBB") == 0
    (method, last, body), = sent
    assert (method, last) == ("POST", endpoint)
    # the chosen target's own envelope, kind included, not a guess
    assert body["conversation"] == {
        "scope_id": "test-city", "provider": "slack", "account_id": "T0TESTWS",
        "conversation_id": "DBBB", "kind": "dm"}


@pytest.mark.parametrize("run,endpoint", CALLERS)
def test_no_flag_with_several_targets_refuses_and_sends_nothing(monkeypatch, mods, tmp_path, run, endpoint):
    sent = route(monkeypatch, mods.common, MULTI)
    with pytest.raises(SystemExit) as refused:
        run(mods, tmp_path)
    assert "re-run this command with --conversation-id <id>" in str(refused.value)
    assert sent == []


@pytest.mark.parametrize("run,endpoint", CALLERS)
def test_flag_naming_a_non_target_refuses_and_sends_nothing(monkeypatch, mods, tmp_path, run, endpoint):
    sent = route(monkeypatch, mods.common, MULTI)
    with pytest.raises(SystemExit) as refused:
        run(mods, tmp_path, "--conversation-id", "CNOPE")
    message = str(refused.value)
    assert "is not a publish target" in message
    assert "CAAA" in message and "DBBB" in message and "CCCC" in message
    assert sent == []


@pytest.mark.parametrize("run,endpoint", CALLERS)
def test_no_flag_with_one_target_is_unchanged(monkeypatch, mods, tmp_path, run, endpoint):
    sent = route(monkeypatch, mods.common, targets(target("CROOM")))
    assert run(mods, tmp_path) == 0
    assert sent[0][2]["conversation"]["conversation_id"] == "CROOM"


def option_help(module, capsys):
    """The option's own entry in --help (not its mention in the usage line)."""
    with pytest.raises(SystemExit):
        module.main(["--help"])
    out = capsys.readouterr().out
    entry = re.search(r"^ +--conversation-id CONVERSATION_ID\b(.*?)(?=^ +-|\Z)",
                      out, re.S | re.M)
    assert entry, out
    return " ".join(("--conversation-id CONVERSATION_ID" + entry.group(1)).split())


def test_flag_spelling_and_help_text_match_reply_current(mods, capsys):
    expected = "--conversation-id CONVERSATION_ID Override Slack channel/DM id"
    for module in (mods.reply, mods.publish, mods.upload):
        assert option_help(module, capsys) == expected
