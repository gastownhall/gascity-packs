from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest


SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[1] / "assets" / "scripts" / "approval_digest.py"
DIGEST_RE = re.compile(r"\Asha256:[0-9a-f]{64}\Z")

PLAN = (
    "---\n"
    "title: Fix issue 666\n"
    "status: draft\n"
    "review:\n"
    "  status: pending\n"
    "---\n"
    "# Implementation plan\n"
    "\n"
    "Bind approval to the approved revision.\n"
)


def load_module():
    spec = importlib.util.spec_from_file_location("gc_approval_digest", SCRIPT_PATH)
    if spec is None or spec.loader is None:
        raise AssertionError("could not load approval_digest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class ApprovalDigestTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str, data: str | bytes) -> pathlib.Path:
        path = self.tmp / name
        if isinstance(data, str):
            data = data.encode("utf-8")
        path.write_bytes(data)
        return path

    def digest(self, data: str | bytes) -> str:
        path = self.write("digest-input.md", data)
        result = run_cli("digest", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        value = result.stdout.strip()
        self.assertRegex(value, DIGEST_RE)
        return value

    def test_helper_is_executable(self) -> None:
        self.assertTrue(os.access(SCRIPT_PATH, os.X_OK))
        self.assertTrue(SCRIPT_PATH.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3\n"))
        load_module()

    def test_status_flip_keeps_digest(self) -> None:
        draft = self.digest(PLAN)
        approved = self.digest(PLAN.replace("status: draft\n", "status: approved\n"))
        no_status = self.digest(PLAN.replace("status: draft\n", ""))
        self.assertEqual(draft, approved)
        self.assertEqual(draft, no_status)

    def test_body_edit_changes_digest(self) -> None:
        self.assertNotEqual(
            self.digest(PLAN),
            self.digest(PLAN.replace("approved revision.", "approved revision!")),
        )

    def test_other_front_matter_key_changes_digest(self) -> None:
        self.assertNotEqual(
            self.digest(PLAN),
            self.digest(PLAN.replace("title: Fix issue 666", "title: Fix issue 667")),
        )

    def test_nested_status_key_changes_digest(self) -> None:
        self.assertNotEqual(
            self.digest(PLAN),
            self.digest(PLAN.replace("  status: pending", "  status: done")),
        )

    def test_status_line_in_body_changes_digest(self) -> None:
        with_body_status = PLAN + "status: draft\n"
        self.assertNotEqual(
            self.digest(with_body_status),
            self.digest(with_body_status.replace(PLAN + "status: draft\n", PLAN + "status: approved\n")),
        )

    def test_no_front_matter_hashes_whole_file(self) -> None:
        data = b"status: draft\n# Plan\nbody\n"
        self.assertEqual(self.digest(data), "sha256:" + hashlib.sha256(data).hexdigest())

    def test_unterminated_front_matter_hashes_whole_file(self) -> None:
        data = b"---\nstatus: draft\ntitle: x\n# Plan\nbody\n"
        self.assertEqual(self.digest(data), "sha256:" + hashlib.sha256(data).hexdigest())

    def test_crlf_status_flip_keeps_digest(self) -> None:
        crlf = PLAN.replace("\n", "\r\n")
        self.assertEqual(
            self.digest(crlf),
            self.digest(crlf.replace("status: draft\r\n", "status: approved\r\n")),
        )

    def test_line_ending_change_changes_digest(self) -> None:
        self.assertNotEqual(self.digest(PLAN), self.digest(PLAN.replace("\n", "\r\n")))

    def test_digest_missing_file_exits_2(self) -> None:
        result = run_cli("digest", str(self.tmp / "missing.md"))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())

    def check(self, path: pathlib.Path, approved: str) -> tuple[int, dict]:
        result = run_cli("check", str(path), "--approved", approved)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        payload = json.loads(lines[0])
        self.assertEqual(set(payload), {"result", "approved", "current", "status"})
        return result.returncode, payload

    def test_check_match_exits_0(self) -> None:
        path = self.write("plan.md", PLAN)
        approved = self.digest(PLAN.replace("status: draft", "status: approved"))
        code, payload = self.check(path, approved)
        self.assertEqual(code, 0)
        self.assertEqual(payload["result"], "match")
        self.assertEqual(payload["approved"], approved)
        self.assertEqual(payload["current"], approved)
        self.assertEqual(payload["status"], "draft")

    def test_check_mismatch_exits_1_with_both_digests(self) -> None:
        approved = self.digest(PLAN)
        edited = PLAN.replace("approved revision.", "edited revision.")
        current = self.digest(edited)
        code, payload = self.check(self.write("plan.md", edited), approved)
        self.assertEqual(code, 1)
        self.assertEqual(payload["result"], "mismatch")
        self.assertEqual(payload["approved"], approved)
        self.assertEqual(payload["current"], current)

    def test_check_empty_approved_is_unbound(self) -> None:
        path = self.write("plan.md", PLAN)
        code, payload = self.check(path, "")
        self.assertEqual(code, 1)
        self.assertEqual(payload["result"], "unbound")
        self.assertEqual(payload["approved"], "")
        self.assertRegex(payload["current"], DIGEST_RE)

    def test_check_schemeless_or_uppercase_hex_is_unbound(self) -> None:
        current = self.digest(PLAN)
        hex_value = current[len("sha256:"):]
        for approved in (hex_value, "sha256:" + hex_value.upper(), "sha1:" + hex_value, current + "0"):
            with self.subTest(approved=approved):
                code, payload = self.check(self.write("plan.md", PLAN), approved)
                self.assertEqual(code, 1)
                self.assertEqual(payload["result"], "unbound")
                self.assertEqual(payload["current"], current)

    def test_check_reports_front_matter_status(self) -> None:
        for line, expected in (
            ('status: "approved"', "approved"),
            ("status: 'approved'", "approved"),
            ("status:   approved  ", "approved"),
        ):
            with self.subTest(line=line):
                path = self.write("plan.md", PLAN.replace("status: draft", line))
                code, payload = self.check(path, self.digest(PLAN))
                self.assertEqual(code, 0)
                self.assertEqual(payload["status"], expected)
        path = self.write("plan.md", PLAN.replace("status: draft\n", ""))
        _, payload = self.check(path, self.digest(PLAN))
        self.assertEqual(payload["status"], "")

    def test_check_missing_plan_exits_2(self) -> None:
        result = run_cli("check", str(self.tmp / "missing.md"), "--approved", "")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())


if __name__ == "__main__":
    unittest.main()
