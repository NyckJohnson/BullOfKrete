# GUI

## Idea

A local GUI across all registered apps: the real coding-agent session in a terminal, each app's
progress at a glance, and doc review where feedback becomes change sets the orchestrator applies.
No approvals in the GUI. Design: `docs/gui.md` (agreed 2026-10-24/27 for v1; restate in bull terms).
It settles the memo's open question as a local web app (Python backend, plain HTML/JS, 127.0.0.1,
token and Origin checks, tmux-backed sessions, xterm.js). Prerequisites from gui.md not yet in bull:
an app registry (`bull apps`), a general "waiting for the human" state (today `status wait` covers
contract changes only), context use in `usage.json`, and the pending-edits queue with its
step-boundary check. gui.md plans six PRs; discuss may split this into several features. Open: how
the GUI itself is built (see "Stack for the GUI").

## Discussion notes

- 2026-11-20: the GUI should give each session a "Clear and resume" button that sends `/clear` and
  then `/bull:resume` to the tmux-backed session (the follow-on feature
  `clear-and-resume-in-one-command` builds it). Keep the session-input path general enough to allow it.
- 2026-11-27: decided: split. This feature covers the prerequisites only (app registry,
  `status --json` with `schema_version` and a waiting state, sessions in tmux via `bull open --tmux`);
  the pending-edits queue, the GUI's console and progress panel, and docs mode become follow-on
  features. Open: whether the GUI app lives in its own repo or as parts inside bull.
- 2026-11-27: deferred: where the GUI app lives (its own repo vs parts inside bull) is decided in
  the GUI app's own discussion; trade-offs weighed (own app keeps bull stdlib-only, one part and
  fast gates, and a service part doesn't fit bull's wheel; parts inside give one install and one
  version). Everything in this feature lives in bull either way, and the GUI reads bull only
  through `bull apps --json` and `bull status --json`.
- 2026-11-27: decided: (1) "waiting for the human" lives in a new machine-local, git-ignored
  `.bull/session.json` (committed status.json would dirty the tree mid-step): the orchestrator runs
  `bull status asking "<what>"` before asking; a hook on the human's reply (Claude Code's
  `UserPromptSubmit`) clears it. The contract-approval `waiting` in status.json is unchanged.
  (2) The same file records whether the session is idle (Claude Code's `Stop` hook, with the time)
  or working (the reply hook). (3) Apps register at `bull init` and `bull open`, so existing apps
  appear the next time they are opened. The registry sits beside the user config
  (`~/.config/bull/apps.json`, XDG-aware); its location is internal.

- 2026-11-28: the session file moved to `.bull/run/session.json` (already git-ignored); the decisions
  log records the move. Mentions of `.bull/session.json` above predate it.

## Agreed scope

- **App registry**: `bull init` (new, relink, adopt, stack repo) and `bull open` record the app's
  absolute path in the per-user registry (re-recording is a no-op). `bull apps [--json]` lists
  each entry: name (folder), path, kind (app or stack repo), whether the folder still exists, its
  tmux session name and whether that session is running. `bull apps forget <path>` removes one.
- **Session state**: `.bull/session.json` (git-ignored, machine-local, `format` 1): `asking`
  ({what, since} or null) and `activity` (`idle` or `working`, with its time). `bull status asking
  "<what>"` sets it (and `--clear`); the reply hook clears `asking` and sets `working`; the stop
  hook sets `idle`. The orchestrator gains one instruction: run `status asking` before asking the
  human anything.
- **`bull status --json` is a public format**: gains `schema_version` (1), the latest usage sample
  (5-hour, weekly, context, and its time) and the session state; documented in the memo's Data
  models. Tools outside bull read state only through it and `bull apps --json`.
- **Sessions in tmux**: `bull open --tmux` starts Claude Code in tmux session
  `bull-<folder>-<short hash of the path>`, or attaches if it already runs (one orchestrator per
  app). tmux missing → refused with the install fix; `bull doctor` lists tmux as optional. Plain
  `bull open` is unchanged.
- **New journey 14, "Several apps at a glance"**: two apps registered and listed; the orchestrator
  asks, the app shows `asking`; the reply clears it; idle and working recorded. Failure paths: a
  deleted app folder is listed as missing and `forget` removes it; `open --tmux` without tmux is
  refused with the fix. The tmux part skips when tmux isn't installed.
- **Modules**: status, appinit, claude_code, hooks, cli, plugin_text (and usage if needed); contract
  changes listed exactly in the outline. No screens.
- **Out of scope** (follow-on features): the pending-edits queue; the GUI app itself (server,
  console, progress panel) and where it lives; docs mode and the feedback agent; sending input to a
  session (`clear-and-resume-in-one-command`); tmux as the default for `bull open`.

## Build notes

- appinit review (unit 2), for cli's unit: `cli/main.py`'s `_EXEMPT` lacks `apps`, though cli's
  spec says `bull apps` runs anywhere and skips the format and settings checks. cli's tests from
  the spec should catch it; check the brief names it.
- appinit review (unit 3), for hands-on: `bull apps forget <path>` normalizes but does not resolve
  symlinks (as the spec says), while `record` stores the resolved path. On macOS
  `bull apps forget /tmp/x` reports "not registered" when `bull apps` lists `/private/tmp/x`.
  Decided 2026-11-28: forget also tries the resolved path (done; decisions log).
