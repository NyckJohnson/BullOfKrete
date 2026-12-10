---
description: "The night session — fix the branches the night's queue run left failed, with nobody there to ask"
argument-hint: "[nothing: bull night starts it]"
---

# The night session

Only `bull night` starts this command. It runs headless, in a night worktree: a fresh checkout
of the app outside the app folder, on the night branch. The night's queue run has already tested
and merged what it could. Your job is the branches it left failed.

Nobody is there to answer, so never ask the human anything. Anything that would need the human
becomes a question for the morning report, through `bull night ask <slug>` (see **When the fix
needs the human** below).

Run `bull status usage-check` before every step. The worktree has no usage sample, so there it
reports `UNKNOWN`: a warning, not a stop. A usage-limit error from Claude ends the session, as do
`bull night budget`'s `STOP` and the stop hour: commit any work in progress and stop. The morning
report says what is left.

## 1. Find the failed branches

`bull queue --json` lists the merge queue, and the night record's waiting list names the branches
the queue run left failed (a gate failed or the merge hit a conflict). Take them in queue order,
one at a time.

## 2. For each failed branch

1. Run `bull night budget`. On `GO`, go on. On `STOP: <reason>`, stop: the session is over.
2. Run `bull night fix <slug>`. It sets aside any active feature and reopens the failed one as
   the active feature at verify, on `feature/<slug>/main` with the trunk merged in.
3. Fix it as a verify fix, the way the orchestrator's **Fixing a finished module** and
   `/bull:feature`'s **Fix a queued feature** say:
    - send each code conflict or failure to the owning module's subagents: code-writer for code,
      test-writer for tests;
    - attempts are capped as usual (`bull status attempt`);
    - the reviewer checks the fix;
    - run `bull gates --all` on the feature branch. All must pass.
4. Accept it again. The feature is already in the memo's "Features" section, so don't add it a
   second time: run `bull status checkpoint accepted`, commit, then run `bull feature accept`,
   which ends on the trunk.
5. Run `bull night merge <slug>`. It runs the queue for that branch once more (the queue run,
   without a tag), which tests it again: on a pass it merges the branch into the night branch;
   otherwise the branch stays waiting. Then it records the result and restores any feature that
   was set aside.

Then go on with the next branch.

## When the fix needs the human

An interactive run would stop and ask the human at these points:

- a contract change not listed in the memo's `Contract changes (<slug>)` lines;
- code not in the spec;
- the attempt cap, or a blocked unit;
- a tool call that is refused.

Here, write the question instead, in the shape the orchestrator's **Asking the human** gives
(where we are, what happened, why it needs the human, the options, your recommendation, what
happens next for each answer). Make it stand on its own: the human reads it in the morning with
nothing else in front of them. Pipe it to `bull night ask <slug>`, which commits the work in
progress, leaves the branch in the merge queue and puts the question in the morning report. Then
go on with the next branch.

## Never

- Never edit the memo's spec or any contracts.
- Never use `bull status approve`, `bull status unblock` or `bull status wait`: approvals and
  unblocking belong to the human.
- Never merge by hand: only `bull night merge <slug>` merges, and nobody merges by hand into the
  trunk.
- Never push. The night run never pushes anything.
- Never ask the human, and never wait for an answer.
