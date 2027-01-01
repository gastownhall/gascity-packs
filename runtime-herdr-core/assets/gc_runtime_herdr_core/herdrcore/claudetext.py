"""Multi-line text for a Claude-family session: a file and one typed line.

Claude Code wraps a multi-line terminal paste in a pasted-content block and
does not obey it unless the user's own message asks it to. For a session
that is Claude-family, :func:`.inputs.deliver` writes multi-line text to an
owner-only file and types one line that names the file; a typed line that
asks the agent to read a file is the user's own message.

Files live in ``<pack state>/prompts/<gc.obj>/``, a 0700 directory per
incarnation, mode 0600 each:

* ``startup-prompt.md``, replaced by the next start of the incarnation;
* ``nudge-<unixnano>[-<n>].md``, one per multi-line nudge, never replacing
  another; the file of the first nudge hc took (gc queues the role prompt as
  the first nudge) stays for the life of the incarnation, recorded in
  ``first-nudge`` once the line naming it was delivered, and the others are
  pruned (by age, :data:`NUDGE_FILE_MAX_AGE_S`) when the next nudge file is
  written. A file whose line hc refused to type is removed at once.

The directory goes with the incarnation's metadata file: ``forget``
(``stop``) removes it with the metadata, and so does the inventory's
garbage collection. A nudge racing ``stop`` can write its file after that
and recreate the directory, so the garbage collection also removes
(:func:`collect_orphans`) any prompts directory with no metadata file and
no live box once everything in it is older than the GC age
(``reads.META_GC_AGE_S``). The first-nudge mark never creates the
directory.

Whether a session is Claude-family is decided once, at start, by
:func:`is_claude_session` and kept in :attr:`.metastore.Meta.claude`.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import time
from typing import AbstractSet, Final, Mapping, Tuple

from ..hc.types import Terminal
from ..rpp.statedir import StateDirError
from .config import write_private_file
from .context import OpContext
from .naming import is_object_nonce

PROMPTS_SUBDIR: Final = "prompts"
STARTUP_FILE: Final = "startup-prompt.md"
NUDGE_PREFIX: Final = "nudge-"
FIRST_NUDGE_MARK: Final = "first-nudge"
NUDGE_FILE_MAX_AGE_S: Final = 24 * 3600.0
_NUDGE_NAME_ATTEMPTS: Final = 1000

PROVIDER_ENV: Final = "GC_PROVIDER"
"""The start environment variable carrying gc's provider name."""

_CLAUDE: Final = "claude"

_OTHER_AFFIXED: Final = ("auggie", "amp", "cursor", "grok", "pi")
_OTHER_PATHLIKE: Final = ("omp",)
_OTHER_EXACT: Final = ("cursor-agent",)
_OTHER_BY_SUBSTRING: Final = (
    "sourcegraph-amp",
    "codex",
    "copilot",
    "kiro",
    "gemini",
    "kimi",
    "mimocode",
    "opencode",
    "zcode",
    "antigravity",
    "oh-my-pi",
    "-pi/",
)
_OTHER_COMPONENTS: Final = ("groq", "cerebras")
"""The provider names gc's ``sessionlog.ProviderFamily``
(gastownhall/gascity ``internal/sessionlog/reader.go``) maps to a
family other than Claude: the name itself, or with a ``/`` prefix or a ``/``
or ``-`` suffix (affixed; ``omp`` only with the ``/`` forms); by substring; or as a ``/``, ``:`` or ``@``
separated component after ``_`` becomes ``-`` (components). Such a provider
is never Claude, even behind a ``claude`` executable."""

_BEACON: Final = re.compile(r"^\[[^\]\r\n]+\] [^\r\n]*•[^\r\n]*$")
_LINE_BREAK: Final = re.compile(r"[\r\n]")


def _is_known_other_family(name: str) -> bool:
    if name in _OTHER_EXACT or any(part in name for part in _OTHER_BY_SUBSTRING):
        return True
    if any(name == word or name.startswith(word + "/") or name.endswith("/" + word) or name.endswith("-" + word) for word in _OTHER_AFFIXED):
        return True
    if any(name == word or name.startswith(word + "/") or name.endswith("/" + word) for word in _OTHER_PATHLIKE):
        return True
    parts = re.split(r"[/:@]", name.replace("_", "-"))
    return any(part in _OTHER_COMPONENTS for part in parts)


def is_claude_session(family: str, command: str) -> bool:
    """Whether a session's agent is Claude Code.

    ``family`` is gc's provider name for the session (``GC_PROVIDER``).
    ``claude`` is Claude; a provider gc knows as another family is not, even
    behind a claude executable; for an empty or custom provider the basename
    of the command's first word decides. When that cannot decide, the
    answer is no."""
    name = family.strip().lower()
    if name == _CLAUDE:
        return True
    if name and _is_known_other_family(name):
        return False
    words = command.split()
    return bool(words) and os.path.basename(words[0]) == _CLAUDE


def session_is_claude(env: Mapping[str, str], command: str) -> bool:
    """:func:`is_claude_session` for a start config's environment and command."""
    return is_claude_session(env.get(PROVIDER_ENV, ""), command)


def is_multiline(text: str) -> bool:
    return "\n" in text or "\r" in text


def strip_trailing_newlines(text: str) -> str:
    """``text`` without the line breaks that end it (a nudge read from stdin
    ends in one); the lines inside stay."""
    return text.rstrip("\r\n")


def looks_like_claude(record: Terminal) -> bool:
    """Whether a live record's program is Claude Code, judged from the
    record alone: the program reports itself as ``claude``, or the process
    in the foreground is a claude executable or runs a claude script. Used
    only when the session's metadata cannot say."""
    if record.status is not None and record.status.app.lower() == _CLAUDE:
        return True
    foreground = record.foreground
    if foreground is None:
        return False
    return any(os.path.basename(word).lower() in (_CLAUDE, _CLAUDE + ".js") for word in (foreground.name, *foreground.argv[:2]))


def prompts_path(pack_state: str, obj: str) -> str:
    """An incarnation's message directory; nothing is created. ``obj`` names
    a file, so only an incarnation nonce is accepted."""
    if not is_object_nonce(obj):
        raise StateDirError("not an incarnation nonce")
    return os.path.join(pack_state, PROMPTS_SUBDIR, obj)


def nudge_file_name(attempt: int = 0) -> str:
    """``nudge-<unixnano>.md``; ``attempt`` > 0 adds ``-<attempt>``, for a
    second nudge in the same clock tick."""
    suffix = f"-{attempt}" if attempt else ""
    return f"{NUDGE_PREFIX}{time.time_ns()}{suffix}.md"


def _nudge_order(name: str) -> Tuple[int, int, str]:
    stem = name[len(NUDGE_PREFIX) :].removesuffix(".md")
    stamp, _, attempt = stem.partition("-")
    return (int(stamp) if stamp.isdigit() else sys.maxsize, int(attempt) if attempt.isdigit() else 0, name)


def write_message(ctx: OpContext, obj: str, key: str, text: str) -> str:
    """Write ``text`` as ``key`` in the incarnation's message directory
    (0700, the file 0600, replaced atomically) and return the file's path.

    Raises :class:`~..rpp.statedir.StateDirError` or :class:`OSError` when it
    cannot be written."""
    if not is_object_nonce(obj):
        raise StateDirError("not an incarnation nonce")
    directory = ctx.state_dir(PROMPTS_SUBDIR, obj)
    path = os.path.join(directory, key)
    write_private_file(path, text.encode("utf-8"))
    return path


def write_nudge(ctx: OpContext, obj: str, text: str) -> str:
    """Write ``text`` as a new nudge file (0600) that replaces no other, and
    return its path. A name taken in the same clock tick gets a counter.

    Raises :class:`~..rpp.statedir.StateDirError` or :class:`OSError` when it
    cannot be written."""
    if not is_object_nonce(obj):
        raise StateDirError("not an incarnation nonce")
    directory = ctx.state_dir(PROMPTS_SUBDIR, obj)
    data = text.encode("utf-8")
    for attempt in range(_NUDGE_NAME_ATTEMPTS):
        path = os.path.join(directory, nudge_file_name(attempt))
        try:
            write_private_file(path, data, replace=False)
        except FileExistsError:
            continue
        return path
    raise OSError("no free nudge file name")


def startup_line(text: str, path: str) -> str:
    """The one line typed for a multi-line startup prompt. A first line that
    is a beacon (``[city] rig/agent • time``) stays in it."""
    broken = _LINE_BREAK.search(text)
    first = (text if broken is None else text[: broken.start()]).strip()
    if _BEACON.match(first):
        return f"{first} Your startup prompt is in {path}. Read that file and follow it now."
    return f"Gas City sent you your startup prompt in {path}. Read that file and follow it now."


def nudge_line(path: str) -> str:
    return f"Gas City sent you a message for this session in {path}. Read that file and act on it now."


def mark_first_delivered(ctx: OpContext, obj: str, path: str) -> None:
    """Record ``path``, a nudge file whose naming line was delivered, as the
    incarnation's first, unless one is recorded already. Best effort: a mark
    that cannot be written only leaves the file prunable."""
    try:
        write_message_new(ctx, obj, FIRST_NUDGE_MARK, os.path.basename(path))
    except (StateDirError, OSError):
        pass


def write_message_new(ctx: OpContext, obj: str, key: str, text: str) -> None:
    """:func:`write_message` for a key that is free, in a directory that
    exists: it is never created, so a mark written after ``forget`` cannot
    bring it back. :class:`FileExistsError` when the key is taken,
    :class:`FileNotFoundError` when the directory is gone."""
    uid = os.getuid()
    _require_own_dir(os.path.join(ctx.pack_state, PROMPTS_SUBDIR), uid)
    directory = prompts_path(ctx.pack_state, obj)
    _require_own_dir(directory, uid)
    write_private_file(os.path.join(directory, key), text.encode("utf-8"), replace=False)


def _require_own_dir(directory: str, uid: int) -> None:
    """Raise :class:`StateDirError` unless ``directory`` is a real directory
    ``uid`` owns; nothing is created or chmodded, and a missing directory
    raises :class:`FileNotFoundError`."""
    info = os.lstat(directory)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid:
        raise StateDirError(f"{directory} is not a directory this user owns")


def discard_nudge(path: str) -> None:
    """Remove a nudge file whose line was never typed."""
    try:
        os.unlink(path)
    except OSError:
        pass


def _first_delivered(directory: str) -> str:
    try:
        with open(os.path.join(directory, FIRST_NUDGE_MARK), encoding="utf-8") as mark:
            name = mark.read(256)
    except (OSError, UnicodeDecodeError):
        return ""
    return name if name.startswith(NUDGE_PREFIX) and os.path.basename(name) == name else ""


def prune(ctx: OpContext, obj: str, now: float) -> None:
    """Remove the incarnation's nudge files older than
    :data:`NUDGE_FILE_MAX_AGE_S` at ``now`` (epoch seconds); fresh ones stay,
    and so does the file of the first nudge delivered: gc queues the role
    prompt as the incarnation's first nudge, and the typed line may name it
    long after."""
    try:
        directory = prompts_path(ctx.pack_state, obj)
        names = os.listdir(directory)
    except (StateDirError, OSError):
        return
    keep = _first_delivered(directory)
    for name in names:
        if not (name.startswith(NUDGE_PREFIX) and name.endswith(".md")) or name == keep:
            continue
        path = os.path.join(directory, name)
        try:
            if now - os.lstat(path).st_mtime > NUDGE_FILE_MAX_AGE_S:
                os.unlink(path)
        except OSError:
            continue


def remove_all(pack_state: str, obj: str) -> None:
    """Remove the incarnation's message directory, when it has one. The
    directory holds only files, so no recursive removal (and no ``shutil``,
    which every op would load) is needed."""
    try:
        directory = prompts_path(pack_state, obj)
        names = os.listdir(directory)
    except (StateDirError, OSError):
        return
    for name in names:
        try:
            os.unlink(os.path.join(directory, name))
        except OSError:
            continue
    try:
        os.rmdir(directory)
    except OSError:
        pass


def _aged_orphan(directory: str, uid: int, cutoff: float) -> bool:
    """Whether ``directory`` is a real directory ``uid`` owns whose own mtime
    and every entry's are at or before ``cutoff``. A symlink is never
    followed; any error answers no."""
    try:
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mtime > cutoff:
            return False
        for name in os.listdir(directory):
            if os.lstat(os.path.join(directory, name)).st_mtime > cutoff:
                return False
    except OSError:
        return False
    return True


def collect_orphans(pack_state: str, keep: AbstractSet[str], now: float, max_age: float) -> None:
    """Remove each incarnation's message directory that is not in ``keep``
    and in which nothing changed for ``max_age`` seconds before ``now``.

    A nudge racing ``stop`` can recreate a directory after ``forget``
    removed it; no metadata file names it then, and nonces are never reused.
    Nothing is created or chmodded: a missing ``prompts`` directory means
    nothing to do. Only nonce-named, real, own directories under a real, own
    ``prompts`` directory are removed;
    errors leave the entry for the next pass."""
    uid = os.getuid()
    root = os.path.join(pack_state, PROMPTS_SUBDIR)
    try:
        _require_own_dir(root, uid)
        names = os.listdir(root)
    except (StateDirError, OSError):
        return
    cutoff = now - max_age
    for name in names:
        if not is_object_nonce(name) or name in keep:
            continue
        if _aged_orphan(prompts_path(pack_state, name), uid, cutoff):
            remove_all(pack_state, name)
