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

## Agreed scope
