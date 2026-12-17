---
description: "Add features after the app is accepted — queue ideas (one, or a file of them) and build them one at a time"
argument-hint: "[idea | path to a backlog file | nothing to continue]"
---

# Features

After the app is accepted, new work comes in as features. You queue ideas in the backlog, then build
them one at a time, each through stages 1 to 6 scoped to what it changes. Follow the **Feature
cycle** in the orchestrator instructions; `bull feature --help` lists the commands.

## 1. Queue

Look at `$ARGUMENTS`:

- **A file path**: run `bull feature import <path> --dry-run` and show the human the ideas it
  found. On OK, run it again without `--dry-run`. If nothing found, show the expected format with
  `bull template backlog` and stop.
- **An idea in words**: queue it with `bull feature add "<Title>: <one line>"`. Add `--top` only if
  the human says so.
- **Nothing**: go to step 2.

When you queued something, commit `docs: queue feature <slug>` (or one commit for an import) on the
current branch.

## 2. Decide

Run `bull status next`.

- **An active feature**: continue it at its stage, in step 3. If `next` says to switch branch, switch
  branch first. A stand-alone tweak is continued with `/bull:tweak`, not here.
- **The app is not accepted yet, or an adoption is active**: the ideas stay queued. Tell the human
  so (a feature can start only after the app is accepted, or after the adoption finishes) and stop.
- **No active feature**: show the queue with `bull feature list` and confirm with the human which
  feature to start: the first queued one, unless the human picks another or reorders with
  `bull feature move <slug> <pos>`. Then, on a clean trunk, run `bull feature start [<slug>]`. It
  commits `chore: start feature <slug>` and switches to `feature/<slug>/main` by itself.

  If the human picks an `abandoned` feature whose branch still exists, resume it instead of
  starting it: see **Resume a set-aside feature**.

  Before starting, compare the idea with the merge queue (`bull queue`, the accepted features
  waiting to merge). When a queued feature looks related (it touches the same files, its branch
  changes a contract this idea uses, or this idea's spec relies on its new behavior), suggest
  `bull feature start <slug> --from <queued slug>` instead, so the feature starts from that
  branch. The human decides whether to use `--from`.

## 3. Stages

Run `bull status usage-check` before every step; on `PAUSE`, follow the orchestrator's rule for a
pause and stop. While a feature is active, `bull status stage` and `bull status checkpoint` apply to
the feature, and every branch and tag comes from `bull status ref`. Tag with
`git tag $(bull status ref tag <name>)`. As everywhere, run each `bull status …` change before its
step's commit, and tag after the commit.

The feature goes on by itself from step to step. At each stage's end (after its checkpoint's commit
and tag), after each module's merge and tag, and after each finished fix to a finished module, hand
off as the orchestrator's **Handing off** says: commit, then run
`bull restart handoff "<what just finished>"`. On `RESTART`, end the turn at once; the restarted
session (or the human's `/bull:resume`) goes on with the feature's next step. On `STOP`, tell the
human the line it prints, and stop.

### 3.1 Discuss

1. Run `bull status stage 1`.
2. Discuss the feature with the human, starting from the brief's "Idea" (`docs/features/<slug>.md`)
   and the memo. Agree on: new and changed journeys, with their failure paths; new or changed
   screens; the affected modules; contract changes; interfaces between parts; and what is out of
   scope.
3. Keep notes in the brief's "Discussion notes" and write what you agreed in its "Agreed scope".
   Commit as you go.

### 3.2 Outline

1. Run `bull status stage 2`.
2. Edit the memo in place:
   - New journeys get the next numbers; changed journeys are edited in place.
   - New modules go at the right place in the build order.
   - In each existing module the feature changes, add `- Changes (<slug>): <files>`, naming every
     file whose behavior or code changes (including implementations that must follow a contract
     change), and update its behavior spec.
   - New files of an existing module go in a new unit: append `| <file>` to its `Files:` line, never
     into a finished unit.
   - A changed contract gets `- Contract changes (<slug>): <what>`; the same goes for an
     interface's entry under `## Interfaces`.
   - Add a decisions-log line for the feature.
   - If the feature came from `Later features` or `Out of scope`, remove it from there.
3. Show the human the memo diff, `git diff <trunk> -- docs/outline.md` (the trunk comes from
   `bull status ref trunk`), and list the contract changes. Say that approval approves those
   contract changes. Revise until approved.
4. On approval:
   1. Run `bull feature plan` and check its output: the reopened units, new modules, contract
      changes, and whether a skeleton is needed. It refuses memo problems; fix them and run it again.
   2. Run `bull status checkpoint outline-approved`.
   3. Commit `docs: feature <slug> outline approved`.
   4. Tag with `git tag $(bull status ref tag outline-approved)`.

### 3.3 Setup and skeleton

The feature's later stages need the `setup` and `skeleton` checkpoints, so record each one even
when its step has nothing to do.

1. **Manual setup, only if the feature needs it.** Run `bull stack setup --section "For a feature"`
   (with `--part <name>` in an app with parts) and walk the human through it as `/bull:setup` does.
   Check with `bull stack check` (`--part <name>` for each part). A feature that adds a part runs
   `bull part add <name> <stack>` first, then that part's whole setup. Then run
   `bull status checkpoint setup` and commit `chore(<slug>): project setup`. If no setup is needed,
   run `bull status checkpoint setup` and commit `chore(<slug>): no setup needed`.
2. **Skeleton, only if `bull feature plan` said `Skeleton needed: yes`.**
   1. Run `bull status stage 3`.
   2. Brief the **skeleton-builder** with `MODE: feature <slug>`, the new modules and the contract
      changes.
   3. Run `bull gates --all --skip-coverage`; on a failure, retry as `/bull:skeleton` does.
   4. Run `bull api <M> --write` for each new or changed module. A contract change listed in the
      memo passes once as pre-approved.
   5. Run `bull status checkpoint skeleton`.
   6. Commit `chore(<slug>): skeleton`.
   7. Tag with `git tag $(bull status ref tag skeleton)`.

   If no skeleton is needed, run `bull status stage 3`, then `bull status checkpoint skeleton`, and
   commit `chore(<slug>): no skeleton needed`.

### 3.4 Prototype

1. Run `bull status stage 4`.
2. Only if screens are new or changed: run `/bull:prototype`'s steps for those screens. The real
   code doesn't do the new things yet (it has stubs), so the human judges them on mocks; tell them
   so. On approval, run `bull status checkpoint ui-approved`, commit, and tag with
   `git tag $(bull status ref tag ui-approved)`.
3. Otherwise run `bull status checkpoint ui-approved` with a note in the commit message that nothing
   changed on screen, commit, and tag.

For feedback that is only about the look, `/bull:tweak` runs quick rounds at this stage.

### 3.5 Build

Run `bull status stage 5` and the Stage 5 loop, as `/bull:build` does; it already uses the
feature's branches and tags. Briefs for reopened units add `CHANGE: <slug>` and the brief's "Agreed
scope".

### 3.6 Verify

1. Run `bull status stage 6`.
2. Run `/bull:verify`'s steps 3 to 8, from mocks-check through hands-on, ticking the gauge as it
   does, with the feature's changes:
   - Brief the **journey-test-writer** with `MODE: feature <slug>`: it adds tests for new journeys
     and updates those of changed ones.
   - `bull gates --journeys` still runs every journey.
   - Fixes to a module that is already done go through the orchestrator's **Fixing a finished
     module**, as `/bull:verify`'s step 7 says; rerun `bull gates --journeys` after them.
   - Brief the **reviewer** with `SCOPE: feature <slug>`: the feature's diff from the trunk, in the
     context of the whole app.
   - At hands-on, list the lines in the decisions log marked "auto-approved (defensive)" that were
     added since the trunk (the feature's start), not since the `app-accepted` tag. Ask whether to
     remove any auto-approved (defensive) case, and route each removal through the owning module,
     as `/bull:verify`'s step 8 does.
   - At hands-on, for feedback that is only about the look, `/bull:tweak` runs quick rounds here.

   Do not run `/bull:verify`'s acceptance (the `app-accepted` checkpoint and tag) or its
   first-release backlog step; the feature's own acceptance below replaces them.
3. On acceptance, the work is committed before `bull feature accept` puts the branch in the merge
   queue:
   1. Run `bull status checkpoint accepted`.
   2. Add the feature to the memo's "Features" section.
   3. Commit `docs: feature <slug> accepted`.
   4. Run `bull feature accept`, which commits on the feature branch and on the trunk, puts the
      branch in the merge queue and ends on the trunk.

   Acceptance runs no `bull gates --all`, no merge and no tag: the merge queue does those when it
   merges the branch. Tell the human the feature's queue position (from `bull queue`), and that
   `bull queue run <slug>` merges it now (and pushes it, when `push.enabled` is on). If a
   `bull queue run` merged but its push failed, tell the human git's message and that
   `bull queue push` retries once the cause is fixed; nothing is undone.
4. Name the next queued feature (from `bull feature list`) and ask whether to start it now.

## Fix a queued feature

After a failed `bull queue run` (a gate failed or the merge hit a conflict), the branch stays
queued and the trunk is untouched. Fix it only when no feature is active:

1. Run `bull queue fix <slug>` for the failed feature. It reopens it as the active feature at
   verify, on `feature/<slug>/main` with the trunk merged in.
2. If it reports code conflicts, send each to the owning module's subagents as a verify fix:
   code-writer for code, test-writer for tests. When the trunk merged cleanly, `bull queue fix`
   already committed the merge; only a merge it left in progress is committed here, once its
   conflicts are resolved.
3. Run `bull gates --all` on the feature branch. All must pass; failures go to the owning module
   as in verify.
4. Then accept again. The feature is already in the memo's "Features" section, so don't add it a
   second time: run `bull status checkpoint accepted`, commit, and run `bull feature accept`
   again, which puts the branch back at the end of the merge queue.

## Stopping

Stop at the usual points: usage-check reports `PAUSE`, a blocked unit, an unlisted contract change
(one not in the memo's `Contract changes (<slug>)` lines), or code not in the spec. Ask the human as
the orchestrator's **Asking the human** describes. At each checkpoint and stage's end, and after
each module and each fix to a finished module, hand off with
`bull restart handoff "<what just finished>"` as **3. Stages** says; the restarted session's
`/bull:resume` goes on. After acceptance, name the next queued feature and ask whether to start it:
that choice is the human's.

## Abandon

Abandon a feature only when the human says so:

1. Commit any work on the feature branch.
2. Run `git switch <trunk>`.
3. Run `bull feature abandon`.
4. Commit `chore: abandon feature <slug>`.

The trunk is left untouched and the feature branch stays, so the feature can be resumed later (see
**Resume a set-aside feature**). Ideas queued on the feature branch are carried over to the trunk's
backlog.

## Park

Park the active feature when it must wait exactly as it is, for example while queued branches are
merged or fixed:

1. Run `bull feature park`. It stashes the uncommitted work (untracked files included), switches to
   the trunk and records the feature as parked, with its branch and stage. The feature branches
   stay as they are.
2. While it is parked, the merge queue, `bull feature start` and `bull feature resume` work as with
   no feature active.

To bring it back, run `bull feature unpark` on a clean trunk, once any feature started meanwhile is
accepted or abandoned. It brings back the feature's branch, its stage and its uncommitted work,
without merging the trunk in. Continue at that stage's section in step 3 (3.1 to 3.6).

- A missing stash makes `bull feature unpark` refuse before any change. Ask the human before
  running `bull feature unpark --no-stash`, which brings the feature back without that work.
- A stash that didn't apply leaves the feature back on its branch: tell the human what git
  reported; the stash is kept, so nothing is lost.

## Resume a set-aside feature

To pause a feature (for example to build a fix to bull or to the app first), abandon it as above;
its branch stays. To pick it up again:

1. On a clean trunk, with no feature active, run `bull feature resume <slug>`. It makes the feature
   active again at the stage it stopped, on its branch with the trunk merged in.
2. If it reports conflicts, send each to the owning module's subagents as a verify fix:
   code-writer for code, test-writer for tests. When the trunk merged cleanly,
   `bull feature resume` already committed the merge. Only when it left a merge in progress do you
   commit the merge here, once its conflicts are resolved.
3. Continue at that stage's section in step 3 (3.1 to 3.6).
