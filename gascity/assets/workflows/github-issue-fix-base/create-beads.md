
Selected decomposition methodology formula: {{decomposition_formula}}.

Use the mayor create beads procedure over approved requirements and the
implementation plan. In `interactive` mode, human-gate bead creation/start. In
`autonomous` mode, generate and approve `tasks.md`, then create the task beads
and implementation convoy non-interactively. In `headless` mode, behave like
`autonomous` but never ask questions; if required input is missing, stop
blocked with a machine-readable `gc.blocked_reason`. Each issue-fix run owns
one generated implementation convoy; review-fix passes remain
iteration-specific. The `tasks.md` front matter must use
`implementation_plan_file`. The launch alias is mode {{mode}}; read the
effective interaction mode from `gc.var.interaction_mode` on the workflow
root.

Concrete issue-fix wrappers may override this step to delegate to
`{{decomposition_formula}}`, but the output must still be the implementation
convoy consumed by the selected implementation formula.

Before writing `tasks.md`, bind the plan approval to the plan bytes. This plan
check runs before `tasks.md` is written and before the `create_beads_gate`
below; the `tasks.md` gate itself is unchanged.

**Step 0 — resume.** If workflow root metadata has
`gc.github.implementation_plan_gate=waiting-human` and
`gc.github.implementation_plan_gate_bead_id=<this bead id>`, this bead is
already re-gating the plan: continue at the interactive re-gate (Step 2)
without re-running the check.

**Step 1 — check.** Run:

```bash
{{pack_root}}/assets/scripts/approval_digest.py check "<gc.github.implementation_plan_path>" --approved "<gc.github.implementation_plan_approved_digest or empty>"
```

The plan is bound when the check exits 0, its reported `status` is `approved`,
and — in `interactive` mode only — the workflow root has
`gc.github.implementation_plan_approved_by=human`. If the check exits 2
(missing or unreadable plan), close this step with `gc.outcome=fail` and
`gc.failure_class=hard`. If the plan is bound, continue below with writing
`tasks.md` and the `create_beads_gate`. If it is not bound, continue at the
interactive re-gate (Step 2) in `interactive` mode, or at the autonomous
handling (Step 3) in `autonomous` and `headless` modes.

**Step 2 — interactive re-gate on this live bead.** Used when `interactive`
mode is not bound: the approval is stale (`mismatch`), missing (`unbound`), or
the plan was never approved (`status`). Do not fail the step here and create
no beads.

- Update the workflow root once, in a single
  `gc bd update <root-bead-id> --set-metadata ...`, with:
  - `gc.github.implementation_plan_gate=waiting-human`
  - `gc.github.implementation_plan_gate_bead_id=<this bead id>`
  - `gc.github.implementation_plan_gate_digest=<current digest reported by the check>`
  - `gc.github.implementation_plan_gate_reason=<mismatch|unbound|status>`
  - `gc.github.implementation_plan_gate_mail_sent=false`

  Resetting `mail_sent` is what lets the "exactly one mail" dedupe below send
  once for the newly presented revision.
- Park the current session with the same
  `gc session wait --sleep --on-beads "$GC_BEAD_ID"` block as the
  `create_beads_gate` below, but with its own note so that gate's
  `grep -Fq "$WAIT_NOTE"` dedupe never matches:
  `WAIT_NOTE="Waiting for human re-approval of the changed GitHub issue fix plan on bead $GC_BEAD_ID."`
- Mail: if workflow root metadata does not have
  `gc.github.implementation_plan_gate_mail_sent=true`, send exactly one mail
  with `gc mail send human ...`. Include the plan path, the approved and
  current digests, the gate reason, workflow root id, this bead id, GitHub
  issue URL, `gc.github.design_review_dir` (its per-attempt
  `implementation-plan.diff` and `apply-summary.md` explain the change), and
  requested response options: approve, request changes, or reject. After
  sending, update workflow root metadata with
  `gc.github.implementation_plan_gate_mail_sent=true` and
  `gc.github.implementation_plan_gate_mail_to=human`.
- Approve: run
  `{{pack_root}}/assets/scripts/approval_digest.py check <gc.github.implementation_plan_path> --approved <gc.github.implementation_plan_gate_digest>`;
  it must exit 0, otherwise recompute the digest, re-present the changed plan,
  and keep waiting. On exit 0, set the plan front matter `status: approved`,
  then update the workflow root once with
  `gc.github.implementation_plan_gate=approved`,
  `gc.github.implementation_plan_approved_digest=<gc.github.implementation_plan_gate_digest>`
  and `gc.github.implementation_plan_approved_by=human`, and return to Step 1,
  which now binds.
- Request changes: apply the plan edits, recompute
  `gc.github.implementation_plan_gate_digest` in the workflow root update that
  keeps `gc.github.implementation_plan_gate=waiting-human`, re-present the
  plan to the human, and keep waiting.
- Reject or abort: close this step with `gc.outcome=fail` and
  `gc.failure_class=hard`.
- Silence, idle, detach, or restart: keep waiting. Plan drift alone never
  fails this step.

**Step 3 — autonomous or headless and not bound.** Never wait on a human in
these modes. If the check reported `status` is `approved`, record
`gc.github.implementation_plan_approved_digest=<current digest reported by the check>`
and `gc.github.implementation_plan_approved_by=autonomous` on the workflow
root and proceed: the design-review loop's approval is the authority in these
modes, and the consumed revision is now recorded. Otherwise stop blocked with
`gc.blocked_reason=implementation-plan-not-approved` on the workflow root.

In `interactive` mode, use the passive wait + mail human gate pattern after
writing `tasks.md` and before creating beads or starting the implementation
convoy. This is not a timeout-driven task.

1. Before waiting, update workflow root metadata with:
   - `gc.github.create_beads_gate=waiting-human`
   - `gc.github.create_beads_gate_bead_id=<this bead id>`
   - preserve any existing `gc.github.create_beads_gate_mail_sent=true`
2. Park the current session so idle handling does not recycle it while the
   human decides:
   ```bash
   SESSION_TARGET="${GC_SESSION_ID:-${GC_SESSION_NAME:-}}"
   SESSION_ATTACH="${GC_SESSION_NAME:-$SESSION_TARGET}"
   WAIT_NOTE="Waiting for human approval to create GitHub issue fix beads on bead $GC_BEAD_ID."
   if [ -n "$SESSION_ATTACH" ]; then
     WAIT_NOTE="$WAIT_NOTE Resume with: gc session attach $SESSION_ATTACH"
   fi
   if [ -n "$SESSION_TARGET" ] && ! gc wait list --session "$SESSION_TARGET" | grep -Fq "$WAIT_NOTE"; then
     gc session wait "$SESSION_TARGET" \
       --sleep \
       --on-beads "$GC_BEAD_ID" \
       --note "$WAIT_NOTE"
   fi
   ```
3. If workflow root metadata does not already have
   `gc.github.create_beads_gate_mail_sent=true`, send exactly one mail with
   `gc mail send human ...`. Include the `tasks.md` path, implementation plan
   path, workflow root id, this bead id, GitHub issue URL, and requested
   response options: approve, request changes, or reject. After sending, update
   workflow root metadata with `gc.github.create_beads_gate_mail_sent=true` and
   `gc.github.create_beads_gate_mail_to=human`.
4. Wait for explicit human feedback from the active session or mail thread. If
   the session idles, detaches, or restarts before the human responds, do not
   close this bead. A resumed worker must read the gate metadata and continue
   waiting from this gate.

Use `gc.github.create_beads_gate=approved` only after explicit human approval,
then create the task beads and implementation convoy. Use `revision_requested`
when `tasks.md` must be revised before bead creation. Close fail only for
explicit rejection or abort, not for silence.
