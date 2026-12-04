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
- Look files live in the stack (human, 2026-12-03): a `tweak_glob` list in stack.toml; a stack
  without it can't be tweaked.

Widened (human, 2026-12-03, after stage 5 had built the scope above): tweaks also run in the first
build, at the prototype stage (4) and at verify (6) before `app-accepted`, without a title, on the
trunk. Not at stages 1–3 or 5 (half-built modules and open look rounds don't mix). Accept reopens
the touched units as inside a feature, but writes no `Changes` lines (there is no feature slug); at
verify the reopened units go back through the Stage 5 loop before verify continues. A title before
`app-accepted` is refused (a stand-alone tweak needs an accepted app).

## Agreed scope

Agreed by the human, 2026-12-03 (tweaks inside a feature at its prototype stage and at verify;
widened the same day to the first build's prototype stage and verify).

- **Look files.** stack.toml gains an optional `tweak_glob` (patterns relative to the part's
  `source_dir`): ios `Modules/*/Views/*.swift` and `**/*.xcassets/**`; react_web
  `Modules/*/Views/**` (`.tsx` and `.css`) and `**/*.css`; the fixture stack gets one for the
  journeys; python_cli and python_service have none. View models and every other file stay out.
- **Commands** (`bull tweak …`): `start ["<Title>"]`, `round "<what>"` (commits the round),
  `undo` (reverts the last round), `restart` (reverts every round back to the start), `accept`,
  `discard`, `status` *json*.
  - Inside the active feature (its stage 4, or stage 6 before acceptance): `bull tweak start`
    with no title opens rounds on the feature branch.
  - With no feature active: `bull tweak start "<Title>"` adds a backlog item and starts it as a
    feature with the outline, setup and skeleton checkpoints recorded, at stage 4, on
    `feature/<slug>/main`; the backlog item is marked as a tweak.
  - In the first build (no feature, before `app-accepted`; widened 2026-12-03): `bull tweak start`
    with no title opens rounds on the trunk at the prototype stage (4) or verify (6). A title is
    refused ("a stand-alone tweak needs an accepted app"). Commits carry no slug (`tweak: <what>`).
  - Refused: on a stack (or, in an app with parts, a part) with no `tweak_glob`; with a feature
    active at another stage; in the first build at a stage other than 4 or 6; during an adoption;
    while rounds are already open.
- **Status.** status.json gains `tweak`: `{start: sha, rounds: list[{sha, what}]}` or null. It is
  cleared by accept and discard.
- **Hook.** While rounds are open, BEFORE_EDIT blocks any edit (by any agent) to a path outside the
  part's `tweak_glob`: "a tweak edits only view and style files: <path>". The other safeguards are
  unchanged.
- **Rounds.** The orchestrator briefs the screen-builder with `MODE: tweak` and the human's change.
  No gates. The human tries the app the stack's way. Each round is one commit (`bull tweak round`).
- **Accept.** The touched files are the diff from `start`. `bull tweak accept` reopens the units
  holding them (state `pending`, attempts reset) and adds the `- Changes (<slug>): <files>` lines to
  the memo. A touched file in no unit (a new file) is refused until the memo lists it in a new unit.
  Inside a feature, its stage 5 loop then picks them up (at verify, the reopened units go back
  through the loop before verify continues). Stand-alone: `ui-approved` is recorded, stage 5 runs
  for the reopened units, then the short verify (all journeys, reviewer with `SCOPE: feature
  <slug>`, no hands-on), then `bull feature accept` → merge queue. In the first build: the same
  reopening, no memo lines; at verify the stage goes back to 5 for the reopened units, then verify
  continues; at the prototype stage nothing is built yet, so the units simply stay pending.
- **Discard.** Reverts every round. Stand-alone, it then abandons the feature.
- **Plugin text.** A new `/bull:tweak` command; `/bull:prototype` (step 6) and verify's hands-on
  recommend it for look-only feedback, in the first build and in a feature; screen-builder learns `MODE: tweak` (only the files the
  change needs, only look files, no gates).
- **Journeys.** A new journey: a stand-alone tweak on a fixture app (two rounds, an undo, a hook
  refusal of a logic file, accept, the reopened unit through stage 5, merge queue). Failure paths: a
  stack without `tweak_glob`; a stand-alone tweak while another feature is active; accept with a new
  file not in the memo. A variant inside a feature at stage 4. A variant in the first build (stage 4
  rounds accepted; refused at stage 5; a title refused).
- **Out of scope:** tweaks to logic; a stand-alone tweak alongside an active feature; protecting
  against shell writes during rounds (the hook covers edits only, as test protection does today);
  multi-part apps get per-part globs but no tweak spanning parts in one round.


## Set aside (2026-12-03)

Abandoned by the human at verify, to be resumed once `reopen-finished-units` (which now includes
resuming a set-aside feature) is merged. Where it stopped: stage 5 complete and `bull gates --all`
passed at 1d24821; mocks-check clean; journeys 1–15 pass. Journey 16's test
(tests/journey/test_j16_tweak.py) is committed and 3 of its 7 tests fail: a stand-alone
`bull tweak start "<Title>"` adds the backlog item, then the feature start refuses the dirty tree.
The memo fix is approved and committed (tweak `start`: commit `docs: queue feature <slug>` before
`FeatureCycle.start`; decisions log 2026-12-03). Still to do on resume: reopen tweak unit 3
(tweaks.py), run its Stage 5 loop, rerun `bull gates --journeys`, then app-review, fixes, hands-on.
