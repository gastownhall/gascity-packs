#!/usr/bin/env python3
"""Status-insensitive digests that bind a human approval to an artifact revision.

`digest <path>` prints `sha256:<64 lowercase hex>` over the file bytes with every
top-level front-matter `status` line removed, so flipping `status: draft` to
`status: approved` does not change the digest while any other edit does.

`check <path> --approved <value>` prints one JSON object
`{"result", "approved", "current", "status"}` and exits 0 on `match`, 1 on
`mismatch` or `unbound` (empty or not `sha256:<64 lowercase hex>`), and 2 when
the file cannot be read or on a usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

FENCE_RE = re.compile(rb"\A---\r?\n?\Z")
STATUS_LINE_RE = re.compile(rb"\Astatus[ \t]*:")
DIGEST_RE = re.compile(r"\Asha256:[0-9a-f]{64}\Z")


def _lines(data: bytes) -> list[bytes]:
    """Split on LF, keeping each line's terminator (LF or CRLF)."""
    lines = data.split(b"\n")
    out = [line + b"\n" for line in lines[:-1]]
    if lines[-1]:
        out.append(lines[-1])
    return out


def _front_matter_end(lines: list[bytes]) -> int | None:
    """Return the index of the closing `---` line, or None without front matter."""
    if not lines or not lines[0].endswith(b"\n") or not FENCE_RE.match(lines[0]):
        return None
    for index in range(1, len(lines)):
        if FENCE_RE.match(lines[index]):
            return index
    return None


def strip_status(data: bytes) -> bytes:
    lines = _lines(data)
    end = _front_matter_end(lines)
    if end is None:
        return data
    kept = [lines[0]]
    kept.extend(line for line in lines[1:end] if not STATUS_LINE_RE.match(line))
    kept.extend(lines[end:])
    return b"".join(kept)


def front_matter_status(data: bytes) -> str:
    """Return the first top-level front-matter `status` value, quotes stripped."""
    lines = _lines(data)
    end = _front_matter_end(lines)
    if end is None:
        return ""
    for line in lines[1:end]:
        if STATUS_LINE_RE.match(line):
            value = line.split(b":", 1)[1].decode("utf-8", errors="replace").strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].strip()
            return value
    return ""


def digest_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(strip_status(data)).hexdigest()


def read_plan(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        print(f"approval_digest: cannot read {path}: {exc}", file=sys.stderr)
        return None


def cmd_digest(args: argparse.Namespace) -> int:
    data = read_plan(args.path)
    if data is None:
        return 2
    print(digest_bytes(data))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    data = read_plan(args.path)
    if data is None:
        return 2
    approved = args.approved
    current = digest_bytes(data)
    if not DIGEST_RE.match(approved):
        result = "unbound"
    elif approved == current:
        result = "match"
    else:
        result = "mismatch"
    payload = {
        "result": result,
        "approved": approved,
        "current": current,
        "status": front_matter_status(data),
    }
    print(json.dumps(payload, sort_keys=True))
    return 0 if result == "match" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    digest = sub.add_parser("digest", help="print the status-insensitive digest of a file")
    digest.add_argument("path")
    digest.set_defaults(func=cmd_digest)
    check = sub.add_parser("check", help="compare a file's digest with an approved digest")
    check.add_argument("path")
    check.add_argument("--approved", required=True, help="approved digest (empty means unbound)")
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
