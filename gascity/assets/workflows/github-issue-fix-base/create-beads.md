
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

Before writing `tasks.md`, and before the `tasks.md` human gate below, check
that the implementation plan you are about to decompose is the revision that
was approved. The design-review loop edits the plan after the
`implementation-plan` gate, so an approval can be stale by the time this step
runs.

If workflow root metadata already has
`gc.github.implementation_plan_gate=waiting-human` and
`gc.github.implementation_plan_gate_bead_id` is this bead, a plan re-gate on
this bead is in progress: continue waiting from that re-gate below instead of
re-running the check.

Otherwise run:

```bash
{{pack_root}}/assets/scripts/approval_digest.py check "<gc.github.implementation_plan_path>" --approved "<gc.github.implementation_plan_approved_digest, or empty when unset>"
```

It prints one JSON object with `result` (`match`, `mismatch` or `unbound`),
the `approved` and `current` digests, and the plan's front-matter `status`.

- Exit 2 means the plan is missing or unreadable: close this bead with
  `gc.outcome=fail` and `gc.failure_class=hard`.
- The plan is bound when the check exits 0, the reported `status` is
  `approved`, and, in `interactive` mode only, workflow root metadata has
  `gc.github.implementation_plan_approved_by=human`. A bound plan proceeds to
  decomposition.
- Otherwise the plan is not bound. Do not write `tasks.md` or create beads
  until it is.

In `interactive` mode, re-gate an unbound plan with the human on this bead.
Drift alone never fails this step. Use `<reason>` `mismatch` or `unbound` from
the check `result`; when the check matched, use `status` if the plan `status`
is not `approved`, or `unbound` if the approval was not recorded by a human.

1. Update workflow root metadata in one
   `gc bd update <root-bead-id> --set-metadata ...` call with:
   - `gc.github.implementation_plan_gate=waiting-human`
   - `gc.github.implementation_plan_gate_bead_id=<this bead id>`
   - `gc.github.implementation_plan_gate_digest=<current>`
   - `gc.github.implementation_plan_gate_reason=<mismatch|unbound|status>`
   - `gc.github.implementation_plan_gate_mail_sent=false`, so exactly one mail
     goes out for this revision even though the `implementation-plan` gate
     already sent one
2. Park the current session so idle handling does not recycle it while the
   human decides:
   ```bash
   SESSION_TARGET="${GC_SESSION_ID:-${GC_SESSION_NAME:-}}"
   SESSION_ATTACH="${GC_SESSION_NAME:-$SESSION_TARGET}"
   WAIT_NOTE="Waiting for human re-approval of the changed GitHub issue fix plan on bead $GC_BEAD_ID."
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
   `gc.github.implementation_plan_gate_mail_sent=true`, send exactly one mail
   with `gc mail send human ...`. Include the implementation plan path, the
   approved and current digests, the `gc.github.implementation_plan_gate_reason`,
   workflow root id, this bead id, GitHub issue URL, and
   `gc.github.design_review_dir`, whose per-attempt `implementation-plan.diff`
   and `apply-summary.md` explain what changed since approval. Request one of:
   approve, request changes, or reject. After sending, update workflow root
   metadata with `gc.github.implementation_plan_gate_mail_sent=true` and
   `gc.github.implementation_plan_gate_mail_to=human`.
4. Wait for explicit human feedback from the active session or mail thread. If
   the session idles, detaches, or restarts before the human responds, do not
   close this bead. A resumed worker must read the gate metadata and continue
   waiting from this re-gate.

- On approval, run
  `{{pack_root}}/assets/scripts/approval_digest.py check "<gc.github.implementation_plan_path>" --approved "<gc.github.implementation_plan_gate_digest>"`.
  On exit 0, set the plan front matter `status: approved`, then write one root
  update with `gc.github.implementation_plan_gate=approved`,
  `gc.github.implementation_plan_approved_digest=<gc.github.implementation_plan_gate_digest>`
  and `gc.github.implementation_plan_approved_by=human`, and re-run the plan
  check above, which now binds, before writing `tasks.md`. On exit 1 the plan
  changed after it was presented: re-present it with a new
  `gc.github.implementation_plan_gate_digest` and keep waiting.
- On a change request, revise the plan, recompute its digest with
  `{{pack_root}}/assets/scripts/approval_digest.py digest`, set the new
  `gc.github.implementation_plan_gate_digest` in a root update that keeps
  `gc.github.implementation_plan_gate=waiting-human`, reply with the new digest,
  and keep waiting.
- On explicit rejection or abort, close this bead with `gc.outcome=fail` and
  `gc.failure_class=hard`. Never close it for silence.

In `autonomous` or `headless` mode, an unbound plan is not re-gated, because
the design-review loop's `status: approved` is the approval authority in these
modes. If the reported `status` is `approved`, record the revision you consume
with one root update setting
`gc.github.implementation_plan_approved_digest=<current>` and
`gc.github.implementation_plan_approved_by=autonomous`, then proceed to
decomposition. Otherwise stop blocked with
`gc.blocked_reason=implementation-plan-not-approved` on the workflow root.
Never wait on a human for the plan in these modes.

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
