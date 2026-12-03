# Tweak flow

## Idea

`/bull:tweak`: quick rounds of screen and style changes with no tests between them; on the human's
accept, the touched files go through the normal build steps. Split off from
faster-gates-for-low-risk-changes (2026-11-28).

## Discussion notes

Carried over from faster-gates-for-low-risk-changes (decided there by the human, 2026-11-28; confirm
at this feature's discuss):

- Use case: while trying many small, often stylistic versions, run no tests at all (not even
  `--fast`) until the human accepts a finished version.
- Rounds: the human describes a change, the screen-builder edits only view/style files, the human
  tries the running app; no gates of any kind between rounds.
- Screens and styles only; logic goes through the normal tested loop. Each stack declares its
  view/style files; a hook refuses edits to other files during a tweak.
- On accept, the units holding touched files are reopened and run the normal Stage 5 steps (tests
  updated, code, review, the module's own tests); only the full suite waits (for the merge queue, if
  merge-queue-and-night-run is built by then).
- Inside the active feature: usable at its prototype stage and verify's hands-on step, which
  recommend it; the result folds into that feature.
- On its own (no feature active): a tweak is a short kind of feature (no discuss, outline or
  skeleton), keeping one active at a time. Not alongside an unrelated active feature.
- Out of scope: tweaks to logic; a stand-alone tweak alongside an active feature.

Discuss (human, 2026-12-03):

- The 2026-11-28 notes above stand as written.
- Stand-alone tweak, after the human accepts the rounds: reopen the units holding touched files and
  run the Stage 5 loop, then a short verify (all journeys, reviewer on the diff; no hands-on, the
  human already tried it), then accept into the merge queue like any feature.
- Rounds: one commit per round. "Undo that" reverts the last round's commit; "start over" reverts
  every round back to the tweak's start. No history is rewritten. Touched files = the diff from the
  tweak's start.
- Open: how a stack declares its view/style files.

## Agreed scope
