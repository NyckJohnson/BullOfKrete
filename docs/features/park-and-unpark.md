# Park and unpark

## Idea

bull feature park sets the active feature aside exactly as it is (stashes uncommitted work, parks its status, switches to the trunk) and bull feature unpark brings branch, status and stash back; needed first by night-run, which merges and fixes queued branches with a feature active

## Discussion notes

Split off from night-run's discuss (human, 2026-12-07): the night run merges and fixes queued
branches even with a feature active, so it needs to set that feature aside exactly as it is and
bring it back. `bull feature abandon` + `resume` doesn't fit: abandon needs everything committed and
resume merges the trunk into the branch. Built first; night-run (abandoned, notes on its branch)
resumes after it. Started `--from tweak-flow` (same features, status, gitrepo and cli code).

- While a feature is parked, other features may be started or resumed (human, 2026-12-07); unpark
  is refused until that one is accepted or abandoned.

## Agreed scope

1. **`bull feature park`.** Refused when no feature is active, the trunk is dirty, a merge or
   rebase is in progress, a tweak is open, or a feature is already parked. Records the current
   branch (any branch, e.g. a module branch); stashes all uncommitted work, untracked files
   included, labelled `bull park <slug>`; switches to the trunk; on the trunk moves the feature's
   whole track (stage, checkpoints, applied contracts) from `feature` to a new committed `parked`
   field in `status.json` (with the branch and stash label) and commits `chore: park feature
   <slug>`. The trunk then has no active feature, so `bull queue run` / `queue fix` work normally.
   The feature branch is not touched.
2. **`bull feature unpark`.** Refused when nothing is parked or a feature is active (e.g. one
   started, resumed or reopened by `queue fix` while parked, not yet accepted or abandoned). Moves
   the track back from `parked` to `feature` on the trunk, commits `chore: unpark feature <slug>`,
   switches to the recorded branch and pops the stash. It never merges the trunk into the branch.
   A missing stash or one that won't apply → it stops and says so; the stash is kept.
3. **While parked**, `bull queue run`, `queue fix`, `feature start` and `feature resume` are
   allowed; parking a second feature is refused (one parked at a time).
4. **Shown to the human:** `bull status`, `bull status next` and the session-start message say the
   feature is parked and that `bull feature unpark` brings it back.
5. **Out of scope:** several parked features at once; the night run itself (`night-run`).
