Check deployment readiness with the installed Compound Engineering deployment
verification agent.

This bead only runs after the cheap conditional gate selected deployment
verification for this change. Produce Go/No-Go deployment checks, read-only
verification queries, rollback concerns, and monitoring focus areas. Do not
re-run applicability as a no-op; skipped deployment-verification lanes are
closed by the gate.

Review the commit this round pinned: workflow root metadata
`gc.build.code_review_head`, shown as `Head` in the review context. Start the
lane artifact with the line `reviewed_head: <that commit>`. If the
implementation worktree's `HEAD` is a different commit, review the pinned
commit anyway, for example with `git diff <diff base>..<pinned commit>`, and
note the difference in the artifact.

Read `gc.build.code_review_context_path` from the workflow root. Write this lane
artifact to `{{artifact_root}}/code-review/deployment-verification.md`. Close
with `gc.outcome=pass`, `code_review.review_verdict=approve|iterate`,
`code_review.lane_report_path=<lane artifact path>`, and
`code_review.reviewed_head=<reviewed commit>`. Do not set
`code_review.verdict` or `code_review.report_path`; the apply-review-findings
lane owns the final loop verdict consumed by the approval check.

Do not invoke provider-native subagents. You are the Gas City lane for this CE
conditional agent.
