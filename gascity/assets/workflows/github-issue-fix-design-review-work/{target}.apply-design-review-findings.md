
Read the current attempt synthesis and update `gc.github.implementation_plan_path` in place.

Never write root metadata `gc.github.implementation_plan_gate*`,
`gc.github.implementation_plan_approved_digest`, or
`gc.github.implementation_plan_approved_by`: a review cannot approve its own
edits. Only a front-matter `status` change leaves the plan's
`{{pack_root}}/assets/scripts/approval_digest.py` digest unchanged; any other
edit made here is re-gated with the human by `create-beads` in `interactive`
mode.

If the global verdict is `approve`:
- set implementation-plan front matter `status: approved`
- add or refresh a short accepted-risks note when relevant
- stamp root metadata `gc.github.design_review_status=approved`
- close this bead with `design_review.verdict=done`

If the global verdict is `iterate`:
- apply all required changes to `implementation-plan.md`
- keep front matter `status: draft`
- stamp root metadata `gc.github.design_review_status=iterating`
- close this bead with `design_review.verdict=iterate`

For every attempt, write:
- `implementation-plan-after.md`
- `implementation-plan.diff`
- `apply-summary.md`

Close with `gc.outcome=pass`, `design_review.verdict=done|iterate`,
`design_review.output_path=<apply-summary path>`, and
`gc.continuation_group=design-review-fixes`. Do not edit source files.
