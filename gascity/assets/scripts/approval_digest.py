#!/usr/bin/env python3
"""Status-insensitive digests that bind a human approval to an artifact revision.

`digest <path>` prints `sha256:<64 lowercase hex>` over the file bytes with every
top-level front-matter `status` line removed, so flipping `status: draft` to
`status: approved` does not change the digest while any other edit does.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

FENCE_RE = re.compile(rb"\A---\r?\n?\Z")
STATUS_LINE_RE = re.compile(rb"\Astatus[ \t]*:")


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    digest = sub.add_parser("digest", help="print the status-insensitive digest of a file")
    digest.add_argument("path")
    digest.set_defaults(func=cmd_digest)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
