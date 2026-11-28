# Faster gates for low-risk changes

## Idea

Only test what changed until the end, e.g. stop running the full suite for visual changes. Conflicts
with today's rule that every module merge needs a recorded full-suite pass on a clean tree (the
merge guard). Discuss how far that relaxes, e.g. the full suite once per feature or before
acceptance instead of once per module (decided 2026-11-19: decide at this feature's discuss).

## Discussion notes

- 2026-11-28 timings in this app (events log): full test step ~11 min (median 684 s), journeys ~2.5 min,
  every other gate step under 1 s. The human's larger apps take 1–2 hours for a full run.
- The human named two use cases:
  - **A. Testless iteration.** While trying many small, often stylistic versions, run no tests at
    all (not even `--fast`) until the human accepts a finished version and sends it to be merged.
  - **B. Overnight merge queue.** An accepted feature isn't merged with a full run; its branch is set
    aside, and every waiting branch is tested and merged overnight, with a report in the morning.
- Decided (human, 2026-11-28):
  1. The accepted version from iteration goes through the normal build steps for the touched files
     (tests updated, code, review, the module's own tests); only the full suite waits for the night.
  2. The night run is a scheduled Claude session that also tries to fix failures (details open).
  3. A new feature may need to start from main or from a queued branch; the human asked whether
     Claude can judge which (proposal open).
  4. Module merges into a feature branch need only the module's own tests and coverage, not the
     full suite; the full suite runs overnight before the trunk.

- Decided (human, 2026-11-28, second round):
  5. Night fixes: when a fix passes the full suite and the reviewer, it merges automatically if it
     stays within the feature's spec and contracts; anything needing a decision (contract change,
     not in spec, attempt cap) stays queued with its question in the morning report.
  6. The night run starts from a local launchd job at a set hour (configurable), running a headless
     Claude session; the Mac must be awake.
  7. Testless iteration changes screens and styles only; logic goes through the normal tested loop.
  8. Testless iteration is a separate quick flow, `/bull:tweak`; the prototype stage and verify's
     hands-on step recommend it.
- Proposed for (3), no objection yet: every feature starts from main; at outline the orchestrator
  compares the feature's changes with each queued branch (same files, a contract the queued branch
  changes, spec relying on its new behavior) and proposes "builds on X"; on approval X's branch is
  merged into the feature branch, the queue tests X first and holds the feature if X fails.
- Decided (human, 2026-11-28, third round):
  9. Tweak runs inside the active feature (prototype stage, verify hands-on) or on its own when no
     feature is active; not alongside an unrelated active feature.
  10. Dependent features use git's own ancestry instead of a memo line: `bull feature start --from
      <queued slug>`; the queue merges ancestors first and holds descendants of a failed or removed
      branch.
  11. Add a manual `bull queue run` (test and merge now, no AI) and push the trunk and new tags to
      the remote after merges.
- Found while discussing: once branches wait side by side, every pair of queued features clashes in
  `.bull/status.json`, `.bull/backlog.json` and the memo's decisions log; bull needs its own merge of
  those files.

## Agreed scope

1. **`/bull:tweak` — testless iteration on screens and styles.**
   - Rounds: the human describes a change, the screen-builder edits only view/style files, the human
     tries the running app; no gates of any kind between rounds.
   - Each stack declares its view/style files; a hook refuses edits to other files during a tweak.
   - On the human's accept, the units holding touched files are reopened and run the normal Stage 5
     steps (tests updated, code, review, the module's own tests); the branch then joins the queue.
   - Inside the active feature: usable at its prototype stage and verify's hands-on step, which
     recommend it; the result folds into that feature.
   - On its own (no feature active): a tweak is a short kind of feature (no discuss, outline or
     skeleton), keeping one active at a time. Not alongside an unrelated active feature.
2. **Module merges inside a feature need only the module's own pass.** The merge guard accepts a
   recorded pass of the module's own tests plus its coverage (and lint, api, interface) on a clean
   tree, instead of the full suite. The first build and adoptions keep today's full-suite rule.
3. **The merge queue.**
   - Accepting a feature (or a stand-alone tweak) queues its branch instead of merging it; a new
     feature can start while branches wait.
   - `bull queue` lists the queue; subcommands reorder and remove entries.
   - `bull queue run [<slug>]` tests and merges now (plain bull, no AI); a failure is reported and
     the branch stays queued.
   - bull merges its bookkeeping files itself (`.bull/status.json`, `.bull/backlog.json`, the memo's
     decisions log and Features section), since queued branches always clash there.
4. **Dependent features via git ancestry.** `bull feature start --from <queued slug>` starts from a
   queued branch (default: the trunk). At start, the orchestrator compares the idea with the queued
   features and suggests `--from` when one looks related; the human decides. The queue merges any
   queued branch that another contains first; descendants of a branch that fails or leaves the queue
   are held, and the report asks the human.
5. **The night run (`/bull:night`).**
   - A launchd job (`bull queue schedule on|off`, hour from a setting, default 01:00) starts a
     headless Claude session; it can also be started by hand.
   - Per queued branch, in order: merge it onto a temporary `queue/<date>` branch made from the
     trunk, run `bull gates --all`; on a pass, fast-forward the trunk to it (never reset) and tag
     `feature/<slug>/accepted`.
   - On a failure or a code conflict: fix through the normal subagents (attempts capped, reviewer
     checks the fix); a fix within the feature's spec and contracts merges automatically; anything
     needing a decision (contract change, not in spec, attempt cap) leaves the branch queued with the
     question written up as for the human.
   - Stops at a usage PAUSE; never uses extra usage. A missed night (Mac asleep) is reported.
   - After merges (night run and `bull queue run`), push the trunk and new tags to the remote if one
     exists; never force; a failed push is reported, not undone; a setting turns pushing off.
   - A dated morning report, shown at the next session start and in `/bull:status`.
6. **Out of scope:** waking the Mac from sleep; phone notifications (its own queued feature);
   risk-based full-suite skipping; tweaks to logic; a stand-alone tweak alongside an active feature;
   relaxing the first build's or an adoption's merge rule.
