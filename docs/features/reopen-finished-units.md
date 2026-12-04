# Reopen finished units

## Idea

a bull status reopen <M> <n> command (with a reason, logged) that sends one finished unit back to pending, attempts reset, module back to in progress, for verify fixes, hands-on fixes and review minors after a module is done. Today the only reopen is bull feature plan, which reopens every unit in the feature's Changes lines (unchanged ones then need a light check), and unit states only move forward (transitions.py). Came from SecureVault verify fixes 2026-11-30; the old ios-pipeline allowed it. Also: a fix branch for a done module (merging the base into the old module branch is refused) and a second done tag (done/<M> already exists)

Widened by the human (2026-12-03): also **resume a set-aside feature** from its existing branch.
Today abandon is one-way (`bull feature start` takes only queued items and refuses an existing
`feature/<slug>/main`), so a feature can't be paused while a pipeline fix is built. First user:
tweak-flow, abandoned at verify on 2026-12-03 with its branch kept; it needs to resume at verify
(the trunk merged in), reopen tweak unit 3, and finish. The case that exposed the gaps: a verify
fix whose journey test fails on the feature branch, so that branch has no full gate pass and the
merge guard refuses to catch the old module branch up (see docs/features/tweak-flow.md, "Set aside").

Widened again by the human (2026-12-03): "problems found in the verify stage need to be able to
reopen and fix them". Verify (first build or a feature's) must have a supported path from a
problem found there (journey failure, review finding, hands-on fix) to reopening the owning
module's unit, fixing it through the normal unit loop, and getting back to verify.

## Discussion notes

- 2026-12-03: today `status.reopen(M, files)` exists but only `bull feature plan` calls it;
  `status.resume_feature` exists but only `bull queue fix` calls it. Verify step 7 says "rerun its
  Stage 5 loop for that unit", but a done unit can't go back, the old `module/<M>` branch needs a
  catch-up merge the merge guard refuses without a full pass on the base, and `done/<M>` is taken.
- Human chose a fresh fix branch over reusing `module/<M>` (which would weaken the merge guard) or
  working on the base (which loses the per-fix merge record).
- Tag name: `done/<M>/fix-<k>` is impossible in git while `done/<M>` exists (a ref can't also be a
  folder), so the fix tag is `<prefix>fixed/<M>/<k>`.

## Agreed scope

1. **`bull status reopen <M> <n> "<reason>"`**: unit n of M (must be `done`) → `pending`, attempts
   reset to 1 (bull's first attempt, as init and feature plan set it); module → `in_progress`; the
   reason logged as a `decision` event (no new event kind). Refused while another module is in
   progress. Only while a stage is running
   (first build, adoption, or an active feature); refused on an accepted trunk with no active
   feature, for an unknown module or unit, for a unit not `done`, or without a reason.
   `bull status next` names the reopened unit's loop step.
   Reopen mirrors the in-stage failure loop:
   - **The stage never moves.** A reopen during verify keeps stage 6 and its checkpoints; only the
     unit and its module step back. `next` names the unit's loop step, and once the fix is merged
     and tagged it names verify again.
   - **The unit goes to `pending`, attempts 1**: test-writer adds or updates the test the problem
     showed was missing, then code-writer, gates and reviewer as usual.
   - **A spec change comes first**: the human decides, the memo and decisions log are updated, then
     the unit is reopened. A code-only fix needs no memo change.
   - **During the fix everything is as usual**: attempts count to the cap, `blocked`/`unblock`,
     and contract changes stop for approval (golden rule 5).
2. **Fix branch**: `bull status ref fix <M>` gives `<prefix>fix/<M>/<k>` (k = next free number),
   cut from the current base; it merges back through the usual merge guard. Its tag is
   `<prefix>fixed/<M>/<k>` (`bull status ref tag fixed/<M>/<k>`); `done/<M>` stays where it is.
3. **`bull feature resume <slug>`**: for an `abandoned` item whose `feature/<slug>/main` exists;
   on a clean trunk with no active feature and no adoption. Switches to the branch, merges the
   trunk in (as `bull queue fix` does), marks the item `active`, and continues at the stage it was
   set aside, read (with its checkpoints) from the branch's own `.bull/status.json`. Refused when the branch is missing, the item isn't abandoned, or another feature or
   an adoption is active.
4. **Plugin text**: verify step 7, hands-on "fix now", and the feature cycle's verify use reopen and
   the fix branch; `/bull:feature` documents resume.
5. **Journeys**: a new journey for a verify fix (reopen → fix branch → unit loop → merge → fixed tag
   → journeys rerun) and one for resuming a set-aside feature, each with their failure paths.

Out of scope: reopening after acceptance with no active feature (that work is a feature);
reopening several units in one command.
