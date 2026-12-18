# Automatic session restarts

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
- 2026-12-16 (human): (6) restart after each module merged, after each fix to a finished module is
  finished, and at the end of each stage. Remove the rule that the human starts each stage: the
  pipeline goes on into the next stage by itself and stops only when a decision needs the human
  (approvals at checkpoints, setup's manual steps, contract changes, blocked units, questions).
  (7) Always restart at those boundaries (setting `session.auto_restart`, on by default; no context
  threshold). (8) Fold in automatic-orchestrator-restarts (dropped from the backlog); this
  feature's title becomes "Automatic session restarts" (slug unchanged).
- 2026-12-16 (human): without tmux or with `session.auto_restart` off, stop at each boundary where
  it would otherwise restart, with today's fresh-session message. Rest of the scope approved
  (phone notice per restart; a timer that fires while still over a limit reschedules itself).

## Agreed scope

Automatic session restarts: bull restarts the orchestrator session from outside, through the app's
tmux session, so a usage pause ends by itself and context stays small. The pipeline goes on by
itself and stops only for a human decision.

1. **Restart mechanism.** A restart types `/clear`, then `/bull:resume`, into the app's tmux session
   (appinit's `bull-<folder>-<hash>`) once the session is idle (session.json activity `idle`). If
   the tmux session isn't running, bull starts it (`bull open --tmux` with `/bull:resume` as the
   first prompt), detached. Phone notifications (when set up) get one notice per restart: "<app>
   restarted: <reason>".
2. **Usage pause.** `bull status pause "usage"` (with `usage.auto_resume` true, the default) installs
   a one-shot launchd job for the app at the later reset time of the limits over their threshold,
   plus `usage.resume_delay_minutes` (default 1). When it fires (or on wake, if the Mac slept):
   pause already cleared → nothing; usage still PAUSE → schedules itself again for the new reset;
   otherwise restarts as in 1. The job removes itself after it runs; `bull status resume` removes a
   pending one. The pause output names the restart time.
   - Failure path: no reset time known → nothing scheduled; the pause output says so.
   - Failure path: tmux not installed → nothing scheduled; the pause output says so with the
     install hint.
3. **Boundary restarts.** The orchestrator records a handoff after each module's merge and tag,
   after each finished fix to a finished module, and at the end of each stage; when the session
   then goes idle (the stop hook), bull restarts it as in 1, at once. Always, while
   `session.auto_restart` is true (default). Without tmux, or with the setting off, the orchestrator
   stops there as it does today: it commits and tells the human "Good point to start a fresh
   session; run `/bull:resume` there."
4. **No more human-started stages.** The orchestrator's rule "Never start the next stage yourself"
   goes. `/bull:resume` (and the orchestrator at a stage end) continues into the next stage by
   itself. It stops only when the human must decide: the approvals at checkpoints (memo, prototype
   flow, acceptance), setup's manual steps while `bull stack check` fails, contract changes, a
   blocked unit, a subagent question, code not in the spec, and choosing the next feature to start.
   The plugin text (orchestrator and commands) is updated to match.
5. **Out of scope:** context-threshold restarts; restarting sessions not run by bull; Windows and
   Linux timers (launchd only, as the night run).
