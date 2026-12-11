"""Tests for the status-insensitive plan approval digest helper.

The digest binds the implementation-plan human gate to the plan's content:
every byte except a top-level front-matter `status` line, so the draft to
approved status flip alone never invalidates an approval (#666).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest


SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "assets" / "scripts" / "approval_digest.py"

DIGEST_RE = r"sha256:[0-9a-f]{64}"


def digest_of(path: pathlib.Path) -> str:
    result = run_cli("digest", str(path))
    if result.returncode != 0:
        raise AssertionError(f"digest failed for {path}: {result.stderr}")
    value = result.stdout.strip()
    assert re.fullmatch(DIGEST_RE, value), f"not a digest: {value!r}"
    return value


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
    )


def write_plan(directory: pathlib.Path, name: str, data: str) -> pathlib.Path:
    path = directory / name
    path.write_text(data, encoding="utf-8", newline="")
    return path


PLAN_DRAFT = (
    "---\n"
    "status: draft\n"
    "title: Fix the plan approval gate\n"
    "---\n"
    "\n"
    "Body text.\n"
)


class DigestTests(unittest.TestCase):
    def test_helper_is_executable(self) -> None:
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_status_flip_keeps_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            draft = write_plan(directory, "draft.md", PLAN_DRAFT)
            approved = write_plan(
                directory,
                "approved.md",
                PLAN_DRAFT.replace("status: draft", "status: approved"),
            )
            no_status = write_plan(
                directory,
                "no-status.md",
                PLAN_DRAFT.replace("status: draft\n", ""),
            )
            digests = {digest_of(path) for path in (draft, approved, no_status)}
        self.assertEqual(len(digests), 1, "status flip alone must not change the digest")

    def test_body_edit_changes_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            before = write_plan(directory, "before.md", PLAN_DRAFT)
            after = write_plan(
                directory,
                "after.md",
                PLAN_DRAFT.replace("Body text.", "Body text changed."),
            )
            self.assertNotEqual(
                run_cli("digest", str(before)).stdout,
                run_cli("digest", str(after)).stdout,
            )

    def test_other_front_matter_key_changes_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            before = write_plan(directory, "before.md", PLAN_DRAFT)
            after = write_plan(
                directory,
                "after.md",
                PLAN_DRAFT.replace("title: Fix the plan approval gate", "title: Another title"),
            )
            self.assertNotEqual(
                run_cli("digest", str(before)).stdout,
                run_cli("digest", str(after)).stdout,
            )

    def test_nested_status_key_changes_digest(self) -> None:
        plan = (
            "---\n"
            "status: draft\n"
            "review:\n"
            "  status: draft\n"
            "---\n"
            "\n"
            "Body text.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            before = write_plan(directory, "before.md", plan)
            after = write_plan(
                directory,
                "after.md",
                plan.replace("  status: draft", "  status: approved"),
            )
            self.assertNotEqual(
                run_cli("digest", str(before)).stdout,
                run_cli("digest", str(after)).stdout,
            )

    def test_status_line_in_body_changes_digest(self) -> None:
        plan = "---\ntitle: Fix the plan approval gate\n---\n\nstatus: draft\nBody text.\n"
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            before = write_plan(directory, "before.md", plan)
            after = write_plan(directory, "after.md", plan.replace("status: draft", "status: approved"))
            self.assertNotEqual(
                run_cli("digest", str(before)).stdout,
                run_cli("digest", str(after)).stdout,
            )

    def test_no_front_matter_hashes_whole_file(self) -> None:
        data = "No front matter here.\nstatus: draft\nBody text.\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", data)
            result = run_cli("digest", str(path))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout.strip(),
            "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest(),
        )

    def test_unterminated_front_matter_hashes_whole_file(self) -> None:
        data = "---\nstatus: draft\nBody text without closing delimiter.\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", data)
            result = run_cli("digest", str(path))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout.strip(),
            "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest(),
        )

    def test_crlf_status_flip_keeps_digest(self) -> None:
        plan = "---\r\nstatus: draft\r\ntitle: Fix the plan approval gate\r\n---\r\n\r\nBody text.\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            draft = write_plan(directory, "draft.md", plan)
            approved = write_plan(
                directory,
                "approved.md",
                plan.replace("status: draft", "status: approved"),
            )
            self.assertEqual(digest_of(draft), digest_of(approved))

    def test_line_ending_change_changes_digest(self) -> None:
        lf = PLAN_DRAFT
        crlf = PLAN_DRAFT.replace("\n", "\r\n")
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            lf_plan = write_plan(directory, "lf.md", lf)
            crlf_plan = write_plan(directory, "crlf.md", crlf)
            self.assertNotEqual(
                run_cli("digest", str(lf_plan)).stdout,
                run_cli("digest", str(crlf_plan)).stdout,
            )


class CheckTests(unittest.TestCase):
    def test_check_match_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", PLAN_DRAFT)
            approved = digest_of(path)
            result = run_cli("check", str(path), "--approved", approved)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["result"], "match")
        self.assertEqual(payload["approved"], approved)
        self.assertEqual(payload["current"], approved)
        self.assertEqual(payload["status"], "draft")

    def test_check_mismatch_exits_1_with_both_digests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            path = write_plan(directory, "plan.md", PLAN_DRAFT)
            approved = digest_of(path)
            changed = write_plan(
                directory,
                "changed.md",
                PLAN_DRAFT.replace("Body text.", "Body text changed."),
            )
            current = digest_of(changed)
            result = run_cli("check", str(changed), "--approved", approved)
        self.assertEqual(result.returncode, 1, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["result"], "mismatch")
        self.assertEqual(payload["approved"], approved)
        self.assertEqual(payload["current"], current)

    def test_check_empty_approved_is_unbound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", PLAN_DRAFT)
            result = run_cli("check", str(path), "--approved", "")
        self.assertEqual(result.returncode, 1, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["result"], "unbound")
        self.assertEqual(payload["approved"], "")

    def test_check_schemeless_or_uppercase_hex_is_unbound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", PLAN_DRAFT)
            for value in (
                digest_of(path).removeprefix("sha256:"),
                "sha256:" + digest_of(path).removeprefix("sha256:").upper(),
            ):
                with self.subTest(approved=value):
                    result = run_cli("check", str(path), "--approved", value)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    payload = json.loads(result.stdout)
                    self.assertEqual(payload["result"], "unbound")

    def test_check_reports_front_matter_status(self) -> None:
        quoted = PLAN_DRAFT.replace("status: draft", 'status: "approved"')
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plan(pathlib.Path(tmp), "plan.md", quoted)
            result = run_cli("check", str(path), "--approved", digest_of(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "approved")

    def test_check_missing_plan_exits_2(self) -> None:
        result = run_cli("check", "/nonexistent/plan.md", "--approved", "sha256:" + "0" * 64)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr)


if __name__ == "__main__":
    unittest.main()
