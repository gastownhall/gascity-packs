Reply to the latest Slack inbound event seen by the current session.

The session's recent transcript is scanned for the most recent
`extmsg.inbound` system-reminder. The reply is published through the
local Slack adapter's /publish endpoint to the same conversation.

When that latest inbound was a thread reply, the reply inherits its
thread_ts and lands in the same thread — including when
--conversation-id names the same conversation explicitly. An
unthreaded inbound keeps the channel-level reply. Use --no-thread to
force a channel-level post, or --reply-to <ts> to anchor elsewhere.

Examples:
  gc slack reply-current --body "ack"
  gc slack reply-current --body-file /tmp/reply.txt
  gc slack reply-current --turn-ref gct-0123456789abcdef0123 --body-file /tmp/reply.txt
  gc slack reply-current --conversation-id D0EXAMPLE1 --body "explicit channel"
  gc slack reply-current --body "top-level on purpose" --no-thread

If the session has no inbound history, --conversation-id is required.

Company reminders include an immutable `turn_ref` and an exact command. Copy
that command: `--turn-ref` binds the reply to the originating channel/thread
even if a newer message in another channel wakes the same agent session.
Post-rollout company turns fail closed when the flag is omitted.

Formatting guard: tildes that would accidentally pair into Slack
strikethrough (e.g. "~$40.5k … ~$12.5k" — tilde as "approximately") are
neutralized by default with a visually identical substitute (U+223C).
Deliberate tight-wrapped `~word~` strikethrough, code spans, lone
tildes, and every other formatting character pass through untouched.
Pass --raw to send the body byte-for-byte verbatim.

Receipt: on success the command prints a terse JSON receipt — delivered
flag, message_id, conversation_id, and thread_ts when threaded (gp-9e7).
A delivered=false receipt adds failure_kind, plus an error message when
the failing layer supplied one (direct-chat failure receipts often
carry only failure_kind). Pass
--verbose to print the full result envelope (the raw receipt, including
gc's transcript entry) instead. Company-turn replies follow the same
contract: the default is the terse receipt, and --verbose prints the
full company report (status/kind/nonce, delegation_key, allow_partial).
A company post parked on a transient failure is delivered=false with
failure_kind "parked" — recovery is automatic, and a retry is safe (the
durable intent reconciles instead of reposting).
