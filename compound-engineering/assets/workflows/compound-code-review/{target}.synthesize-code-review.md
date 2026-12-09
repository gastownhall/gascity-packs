Synthesize the Compound Engineering code-review lanes.

Merge correctness, testing, maintainability, standards, CE always-on agent
outputs, selected conditional reviewer outputs, skipped conditional no-op
artifacts, deployment-verification notes, and gap-analysis findings into one
implementation-review report. Count skipped conditional artifacts as coverage
records, not reviewer failures. Deduplicate overlaps, suppress non-actionable
noise, classify required fixes, and write the approval verdict used by
`.gc/scripts/checks/implementation-review-approved.sh`. Required fixes must be
specific enough for the single apply step to resolve them directly.

Read the review context from `gc.build.code_review_context_path` and all lane
artifacts from `{{artifact_root}}/code-review/`. Write the synthesized report to
`gc.build.code_review_report_path`, which should be
`{{artifact_root}}/code-review/review-report.md`.

Check that the round reviewed one commit before you approve. Read
`gc.build.code_review_head` from the workflow root. Every selected lane
artifact, meaning the always-on lanes and the selected conditional lanes, must
start with `reviewed_head: <that commit>`. Skipped conditional no-op artifacts
are exempt. If a selected lane artifact names a different commit or none, do
not approve: add a required finding that names each such lane and asks for it
to be reviewed again at the pinned commit, and use `status: changes_required`.
Name the pinned commit in the report's `## Verification` section.

The synthesized report must be valid for `gc.build.review.v1`: start with YAML
front matter containing `schema: gc.build.review.v1`, `workflow`,
`methodology`, `producer`, `status`, and `trace`; include a Markdown coverage
table; and include `## Verdict`, `## Findings`, and `## Verification`
sections. Use `status: changes_required` when required fixes remain, and use
schema-allowed coverage statuses only (`covered`, `blocked`, `deferred`,
`not_applicable`, `out_of_scope`, `superseded`). Do not use `violated`,
`resolved`, `approved`, or `changes_required` as coverage row statuses. Include
`rationale: <why this id is not covered>` on every non-`covered` coverage row.

Use this front matter shape exactly. Do not use dotted YAML keys such as
`workflow.id`, and do not make `trace` a list:

```yaml
---
schema: gc.build.review.v1
workflow:
  id: <workflow-root-id>
  formula: compound-review
methodology:
  pack: compound-engineering
  name: compound-review
producer:
  formula: compound-code-review
  stage: synthesize-code-review
  attempt: 1
status: changes_required
trace:
  upstream:
    - path: <relative input artifact path>
      hash: sha256:<input artifact digest>
      ids: [<finding-or-lane-id>]
  coverage:
    - id: <finding-or-lane-id>
      status: covered
---
```

The Markdown coverage table must have `ID` and `Status` columns, and its rows
must exactly match `trace.coverage`.

Close with `gc.outcome=pass`,
`code_review.review_verdict=approve|iterate`, and
`code_review.review_report_path=<synthesized report path>`. Do not set
`code_review.verdict` or `code_review.report_path`; the apply-review-findings
lane owns the final loop verdict consumed by the approval check.

Do not invoke provider-native subagents. Synthesis happens in this Gas City lane.
