# Reopen finished units

## Idea

a bull status reopen <M> <n> command (with a reason, logged) that sends one finished unit back to pending, attempts reset, module back to in progress, for verify fixes, hands-on fixes and review minors after a module is done. Today the only reopen is bull feature plan, which reopens every unit in the feature's Changes lines (unchanged ones then need a light check), and unit states only move forward (transitions.py). Came from SecureVault verify fixes 2026-11-30; the old ios-pipeline allowed it. Also: a fix branch for a done module (merging the base into the old module branch is refused) and a second done tag (done/<M> already exists)

## Discussion notes

## Agreed scope
