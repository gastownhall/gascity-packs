from __future__ import annotations

import hashlib
import importlib.util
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
        path = self.write("plan.md", data)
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


if __name__ == "__main__":
    unittest.main()
