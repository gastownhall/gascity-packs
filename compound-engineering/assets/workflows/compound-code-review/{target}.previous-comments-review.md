Review previous PR comments with the installed Compound Engineering previous
comments persona.

This bead only runs after the cheap conditional gate selected previous-comment
review for this change. Verify that existing PR review comments or review
threads have been addressed. Do not re-run applicability as a no-op; skipped
previous-comment lanes are closed by the gate.

Review the commit this round pinned: workflow root metadata
`gc.build.code_review_head`, shown as `Head` in the review context. Start the
lane artifact with the line `reviewed_head: <that commit>`. If the
implementation worktree's `HEAD` is a different commit, review the pinned
commit anyway, for example with `git diff <diff base>..<pinned commit>`, and
note the difference in the artifact.

Read `gc.build.code_review_context_path` from the workflow root. Write this lane
artifact to `{{artifact_root}}/code-review/previous-comments.md`. Close with
`gc.outcome=pass`, `code_review.review_verdict=approve|iterate`,
`code_review.lane_report_path=<lane artifact path>`, and
`code_review.reviewed_head=<reviewed commit>`. Do not set
`code_review.verdict` or `code_review.report_path`; the apply-review-findings
lane owns the final loop verdict consumed by the approval check.

Do not invoke provider-native subagents. You are the Gas City lane for this
conditional persona.
