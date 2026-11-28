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

- Decided (human, 2026-11-28, fourth round): split this feature in four. This feature keeps only the
  module-only merge pass (old scope item 2). Queued right after it: merge-queue-and-night-run (old
  items 3, 4 and 5 without pushing), tweak-flow (old item 1), and push-after-merge (pushing, plus
  version bumping and README updates, to be discussed). Each new brief carries the decisions made
  here.

## Agreed scope

1. **Module merges inside a feature need only the module's own pass.** The merge guard accepts a
   recorded pass of the module's own tests plus its coverage (and lint, api, interface) on a clean
   tree, instead of the full suite. The first build and adoptions keep today's full-suite rule.
2. **The full suite still runs before the trunk.** Until merge-queue-and-night-run exists, the
   feature's acceptance step (`bull gates --all` on the feature branch before merging to the trunk)
   is the full run.
3. **Out of scope:** everything moved to the three split-off features (the tweak flow, the merge
   queue and night run, pushing after merges); risk-based full-suite skipping; relaxing the first
   build's or an adoption's merge rule.
