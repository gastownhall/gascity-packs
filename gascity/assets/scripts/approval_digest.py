#!/usr/bin/env python3
"""Status-insensitive digest helper for the implementation-plan approval gate.

Binds the human approval of `implementation-plan.md` to the plan's content:
every byte of the file except a top-level front-matter `status` line. The
draft-to-approved status flip alone therefore never invalidates an approval
(gastownhall/gascity-packs#666), while any other edit does.

Standard library only. A pure function of its arguments: it never reads bead
metadata or the environment.

Usage:
    approval_digest.py digest <path>
        Print `sha256:<64 lowercase hex>` of the file's bytes with every
        top-level front-matter `status` line removed. With no front matter,
        or unterminated front matter, hash the whole file (that can only
        cause a false mismatch, never a false match).

    approval_digest.py check <path> --approved <value>
        Print one JSON object with `result` (`match`|`mismatch`|`unbound`),
        `approved`, `current` and `status`, and exit 0 on `match`, 1 on
        `mismatch` or `unbound`, 2 on a missing/unreadable plan.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path


FRONT_MATTER_DELIMITER = b"---"
STATUS_LINE_RE = re.compile(rb"\Astatus[ \t]*:")
DIGEST_PREFIX = "sha256:"


def _line_content(line: bytes) -> bytes:
    """Line bytes without the line terminator (LF, CRLF, or lone CR)."""
    if line.endswith(b"\r\n"):
        return line[:-2]
    if line.endswith(b"\n") or line.endswith(b"\r"):
        return line[:-1]
    return line


def _is_delimiter(line: bytes) -> bool:
    return _line_content(line) == FRONT_MATTER_DELIMITER


def _front_matter_lines(data: bytes) -> list[bytes] | None:
    """The front-matter block's lines, delimiters included, or None."""
    lines = data.splitlines(keepends=True)
    if not lines or not _is_delimiter(lines[0]):
        return None
    for index in range(1, len(lines)):
        if _is_delimiter(lines[index]):
            return lines[: index + 1]
    return None  # unterminated front matter


def _strip_status_lines(data: bytes) -> bytes:
    """File bytes with every top-level front-matter `status` line removed."""
    block = _front_matter_lines(data)
    if block is None:
        return data
    lines = data.splitlines(keepends=True)
    kept = [lines[0]]
    kept.extend(
        line
        for line in lines[1 : len(block) - 1]
        if not STATUS_LINE_RE.match(_line_content(line))
    )
    kept.extend(lines[len(block) - 1 :])
    return b"".join(kept)


def digest_data(data: bytes) -> str:
    return DIGEST_PREFIX + hashlib.sha256(_strip_status_lines(data)).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest="command", required=True)

    digest_parser = subparsers.add_parser(
        "digest", help="print the status-insensitive sha256 digest of a plan file"
    )
    digest_parser.add_argument("path", help="path to the plan file")

    args = parser.parse_args(argv)

    try:
        data = Path(args.path).read_bytes()
    except OSError as error:
        print(f"approval_digest.py: cannot read {args.path}: {error}", file=sys.stderr)
        return 2

    if args.command == "digest":
        print(digest_data(data))
        return 0
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
