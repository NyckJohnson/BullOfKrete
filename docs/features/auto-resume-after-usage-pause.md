# Auto-resume after usage pause

## Idea

when bull pauses because plan usage is near its limit, restart on its own 1 minute after the usage window resets

## Discussion notes

- 2026-12-16 (orchestrator, findings): today `bull status pause "usage"` records the pause and the
  human must open a fresh session and run `/bull:resume`. Pieces already in place: `.bull/usage.json`
  holds `five_hour_resets` / `weekly_resets`; `usage-check` already treats a sample whose reset time
  has passed as reset (so a stale sample after the reset checks OK); `bull open --tmux` runs the
  session in tmux `bull-<folder>-<hash>`; the notify relay already types into that tmux session only
  while `session.json` activity is `idle`; the night run already installs a launchd job. A session
  cannot restart itself from inside (see clear-and-resume-in-one-command), so the restart must come
  from outside: a timer that types into, or starts, the tmux session. Related queued idea:
  automatic-orchestrator-restarts (restart at module boundaries), out of scope here.
- 2026-12-16 (human, decisions): (1) restart through tmux: if the app's tmux session runs and is
  idle, type `/clear` then `/bull:resume`; if none runs, start one and resume there. (2) Clear first:
  yes. (3) On by default: `usage.auto_resume` (true), `usage.resume_delay_minutes` (1). (4) Timer: a
  one-shot launchd job set when the pause is recorded, at the later of the exceeded limits' reset
  times plus the delay; runs on wake if the Mac slept; does nothing if the pause is already cleared;
  nothing scheduled when no reset time is known (the pause message says so). (5) No tmux installed:
  nothing scheduled, the pause message says so with the install hint.
- 2026-12-16 (human): also include restarting at boundaries to keep context small (the queued idea
  automatic-orchestrator-restarts): same mechanism, but immediately instead of on a timer.

## Agreed scope
