# Changelog

All notable changes to teams-mini are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] — initial release

The Microsoft Teams counterpart of slack-mini: the minimum viable Teams→gc
surface, requested by a design partner whose non-engineering teammates live
in Teams.

### Added

- Teams adapter (`adapter/main.go`, `adapter/auth.go`, `adapter/grant.go`;
  module `github.com/gastownhall/gc-teams-mini-adapter`, standard library
  only):
  - Public Bot Framework messaging endpoint at `/api/messages`. Every
    request's bearer JWT is verified: RS256 signature against the JWKS named
    by the Bot Framework OpenID configuration, issuer, audience (the app
    id), `nbf`/`exp` with 5-minute skew, and the `serviceurl` claim against
    the activity. Keys are cached 24h and refreshed early on an unknown
    `kid`, rate-limited to one refresh per 5 minutes.
  - Handles `message` activities only; in channels and group chats only when
    the bot is mentioned. Activities from another tenant are dropped. The
    bot's own `<at>` mention is removed and other people's are kept as
    `@Name`. Each bridged message is POSTed to
    `/v0/city/{city}/extmsg/inbound`, addressed to the mayor session
    (override with `TEAMS_MINI_INBOUND_TARGET`). Failed checks answer 403.
  - Signing keys are prefetched at start; a failed fetch backs off for five
    minutes while the cached set keeps serving, so an unreachable Microsoft
    neither blocks startup nor is re-dialled on every request.
  - Outbound `/post-message` endpoint on the gc-proxied UDS, posting Teams
    markdown via the Bot Framework conversations API, as a new message or a
    reply to an activity. The client-credentials token is cached and
    refreshed a minute before expiry; `TEAMS_APP_TYPE` selects the
    multi-tenant or single-tenant authority.
  - Per-conversation `serviceUrl` remembered in memory from inbound
    activities, with `TEAMS_SERVICE_URL` as the fallback. Nothing is written
    to disk. The bot's token is only sent to one of those service URLs: a
    caller cannot supply its own, which would let anyone who can reach the
    internal listener collect the token.
  - Self-registers as an extmsg adapter on start (`REGISTER_ON_START`).
  - Serves gc's extmsg callback: `/publish` posts gc-initiated messages to
    Teams and answers with a receipt whose failure kind (auth, not_found,
    rate_limited, permanent, transient) tells gc whether to retry;
    `/child-conversation` answers 501, since this tier opens no threads. The
    start-up log names the callback base gc actually calls.
  - Write-auth-hardened cities: `TEAMS_MINI_GRANT_COMMAND` mints a fresh
    `X-GC-City-Write` grant for every gc write, using the same exec contract
    as a gc context's `grant_command` (`GC_GRANT_INFO`). Unset, nothing
    changes.
- `gc teams-mini post-message` verb, a bash wrapper
  (`commands/post-message.sh`) that relays to the adapter through gc's
  `/svc/teams-mini` reverse proxy.
- Teams app manifest (`manifest/manifest.json`) with placeholder icons and
  packaging instructions.
- `pack.toml` declaring the adapter as a `proxy_process` service named
  `teams-mini`; `adapter/run.sh` builds the binary on first start when the
  pack was installed git-only, as the Slack tiers do.

### Notes

- Teams has no ingress-free transport. A public HTTPS endpoint is required.
- No on-disk registries. Conversation bindings, per-session identity and rig
  routing are out of scope for this tier.
