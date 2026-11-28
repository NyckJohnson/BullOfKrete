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

## Agreed scope
