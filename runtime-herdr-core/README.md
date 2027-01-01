# runtime-herdr-core

A Gas City **runtime pack**: runtime `herdr-core` runs agent sessions in
[herdr-core](https://github.com/herdrdev/herdr-core) (`hc`), the terminal
daemon the Herdr desktop app is built on. The pack ships one executable that
speaks the Runtime Provider Protocol (RPP v0). It is typed Python, standard
library only, Python 3.9 or later, so it needs no binary of its own.

## Status: runtime ops in, not released

The executable implements gc's runtime ops on herdr-core and is v2-ready:
it declares `observe.v1`, `report-attachment`, `report-activity`,
`city-scoped`, `conformance-faults`, `server-lifecycle`, `carrier.ops`,
`idle-boundary`, `input-outcome`, `fs.host` (locality `local`; see
[Host work](#how-sessions-run)), and `proc.provision` with `proc.launch`
(see [Provision and launch](#how-sessions-run)), and passes
`gc runtime check` and `gc runtime conformance` against fake-hc in a
scratch city (see [Tests](#tests)). The pack is not in `registry.toml` yet: it is published
once it has run real cities on a pinned herdr-core. To use it, install the
pinned herdr-core with `gc herdr-core install` (see
[Install and commands](#install-and-commands)); `gc doctor` runs the
pack's [checks](#doctor). A `herdr-core` or `hc` on `PATH` is never used.

The pack needs a gc built from a gascity commit that contains `a07d754c75`
(gastownhall/gascity#9129), which no gc release does yet:
`gc version --long` names the commit a gc was built from, and in a gascity
clone `git merge-base --is-ancestor a07d754c75 <commit>` exits 0 when that
commit contains it. Never run the pack on a gc built from `5e24c6e2b9`
(gastownhall/gascity#9032) up to `a07d754c75`. Such a gc honors `fs.host`
without that commit's tmux fence, so when a session starts again it ends
every pane of a tmux server founded inside the session's box
(`tmux new -d`, or the user's default server when none was running, with
the user's own shells and editors), and drain-ack escalation can take such
a pane for a wedged session's agent and end it. The pack cannot refuse such
a gc: its handshake is fixed, gc passes its ops no version, and nothing
enforces a gc floor.

gc starts this pack's sessions through its un-welded start (`provision`,
then `launch`, then gc's own dialog pass and a queued first turn) only
when it contains gastownhall/gascity#9226 (and gastownhall/gascity#9225,
which binds the queued turn to its launch). An older gc never calls
`provision` or `launch` for a pack without `proc.exec`, so it keeps the
welded `start`, which still types the first turn itself; so does a current
gc whose handshake read failed, and one that cached the handshake before
the pack was upgraded, until it restarts. A pack downgraded in place under
a gc that cached `proc.launch` fails every start (`provision` and `launch`
exit 2) until gc restarts.

The runtime is named `herdr-core`, never `herdr`: `herdr` is a gc builtin,
and declaring it is a composition error (RUNTIME-SEL-007).

## Layout

```text
runtime-herdr-core/
  pack.toml                        [runtimes.herdr-core] -> assets/bin/gc-runtime-herdr-core
  mypy.ini                         mypy --strict; disallow_any_expr in rpp/ and herdrcore/
  commands/{install,status,upgrade,restart-core}/   gc herdr-core <verb>
  doctor/{hc-python,hc-binary,hc-core,hc-scope-hygiene,hc-state-perms}/   gc doctor checks
  assets/
    hc-pin.json                    the pinned herdr-core: version, minimum, tested, sha256 per platform
    bin/gc-runtime-herdr-core      0755, #!/usr/bin/env -S python3 -I -S
    bin/gc-herdr-core-launch       0755, the agent launcher hc runs in each terminal
    shim/hc.in                     the in-agent hc shim's template
    gc_runtime_herdr_core/
      main.py                      argv dispatch; reads os.environ (as do the launcher and shim)
      handshake.py                 the capabilities this build declares
      rpp/                         provider-neutral RPP kit
        exitcodes.py wire.py ops.py perop.py cancel.py redact.py flock.py
        statedir.py jsonval.py outcome.py
      hc/                          herdr-core client
        paths.py version.py client.py types.py parse.py errors.py
      herdrcore/                   runtime semantics
        ops_table.py context.py config.py core.py command.py naming.py
        records.py metastore.py procs.py attach.py activity.py reads.py
        lifecycle.py unwelded.py provisioned.py staging.py spawnfile.py
        envplan.py launch.py shim.py
        inputs.py screen.py readiness.py server.py corescan.py coreid.py
        pin.py install.py admin.py commands.py doctor.py appvis.py infra_argv.py
  tests/
    fakehc/                        hc double (in process, or as a herdr-core binary) + vendored schema
    unit/                          the unit tier
    conformance.sh                 gc runtime check + gc runtime conformance against fake-hc
    gccontract/                    gc's un-welded launch contract through gc's exec provider (fake-hc)
    live/                          the live tier: the pack against the pinned herdr-core (CI runners only)
    infra_argv_drift.py            CI: the infrastructure argv table equals gc's at the pinned commit
  soak/                            the scratch-city soak: RUNBOOK.md and its harness (runs only on a disposable VM)
  docs/soak-report.md              the soak report (the first 24-hour soak)
  docs/soak2-report.md             Soak 2's report (the 12-hour repeat on the per-op cost and core-start fixes)
```

## Install and commands

Import the pack under the binding `herdr-core` so its commands read as
below (`gc <binding> <verb>`); the pack's messages name them so.

```toml
[imports.herdr-core]
source = "<this pack>"
```

- **The pin.** `assets/hc-pin.json` names the one herdr-core version the
  pack installs (0.1.19), the oldest it drives, the versions it was tested
  against, and the release asset and sha256 of each platform's build
  (`linux-x86_64`, `linux-aarch64`, `macos-aarch64`, `macos-x86_64`, from
  herdr-core's release manifest). A missing or malformed pin fails every op
  that needs hc. Moving the pin is a pack release.
- **`gc herdr-core install`** checks that the release manifest agrees with
  the pin, downloads the asset and checks its sha256 against the pin before
  writing anything, reads the one `herdr-core` file out of the archive
  (nothing else is extracted, nothing is run), and renames a staged
  directory into place at
  `<password-database home>/.local/share/gc-runtime-herdr-core/hc/<version>/`
  (never `$HOME` or `XDG_DATA_HOME`). The binary and its directory are
  read-only, so `hc update` refuses to replace it, and `install.json`
  records what was installed. Older versions are collected; the pinned
  one, the most recently installed other one (to roll back to) and any a
  process still runs are kept, and nothing is removed when the process
  table cannot be read. When the pinned build is already installed and
  verifies against its `install.json`, nothing is fetched.
- **`gc herdr-core status`** reports the pin, the install and the city's
  core (version, pid, live terminals, whether the pack started it).
  `status --env` prints the core's discovery tuple:
  `env $(gc herdr-core status --env) herdr-app` connects the Herdr app to
  the city's core. Run outside a city (`GC_CITY_PATH` unset or empty), it
  refuses: the fixed bucket's tuple would let herdr-core's own CLI start a
  core for no city.
- **`gc herdr-core upgrade`** installs the pin, then hands the city's core
  over with `herdr-core server restart` under the pack's allowlist
  environment: hc keeps every program and its screen across a planned
  restart, so sessions keep running. A core started outside the pack is
  refused (the restart would keep its environment), and so is a city that
  drives its own `hc_bin` (the pack does not upgrade that build).
- **`gc herdr-core restart-core`** stops the city's own core and starts a
  fresh one under the allowlist: the fix for a core started outside the
  pack. Stopping a core ends its programs, so it refuses while the city
  runs or any terminal runs there (`gc stop` first). It refuses a core that is not the city's
  (another user's, or one whose core id is not the one hc keeps in the
  city's state directory; where that id cannot be read, one with another
  hc session or state root). Its
  start clears `server-stop`'s stopped mark, as a session start does.
- **The binary.** The pinned install, unless the city's pack config
  (`<R>/pack/<city id>/config.json`) sets `hc_bin` and
  `"allow_unpinned": true`, an explicit choice to drive another build.

## Doctor

Each check is `doctor/<check>/run.sh` and runs as gc runs pack checks (the
pack directory as cwd, `GC_CITY_PATH` naming the city), resolving the
city's core as the ops do, within a 10 s budget (a check that runs out
warns). They only read: a check never starts a core or writes state.

| Check | Error | Warning |
|---|---|---|
| `hc-python` | no `python3`, or one older than 3.9 | |
| `hc-binary` | not installed; changed since install; from another release; `hc_bin` without `allow_unpinned` | installed without `gc herdr-core install`; writable; `hc_bin` with `allow_unpinned` |
| `hc-core` | down while the city runs (once a read found it down, and not stopped by `server-stop`: a city `gc stop` parked stays down, OK, until a session start); a failed start in the last 5 minutes; a core of the session on another socket; older than the minimum; started outside the pack; running a binary from outside the pack's install root (or other than `hc_bin` when the city sets one) | version differs from the pin (`upgrade`), including a core still running a build the pack installed before the pin moved (named as an older install of the pack, recognised by its real path under the install root and its `install.json`); an untested version; a package manager's hc (hc reports any binary in a folder it cannot write as from a `system package manager`; the pack's own read-only install of the pinned build is recognised by its real path under the install root, its `install.json` and the pin's sha256, so a symlink at the pinned path is not); on Linux, no systemd user manager or lingering off (lingering on is disclosed as a note); inside gc's service cgroup; still running while the city is stopped |
| `hc-scope-hygiene` | the city's supervisor or controller, Dolt server or watchdog, or bd proxy carries `HC_SCOPE`, runs under a herdr-core holder or core, or in an `hc-hold-*`/`hc-serve-*` cgroup | its environment cannot be read |
| `hc-state-perms` | hc's state directories are not this user's 0700 directories, or `terminals.json` is readable by others through them (hc writes it with the umask's mode, which 0700 directories keep private) | |

`hc-scope-hygiene` attributes a process to the city by the city path in
its argv or config (`--config`, `--root`, the watchdog's arguments), by
`GC_CITY`, `GC_CITY_PATH` or `GC_CITY_ROOT` in its environment, or (a
supervisor or controller) by holding the city's controller socket. gc's
nudge pollers are left out: they are session-scoped and spawned from
agents by design.

## Herdr app labels (opt-in)

With `"app_visibility": "labels"` in the city's pack config, every
session's terminal is labelled `herdr.space=gc-<city>[-<rig>]` and
`herdr.tab=<its hc terminal name>`, which puts it on the Herdr app's
screens. It is off by default: the app sets `keep=true` on what it adopts,
so an agent that exits leaves a shell, which the pack reads as the
session's death (gc restarts it).

It is experimental: whether the Herdr app adopts ids in this style (it
names its own spaces and tabs with ids such as `s1` and `t2`) has not been
checked against the app yet, so the sessions may not appear there.

## How sessions run

- **One core per city and state root**, started by the pack with `herdr-core
  server start` under a minimal explicit environment: the password-database
  user, a fixed `PATH` (the hc binary's directory, then the system's), the
  locale, the discovery tuple, the pack-owned hc config, and the user
  manager's runtime directory and bus when they exist. No gc token or
  provider credential reaches the core. A running core is judged by how
  it was started: `start` refuses one someone else started and names the
  fix, and refuses a core listening on another socket for this session
  too. What is judged depends on where hc placed the core:
  - **No service manager:** the core's live environment.
  - **systemd user manager:** the unit's environment file, where hc
    writes the starter's environment, never the manager's own block. The
    file is read only when the core runs as an hc core unit: its
    `RUNTIME_DIRECTORY` ends in `hc-serve-<8 hex>` and its control group
    is that same unit, or, before systemd 244 (no `RUNTIME_DIRECTORY`),
    its control group is an `hc-serve-<8 hex>.service`. Otherwise its live
    environment is judged. A holder runs as a unit its core started, with
    that core's environment, and when it restarts a crashed core it writes
    its own environment, manager's block included, into the new core's
    file. So when a `start` accepts a systemd core, the pack records the
    core's environment less systemd's service variables, as a SHA-256
    digest of each value by name (`core-lineage.json`, never a value),
    and a file name the pack never sets passes only with the value
    recorded for it. No live holder is asked, so a holder a foreign core
    started never vouches for it. A core restarted by a holder of a core
    no `start` accepted (or with names its manager's block gained since
    that core started) is refused until `restart-core`.
  - **macOS launchd:** the core runs with launchd's environment, which
    never shows its starter's. Its command line names the process that
    asked launchd for it and when. Before the pack waits on its own
    `herdr-core server start` (or `server restart`), it adds that hc's
    pid and when it ran it to its list of recent starts (`core-start.json`),
    and when it ended; a core asked for by that pid in that time is the
    pack's, even when the pack's hc timed out, or other starts of the pack
    ran or checked since. An entry whose hc never ended (the pack was
    killed waiting on it) counts for two minutes. When a `start` accepts a
    launchd core, the pack records its pid, process start time and hc's
    core id (`core-identity.json`), and a live core matching all of it is
    the pack's. A core a holder of the city restarted after a crash is
    judged by that holder's environment (`ps -E`), and only when the holder
    started no later than the core was asked for; a `start` that accepts it
    records it too, so it stays the pack's once that holder ends. Every
    other launchd core is refused: one someone else's hc started,
    including one that came up while the pack's own start ran, and one
    whose starter pid was reused. Only `start` records: `status`, doctor
    and `upgrade` only read. The records are private files of the pack's
    state.

  Where an environment is judged, the discovery tuple is compared by
  value. Every other variable is judged by name only: it must be one the
  pack's allowlist sets, a locale variable, hc's own marks, the terminal
  settings `attach` passes, or, in a live environment, systemd's service
  variables; in a unit's file, another name passes only with the value
  the lineage records. Before its own `server start` the pack removes hc's restart
  handoff (`restart-env.json` in the city's state directory), so a
  restart someone else asked for does not hand its environment to the
  pack's core; upgrade's `server restart` keeps it.
  `restart-core` replaces a refused core with one the pack starts; it
  knows the city's core by the core id hc keeps in the city's state
  directory, so it needs no process environment. Where a
  process's environment is read cut at whitespace (`ps -E`), a state root
  with whitespace is refused. A read that
  finds the core down answers unknown and starts it in the background, at
  most one at a time and none for five minutes after a failed start, and
  none for a city at rest: one `server-stop` parked, or one no core has
  ever run for (below).
- **The pack-owned hc config** (`R/hc-config/herdr-core/config.toml`): no
  typed notes into agents (`notes = false`), 16 MB history
  (`history_mb = 16.0`), nothing from `~/.config/herdr-core`. hc reads it
  into the typed `Config` of its `config.rs` and refuses every
  `terminal.run` when a key has the wrong type, so the unit tier checks the
  file against that table. Every `start` rewrites the file where it
  differs, so a core an earlier release started reads the current one at
  its next `terminal.run`, without a restart.
- **Names and identity.** A session is the newest terminal labelled with its
  exact gc name (`gc.session`), in its city (`gc.city`); each start gets a new
  incarnation nonce (`gc.obj`). The hc terminal name is a digest of the city
  and gc name, which makes a second `terminal.run` of a live session fail.
  Identity (`GC_SESSION_ID`, `GC_RUNTIME_EPOCH`, `GC_INSTANCE_TOKEN`,
  `GT_PROCESS_NAMES`) and `GC_CONTINUATION_EPOCH` are written to
  `R/pack/<city id>/meta/<gc.obj>.json` (0600) before the terminal exists;
  the metadata ops read and write it, so `get-meta` answers the launch's
  epochs and token from the moment its box exists.
- **Dead boxes.** A finished record, and a live one no longer running the
  program the pack started (a kept terminal's replacement shell, a lost
  holder), is a dead box: `peek` still reads its screen, `kill-object corpse`
  removes it, and a plain `start` recycles it.
- **The launcher.** hc gets only `TERM`; the session's environment, command
  and work directory travel in a spawn file on tmpfs (0600, created
  exclusively, never following links), which the launcher unlinks before it
  reads it. The launcher removes `HC_SCOPE` (hc's holder-loss sweep kills
  every process carrying it), `HC_SOCKET`, `HC_SESSION` and the core's own
  state and config directories the session does not set (the user's runtime
  directory and session bus stay, as in a tmux pane), applies the session
  environment (`""` unsets), puts the hc shim first on `PATH`, and execs the
  agent. When `start`'s probe (the launcher's exact `systemd-run --user
  --scope --slice=…` invocation, kept per core process on success and for
  five minutes on failure) shows a user manager can place it, the agent runs
  in its own scope under `GC_AGENT_SLICE` (the session's, else gc's, else
  `gascity-agents.slice`); otherwise, or when the launcher cannot run
  `systemd-run`, it starts unwrapped and `start` warns. The shim (one per
  city, in the city's pack state) gives in-agent `hc` the city core's exact
  tuple and refuses while the core is down instead of starting a second
  one.
- **Host work (`fs.host`).** It needs a gc that contains
  gastownhall/gascity#9129 (`a07d754c75`): a gc built from
  gastownhall/gascity#9032 (`5e24c6e2b9`) up to it honors `fs.host`
  without the tmux fence below, and ends the panes of a tmux server
  founded inside a box when the session starts again (see
  [Status](#status-runtime-ops-in-not-released)). Boxes run on gc's host
  as gc's user with gc's view of the filesystem, and the pack declares
  `fs.host` (with locality `local`, which gc requires for it). Into a name
  that holds no live box, gc then
  stages the work directory (`pack_overlay_dirs` with its
  `per-provider/<provider>/` slots, `overlay_dir`, `copy_files`, merging
  its hook and settings files), runs `pre_start` (fatal) before `start`
  and `session_setup` and the setup script (warnings) after it, on the
  host, and leaves those fields out of the start config. gc gives each of
  those commands the city's `[session] setup_timeout` (10 s unless set;
  once `setup_max_timeout` is set, it bounds only how long a command stays
  silent), where `start` gives each up to 30 s, so raise it for a
  `pre_start` that needs longer. `start` does
  exactly what its config carries (an omitted field is not staged or
  run), so a gc older than `fs.host` itself (gastownhall/gascity#9023),
  or one whose cached handshake predates the declaration, still sends
  them and `start` does that work as below; so
  does a current gc when it cannot read whether a live box holds the name
  (`observe` fails or answers unknown), so the pack's own staging stays
  load-bearing. gc also materializes skills and MCP for agents on this
  runtime (at the scope root, or in a worktree through a `pre_start`
  entry it runs on the host), where without `fs.host` it refuses an
  agent with effective MCP.
  `session_setup` gc runs comes after `start` returns, so after the first
  turn (`nudge`); gc runs it without `GC_TMUX_SOCKET`, so keep commands
  that drive tmux out of `session_setup` for this runtime. gc also reads
  the agent's transcripts on its own host for turn tracking (the agent
  gets gc's `HOME`, see below), and runs its process-table cleanup for the
  pack's sessions: before a session starts it ends its stopped
  incarnation's leftovers, the orphan sweep ends the leftovers of a
  closed session or of one stopped with no live box under its name, and
  drain-ack escalation looks for a wedged session's processes. A leftover
  is a process carrying the session's `GC_SESSION_ID` and `GC_CITY_PATH`
  that no box `inventory` lists carries. hc's core is started under an
  allowlist environment with no session's identity, so it is never one.
  Since gastownhall/gascity#9129, that cleanup never treats a tmux server
  or client carrying a `GC_SESSION_ID`, or anything in its panes, as a
  session's process for this pack (gc drops that fence only for a pack
  that declares `proc.exec` without `carrier.ops`, whose agent it reads as
  running in its box's tmux; this one declares `carrier.ops` and never
  `proc.exec`): a tmux server founded inside
  a box (`tmux new -d`, or the user's default server when none was
  running, which copies the box's environment) keeps every pane. What
  gc's docs leave over: a process that leaves such a pane and is adopted
  by init (or the user's subreaper) is no longer under tmux and counts as
  a leftover, so once a box has founded the user's default tmux server,
  something started there later can be ended as the session's leftover
  once it leaves its pane; a tmux session an agent starts inside a box is
  never cleaned up by gc; tmux is recognized by its process name (`tmux`,
  or the title a renamed tmux binary of up to 14 characters takes on
  Linux; on macOS only `tmux`), so a tmux under another name is not
  fenced; in a city that also runs ACP agents the fence covers their
  processes too; and drain-ack escalation finds nothing to end for this
  pack's sessions, so a wedged session's slot stays occupied until its
  box exits. `observe` reports
  `agent_pid`, a host pid: the agent's when it is asked about process
  names and finds one, else the box's program. The agent gets gc's `HOME`
  (unless the session environment sets it), so the transcripts gc reads
  under its own home are the ones the agent writes; the core keeps the
  password-database home.
- **Provision and launch (gc's un-welded start).** `provision` does what
  `start` does before its terminal: it starts or checks the core, refuses
  a `fresh_only` provision over any record of the name (exit 73) and a
  live session (`already exists`, nothing staged), recycles finished and
  broken records, stages and runs `pre_start` exactly as the config
  carries them (under `fs.host` gc does that itself into a vacant name),
  and writes a small provision record (`R/pack/<city id>/provision/`,
  0600): the identity to seed, and `session_setup` and the setup script
  when the config carries them. It creates no terminal, spawn file or
  process, so `is-running` answers false, `observe` absent and
  `inventory` leaves the name out until `launch`. `launch` creates the
  terminal as `start` does (metadata first, then the shims, the spawn file
  and `terminal.run`), waits for the agent's processes, runs the deferred
  session steps (or its own config's, never both) once the agent runs, and
  types nothing: gc answers startup dialogs through `watch-startup`,
  `peek` and `send-keys` and queues the first turn, which its nudge queue
  sends through `nudge` once the agent takes input. A `fresh_only` launch
  over any record exits 73 and touches nothing; a launch with no provision
  record and no record of the name exits 1 (a `stop` between the two ops
  wins: it drops the record, as `server-stop` drops the city's), and one
  into a parked city (whatever record it finds) or a never-started city
  without a record exits 1 without starting a core (it checks and starts
  the core under the kick lock `server-stop` holds throughout, so a
  `server-stop` never parks the city in between). Without
  `fresh_only`, `launch` replaces a running agent: it checks `work_dir`
  first (a launch whose `work_dir` is missing ends nothing), ends the old
  incarnation's tree as `stop` does (refused while its processes may
  survive), creates the new terminal, and only then removes the old
  record, so the name reads dead, never absent, in between. The new
  incarnation keeps the old one's metadata (a warm box keeps its keys)
  less the pack's own per-incarnation keys, with the provision record's
  identity and the launch env's over it: a key the config does not carry
  keeps the box's value, and `get-meta` answers the new launch from the
  moment `launch` returns, before gc writes it. Known limits: a provision
  record is good for 10 minutes (a gc that crashed between the two ops
  provisions again); an agent that exits during startup fails the launch
  and leaves its box for gc's failed-start cleanup, which checks the box's
  token only on a fresh start; the pack cannot fence input, so gc checks a
  queued first turn against the live launch just before the send, not at
  the keystroke; and an agent that reports `blocked` (its own question)
  refuses the turn (`pending_interaction`, nothing typed) until it is
  answered, while gc's queue keeps it first; and a provision over a live
  intact session refuses with "already exists" (exit 1), which gc at
  f5302d1 maps to a session collision only for `start`, so its non-fresh
  start paths read it as a plain provider error.
- **Start** (the welded start every gc without gastownhall/gascity#9226
  calls) stages `pack_overlay_dirs`, `overlay_dir` (with
  `per-provider/<GC_PROVIDER>/`) and `copy_files`, runs `pre_start`
  (fatal), creates the terminal in `work_dir` (which must exist by then;
  the home without one), runs `session_setup` and the setup script
  (warnings), each only when the config carries it, then types `nudge` once the agent is ready (its prompt, read
  as gc reads a pane: the bottom-most prompt line, NBSP as a space, a box
  border skipped, and a numbered menu's cursor row no prompt; else its
  delay, at most 60 s as in gc; else its first status report; else settled
  output). A wait that runs out without readiness (a boot slower than the
  wait, a prompt prefix that never matches) types the turn all the same,
  as gc's tmux and herdr providers type it on a probe that timed out. A
  wait cut short by the op's deadline types it too once some screen
  settled during it, which is this pack's own choice, not gc's: gc's tmux
  provider returns before it types, and gc's herdr provider skips the turn
  and records it unconfirmed. When no screen settled, the turn is withheld
  instead, as a dialog may not be drawn yet. The pack stops waiting 5 s
  before its deadline, so with 5 s or less left it does not wait at all:
  only a ready prompt or a status report already there gets the turn.
  Whenever the turn is typed without readiness, `start` warns (`the first
  turn was typed without readiness: ...`). gc
  answers startup dialogs only once `start` returns, so a screen showing
  one of gc's known dialogs is never ready, and a dialog still on screen
  when the wait settles or ends withholds the turn with a warning and
  `GC_STARTUP_DELIVERY_UNCONFIRMED` in the metadata. A bare "rate limit"
  mention withholds the turn only on a menu: gc's provider rate-limit
  screen (the mention, in any case, with `Keep trying` and `Stop`) or a
  numbered menu's cursor row beside it. Once `start` returns, gc's startup
  pass answers a screen with a bare marker "Stop" (Down, Enter), so the
  turn's Enter would pick the menu's selected option first. With no menu
  (a status line's, a tip's) the mention is no dialog: with no prompt line
  on another line it keeps the wait going, and the wait's end types the
  turn. Known limit: a turn withheld over a
  dialog is not typed later, as gc answers the dialog but does not type
  an exec runtime's first turn after `start`; the marker is for
  operators. Any other menu gc does not know as a dialog gets the turn at
  the wait's end, as in gc. `session_live` (tmux
  theming and keybindings) is never run: herdr-core runs no tmux server,
  and run on the host it would reach a person's own; `start` warns that it
  is not applied. `terminal.run` is sent once: after a lost reply
  the start takes the terminal its `gc.obj` names, so a command never runs
  twice, and a start that fails while it creates the terminal ends its
  processes as `stop` does, by their `GC_INSTANCE_TOKEN` too, and keeps
  the metadata while its terminal may still run. When hc cannot read the
  created terminal afresh or list the city's boxes, it ends the terminal's
  tree (unless its pid started after the terminal was created, a recycled
  one) but scans nothing by the token, and leaves the box to gc's stop. A
  created terminal hc no longer holds is still scanned for by the token
  before its metadata, the token's only copy, goes. One that fails or is
  canceled later leaves the box, which gc stops. An agent that exits
  during startup fails the start, unless its lifecycle is `one_shot`.
  Staging does not merge: the files gc JSON-merges (`.claude/settings.json`,
  `.gemini/settings.json`, `.codex/hooks.json`, `.cursor/hooks.json`,
  `.agents/hooks.json`, `.github/hooks/gascity.json`) and a Kiro
  `AGENTS.md` already in the work directory are kept, with a warning. Only
  `per-provider/<GC_PROVIDER>/` is staged: a custom provider's family slot
  and `install_agent_hooks`' extra slots are not (gc stages those when it
  does the host work under `fs.host`). Staging and `copy-to` write nothing outside
  the work directory: nothing is written through a symlink below it (one
  where a file or directory would go fails the staging or the copy; gc
  writes through it), and a `copy_files` destination that leaves the work
  directory is skipped with a warning (gc adds its hook files with
  city-relative destinations meant for container providers). A
  `copy_files` entry or `copy-to` source that is its own destination is
  skipped, as in gc, and a file staged onto itself (a hard link, or an
  overlay that is the work directory) is left as it is, where gc's copy
  empties it.
- **Input.** gc drives a box only through the pack's own `nudge`, `peek`,
  `send-keys`, `interrupt` and `clear-scrollback` (`carrier.ops`); it never
  sends tmux commands, and `exec` exits 2 without reading them. `peek`
  shows the agent's screen and `set-meta`/`get-meta` keep its ready prompt
  (`GC_READY_PROMPT_PREFIX`, byte for byte), so gc can find a safe idle
  boundary (`idle-boundary`). Input goes to the current incarnation by
  address, and the four driving ops answer with a typed outcome
  (`input-outcome`): exit 0 when the input was delivered (a `nudge` may add
  one `delivered_unobserved` line), exit 80 with exactly one
  `{"outcome":…,"detail":…}` line for every other outcome, exit 1 when the
  outcome is unknown. A non-success word is never printed on exit 0, so
  every gc reads the same answer: one that does not read `input-outcome`
  sees exit 80 as an ordinary failure. See [Input outcomes](#input-outcomes).
- **Activity.** A program that never reported OSC 7501 status is active
  when its screen changes: `inventory` and `get-last-activity` read the
  screen of each such running agent (hc keeps no output time). `inventory`
  reads within its deadline and stops when canceled, and reports no last
  activity (`null`) for a box whose screen it did not read on that pass (a
  failed read, the deadline), never an old time.
- **Stop and kill-object** end the whole process tree: descendants captured
  before hc's kill, the incarnation's re-parented processes (a daemon a
  live agent started, every child of one already gone) found by its
  `GC_INSTANCE_TOKEN` whatever the box's state, every process still the one
  captured (same start time) sent TERM then KILL. Every process carrying
  the token dies, one the agent meant to outlive it too. That is wider
  than gc's own orphan sweep, which for this pack ends only leftovers
  adopted by init or the user's subreaper, of sessions that are closed or
  stopped with no live box under their name: a shared per-user
  daemon first started from inside a box carries its token and dies with
  it, such as a Bazel or Gradle server, an ssh `ControlMaster` or a
  `gpg-agent`; the next use starts it again. One started during the kill
  (a TERM handler's `setsid` child) is found by scanning for the token
  again once the captured processes are dead, until a scan finds none (at
  most three more rounds). Infrastructure and its whole subtree is never
  killed: city infrastructure (gc's managed Dolt watchdog, bd's database
  proxy, gc's nudge poller) and, as gc never signals tmux, any tmux server
  or client (its executable, or a `tmux: server` / `tmux: client` title).
  A tmux server copies its founder's environment, so one founded from
  inside a box carries the token into every pane it later runs: the
  user's own shells and editors, or a whole tmux-runtime city when a gc
  command run in the box founded it. A herdr-core box never runs inside
  tmux; a tmux server the box itself runs under (hc's core started from a
  pane) fences none of the box's own tree. The pack's fence differs from
  gc's in two ways. gc's covers a tmux server or client carrying a
  `GC_SESSION_ID` and everything under it, and on Linux also recognizes a
  renamed tmux (a name of up to 14 characters) by its title; the pack's
  covers any tmux server or client, with or without a session id, but
  knows tmux only by the exact names above. So on Linux such a renamed
  tmux founded from a box is spared by gc's cleanup yet still dies with
  the box's stop, `kill-object` or `server-stop`. The
  fence covers only what is still under a server: a
  process that detaches from a pane of a server founded from a box (an
  `ssh -fN`, a `nohup` job whose shell exited, an agent such as `ssh-agent`
  started there) is re-parented out of it, still carries the token and
  dies; a renamed tmux (`tmux-next`) or a GNU `screen` server founded from
  a box is not fenced and dies with every window it runs; and work an
  agent runs under tmux (`tmux new -d 'make'`, a `tmux -D` server outside
  its process group) is fenced, so it outlives the box's stop. Other live
  sessions' trees are
  protected. Nothing under a process that
  cannot be read is signalled (an unreadable process may be
  infrastructure), nor is one that turns unreadable before its signal (its
  pid may have been recycled). When such a process is found, a process
  outlives its KILL, one still carries the token after the last round (a
  daemon that respawns), or the process table cannot be read (hc's
  kill still happens), the op exits 1 and the box and its metadata stay:
  gc's retry (the next stop or start, or a corpse kill) finds what is left
  by the token, and a `start` launches nothing while it may survive, for
  up to 15 minutes from its first refusal: a survivor that never goes (an
  unkillable process, one respawned from outside the kill, such as a user
  service that imported the box's environment, a process table that never
  reads) would refuse every start, so after that the start warns, naming
  what may survive, removes the old box and goes ahead beside it. The
  refusal names the time it stops. The first refusal is recorded in the
  box's metadata, else in a label of its terminal record; a box where
  neither takes it counts the 15 minutes from its creation, so one older
  than that is not refused at all, and a refusal names its creation. A
  process that does not carry the token, or whose environment cannot be
  read, is not found that way.
- **Attachment.** hc counts no viewers; a box is attached while the pack's
  `attach` runs (it holds a lock) or a `herdr-core|hc attach` process of this
  user targets it on this city's core. `is-attached` exits 1 when it cannot
  tell, including when such a process's environment cannot be read.
  `attach` checks the core answers first and runs `hc attach` with the
  core's allowlist environment, so it never starts a core on gc's.
- **Server teardown** (`server-lifecycle`). gc runs `server-stop` after
  it stops the city's sessions, at `gc stop` and at the orchestrator's
  shutdown, as a backstop: a session its own stops could not see ends with
  the core. With the core answering, every record of the city is ended as
  `stop` ends it (tree, token scan, infrastructure fenced); a terminal the
  city did not start (a person's, or one an agent opened through the
  in-agent `hc`) survives, and while one runs the core keeps running for
  it; otherwise the core is stopped and the op waits until it is gone.
  With the core not answering its socket, hc may still keep the city's
  records: it keeps them across a core restart, finished, and one left
  behind would refuse gc's next start of its name (`fresh_only`, exit 73)
  while every read of the stopped city answers it absent. So while the
  pack keeps an incarnation's metadata (it does until the record is
  removed), `server-stop` starts the core, holding the kick lock, and stops
  the city with it as above. A core that cannot be started, or a core of
  the city listening on another socket (`core.lock`: run
  `gc herdr-core restart-core`), is reported and leaves the city unparked,
  so reads kick the core back. Whatever the core, its programs may still
  run under their holders (`herdr-core hold --socket <session>.holder.<id>.sock`),
  so the process table is scanned: each incarnation is found by the pid
  and start time its metadata keeps (with the boot they count from: on
  Linux a start time counts clock ticks from boot, so one kept from
  another boot never names a process), as a city holder's program carrying
  its `GC_INSTANCE_TOKEN`, and by that token; its tree is ended, the token
  is scanned for again as `stop` does, and a holder left with no program
  is ended too. That sweep fences exactly as `stop`'s kill
  does, through the same fence and the same rescan: city infrastructure and
  any tmux server or client (with everything under it) is never signalled,
  so a tmux server founded from inside a box, its panes, and another
  city's tmux server carrying the token survive, while a tmux server the
  box's program runs under (hc's core started from a pane) fences none of
  that program's tree. The one exception to the fence is the city's own
  idle holders, matched by their exact `hold --socket` argv with the
  city's socket prefix: they are ended directly (a holder is never a tmux
  or infrastructure process). Exit 0 means the
  city's core is gone (or kept only for a foreign terminal) and no program
  of the city's sessions runs, so a second call exits 0; exit 1 names what
  may survive: a process that outlives its kill or cannot be read, a
  record whose metadata cannot be read, a process table that cannot be
  read, a holder that runs a process that cannot be read (or a program
  while an incarnation's metadata names neither its pid nor its instance
  token), an incarnation's program the fence keeps (a box whose program is
  a tmux client: only the core can end it), a core that runs but does not
  answer, one that answers but fails, one that cannot be started while hc
  may keep the city's records, a core of the city listening on another
  socket, or a start of the core in flight that does not finish in time.
- **A stopped city stays stopped.** When `server-stop` stops the core
  itself, it first marks the city parked (`parked.json` in the city's pack
  state); so does a `server-stop` that finds the core already down and
  no incarnation's metadata kept. While the mark is there, no read starts the core again, and with
  no holder or core process of the city left every read answers an empty
  city: `inventory` complete and empty, `observe` absent, `list-running`
  empty, `is-running`, `process-alive` and `is-attached` `false`, `peek`
  exit 66. That is what gc's stop confirmation and `gc status` read after
  a stop. It is the truth: nothing of the city runs, and only `start`
  brings the core back (every record of the city was ended and removed
  first, so that start's `fresh_only` finds no record of the name). A start clears the
  mark first, before it tries the core: one whose core then fails to
  start leaves the city unparked, and reads kick again as for any core
  that is down. The mark holds only while nothing of the core runs. gc
  never sends a start for a session it reads unknown, so a parked city
  with a holder still running would be stranded: `server-stop` clears the
  mark at its end when a holder or core process still runs (a core kept
  for what runs is not parked), and a read that finds one parked anyway
  (a `server-stop` killed at its deadline) answers unknown and kicks the
  core back to adopt it. `server-stop` holds the kick lock throughout, so
  a kick in flight finishes first and none starts the core while it
  sweeps. A core that ends without `server-stop` (a crash, a reboot) is
  not parked, and a read kicks a start as before.
  With the core down and nothing of it running, `is-running` and
  `process-alive` answer `false` and `stop` ends what the metadata still
  names, parked or not, without starting a core.
- **A city that never started reads empty.** hc keeps every record of a
  session, live or finished, under `$XDG_STATE_HOME/herdr-core/<session>`,
  which it creates before any core or holder of the session runs. While
  that directory does not exist and nothing of the core runs, the city is
  at rest like a parked one: every read answers an empty city and none
  starts a core, so `gc doctor` before `gc start` starts nothing. Its first
  session start brings the core up. A directory that cannot be examined,
  or a holder of the session still running, is not taken for a city that
  never started: reads answer unknown and kick, as for any core that is
  down.
- **Not implemented**: `exec`, `provision` and `check-image` (exit 2 without
  reading stdin), `program-status` and session events.

## Input outcomes

How each answer from hc reads as gc's outcome words (gascity
`docs/reference/exec-session-provider.md`, "Typed input outcomes"). It needs
a gc that reads `carrier.ops` and `input-outcome`; an older gc sees exit 0
for a delivery and an ordinary failure for exit 80.

| hc's answer | Ops | Outcome | Exit |
|---|---|---|---|
| `send` typed, and the program went `working` (`started: true`) | `nudge` | `delivered` | 0 |
| `send` typed into a program that never reports OSC 7501 status (`started: null`) | `nudge` | `delivered` (as tmux's fire-and-forget `send-keys`) | 0 |
| `send` typed into a program that reports status but did not go `working` in hc's window (`started: false`) | `nudge` | `delivered_unobserved` | 0 + line |
| `send` written whole, then no reply: hc still holds it at the op's deadline (a person keeps typing), or the reply was lost | `nudge` | `delivered_unobserved` | 0 + line |
| `keys` or `interrupt` answered (whatever the interrupt observed) | `send-keys`, `interrupt` | `delivered` | 0 |
| the box's incarnation is intact (hc keeps no scrollback to clear) | `clear-scrollback` | `delivered` | 0 |
| no record carries the name; its newest record is finished or broken (a kept terminal's replacement shell, a lost holder); hc answers `not_found` or `finished` | all four | `gone` | 80 |
| `blocked`: the program waits on its own question | `nudge` | `pending_interaction` | 80 |
| `status_mismatch` | `nudge` | `busy` | 80 |
| `unavailable`: the terminal is starting or waits for a shell | all four | `not_sent` | 80 |
| the request never reached hc, or reached it cut short (hc acts on no part of a request) | all four | `not_sent` | 80 |
| the core is down (no socket, refused, no connection in time) | all four | `unavailable` | 80 |
| a tmux key with no herdr-core spelling (nothing is sent) | `send-keys` | `rejected` | 80 |
| nudge text that is not UTF-8 (hc's JSON cannot carry it; nothing is sent) | `nudge` | `rejected` | 80 |
| a request written, then no reply (timeout or lost connection) | `send-keys`, `interrupt`, `clear-scrollback` | unknown: a retried Esc or Ctrl-C can end the program | 1 |
| the core is a version the pack does not drive (`needs_update`, `unsupported_generation`, `incompatible`, a refused hello) | all four | unknown, "hc version unsupported: run gc doctor" | 1 |
| any other hc error kind | all four | unknown, naming the kind | 1 |

A `nudge` whose request reached hc whole is delivered: hc types a send only
once a person stops typing and finishes it after the pack stops waiting, so
a nudge still held at the op's deadline, or whose reply was lost, is typed
later, and gc's queue never sends it twice. The pack keeps no record of
sends. **Accepted limit:** a nudge hc still holds is lost if the core dies
before the person stops typing (rare). gc's nudge queue itself is
at-least-once: a gc process that dies mid-op redelivers after its claim's
lease (about two minutes) runs out, and a send hc holds for a person's pause
widens that window to the op's whole budget. A nudge stops waiting for hc
5 s before its deadline, so its answer reaches gc before gc gives up on the
op. `detail` is at most 1 KiB, one line, and redacted like stderr.

Under `conformance-faults` the pack injects `GC_RPP_FAULT` at its hc calls,
so every op takes its real path: `unavailable` (every call fails before
anything is written), `blocked` (the core refuses a `send` as `blocked`),
`lose_reply` and `hold_send` (an input call, and `clear-scrollback`'s
`terminal.get`, is done and its reply dropped, as a lost connection or a
send held past the deadline) and `dead` (every record reads finished).

## Claude sessions: multi-line text

Claude Code wraps a multi-line terminal paste in a pasted-content block and does not obey it unless the user's own
message asks it to. For a session whose agent is Claude, `nudge` and the first turn (the start config's `nudge`) send
multi-line text (any `\n` or `\r`) as a file and type one line naming it:

- **Startup prompt:** written when `start` types the config's `nudge` itself, to
  `<pack state>/prompts/<gc.obj>/startup-prompt.md`; the line is `Gas City sent you your startup prompt in <path>. Read
  that file and follow it now.` A first line shaped `[city] rig/agent • time` stays in front of it. A resumed start
  writes the file again. `launch` types nothing: when gc queues the first turn itself
  (`prompt_delivery = "nudge-fallback"`) it arrives through `nudge`, as a nudge file below, without the beacon.
- **Nudge:** `<pack state>/prompts/<gc.obj>/nudge-<unixnano>[-<n>].md`, a name never reused (a counter breaks a tie within one clock tick); the line is `Gas City sent you a message for this
  session in <path>. Read that file and act on it now.`
- **Single-line text** is typed with no file, for every provider; a line break that ends it is dropped for a Claude
  session, and text of nothing but line breaks is `not_sent` with nothing typed. So is multi-line text for every provider
  that is not Claude: nothing about them changes and no `prompts` directory is created.
- **Files:** the directory is mode 0700 and each file 0600. A nudge file older than 24 hours is removed when the next
  nudge file is written, except the file of the first nudge hc took (recorded in `first-nudge` once its line was
  delivered): gc queues the role prompt as the first nudge, and the line typed after a compaction or `/clear` still
  names it. A nudge file whose line hc refused to type is removed at once. `stop` and the inventory's metadata garbage collection remove the whole directory with the
  incarnation's metadata. A nudge that races `stop` can recreate the directory after that; the garbage collection also
  removes a directory with no metadata and no live terminal once everything in it is older than the collection age.
- **When the metadata cannot be read** and the record shows a Claude program (it reports itself as `claude`, or its
  foreground process is a claude executable or script), the answer is `not_sent` and nothing is typed: a pasted block
  would be counted delivered and ignored. For any other program the text is typed as for a program other than Claude,
  and the op's stderr says why.
- **When the file cannot be written** the answer is `not_sent` with the reason and nothing is typed; there is no paste
  fallback.
- **Which sessions are Claude:** decided once at start from gc's provider name (`GC_PROVIDER`) and the command, and
  kept in the incarnation's metadata (never shown by `get-meta` or `observe`). The provider `claude` is Claude. A
  provider gc maps to another family (for example `codex`, `copilot`, `opencode`, `cursor`) is not, even behind a
  `claude` executable. For an empty or custom provider the basename of the command's first word decides: `claude` is
  Claude. When that cannot decide, the session is treated as not Claude. Metadata written before this existed reads as
  not Claude; metadata that cannot be read at delivery is handled as above.

Verify: `python -m pytest tests/unit/test_herdrcore_claudetext.py -q` (a Linux host; the city tier reads `/proc`).

## Foundations

- **One dispatch for every transport.** A handler gets an `OpRequest` (op,
  args, stdin, an env snapshot, a cancel token, a deadline, a redactor) and
  returns an `OpResult`. The per-op runner builds requests from argv and the
  process environment; handlers never read the environment themselves, so a
  long-lived transport can build the same requests and get the same answers.
  Only ops that take stdin read it, so `exec`, `provision` and `check-image`
  exit 2 without reading the tmux commands gc's carrier pipes to them.
- **Deterministic discovery.** Every gc process of a city (supervisor, CLI,
  cron, ssh, sudo) must find the same core. The city key is the raw
  `GC_EXEC_CITY_PATH` (`GC_CITY_PATH` for doctor and pack commands), or the
  fixed bucket `unscoped` when it is unset: never the cwd. That bucket only
  identifies: an op whose `GC_EXEC_CITY_PATH` is unset or empty names no
  city, and no core is started or read for it. `observe` answers unknown,
  `inventory` incomplete, every other op but `protocol` exits 1 naming the
  variable; `restart-core` and `upgrade` refuse without `GC_CITY_PATH`, and
  `status` reports only the pin and the install (`status --env` refuses).
  See [Running outside a city](#running-outside-a-city). The city id is
  `sha256(machine + "\0" + key)`, where `machine` is what herdr-core itself
  keys a machine on: `/etc/machine-id`, or on macOS the hardware UUID
  (IOPlatformUUID, read in process). Only when `/etc/machine-id` is missing,
  empty or `uninitialized` does it fall back to D-Bus's copy and then to
  `uname -n`, a last resort because machines get renamed; an id file that
  exists but cannot be read fails the call. The hc session is `gc-` plus 10
  hex digits of `sha256(city id + "\0" + R)`, so every state root gets its own
  core and sockets. All state lives under `R`: `GC_EXEC_STATE_DIR`, else
  `<password-database home>/.local/state/gc-runtime-herdr-core`, with its
  parents resolved so every spelling of one root names one core. `R` is a
  0700 directory owned by the user (a symlink or another owner's directory is
  refused). The caller's `XDG_*`, `HOME`, `TMPDIR`, `HC_SOCKET` and
  `HC_SESSION` are ignored, and nothing is written under the city path. A
  socket path too long for `sun_path`, counting the
  `<session>.holder.<8hex>.sock` sockets hc binds beside it
  (herdr-core `crates/herdr-core/src/paths.rs`), moves to
  `/tmp/gc-herdr-core-<uid>/`.
- **Deadlines.** An op's deadline is `GC_EXEC_DEADLINE_MS` when gc sends it,
  else gc's own timeout for the op (30 s; 120 s for start; 4 s for observe
  and is-attached). gc sends it (gastownhall/gascity#9012) on every op but
  `attach`, and on `watch-startup` only when its start has a deadline
  (`[session] startup_timeout`, 60 s by default). Every inner wait ends at
  least 1 s before it.
- **How ops end.** When gc cancels an op (its deadline passed, or the caller
  stopped waiting) it sends SIGTERM to the op's process group and SIGKILL
  2 s later, and reports the op canceled whatever it exits with. The runner
  turns SIGTERM into exit 1 (`<op>: canceled (terminated)`); a SIGTERM that
  arrives while Python is still loading the pack, before anything is read or
  written, ends the process by the signal instead. An op whose gc has exited
  ends with exit 1 and prints nothing more.

  `watch-startup` is different. It streams the screen until gc stops
  reading, and gc then ends it with SIGKILL to the process, with no SIGTERM
  first. Every `watch-startup` ends that way: one per start of an agent
  whose provider lists `process_names` or sets `accept_startup_dialogs`,
  usually within a second. It ends itself (exit 0) only 1 s before its
  deadline. It only reads the name's records and the box's screen over hc's
  socket. It starts no process, and it writes nothing to stderr while it
  streams (gc would read stderr as the stream failing and recheck the screen
  with `peek`). So the kill leaves nothing behind.

  A session's `stop` ends its whole process tree, so an op started by a gc
  command inside the session (an agent acknowledging a drain, say) can also
  end by SIGTERM.

  In an op trace, then, `watch-startup` ending by signal 9 and an occasional
  op ending by signal 15 are expected. Any other op ending by signal 9
  outlived gc's 2 s grace, or something else killed it.
- **The hc client.** One plain-mode connection per call, and every
  connection opens with the core's hello, gated (generation 1, at least the
  policy's minimum version) before the call is written on it: a core
  restarted or upgraded between two calls, idle or not, is gated before it
  is sent anything. A fixed per-call timeout table, cut by the deadline
  (`send` gets the deadline less 2 s). A connection dropped during the
  hello is retried once, as are `get`, `list` and `read` when it drops
  before the reply; nothing else ever. Every failure carries `written`:
  whether the request may have reached the core, which tells a driving op
  whether hc may still type what it sent.
- **stderr** is `"<op>: <message>"`, redacted: sensitive-key values (gc's
  markers) of 4 bytes (UTF-8) or more, every session-env value of 8 bytes
  (UTF-8) or more, `GC_INSTANCE_TOKEN` always, and secret-looking
  assignments. Tracebacks appear only under `GC_HERDR_CORE_DEBUG=1`,
  redacted too.
- **Per-op cost.** gc runs every op as a fresh process, so every import is
  paid on every call. Each op loads only its own modules: the op table names
  each handler by module and imports it when the op runs, and the modules
  and standard library that only cold paths need are imported where they
  are used (`tests/unit/test_op_imports.py` fails when a hot op loads one).
  Value records use `rpp.frozen` rather than `dataclasses`: a frozen
  dataclass costs about a millisecond per class per process to define on
  CPython 3.9-3.14, which a one-process-per-op runtime pays on every op.
  Nor do they use `typing.NamedTuple`, which on CPython 3.14 imports
  `annotationlib` and `ast`.
  `tests/bench_ops.py` measures each op's CPU (see Tests).

## Running outside a city

The pack needs `GC_EXEC_CITY_PATH` on every op that can start a session or
its core (`start`, every op that reads or drives a session, `server-stop`):
it names the city, and the pack keys the core and its state on it. gc sets
it, with `GC_EXEC_CITY_NAME`, on every op it runs for a city, so a city's
supervisor, reconciler and CLI never meet the refusal. Doctor checks and
`gc herdr-core` commands use `GC_CITY_PATH`, which gc sets on them.

`gc runtime check` and `gc runtime conformance` run the pack outside any
city, so until their runners give the provider a private city, run them
with a scratch one, as `tests/conformance.sh` does:

```sh
scratch="$(mktemp -d)"
export GC_EXEC_CITY_NAME=scratch GC_EXEC_CITY_PATH="$scratch/city"
export GC_EXEC_STATE_DIR="$scratch/state"
gc runtime check <pack>/assets/bin/gc-runtime-herdr-core
gc runtime conformance <pack>/assets/bin/gc-runtime-herdr-core
```

The scratch city and the conformance kit's own city keys each get their
own core under the scratch state directory: stop each before removing the
directory, as the script's teardown does. Never give them a live city's
path: the conformance kit starts and ends sessions in the city it is given.

## Tests

The unit tier never builds, installs or runs a real herdr-core (its
holder-loss sweep can kill unrelated processes). Every hc conversation is
with fake-hc: a stdlib JSON-RPC server on a real Unix socket whose programs
are real child processes in their own sessions. Every reply it sends and
every request the client makes is checked against `hc.openrpc.json`,
vendored at the pinned tag (`tests/fakehc/hc.openrpc.provenance.json`).
fake-hc also reads the core's `config.toml` as hc does
(`tests/fakehc/hcconfig.py`): a known key of the wrong type fails
`terminal.run` with an error of kind `config`.

From this directory, with the CI tool pins in any Python 3.9+ environment
kept outside the repository:

```bash
python -m pip install mypy==1.19.1 pytest==8.4.2 jsonschema==4.25.1 types-jsonschema==4.25.1.20251009 tomli==2.5.0
python -m pytest tests/unit -q
python -m mypy --config-file mypy.ini                       # the 3.9 floor
python -m mypy --config-file mypy.ini --python-version 3.12
GC_HC_SCHEMA_FETCH=1 python -m pytest tests/unit/test_fakehc_schema.py -q   # network: vendored == tag
```

gc's own checks of the runtime, against fake-hc run as the hc binary (a gc
build on `PATH` or in `GC_BIN`; `PYTHON` is an interpreter with
`jsonschema`, and `tomli` below Python 3.11, for fake-hc):

```bash
GC_BIN=/path/to/gc PYTHON=python tests/conformance.sh --json
```

It runs `gc runtime check` and `gc runtime conformance` in a scratch city
(`GC_EXEC_CITY_PATH` under its scratch directory) and fails unless every
requirement passes or is skipped, the report is v2-ready, and the provision
group (`RPP-PROVISION-001` to `005`) passes rather than skips. All state goes
to a scratch `GC_EXEC_STATE_DIR`; `--default-root` (CI only) proves the
default state root instead. Without `--json` it reads the text report, for a
gc that cannot encode it.

gc's un-welded launch contract (`runtimetest.RunUnweldedLaunchContract`)
runs through gc's own exec provider against fake-hc, with the pinned
gascity module (or a local checkout in `GASCITY_SRC`):

```bash
GASCITY_PIN=<commit> PYTHON=python tests/gccontract/run.sh
```

It copies the module to a scratch directory, installs
`tests/gccontract/unwelded_test.go.in` there as a test of gc's
`internal/runtime/exec` package, and runs it: the launch is identified from
the moment the start returns, the first turn is handed back and queued, a
startup dialog is answered before it, the queue delivers it once, a refused
turn is retried, a fresh start over a held name collides, and an agent that
dies during startup leaves no box. The packs repository never compiles the
template itself.

`tests/bench_ops.py` measures each op's CPU the way gc runs it: a fresh
process per run, against fake-hc on a scratch state root it removes after.
It prints the median and p90 CPU (user+sys) and the median wall time per op;
`--compare` interleaves runs of a second entry, such as the runtime at an
older commit, and prints before, after and the change:

```bash
mkdir /tmp/hcbase && git -C .. archive <commit> runtime-herdr-core | tar -x -C /tmp/hcbase
python tests/bench_ops.py --runs 30 --compare /tmp/hcbase/runtime-herdr-core/assets/bin/gc-runtime-herdr-core
```

The process-table ops (`observe` with names, `is-attached`, `inventory`,
`process-alive`, `start`, `stop`) scale with the host's process count, which
the bench prints.

CI runs all of this in the `runtime-herdr-core` job on Python 3.9 and 3.12
(the contract harness on the 3.12 leg), with gc pinned to a gascity commit,
and the unit tier again in the shared pytest step. The 3.12 leg also runs `tests/unit/test_op_imports.py` on
Python 3.14, since what an op imports can change with the interpreter.

The soak harness (`soak/`, see `soak/RUNBOOK.md`) runs a scratch city on
a real herdr-core, but only on a disposable VM: every tool refuses unless
`/etc/gc-soak-throwaway` holds the host's own machine id. Its unit tests run
anywhere, on synthetic logs and fake-hc:

```bash
python -m pytest soak/tests -q
(cd soak && python -m mypy --config-file mypy.ini && python -m mypy --config-file mypy.ini bin/soak-agent)
```

When the hc pin moves, re-vendor `tests/fakehc/hc.openrpc.json` from the new
tag and update its provenance file; the network check then proves the copy.
Check the tag's `crates/herdr-core/src/config.rs` against `HC_CONFIG_KEYS` in
`tests/fakehc/hcconfig.py` too, and that hc still keeps its records under
`$XDG_STATE_HOME/herdr-core/<session>` (`paths.rs`) and creates that directory
before any core or holder runs: a city without it reads empty.

### Live tier

`tests/live` drives the pack against the pinned herdr-core itself, fetched
by `tests/live/fetch_hc.py` through the pack's own install path (the release
manifest must agree with `hc-pin.json`, and the archive's sha256 must equal
the pin's before anything is written). It SIGKILLs hc holders and holder
cgroups on purpose, so it refuses to run unless `GITHUB_ACTIONS=true`, or
unless `GC_HC_LIVE_THROWAWAY_HOST` equals `$HOME` on a disposable machine.
Never run it on a host that runs other cities, a Herdr app or anything you
want to keep.

The `runtime-herdr-core live` workflow runs it nightly, on demand, and on
pull requests that change the workflow or `tests/live`. It is not a required
check yet. It has two placement lanes: `plain` (the core gets a scratch
runtime directory, so hc places nothing in systemd units) and `systemd` (a
real user manager started with lingering: the core and holders run in
`hc-serve-*` and `hc-hold-*` units). A runner without a user manager fails the
systemd lane and says so in the job summary.

Suites (each in its own scratch `GC_EXEC_STATE_DIR`; teardown stops every
core under it and fails if any hc process or unit of the run is left):

- `gc runtime check` and `gc runtime conformance --json` against the real hc
  (gc at the same pinned gascity commit as the fake-hc job), in a named
  scratch city (`GC_EXEC_CITY_NAME` and `GC_EXEC_CITY_PATH`), since the pack
  starts no session for an op that names no city: v2-ready, no failed
  requirement, the provision group passing;
- gc's own start ladder: the pinned gc's controller (`gc start
  --foreground`) over a scratch city that imports the pack runs each agent
  as an always-on named session. A workspace-trust dialog at launch is
  answered by gc before the first turn, which is typed once at the prompt,
  and `start` is never called (the pack's test op log, `GC_HC_TEST_OPLOG`,
  honoured only under `GC_HC_TEST=1`, records each op's name, session,
  exit code and outcome word, never a payload). A first turn the agent
  refuses with OSC 7501 `blocked` is answered `pending_interaction`, types
  nothing, and is typed exactly once after the person answers, with
  nothing dead-lettered;
- each lane really is its placement;
- holder crashes: infrastructure stand-ins with gc's and bd's infrastructure
  argv, started detached from an agent's shell, under a holder SIGKILL (K1)
  in four cases (A: launcher strip and re-scope plus an infrastructure
  scope; B: no re-scope; C: no launcher, the negative control that must lose
  the infrastructure; D: launcher only), and under a cgroup-wide kill of the
  holder's unit (K2) on the systemd lane for C and D. In C a witness the
  agent leaves in the holder's cgroup without `HC_SCOPE` (out of the sweep's
  reach) survives K1 and dies under K2, so K2's cgroup-wide reach is shown,
  not assumed. A and B under K2 need
  gc's own infrastructure scope around a real managed store and are skipped
  with that reason;
- a kept terminal restarted after a holder loss reads dead, and gc's
  reaction (kill the object, start again) brings the session back;
- a nudge held by a person typing every second for 60 s (an `hc attach` on
  a pseudo-terminal) is typed exactly once, after they stop, while gc's
  queue redelivers on anything but a delivery; `observe` stays within 4 s;
- session secrets leave no trace on disk after the session ends, a `start`
  (or a `launch` after `provision`) killed mid-flight before its
  `terminal.run` leaves no spawn file past the next op's sweep, and a secret echoed to the screen is gone once the record
  is (the systemd lane checks the production spawn directory under
  `/run/user/<uid>`; the plain lane a scratch one);
- an agent's own `hc` with the city core SIGKILLed: the shim refuses (or
  reaches the city's own core if a holder restarted it), no hc core or
  holder carries the agent's environment, and a second session is not
  refused as foreign;
- holder-loss orphans: the agent's `setsid sleep` is reaped by the corpse
  kill while a fenced infrastructure stand-in survives;
- a core started outside the pack is refused with the `restart-core` fix.

Every kill the harness performs targets a process it started (recorded with
its start time), a process carrying the run's mark, hc runtime of the run's
own scratch state root, or the `hc-hold-*` unit read from the cgroup of one
of its own core's holders, and goes through a pidfd where Python has one. The
suites drive only the binary `fetch_hc.py` installed and verified against the
pin. The harness logic itself is unit-tested against fake-hc
(`tests/unit/test_live_harness.py`).
