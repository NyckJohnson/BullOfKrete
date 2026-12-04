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

## Agreed scope
