"""Claude-family sessions get multi-line text as a file and one typed line
naming it: a multi-line paste reaches Claude Code as a pasted-content block
it does not obey."""

from __future__ import annotations

import json
import os
import re
import time
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Dict, List

import pytest
from cityharness import City, in_thread
from fakehc.rawclient import raw_call

from gc_runtime_herdr_core.herdrcore import claudetext
from gc_runtime_herdr_core.herdrcore.metastore import Meta, MetaStore
from gc_runtime_herdr_core.herdrcore.reads import _collect_garbage
from gc_runtime_herdr_core.rpp.cancel import CancelToken

CLAUDE_ENV = {"GC_PROVIDER": "claude"}
NUDGE_LINE = re.compile(r"^Gas City sent you a message for this session in (\S+)\. Read that file and act on it now\.$")


STARTUP_LINE = re.compile(
    r"^(?:(\[[^\]]+\] .*•.*?) Your startup prompt is in|Gas City sent you your startup prompt in) (\S+)\. Read that file and follow it now\.$"
)
BEACON = "[city] rig/agent • 2026-12-07T18:44:41"
READY = {"command": "printf 'READY>\\n'; exec cat", "ready_prompt_prefix": "READY>"}


def wait_for(predicate: Callable[[], object], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def config(env: Dict[str, str], **fields: object) -> str:
    doc: Dict[str, object] = {"command": "cat", "env": env}
    doc.update(fields)
    return json.dumps(doc)


def start_with_turn(city: City, env: Dict[str, str], nudge: str, name: str = "mc-a") -> None:
    doc = {**READY, "env": env, "nudge": nudge}
    done = city.start(name, json.dumps(doc))
    assert done.code == 0, done.stderr


def object_dirs(city: City) -> List[Path]:
    root = prompts_dir(city)
    return sorted(root.iterdir()) if root.exists() else []


def prompts_dir(city: City) -> Path:
    return Path(city.context().pack_state) / "prompts"


def one_message_file(city: City) -> Path:
    [obj_dir] = list(prompts_dir(city).iterdir())
    assert obj_dir.stat().st_mode & 0o777 == 0o700
    [path] = [p for p in obj_dir.iterdir() if p.name.startswith("nudge-")]
    assert path.stat().st_mode & 0o777 == 0o600
    return path


def typed(city: City) -> List[str]:
    return city.fake.input_log(city.address("mc-a"))  # type: ignore[union-attr]


def test_a_multi_line_nudge_to_a_claude_session_is_a_file_and_one_typed_line(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    text = "line one\nline two\n"
    assert city.run("nudge", "mc-a", stdin=text.encode()).code == 0
    [line] = typed(city)
    found = NUDGE_LINE.match(line)
    assert found, line
    path = one_message_file(city)
    assert found.group(1) == str(path)
    assert path.read_text() == text


def test_a_multi_line_startup_prompt_is_an_owner_only_file_and_one_typed_line(city: City) -> None:
    text = f"{BEACON}\n\n# Role\nDo the work.\n"
    start_with_turn(city, CLAUDE_ENV, text)
    [line] = typed(city)
    found = STARTUP_LINE.match(line)
    assert found, line
    assert found.group(1) == BEACON
    [obj_dir] = object_dirs(city)
    assert obj_dir.stat().st_mode & 0o777 == 0o700
    path = obj_dir / "startup-prompt.md"
    assert found.group(2) == str(path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text() == text


def test_a_multi_line_startup_prompt_without_a_beacon_is_a_plain_naming_line(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, "# Role\nDo the work.\n")
    [line] = typed(city)
    found = STARTUP_LINE.match(line)
    assert found and found.group(1) is None, line


def test_a_single_line_nudge_to_a_claude_session_is_typed_unchanged_without_a_file(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("nudge", "mc-a", stdin=b"just one line").code == 0
    assert typed(city) == ["just one line"]
    assert object_dirs(city) == []


def test_a_resumed_start_types_the_file_naming_line(city: City) -> None:
    text = f"{BEACON}\n\nresume me\n"
    start_with_turn(city, CLAUDE_ENV, text)
    assert city.run("stop", "mc-a").code == 0
    assert object_dirs(city) == []
    start_with_turn(city, CLAUDE_ENV, text)
    [line] = typed(city)
    assert STARTUP_LINE.match(line), line
    [obj_dir] = object_dirs(city)
    assert (obj_dir / "startup-prompt.md").read_text() == text


@pytest.mark.parametrize("provider", ["codex", "kiro"])
def test_other_providers_are_typed_byte_for_byte_without_a_prompts_directory(city: City, provider: str) -> None:
    env = {"GC_PROVIDER": provider}
    assert city.start("mc-a", config(env)).code == 0
    text = "line one\nline two\n"
    assert city.run("nudge", "mc-a", stdin=text.encode()).code == 0
    assert typed(city) == [text]
    assert not prompts_dir(city).exists()
    start_with_turn(city, env, f"{BEACON}\nbody\n", name="mc-b")
    assert not prompts_dir(city).exists()


@pytest.mark.parametrize(
    "family, command, expected",
    [
        ("claude", "anything", True),
        ("Claude", "anything", True),
        ("codex", "/usr/bin/claude", False),
        ("copilot", "claude", False),
        ("opencode", "claude --flag", False),
        ("cursor", "claude", False),
        ("groq", "claude", False),
        ("vendor/groq", "claude", False),
        ("acme:cerebras@eu", "claude", False),
        ("my_groq", "claude", True),
        ("groqish", "claude", True),
        ("team-pi/agent", "claude", False),
        ("team-pi", "claude", False),
        ("omp/agent", "claude", False),
        ("team-omp", "claude", True),
        ("oh-my-pi", "claude", False),
        ("", "claude", True),
        ("", "/opt/bin/claude --model x", True),
        ("", "cat", False),
        ("", "", False),
        ("my-custom-agent", "/opt/bin/claude", True),
        ("my-custom-agent", "my-custom-agent", False),
    ],
)
def test_family_decision_table(family: str, command: str, expected: bool) -> None:
    assert claudetext.is_claude_session(family, command) is expected


def test_the_decision_is_taken_from_the_start_environment_and_command() -> None:
    assert claudetext.session_is_claude({"GC_PROVIDER": "claude"}, "cat") is True
    assert claudetext.session_is_claude({}, "/x/claude") is True
    assert claudetext.session_is_claude({"GC_PROVIDER": "codex"}, "/x/claude") is False


def test_metadata_written_before_the_claude_field_reads_as_not_claude(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    ctx = city.context()
    [path] = list(Path(ctx.state_dir("meta")).iterdir())
    doc = json.loads(path.read_text())
    assert doc["claude"] is True
    del doc["claude"]
    path.write_text(json.dumps(doc) + "\n")
    meta = MetaStore(ctx.state_dir("meta")).read(path.stem)
    assert isinstance(meta, Meta) and meta.claude is False
    assert city.run("nudge", "mc-a", stdin=b"a\nb\n").code == 0
    assert typed(city) == ["a\nb\n"]


def test_the_claude_decision_is_never_shown_by_get_meta_or_observe(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("get-meta", "mc-a", "claude").stdout == b""
    observed = city.run("observe", "mc-a", stdin=b"[]").text
    assert '"claude"' not in observed


def test_unreadable_metadata_types_the_text_unchanged_and_says_why_on_the_ops_stderr(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    [path] = list(Path(city.context().state_dir("meta")).iterdir())
    path.write_text("not json")
    text = "a\nb\n"
    done = city.run("nudge", "mc-a", stdin=text.encode())
    assert done.code == 0
    assert typed(city) == [text]
    assert object_dirs(city) == []
    assert "cannot be read" in done.stderr and "MetaError" in done.stderr


def test_unreadable_metadata_at_the_first_turn_says_why_on_the_starts_stderr(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    from gc_runtime_herdr_core.herdrcore import inputs

    deliver = inputs.deliver

    def corrupting(ctx: object, client: object, target: object, text: str, **kwargs: object) -> object:
        for path in Path(city.context().state_dir("meta")).iterdir():
            path.write_text("not json")
        return deliver(ctx, client, target, text, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(inputs, "deliver", corrupting)
    doc = {**READY, "env": CLAUDE_ENV, "nudge": "a\nb\n"}
    done = city.start("mc-a", json.dumps(doc))
    assert done.code == 0, done.stderr
    assert "cannot be read" in done.stderr and "MetaError" in done.stderr


def test_stop_removes_the_prompts_directory(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    assert len(object_dirs(city)) == 1
    assert city.run("stop", "mc-a").code == 0
    assert object_dirs(city) == []


def test_kill_object_removes_the_prompts_directory(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    assert len(object_dirs(city)) == 1
    obj = json.loads(city.run("observe", "mc-a", stdin=b"cat\n").stdout)["object"]
    assert city.run("set-meta", "mc-a", "GT_PROCESS_NAMES", stdin=b"not-running").code == 0
    done = city.run("kill-object", "mc-a", stdin=json.dumps({"object": obj, "mode": "zombie"}).encode())
    assert done.text.strip() == "killed", done.stderr
    assert object_dirs(city) == []


def test_a_start_that_recycles_a_broken_record_removes_its_prompts_directory(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    [old_dir] = object_dirs(city)
    old = city.address("mc-a")
    raw_call(city.paths.socket, "terminal.keep", {"terminal": old, "keep": True})
    city.fake.lose_holder(old)  # type: ignore[union-attr]
    done = city.start("mc-a", config(CLAUDE_ENV))
    assert done.code == 0, done.stderr
    assert not old_dir.exists()


def test_garbage_collection_removes_the_prompts_directory_of_an_ended_incarnation(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    assert len(object_dirs(city)) == 1
    ctx = city.context()
    [meta_file] = list(Path(ctx.state_dir("meta")).iterdir())
    aged = time.time() - 2 * 3600
    os.utime(meta_file, (aged, aged))
    _collect_garbage(city.context(), frozenset())
    assert object_dirs(city) == []
    assert list(Path(ctx.state_dir("meta")).iterdir()) == []


def test_a_launch_that_replaces_a_running_agent_removes_its_prompts_directory(city: City) -> None:
    assert city.run("provision", "mc-a", stdin=config(CLAUDE_ENV).encode()).code == 0
    assert city.run("launch", "mc-a", stdin=config(CLAUDE_ENV).encode()).code == 0
    assert city.run("nudge", "mc-a", stdin=b"a\nb\n").code == 0
    [old_dir] = object_dirs(city)
    done = city.run("launch", "mc-a", stdin=config(CLAUDE_ENV).encode())
    assert done.code == 0, done.stderr
    assert not old_dir.exists()


def test_a_canceled_start_forgets_the_prompts_directory_of_its_incarnation(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    removed: List[str] = []
    original = claudetext.remove_all

    def spy(pack_state: str, obj: str) -> None:
        removed.append(obj)
        original(pack_state, obj)

    monkeypatch.setattr(claudetext, "remove_all", spy)
    city.fake.delay_reply("terminal.run", 1.0)  # type: ignore[union-attr]
    cancel = CancelToken()
    results = []
    thread = in_thread(lambda: results.append(city.run("start", "mc-a", stdin=config(CLAUDE_ENV).encode(), cancel=cancel)))
    wait_for(lambda: city.fake.call_count("terminal.run") == 1)  # type: ignore[union-attr]
    cancel.cancel("terminated")
    thread.join(timeout=20)
    assert results and results[0].code == 1
    wait_for(lambda: len(removed) == 1)
    assert list(Path(city.context().state_dir("meta")).iterdir()) == []
    assert object_dirs(city) == []


def test_server_stop_removes_the_prompts_directory_of_every_session(city: City) -> None:
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    assert len(object_dirs(city)) == 1
    done = city.run("server-stop")
    assert done.code == 0, done.stderr
    assert object_dirs(city) == []


def nudge_files(obj_dir: Path) -> list[Path]:
    return sorted(obj_dir.glob("nudge-*.md"), key=lambda p: claudetext._nudge_order(p.name))


def test_the_next_nudge_prunes_nudge_files_older_than_a_day_and_keeps_fresh_ones(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    for body in (b"first\nfirst\n", b"old\nold\n", b"fresh\nfresh\n"):
        assert city.run("nudge", "mc-a", stdin=body).code == 0
    [obj_dir] = object_dirs(city)
    first, old, fresh = nudge_files(obj_dir)
    aged = time.time() - 25 * 3600
    os.utime(old, (aged, aged))
    assert city.run("nudge", "mc-a", stdin=b"newest\nnewest\n").code == 0
    names = {p.name for p in obj_dir.glob("nudge-*.md")}
    assert old.name not in names and fresh.name in names and first.name in names and len(names) == 3


def test_the_first_nudge_of_an_incarnation_survives_the_prune_however_old_it_is(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    role = "# Role\nDo the work.\n"
    assert city.run("nudge", "mc-a", stdin=role.encode()).code == 0
    assert city.run("nudge", "mc-a", stdin=b"second\nsecond\n").code == 0
    [obj_dir] = object_dirs(city)
    first, second = nudge_files(obj_dir)
    aged = time.time() - 30 * 3600
    for path in (first, second):
        os.utime(path, (aged, aged))
    assert city.run("nudge", "mc-a", stdin=b"third\nthird\n").code == 0
    names = {p.name for p in obj_dir.glob("nudge-*.md")}
    assert first.name in names and second.name not in names and len(names) == 2
    assert first.read_text() == role


def refuse_sends(city: City) -> None:
    city.fake.set_status(city.address("mc-a"), "blocked", kind="permission")  # type: ignore[union-attr]


def allow_sends(city: City) -> None:
    city.fake.set_status(city.address("mc-a"), "idle")  # type: ignore[union-attr]


def test_a_refused_nudge_leaves_no_file_and_the_delivered_retry_survives_the_prune(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    role = "# Role\nDo the work.\n"
    refuse_sends(city)
    refused = city.run("nudge", "mc-a", stdin=role.encode())
    assert refused.code == 80 and json.loads(refused.text)["outcome"] == "pending_interaction"
    [obj_dir] = object_dirs(city)
    assert nudge_files(obj_dir) == []
    allow_sends(city)
    assert city.run("nudge", "mc-a", stdin=role.encode()).code == 0
    [delivered] = nudge_files(obj_dir)
    assert delivered.name in typed(city)[-1]
    assert city.run("nudge", "mc-a", stdin=b"second\nsecond\n").code == 0
    aged = time.time() - 30 * 3600
    for path in nudge_files(obj_dir):
        os.utime(path, (aged, aged))
    assert city.run("nudge", "mc-a", stdin=b"third\nthird\n").code == 0
    names = {p.name for p in nudge_files(obj_dir)}
    assert delivered.name in names and len(names) == 2
    assert delivered.read_text() == role


def test_the_first_delivered_nudge_is_protected_even_when_a_refused_one_came_before_it(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    refuse_sends(city)
    assert city.run("nudge", "mc-a", stdin=b"orphan\norphan\n").code == 80
    allow_sends(city)
    assert city.run("nudge", "mc-a", stdin=b"mail\nmail\n").code == 0
    assert city.run("nudge", "mc-a", stdin=b"# Role\nDo the work.\n").code == 0
    [obj_dir] = object_dirs(city)
    mail, role = nudge_files(obj_dir)
    assert mail.read_text() == "mail\nmail\n"
    aged = time.time() - 30 * 3600
    for path in (mail, role):
        os.utime(path, (aged, aged))
    assert city.run("nudge", "mc-a", stdin=b"third\nthird\n").code == 0
    names = {p.name for p in nudge_files(obj_dir)}
    assert mail.name in names and role.name not in names and len(names) == 2


@pytest.mark.parametrize("body", [b"\n", b"\r\n\n"])
def test_text_of_only_line_breaks_types_nothing_for_a_claude_session(city: City, body: bytes) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    done = city.run("nudge", "mc-a", stdin=body)
    assert done.code == 80, done.stderr
    answer = json.loads(done.text)
    assert answer["outcome"] == "not_sent"
    assert "nothing was typed" in answer["detail"]
    assert typed(city) == []
    assert object_dirs(city) == []


def test_a_trailing_newline_does_not_make_a_one_line_nudge_a_file(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("nudge", "mc-a", stdin=b"just one line\n").code == 0
    assert city.run("nudge", "mc-a", stdin=b"another\r\n\n").code == 0
    assert typed(city) == ["just one line", "another"]
    assert object_dirs(city) == []


def test_two_nudges_in_one_clock_tick_keep_their_own_files(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time_ns", lambda: 1_700_000_000_000_000_000)
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("nudge", "mc-a", stdin=b"one\none\n").code == 0
    assert city.run("nudge", "mc-a", stdin=b"two\ntwo\n").code == 0
    [obj_dir] = object_dirs(city)
    assert sorted(p.read_text() for p in obj_dir.glob("nudge-*.md")) == ["one\none\n", "two\ntwo\n"]
    lines = typed(city)
    assert len(set(lines)) == 2


@pytest.mark.parametrize("damage, named", [("corrupt", "cannot be read"), ("absent", "no incarnation metadata")])
def test_unreadable_metadata_of_a_claude_session_types_nothing_and_reports_not_sent(city: City, damage: str, named: str) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    city.fake.set_status(city.address("mc-a"), "idle", app="claude")  # type: ignore[union-attr]
    [path] = list(Path(city.context().state_dir("meta")).iterdir())
    if damage == "corrupt":
        path.write_text("not json")
    else:
        path.unlink()
    done = city.run("nudge", "mc-a", stdin=b"a\nb\n")
    assert done.code == 80, done.stderr
    answer = json.loads(done.text)
    assert answer["outcome"] == "not_sent"
    assert named in answer["detail"] and "Claude" in answer["detail"]
    assert typed(city) == []
    assert object_dirs(city) == []


def test_a_program_is_claude_by_its_report_or_its_foreground_process() -> None:
    def record(app: str = "", foreground: object = None) -> SimpleNamespace:
        return SimpleNamespace(status=SimpleNamespace(app=app) if app else None, foreground=foreground)

    def process(name: str, *argv: str) -> SimpleNamespace:
        return SimpleNamespace(name=name, argv=argv)

    assert claudetext.looks_like_claude(record(app="claude"))  # type: ignore[arg-type]
    assert claudetext.looks_like_claude(record(foreground=process("claude", "claude", "--x")))  # type: ignore[arg-type]
    assert claudetext.looks_like_claude(record(foreground=process("node", "node", "/opt/bin/claude")))  # type: ignore[arg-type]
    assert not claudetext.looks_like_claude(record(app="codex", foreground=process("codex", "codex")))  # type: ignore[arg-type]
    assert not claudetext.looks_like_claude(record())  # type: ignore[arg-type]


def test_an_unwritable_message_directory_types_nothing_and_reports_not_sent(city: City) -> None:
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("nudge", "mc-a", stdin=b"a\nb\n").code == 0
    [obj_dir] = object_dirs(city)
    typed_before = typed(city)
    for child in obj_dir.iterdir():
        child.unlink()
    obj_dir.rmdir()
    obj_dir.write_text("a file where the message directory belongs")
    done = city.run("nudge", "mc-a", stdin=b"c\nd\n")
    assert done.code == 80, done.stderr
    answer = json.loads(done.text)
    assert answer["outcome"] == "not_sent"
    assert "nothing was typed" in answer["detail"]
    assert typed(city) == typed_before


@pytest.mark.parametrize("text", [f"{BEACON}\r# Role\rDo the work", f"{BEACON}\r# Role\nDo the work", f"{BEACON}\r\nDo the work", "plain\rtext"])
def test_the_startup_line_is_one_line_whatever_the_line_breaks(text: str) -> None:
    line = claudetext.startup_line(text, "/p/startup-prompt.md")
    assert not claudetext.is_multiline(line)
    assert "Do the work" not in line and "text" not in line


@pytest.mark.parametrize("obj", ["../meta", "/tmp/victim", "", ".", "..", "a" * 31, "A" * 32])
def test_a_name_that_is_not_an_incarnation_nonce_never_touches_the_filesystem(tmp_path: Path, obj: str) -> None:
    pack_state = tmp_path / "state"
    (pack_state / claudetext.PROMPTS_SUBDIR).mkdir(parents=True)
    victim = pack_state / "meta"
    victim.mkdir()
    (victim / "keep").write_text("x")
    outside = tmp_path / "victim"
    outside.mkdir()
    (outside / "keep").write_text("x")
    target = obj if obj != "/tmp/victim" else str(outside)
    (victim / "nudge-1.md").write_text("old")
    aged = time.time() - 48 * 3600
    os.utime(victim / "nudge-1.md", (aged, aged))
    claudetext.prune(SimpleNamespace(pack_state=str(pack_state)), target, time.time())  # type: ignore[arg-type]
    claudetext.remove_all(str(pack_state), target)
    assert (victim / "keep").exists() and (outside / "keep").exists()
    assert (victim / "nudge-1.md").exists()


def test_writing_a_message_for_a_name_that_is_not_a_nonce_is_refused(city: City) -> None:
    from gc_runtime_herdr_core.rpp.statedir import StateDirError

    with pytest.raises(StateDirError):
        claudetext.write_message(city.context(), "../meta", claudetext.STARTUP_FILE, "a\nb\n")


GC_AGED_S = 2 * 3600.0


def age(*paths: Path, seconds: float = GC_AGED_S) -> None:
    """Set each path's own mtime (never a symlink's target) ``seconds`` into the past."""
    then = time.time() - seconds
    for path in paths:
        os.utime(path, (then, then), follow_symlinks=False)


def stopped_session_dir(city: City) -> Path:
    """The prompts directory of an incarnation that was started, delivered a
    multi-line prompt and was stopped; the directory itself is gone."""
    start_with_turn(city, CLAUDE_ENV, f"{BEACON}\nbody\n")
    [obj_dir] = object_dirs(city)
    assert city.run("stop", "mc-a").code == 0
    assert not obj_dir.exists()
    return obj_dir


def recreate_as_a_racing_nudge(city: City, obj_dir: Path) -> Path:
    """Write a nudge file for a forgotten incarnation, as a nudge that read
    the metadata before ``forget`` does; this recreates the directory."""
    late = Path(claudetext.write_nudge(city.context(), obj_dir.name, "late\nnudge\n"))
    assert late.parent == obj_dir
    return late


def live_claude_session_with_role(city: City) -> tuple[Path, Path, Path]:
    """A running Claude session whose first delivered nudge (the role prompt)
    is recorded in ``first-nudge``: the directory, the role file, the mark."""
    assert city.start("mc-a", config(CLAUDE_ENV)).code == 0
    assert city.run("nudge", "mc-a", stdin=b"# Role\nDo the work.\n").code == 0
    [obj_dir] = object_dirs(city)
    [first] = nudge_files(obj_dir)
    mark = obj_dir / claudetext.FIRST_NUDGE_MARK
    assert mark.read_text() == first.name
    return obj_dir, first, mark


def test_garbage_collection_removes_a_prompts_directory_a_racing_nudge_recreated_after_stop(city: City) -> None:
    obj_dir = stopped_session_dir(city)
    late = recreate_as_a_racing_nudge(city, obj_dir)
    age(late, obj_dir)
    _collect_garbage(city.context(), frozenset())
    assert not obj_dir.exists()


def test_the_first_nudge_mark_never_recreates_the_directory_of_a_stopped_session(city: City) -> None:
    obj_dir = stopped_session_dir(city)
    claudetext.mark_first_delivered(city.context(), obj_dir.name, str(obj_dir / "nudge-1.md"))
    assert not obj_dir.exists()


def test_garbage_collection_keeps_the_aged_prompts_directory_of_a_live_session(city: City) -> None:
    obj_dir, first, mark = live_claude_session_with_role(city)
    ctx = city.context()
    [meta_file] = list(Path(ctx.state_dir("meta")).iterdir())
    meta_file.unlink()
    age(first, mark, obj_dir)
    _collect_garbage(ctx, frozenset({obj_dir.name}))
    assert first.read_text() == "# Role\nDo the work.\n"
    assert mark.read_text() == first.name


def test_garbage_collection_keeps_an_aged_prompts_directory_whose_metadata_is_fresh(city: City) -> None:
    obj_dir, first, mark = live_claude_session_with_role(city)
    age(first, mark, obj_dir)
    _collect_garbage(city.context(), frozenset())
    assert first.read_text() == "# Role\nDo the work.\n"
    assert mark.read_text() == first.name


def test_garbage_collection_keeps_an_orphan_until_everything_in_it_has_aged(city: City) -> None:
    obj_dir = stopped_session_dir(city)
    late = recreate_as_a_racing_nudge(city, obj_dir)
    _collect_garbage(city.context(), frozenset())
    assert late.exists()
    age(late, seconds=5)
    age(obj_dir)
    _collect_garbage(city.context(), frozenset())
    assert late.exists()
    age(late, obj_dir)
    _collect_garbage(city.context(), frozenset())
    assert not obj_dir.exists()


def test_garbage_collection_never_creates_the_prompts_directory(city: City) -> None:
    root = prompts_dir(city)
    assert not root.exists()
    _collect_garbage(city.context(), frozenset())
    assert not root.exists()


def test_garbage_collection_leaves_symlinks_files_and_other_names(city: City, tmp_path: Path) -> None:
    root = prompts_dir(city)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = tmp_path / "target"
    target.mkdir()
    (target / "nudge-1.md").write_text("x")
    link = root / ("a" * 32)
    link.symlink_to(target, target_is_directory=True)
    other = root / "not-a-nonce"
    other.mkdir()
    (other / "nudge-1.md").write_text("x")
    plain = root / ("b" * 32)
    plain.write_text("x")
    orphan = root / ("d" * 32)
    orphan.mkdir()
    (orphan / "nudge-1.md").write_text("x")
    age(target / "nudge-1.md", target, link, other / "nudge-1.md", other, plain, orphan / "nudge-1.md", orphan)
    _collect_garbage(city.context(), frozenset())
    assert not orphan.exists()
    assert link.is_symlink() and (target / "nudge-1.md").read_text() == "x"
    assert (other / "nudge-1.md").read_text() == "x"
    assert plain.read_text() == "x"


class OtherUidOs:
    """``os`` as ``claudetext`` sees it when another user runs the process; the
    state-dir ownership checks elsewhere keep the real uid."""

    def __getattr__(self, name: str) -> object:
        return getattr(os, name)

    @staticmethod
    def getuid() -> int:
        return os.getuid() + 1


def aged_foreign_candidate(city: City) -> Path:
    root = prompts_dir(city)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    foreign = root / ("c" * 32)
    foreign.mkdir()
    (foreign / "nudge-1.md").write_text("x")
    age(foreign / "nudge-1.md", foreign)
    return foreign


def test_garbage_collection_leaves_a_prompts_root_another_user_owns(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    foreign = aged_foreign_candidate(city)
    ctx = city.context()
    monkeypatch.setattr(claudetext, "os", OtherUidOs())
    _collect_garbage(ctx, frozenset())
    assert (foreign / "nudge-1.md").read_text() == "x"
    monkeypatch.undo()
    _collect_garbage(ctx, frozenset())
    assert not foreign.exists()


class ForeignChildOs:
    """``os`` as ``claudetext`` sees it when ``child`` is owned by another
    user and everything else by the caller."""

    def __init__(self, child: Path) -> None:
        self.child = str(child)

    def __getattr__(self, name: str) -> object:
        return getattr(os, name)

    def lstat(self, path: str) -> object:
        info = os.lstat(path)
        if str(path) != self.child:
            return info
        return types.SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid + 1, st_mtime=info.st_mtime)


def test_garbage_collection_leaves_a_directory_another_user_owns(city: City, monkeypatch: pytest.MonkeyPatch) -> None:
    foreign = aged_foreign_candidate(city)
    ctx = city.context()
    monkeypatch.setattr(claudetext, "os", ForeignChildOs(foreign))
    _collect_garbage(ctx, frozenset())
    assert (foreign / "nudge-1.md").read_text() == "x"
    monkeypatch.undo()
    _collect_garbage(ctx, frozenset())
    assert not foreign.exists()


def test_garbage_collection_does_not_follow_a_symlinked_prompts_root(city: City, tmp_path: Path) -> None:
    victim_root = tmp_path / "victim_root"
    victim = victim_root / ("e" * 32)
    victim.mkdir(parents=True)
    precious = victim / "precious.txt"
    precious.write_text("x")
    age(precious, victim)
    prompts_dir(city).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    prompts_dir(city).symlink_to(victim_root, target_is_directory=True)
    _collect_garbage(city.context(), frozenset())
    assert prompts_dir(city).is_symlink()
    assert precious.read_text() == "x"


def test_garbage_collection_keeps_an_orphan_whose_directory_changed_recently(city: City) -> None:
    root = prompts_dir(city)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    orphan = root / ("d" * 32)
    orphan.mkdir()
    old = orphan / "nudge-1.md"
    old.write_text("x")
    age(old)
    _collect_garbage(city.context(), frozenset())
    assert old.exists()


def test_the_first_nudge_mark_is_not_written_through_a_symlinked_directory(city: City, tmp_path: Path) -> None:
    ctx = city.context()
    target = tmp_path / "target"
    target.mkdir()
    root = prompts_dir(city)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    obj = "f" * 32
    (root / obj).symlink_to(target, target_is_directory=True)
    claudetext.mark_first_delivered(ctx, obj, str(root / obj / "nudge-1.md"))
    assert list(target.iterdir()) == []
