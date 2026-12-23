from __future__ import annotations

import pathlib
import re
import unittest


PACK_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILD_BASIC = PACK_ROOT / "assets" / "workflows" / "build-basic"
DECOMPOSE = BUILD_BASIC / "decompose.md"

# Metadata keys gc's classifier reads: classifierMetadataKeys in
# internal/coordclass/classify.go at gastownhall/gascity f96e0118 (gc.kind, gc.formula_contract,
# gc.root_bead_id, gc.synthetic, gc.synthetic_kind, session_id). classMeta
# ignores every other key, so any other key cannot change a bead's class.
# Re-check this list against that table when gc is upgraded.
CLASSIFIER_METADATA_KEYS = frozenset(
    {
        "gc.kind",
        "gc.formula_contract",
        "gc.root_bead_id",
        "gc.synthetic",
        "gc.synthetic_kind",
        "session_id",
    }
)

ASSIGNED_KEY = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)=")
JSON_KEY = re.compile(r'"([A-Za-z_][A-Za-z0-9_.]*)"\s*:')


def convoy_creation_step_one() -> str:
    text = DECOMPOSE.read_text(encoding="utf-8")
    flow = text.split("Use the convoy creation flow exactly:", 1)
    if len(flow) != 2:
        raise AssertionError("decompose.md has no convoy creation flow")
    match = re.search(r"^1\. (.*?)^2\. ", flow[1], re.MULTILINE | re.DOTALL)
    if match is None:
        raise AssertionError("decompose.md convoy creation flow has no step 1")
    return match.group(1)


def metadata_keys_set_by(step: str) -> set[str]:
    return set(ASSIGNED_KEY.findall(step)) | set(JSON_KEY.findall(step))


class DecomposeRootKeyTests(unittest.TestCase):
    """Decompose must create work items gc classifies as work, not graph.

    gc puts any bead with a non-blank gc.root_bead_id in the graph class
    (isWorkflowMetadata, internal/coordclass/classify.go), and a split-store
    city refuses `gc bd create` for a graph-class bead
    (cmd/gc/bd_relocated_classes.go). Work items carry the workflow root as
    gc.build.workflow_root_id instead.
    """

    def test_step_one_does_not_assign_root_bead_id(self) -> None:
        self.assertNotIn("gc.root_bead_id=", convoy_creation_step_one())

    def test_step_one_records_workflow_root_under_build_key(self) -> None:
        step = convoy_creation_step_one()
        self.assertIn("gc.build.workflow_root_id=<workflow-root-id>", step)
        self.assertIn('{"gc.build.workflow_root_id":"<workflow-root-id>"}', step)

    def test_step_one_forbids_root_bead_id_on_work_items(self) -> None:
        step = " ".join(convoy_creation_step_one().split())
        self.assertIn("Never set `gc.root_bead_id`", step)
        self.assertIn("split-store city refuses `gc bd create`", step)
        self.assertIn("Do not use `gc bd create --root-bead`", step)

    def test_step_one_forbids_every_classifier_metadata_key(self) -> None:
        step = " ".join(convoy_creation_step_one().split())
        forbidden = step.split("Never set", 1)[1].split("on a work item", 1)[0]
        missing = sorted(
            key for key in CLASSIFIER_METADATA_KEYS if f"`{key}`" not in forbidden
        )
        self.assertEqual(missing, [])

    def test_step_one_sets_no_classifier_metadata_key(self) -> None:
        keys = metadata_keys_set_by(convoy_creation_step_one())
        self.assertIn("gc.build.workflow_root_id", keys)
        self.assertEqual(sorted(keys & CLASSIFIER_METADATA_KEYS), [])

    def test_no_build_basic_prompt_assigns_root_bead_id(self) -> None:
        offenders = [
            path.name
            for path in sorted(BUILD_BASIC.glob("*.md"))
            if "gc.root_bead_id=" in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
