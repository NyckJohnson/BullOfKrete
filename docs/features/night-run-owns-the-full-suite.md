# Night run owns the full suite

## Idea

Since the night run now runs the full test suite (bull gates --all) on the merge queue, the pipeline should stop running it during the day. (1) The full-suite run after the build phase (Stage 5's closing bull gates --all, and any other day-time full runs inside a feature) should be dropped or deferred to the night run, so it no longer interrupts the work flow. (2) Features keep asking the human to run the merge queue (bull queue run) early before a new feature can start; instead, a new feature should start without prompting for an early merge, leaving queued branches for the night run (building on a queued feature with --from where needed). Any early merge should be the human's choice, not a prompt.

## Discussion notes

## Agreed scope
