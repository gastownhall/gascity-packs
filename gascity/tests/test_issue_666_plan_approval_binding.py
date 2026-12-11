"""Repro for gastownhall/gascity-packs#666.

The implementation-plan human gate must bind approval to an identity of the
approved artifact (a status-insensitive digest recorded on the workflow root),
and create-beads must check the current plan against that recorded identity
instead of leaving the comparison to worker judgment.
"""
from __future__ import annotations

import os
import pathlib
import unittest

PACK_ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = PACK_ROOT / "assets" / "workflows" / "github-issue-fix-base"
SCRIPT = PACK_ROOT / "assets" / "scripts" / "approval_digest.py"


class PlanApprovalBindingTest(unittest.TestCase):
    def test_approval_records_plan_digest_and_create_beads_checks_it(self) -> None:
        plan = (WORKFLOWS / "implementation-plan.md").read_text()
        create_beads = (WORKFLOWS / "create-beads.md").read_text()

        for key in (
            "gc.github.implementation_plan_gate_digest",
            "gc.github.implementation_plan_approved_digest",
            "approval_digest.py check",
        ):
            with self.subTest(asset="implementation-plan.md", fragment=key):
                self.assertIn(key, plan)
        for key in (
            "gc.github.implementation_plan_approved_digest",
            "approval_digest.py check",
        ):
            with self.subTest(asset="create-beads.md", fragment=key):
                self.assertIn(key, create_beads)

    def test_digest_helper_exists_and_is_executable(self) -> None:
        self.assertTrue(SCRIPT.exists(), f"{SCRIPT} must exist")
        self.assertTrue(os.access(SCRIPT, os.X_OK), f"{SCRIPT} must be executable")


if __name__ == "__main__":
    unittest.main()
