# Bookkeeping merge hardening

## Idea

in the merge queue's bookkeeping merge, report a conflict when both sides changed the same backlog item differently (today the trunk's version wins silently), and keep each side's added lines in the memo's Decisions log and Features sections as written (today lines are de-duplicated by text, so blank or repeated lines inside a new entry are dropped). From merge-queue-and-night-run verify, 2026-12-01.

## Discussion notes

## Agreed scope
