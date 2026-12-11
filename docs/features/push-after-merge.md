# Push after merge

## Idea

After merges to the trunk (the merge queue's `bull queue run` and night run, possibly feature
acceptance), push the trunk and new tags to the remote. Pushing a release likely needs a version
bump and possibly README updates, which may be complicated; details to discuss. Split off from
faster-gates-for-low-risk-changes (2026-11-28).

## Discussion notes

- Starting point from faster-gates-for-low-risk-changes (2026-11-28): push only if a remote exists;
  never force; a failed push is reported, not undone; a setting turns pushing off.
- Open (human, 2026-11-28): version bumping (what decides the bump, where the version lives per
  stack) and README updates on push.

- Discuss (2026-12-10). Today nothing in bull pushes. The trunk moves only in `bull queue run` and
  the night run (fast-forward plus `feature/<slug>/accepted` tags; the night tags after the trunk
  moved). Acceptance adds only a bookkeeping commit to the trunk. bull's tags are lightweight, so
  `--follow-tags` would skip them: tags are pushed by name.
- Human decided (2026-12-10): 1a push only after a queue run or night run that moved the trunk;
  2a push the trunk plus the tags that run made; 3b a setting, off by default (opt-in per app);
  4a version bumps and README updates are left out, queued as feature `automatic-version-and-readme-update` at the top.

## Agreed scope

- When: at the end of `bull queue run` and of the night run, only when that run moved the trunk
  (at least one entry merged). Nothing else pushes (not acceptance, not `queue fix`).
- What: the trunk branch, and by name the `feature/<slug>/accepted` tags the remote doesn't have
  yet (this run's, plus any an earlier failed push left behind). Never forced, never other
  branches or tags.
- Where: the trunk's upstream remote; no upstream and no `origin` → no push, reported as "not
  pushed: no remote". Non-interactive (a push that would prompt for credentials fails instead of
  waiting), so the night can't hang.
- Setting: `push.enabled`, default false. Off → no push and no message.
- Failure: a failed push (rejected, no network, auth) is reported with git's message: in
  `queue run`'s output (and its `--json`), and as a line in the night report. Nothing is undone;
  the merge and tags stay local; the next push carries them (see "What").
- Out of scope: version bumps and README updates (feature `automatic-version-and-readme-update`); pushing feature
  branches; pull/fetch before merging.
