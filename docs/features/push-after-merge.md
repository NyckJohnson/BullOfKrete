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

## Agreed scope
