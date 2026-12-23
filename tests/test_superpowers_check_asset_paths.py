"""superpowers resolves its check scripts from the gascity pack's assets.

gc resolves a check path through the formula layers only in the
`../assets/<relative path>` form; a `.gc/scripts/checks/<name>` path needs a copy installed in the rig,
which importing the pack does not make. superpowers ships no check scripts of
its own: it imports gascity, and the gascity layer provides them.
"""

from __future__ import annotations

import os
import tomllib
import unittest
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK = REPO_ROOT / "superpowers"
GASCITY_CHECKS = REPO_ROOT / "gascity" / "assets" / "scripts" / "checks"
LAYER_PREFIX = "../assets/scripts/checks/"


def walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


class SuperpowersCheckAssetPathTests(unittest.TestCase):

    def test_formula_checks_are_layer_resolved_gascity_assets(self) -> None:
        seen = 0
        for formula in sorted((PACK / "formulas").glob("*.formula.toml")):
            data = tomllib.loads(formula.read_text(encoding="utf-8"))
            for node in walk(data):
                check = node.get("check")
                if not isinstance(check, dict) or "path" not in check:
                    continue
                path = check["path"]
                seen += 1
                with self.subTest(formula=formula.name, path=path):
                    self.assertTrue(path.startswith(LAYER_PREFIX), f"{path!r} is not {LAYER_PREFIX}<name>")
                    script = GASCITY_CHECKS / path.removeprefix(LAYER_PREFIX)
                    self.assertTrue(script.is_file(), f"gascity ships no {script.name}")
                    self.assertTrue(os.access(script, os.X_OK), f"{script} must be executable")
        self.assertGreater(seen, 0, "expected superpowers formulas to declare checks")

    def test_prompts_do_not_send_agents_to_launcher_local_scripts(self) -> None:
        surfaces = [
            path
            for sub_dir in ("assets", "agents", "formulas", "skills")
            for path in sorted((PACK / sub_dir).rglob("*"))
            if path.is_file() and path.suffix in {".md", ".toml"}
        ]
        self.assertTrue(surfaces)
        for path in surfaces:
            with self.subTest(asset=str(path.relative_to(PACK))):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn(".gc/scripts", text)
                # The check script reads this name; other tests ignore case.
                self.assertEqual(text.count("GC_BEAD_ID="), text.lower().count("gc_bead_id="))


if __name__ == "__main__":
    unittest.main()
