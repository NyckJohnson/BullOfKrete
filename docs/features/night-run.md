# Night run

## Idea

a scheduled headless /bull:night session tests, fixes and merges the queued feature branches overnight and leaves a morning report

## Discussion notes

Split off from merge-queue-and-night-run (human, 2026-11-29); it builds on that feature's merge
queue. Carried over (decided 2026-11-28, confirm at this feature's discuss):

- A launchd job (`bull queue schedule on|off`, hour from a setting, default 01:00) starts a headless
  Claude session running `/bull:night`; it can also be started by hand; the Mac must be awake.
- Per queued branch, in order: merge onto `queue/<date>` from the trunk, `bull gates --all`; on a
  pass, fast-forward the trunk and tag `feature/<slug>/accepted`.
- Night fixes go through the normal subagents (attempts capped, reviewer checks the fix); a fix
  within the feature's spec and contracts merges automatically; anything needing a decision
  (contract change, not in spec, attempt cap) leaves the branch queued with the question written up.
- Stops at a usage PAUSE; never uses extra usage. A missed night is reported.
- A dated morning report, shown at the next session start and in `/bull:status`.
- **Permissions (human, 2026-11-29):** the night session may do exactly what an interactive session
  does when the human says "resume" or "go ahead": the same permission settings, no wider. Since
  nobody can answer a prompt at night, a call that would prompt counts as a question for the human:
  the branch stays queued and the morning report asks.
- Out of scope: waking the Mac; phone notifications; pushing (push-after-merge).

Discuss (human, 2026-12-07; feature started `--from tweak-flow`, since both change the status
contract, next_step, the plugin text and the cli wiring):

1. **Working copy.** The human always works on a branch that can be set aside and brought back, so
   an active feature or a dirty feature branch does not stop the night: the night run sets it aside,
   does its work, and brings it back. A dirty trunk is a bigger problem: the night stops for that
   app, and the morning report asks the human to sort it out.
2. **Usage.** A headless session doesn't write `usage.json` (only the status line does). The night
   starts only if the last recorded sample checks OK (a passed reset counts as 0%, as today), and a
   setting caps the night's AI work; reaching the cap, or a usage limit, stops the night and the
   report says so.
3. **Fixes are in scope**, as carried over.
4. **Several apps.** One machine-wide launchd job; `bull queue schedule on|off` opts an app in or
   out; at the set hour it runs the opted-in apps one after the other, each with its own morning
   report. An app whose night updates a copy of bull itself runs last.
5. **Setting a feature aside** (follow-up A): the night run merges *and* fixes with a feature
   active: it stashes uncommitted work, parks the feature's status, switches to the trunk, and
   afterwards brings branch, status and stash back exactly as they were; if bringing it back fails
   it stops and leaves the stash and a note in the report.
6. **Apps that update bull** (follow-up B): an app setting (e.g. `night.after_merge = "uv tool
   install --reinstall ."`) marks such an app; apps with it set run last, and the command runs once
   after their night's merges.

Resumed 2026-12-08 (trunk merged in). Since the last discuss, park-and-unpark is built and merged:
decision 5 is now `bull feature park` before the night's work and `bull feature unpark` after it.
The per-user app registry (`bull apps`, appinit) already lists the machine's apps.

Discuss (human, 2026-12-08):

7. **Usage cap.** A headless session writes no usage sample, so the cap is what bull can count:
   `night.stop_at` (default 06:00; no new AI work starts after it) and `night.max_fixes` (branches
   fixed per night, default 3). A usage-limit error from Claude also ends the night. The night still
   starts only if the last recorded sample checks OK (decision 2).
8. **bull drives, AI only on failure.** A plain `bull night` (what launchd runs) parks the active
   feature, runs `bull queue run`, and only if a branch failed starts a headless `claude -p` session
   running `/bull:night`, which fixes it (`bull queue fix`, the normal subagents, accept again) and
   reruns the queue. A night where everything passes uses no AI.
9. **Missed night.** launchd runs a missed job when the Mac wakes; if that is after `night.stop_at`,
   the night does nothing and the report says it was missed.
10. **Morning report.** `.bull/night/<date>.md`, machine-local and git-ignored; the session-start
   message and `/bull:status` (and `bull status`) show it until `bull night seen` or the next night.

## Agreed scope
