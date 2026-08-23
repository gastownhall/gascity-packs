"""Tests for slack upload's gc-vs-adapter routing path.

Mirror of ``test_slack_chat_reply_current``: by default ``gc slack
upload`` routes through gc's ``/extmsg/outbound-file`` so transcript
recording + peer fanout fire. ``--via adapter`` is preserved as the
diagnostic path that hits the local adapter directly.
"""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import pytest

PACK_DIR = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PACK_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv("GC_CITY_NAME", "test-city")
    monkeypatch.setenv("GC_CITY_PATH", str(tmp_path))
    monkeypatch.setenv("GC_API_BASE_URL", "http://127.0.0.1:8372")
    monkeypatch.setenv("SLACK_WORKSPACE_ID", "T0TESTWS")
    monkeypatch.setenv("GC_SESSION_ID", "gc-test-session")
    monkeypatch.delenv("GC_SLACK_ADAPTER_ENV", raising=False)


def _import_modules():
    for name in ("slack_chat_upload", "slack_intake_common"):
        sys.modules.pop(name, None)
    import slack_intake_common  # type: ignore
    import slack_chat_upload  # type: ignore
    return slack_chat_upload, slack_intake_common


def _fake_binding() -> dict[str, str]:
    return {
        "scope_id": "test-city",
        "provider": "slack",
        "account_id": "T0TESTWS",
        "conversation_id": "C0123ROOM",
        "kind": "room",
    }


def _make_file(tmp_path: pathlib.Path) -> pathlib.Path:
    p = tmp_path / "report.txt"
    p.write_text("payload bytes", encoding="utf-8")
    return p


def test_default_via_routes_through_gc_outbound_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["method"] = method
        captured["url"] = url
        captured["body"] = body
        captured["csrf"] = csrf
        return {"Receipt": {"Delivered": True, "FileID": "F123"}}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
        "--initial-comment", "hi peers",
    ])
    assert exit_code == 0
    assert captured["method"] == "POST"
    assert captured["url"] == (
        "http://127.0.0.1:8372/v0/city/test-city/extmsg/outbound-file"
    )
    assert captured["csrf"] is True
    body = captured["body"]
    assert body["session_id"] == "gc-test-session"
    assert body["conversation"]["conversation_id"] == "C0123ROOM"
    assert body["file_path"] == str(file_path.resolve())
    assert body["initial_comment"] == "hi peers"

    # Terse receipt by default (gp-9e7 item 4): no result envelope echo.
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "delivered": True,
        "file_id": "F123",
        "conversation_id": "C0123ROOM",
    }


def test_verbose_restores_full_envelope(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upload, common = _import_modules()

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        return {"Receipt": {"Delivered": True, "FileID": "F123"}}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
        "--verbose",
    ])
    assert exit_code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["via"] == "gc"
    assert out["session_id"] == "gc-test-session"
    assert out["result"]["Receipt"]["FileID"] == "F123"


def test_via_adapter_keeps_direct_adapter_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["method"] = method
        captured["url"] = url
        captured["body"] = body
        captured["csrf"] = csrf
        return {"delivered": True, "file_id": "F999"}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
        "--via", "adapter",
    ])
    assert exit_code == 0
    assert captured["url"].endswith("/publish-file")
    # No /extmsg/ prefix — adapter-direct path bypasses gc entirely.
    assert "/extmsg/" not in captured["url"]

    # Terse receipt: adapter-direct receipts summarize identically.
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "delivered": True,
        "file_id": "F999",
        "conversation_id": "C0123ROOM",
    }


def test_thread_ts_and_idempotency_propagate_through_gc_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["body"] = body
        return {"Receipt": {"Delivered": True, "FileID": "F1"}}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())

    file_path = _make_file(tmp_path)
    upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
        "--thread-ts", "1700000.000100",
        "--idempotency-key", "up-42",
        "--title", "Run 7",
        "--filename", "out.txt",
    ])
    body = captured["body"]
    assert body["reply_to_message_id"] == "1700000.000100"
    assert body["idempotency_key"] == "up-42"
    assert body["title"] == "Run 7"
    assert body["filename"] == "out.txt"


def test_thread_current_unwraps_helper_tuple(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Regression for the gc-j8h live-smoke bug.

    `find_latest_inbound_message_id_for_session` returns
    `tuple[str, dict]`; the upload script must extract `match[0]`
    rather than passing the whole tuple as `thread_ts`. Without
    the unpack, gc rejects the request with a 422 because
    `reply_to_message_id` arrives on the wire as a 2-element list
    instead of a string.
    """
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["body"] = body
        return {"Receipt": {"Delivered": True, "FileID": "F2"}}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())
    monkeypatch.setattr(
        common,
        "find_latest_inbound_message_id_for_session",
        lambda _sid: ("1700000700.000700", _fake_binding()),
    )

    file_path = _make_file(tmp_path)
    upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
        "--thread-current",
    ])
    body = captured["body"]
    # Critical: a plain string, NOT the (msg_id, conversation) tuple.
    assert body["reply_to_message_id"] == "1700000700.000700"
    assert isinstance(body["reply_to_message_id"], str)


# --- bindingless mode (--conversation-id), added for ci-ta49 / gp-8z7 -----
#
# Mirrors `gc slack publish-to-channel`: an explicit conversation id
# skips the extmsg-binding lookup and posts straight to the adapter's
# /publish-file, so sessions with no binding (mayor / chief-of-staff)
# can attach files to any channel.


def _forbid_binding_lookup(common, monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(_sid: str):
        raise AssertionError(
            "look_up_binding must not be called in bindingless mode")
    monkeypatch.setattr(common, "look_up_binding", _boom)


def test_conversation_id_posts_bindingless_via_adapter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["method"] = method
        captured["url"] = url
        captured["body"] = body
        return {"delivered": True, "file_id": "F0EVIDENCE"}

    monkeypatch.setattr(common, "_request", fake_request)
    _forbid_binding_lookup(common, monkeypatch)

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-mayor",
        "--conversation-id", "C0INCIDENT",
        "--initial-comment", "evidence photo",
    ])
    assert exit_code == 0
    assert captured["method"] == "POST"
    assert captured["url"].endswith("/publish-file")
    assert "/extmsg/" not in captured["url"]
    body = captured["body"]
    assert body["session_id"] == "gc-mayor"
    assert body["conversation"] == {
        "scope_id": "test-city",
        "provider": "slack",
        "account_id": "T0TESTWS",
        "conversation_id": "C0INCIDENT",
        "kind": "room",
    }
    assert body["initial_comment"] == "evidence photo"

    # Terse receipt by default (gp-9e7 item 4).
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "delivered": True,
        "file_id": "F0EVIDENCE",
        "conversation_id": "C0INCIDENT",
    }


def test_conversation_id_kind_and_thread_ts_propagate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    upload, common = _import_modules()
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        captured["body"] = body
        return {"delivered": True, "file_id": "F1"}

    monkeypatch.setattr(common, "_request", fake_request)
    _forbid_binding_lookup(common, monkeypatch)

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-mayor",
        "--conversation-id", "D0DMCHAN",
        "--kind", "dm",
        "--thread-ts", "1785000000.000200",
    ])
    assert exit_code == 0
    body = captured["body"]
    assert body["conversation"]["kind"] == "dm"
    assert body["reply_to_message_id"] == "1785000000.000200"


def test_conversation_id_delivered_false_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """HTTP 200 + delivered=false must exit 1, like publish-to-channel."""
    upload, common = _import_modules()

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        return {"delivered": False, "failure_kind": "auth",
                "error": "missing_scope"}

    monkeypatch.setattr(common, "_request", fake_request)
    _forbid_binding_lookup(common, monkeypatch)

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-mayor",
        "--conversation-id", "C0INCIDENT",
    ])
    assert exit_code == 1
    err = capsys.readouterr().err
    assert "delivered=false" in err
    assert "failure_kind=auth" in err


def test_conversation_id_schema_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upload, common = _import_modules()

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        return {"some_other_field": "value"}

    monkeypatch.setattr(common, "_request", fake_request)
    _forbid_binding_lookup(common, monkeypatch)

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-mayor",
        "--conversation-id", "C0INCIDENT",
    ])
    assert exit_code == 1
    assert "schema_mismatch" in capsys.readouterr().err


def test_binding_path_receipt_still_not_gated(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Pins the legacy contract: without --conversation-id, upload prints
    the receipt and exits 0 even when delivered=false (documented
    fall-through for missing_scope). Changing that is out of scope for
    gp-8z7 — this test exists so a future change to it is deliberate."""
    upload, common = _import_modules()

    def fake_request(method: str, url: str, body: dict[str, Any] | None = None,
                     *, csrf: bool = True, timeout: float = 30.0) -> dict[str, Any]:
        return {"Receipt": {"Delivered": False, "FailureKind": "auth"}}

    monkeypatch.setattr(common, "_request", fake_request)
    monkeypatch.setattr(common, "look_up_binding", lambda _sid: _fake_binding())

    file_path = _make_file(tmp_path)
    exit_code = upload.main([
        "--file", str(file_path),
        "--session", "gc-test-session",
    ])
    assert exit_code == 0


def test_conversation_id_rejects_via_gc(tmp_path: pathlib.Path) -> None:
    upload, _ = _import_modules()
    file_path = _make_file(tmp_path)
    with pytest.raises(SystemExit) as exc:
        upload.main([
            "--file", str(file_path),
            "--conversation-id", "C0INCIDENT",
            "--via", "gc",
        ])
    assert "--via gc" in str(exc.value)


def test_conversation_id_rejects_thread_current(tmp_path: pathlib.Path) -> None:
    upload, _ = _import_modules()
    file_path = _make_file(tmp_path)
    with pytest.raises(SystemExit) as exc:
        upload.main([
            "--file", str(file_path),
            "--conversation-id", "C0INCIDENT",
            "--thread-current",
        ])
    assert "--thread-ts" in str(exc.value)


def test_kind_requires_conversation_id(tmp_path: pathlib.Path) -> None:
    upload, _ = _import_modules()
    file_path = _make_file(tmp_path)
    with pytest.raises(SystemExit) as exc:
        upload.main([
            "--file", str(file_path),
            "--kind", "dm",
        ])
    assert "--conversation-id" in str(exc.value)


def test_conversation_id_requires_workspace_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    upload, common = _import_modules()
    monkeypatch.setenv("SLACK_WORKSPACE_ID", "")
    _forbid_binding_lookup(common, monkeypatch)
    file_path = _make_file(tmp_path)
    with pytest.raises(SystemExit) as exc:
        upload.main([
            "--file", str(file_path),
            "--session", "gc-mayor",
            "--conversation-id", "C0INCIDENT",
        ])
    assert "SLACK_WORKSPACE_ID" in str(exc.value)
