Review Swift and iOS risk with the installed Compound Engineering Swift iOS
persona.

This bead only runs after the cheap conditional gate selected Swift/iOS review
for this change. Inspect Swift, SwiftUI, UIKit, iOS entitlements, privacy
manifests, Core Data, package manifests, storyboards, XIBs, or semantic project
settings and return structured findings for synthesis. Do not re-run
applicability as a no-op; skipped Swift/iOS lanes are closed by the gate.

Review the commit this round pinned: workflow root metadata
`gc.build.code_review_head`, shown as `Head` in the review context. Start the
lane artifact with the line `reviewed_head: <that commit>`. If the
implementation worktree's `HEAD` is a different commit, review the pinned
commit anyway, for example with `git diff <diff base>..<pinned commit>`, and
note the difference in the artifact.

Read `gc.build.code_review_context_path` from the workflow root. Write this lane
artifact to `{{artifact_root}}/code-review/swift-ios.md`. Close with
`gc.outcome=pass`, `code_review.review_verdict=approve|iterate`,
`code_review.lane_report_path=<lane artifact path>`, and
`code_review.reviewed_head=<reviewed commit>`. Do not set
`code_review.verdict` or `code_review.report_path`; the apply-review-findings
lane owns the final loop verdict consumed by the approval check.

Do not invoke provider-native subagents. You are the Gas City lane for this
conditional persona.
