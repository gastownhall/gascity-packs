Run the Compound Engineering gap-analysis review lane.

Use the assigned coherence-review role to compare the implementation result
against the approved requirements, plan, decomposition, and implementation
summary. Flag only missing delivered behavior, contradicted requirements,
untested required acceptance criteria, or implementation work that drifted from
the approved plan.

Write findings with concrete artifact, file, or command references so the
synthesis lane can merge them with the rest of the code-review findings.

Review the commit this round pinned: workflow root metadata
`gc.build.code_review_head`, shown as `Head` in the review context. Start the
lane artifact with the line `reviewed_head: <that commit>`. If the
implementation worktree's `HEAD` is a different commit, review the pinned
commit anyway, for example with `git diff <diff base>..<pinned commit>`, and
note the difference in the artifact.

Read `gc.build.code_review_context_path` from the workflow root. Write this lane
artifact to `{{artifact_root}}/code-review/gap-analysis.md`. Close with
`gc.outcome=pass`, `code_review.review_verdict=approve|iterate`,
`code_review.lane_report_path=<lane artifact path>`, and
`code_review.reviewed_head=<reviewed commit>`. Do not set
`code_review.verdict` or `code_review.report_path`; the apply-review-findings
lane owns the final loop verdict consumed by the approval check.

Do not invoke provider-native subagents or upstream plugin runtime commands.
