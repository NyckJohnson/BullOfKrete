---
description: "Stage 6 — test and verify the full app (checkpoint 4)"
---

# Stage 6: Verify

Every module is built and merged. Now you check the app as a whole: no mocks left in real code, a
journey test for every journey, a review across all modules, and the human's own hands-on try. It
ends when the human accepts the app; then you help them queue what comes next.

During an adoption, `/bull:adopt`'s stage 6 replaces this command; follow it instead. During a
feature, run only the checks from mocks-check through hands-on (steps 3 to 8, with the feature's
changes), and take the feature's acceptance and next step from `/bull:feature`, not steps 9 to 11.

1. Run `bull status usage-check`. If it reports `PAUSE`, follow the orchestrator's rule for a pause
   and stop.
2. Run `bull status stage 6`. If it is refused, tell the human which earlier step is missing and
   stop.
3. Set the progress gauge:
   `bull status plan verify mocks-check <one item per journey> app-review fixes hands-on backlog`,
   with one item per memo journey in the middle. Mirror the items as a task list. Run
   `bull status tick <item>` as each item finishes, before that step's commit.
4. **mocks-check.** Check that real implementations are wired in everywhere: mocks only in tests and
   previews. Search the source for the mock types and make sure nothing else uses them. Route
   anything you find as in step 7. Tick `mocks-check`.
5. **Journey tests.** Run `bull status usage-check`, then brief the **journey-test-writer**: one
   journey test per memo journey. In an app with parts, write one brief per part whose stack has
   journey tests, with that part's `PART: <name> (<stack>)` line and only that part's journeys. Then
   run `bull gates --journeys`. Tick each journey as its test passes, and commit.
6. **app-review.** Run `bull status usage-check`, then brief the **reviewer** with
   `SCOPE: whole app` (in an app with parts, list every part). It checks consistency across modules
   and the stack's whole-app items, which it reads from the stack rules. Tick `app-review`.
7. **fixes.** Send each failing journey test and each review finding to the owning module's unit,
   following the orchestrator's **Fixing a finished module**: reopen the unit, fix it on a fresh fix
   branch through the Stage 5 loop for that unit (attempts count), merge it and tag it
   `fixed/<M>/<k>`. After each fix to a finished module is merged and tagged, commit and hand off
   as the orchestrator's **Handing off** says, with `bull restart handoff "<M> fix <k> merged and
   tagged"`; the restarted session goes on with the next fix. If the design is wrong, not just the
   code, propose a memo change first, following **Asking the human**, and fix the code only after
   the human approves it. When the fixes are merged, rerun `bull gates --journeys` before going on.
   Tick `fixes`.
8. **hands-on.** Ask the human to use the app the way its users will (the stack's setup guide says
   how), going through every journey in the memo. Collect what they find as a numbered list. For
   each item, ask whether to:
   - **fix now**: send it through **Fixing a finished module** as in step 7, then rerun
     `bull gates --journeys`;
   - **later**: queue it with `bull feature add "<Title>: <what they said>"`;
   - **drop**: note it and move on.

   Retest each fix with the human. Repeat until the list is empty. When the feedback is only about
   the look, in the first build and inside a feature alike, recommend `/bull:tweak` instead:
   quicker rounds with no gates between them, and the tested loop after the human accepts the look.

   Then list every line in the decisions log marked "auto-approved (defensive)" since the
   `app-accepted` tag (on the first build, since the start), with its module and what the code
   does. These are the error-handling cases coverage triage added without asking. Ask the human
   whether to remove any auto-approved (defensive) case. Route each removal to the owning module's
   unit as in step 7: delete its spec line, and remove its code and test. Then ask them to accept
   the app.
9. On acceptance:
   1. Tick `hands-on`.
   2. Run `bull status checkpoint app-accepted`.
   3. Commit `chore: app accepted`.
   4. Run `git tag app-accepted`.
10. **backlog.** Help the human decide what to build next:
    1. Preview both lists the memo keeps for later:
       `bull feature import docs/outline.md --section "Later features" --dry-run` and
       `bull feature import docs/outline.md --section "Out of scope" --dry-run`.
    2. Show them as two short lists, plus what step 8 already queued. Ask which to queue and in what
       order.
    3. Queue each chosen item with `bull feature add "<Title>: <desc>"` (add `--top` where the human
       asks for it first). Reorder with `bull feature move <slug> <pos>`.
    4. Tick `backlog`, then run `bull status plan verify --clear`.
    5. Commit `docs: queue features after first release`.
    6. Show the queue with `bull feature list`.
11. Ask the human whether to start the first feature now or later. To start it, they run
    `/bull:feature`.
