Prepare the Compound Engineering code-review context for this review round.

This step runs at the start of every review round, not only the first. A
fix from the previous round may have changed the code, so build the context
from the code as it stands now and overwrite the previous round's context.

Resolve the implementation summary, changed files, diff base, requirements, plan, decomposition output, and artifact root. Write a compact context bundle for the review lanes.

Pin the commit this round reviews:

- Run `git rev-parse HEAD` in the implementation worktree. This is the round's
  head commit.
- In the context, show the worktree, the diff base and the head commit as
  `Head`, and give the diff command as `git diff <diff base>..<head commit>`,
  not `..HEAD`. List changed files from that same diff.
- If the worktree has uncommitted changes, list them under a warning in the
  context. Reviewers review the committed head only.
- If root metadata `gc.build.review_fix_summary_path` names an existing fix
  summary, a previous round ran. Add a `Previous round` section with that path
  and the previous synthesized report at `gc.build.code_review_report_path`,
  so reviewers can check the fixes.

Create `{{artifact_root}}/code-review/` if needed. Write:

- Review context: `{{artifact_root}}/code-review/context.md`
- Synthesized report path: `{{artifact_root}}/code-review/review-report.md`
- Review-fix summary path: `{{artifact_root}}/code-review/apply-summary.md`

Record those paths on the workflow root as:

- `gc.build.code_review_context_path`
- `gc.build.code_review_report_path`
- `gc.build.review_fix_summary_path`
- `gc.build.code_review_status=ready`
- `gc.build.code_review_head=<head commit, full sha>`

Close this setup step with `gc.outcome=pass` only after the context file exists,
the root metadata points at all three paths, and `gc.build.code_review_head`
names this round's head commit.

Do not invoke provider-native subagents or upstream plugin runtime commands.
This graph stage is the delegation mechanism.
