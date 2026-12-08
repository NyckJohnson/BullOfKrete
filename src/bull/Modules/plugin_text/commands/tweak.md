---
description: "Tweak the look in quick rounds — views and styles only, no gates between rounds, then the tested loop"
argument-hint: "[title of a stand-alone tweak | nothing to tweak inside the active feature or the first build]"
---

# Tweaks

A tweak is a quick series of look-only changes: the views and styles that the stack's `tweak_glob`
names. Each round is one change and one commit. There are no gates between rounds, so the human
sees each change fast. When the human likes the look, accept the rounds: the units that hold the
touched files are reopened and rebuilt: the normal Stage 5 loop at stage 4 and for a stand-alone
tweak, **Fixing a finished module** at verify. Follow the **Tweaks** paragraph of the
orchestrator's **Feature cycle**.

Run `bull status usage-check` before every step. On `PAUSE`, follow the orchestrator's rule for a
pause and stop. Ask the human as the orchestrator's **Asking the human** describes.

## 1. Start

If tweak rounds are already open (`bull tweak status` shows them), go to step 2.

- **Inside a feature.** A feature is active, at stage 4 (prototype) or stage 6 (verify, before
  acceptance). Switch to `feature/<slug>/main` and run `bull tweak start`, with no title.
- **In the first build.** The app is not accepted yet and is at the prototype stage (stage 4) or
  at verify (stage 6, before `app-accepted`). Run `bull tweak start` on a clean trunk, with no
  title.
- **Stand-alone.** No feature is active and the app is accepted (`app-accepted`). Run
  `bull tweak start "<Title>"` on a clean trunk, with a short title for the change. It queues a
  tweak item, starts it as a short feature with no discuss, outline or skeleton (it begins at
  stage 4), and switches to `feature/<slug>/main`.
- **An app with parts.** Add `--part <name>` to name the part whose look changes.

`bull tweak start` commits by itself. It refuses when:

- the stack declares no look files (no `tweak_glob`): this app's look can't be tweaked. Tell the
  human, and offer `/bull:prototype` or `/bull:verify` feedback through the normal loop instead.
- a feature is active and you gave a title: run it again with no title, inside that feature.
- the active feature is at another stage: tweaks run only at stage 4, or stage 6 before
  acceptance. Tell the human and continue the feature with `/bull:feature`.
- no feature is active after `app-accepted` and you gave no title: ask the human for one.
- the first build and you gave a title (a stand-alone tweak needs an accepted app): run it again
  with no title.
- the first build is at another stage: tweaks run only at the prototype stage or at verify. Tell
  the human and continue with `bull status next`.
- the tree is not clean: commit first.
- the app has parts and you named none: add `--part <name>`.

## 2. Rounds

Repeat for each change the human asks for:

1. Run `bull status usage-check`.
2. The human describes a change to the look.
3. Brief the **screen-builder** in the orchestrator's brief shape, with `MODE: tweak` and the change
   in the human's words. In an app with parts, add the `PART: <name> (<stack>)` line. List the
   look files the change touches in `READ ONLY THESE:`.
4. When it returns `done`, run `bull tweak round "<what>"`, with a few words on what changed. It
   commits the round. If it refuses with "nothing changed since the last round", or because the
   what is empty, say what the round changed (or ask the screen-builder why nothing changed).
5. The human tries the app the stack's way: `bull stack setup` says how to run it. Ask what to
   change next, or whether the look is right.

Run no gates of any kind between rounds: no build, no tests, no lint. The tested loop comes after
accept.

Commit any memo or brief edit you make during the rounds before the next round or before accept:
a round refuses changed files that aren't look files, and undo, restart, accept and discard need a
clean tree.

- **"Undo that"**: run `bull tweak undo`. It puts the look files back as they were before the last
  round and commits that.
- **"Start over"**: run `bull tweak restart`. It puts the look files back as they were when the
  rounds started and commits that.

Neither rewrites history: each one is a new commit.

Logic is out of scope. A tweak changes only look files; a hook blocks edits to anything else. When
the human asks for a change in behavior, or the screen-builder returns `blocked` because the change
needs logic, say so. Offer to queue it as a feature with `bull feature add "<Title>: <one line>"`,
and commit `docs: queue feature <slug>`.

## 3. Accept

When the human accepts the look:

1. Run `bull status usage-check`.
2. Run `bull tweak accept`. It reopens the units that hold the touched files, adds the
   `- Changes (<slug>)` lines to the memo (not in the first build, which has no feature slug),
   closes the rounds and commits. It prints the touched files, the reopened units and any touched
   files outside every module.
3. If it refuses with a new file (a look file that no unit holds), add the file to the memo in a
   new unit of its module: append `| <file>` to the module's `Files:` line. Run
   `bull feature plan` (in the first build, `bull status init-modules --replace` instead), commit,
   then accept again.
4. Other refusals and their fix:
   - "nothing changed since the tweak started": there is nothing to accept. Run `bull tweak discard`.
   - a touched file in a folder that is not a module: handle it like a new file. Tell the human,
     and list it in the memo before you accept again.

Then:

- **Inside a feature**: continue `/bull:feature` at the feature's stage. At stage 4, the prototype
  goes on. At verify, the feature stays at stage 6: each reopened module is rebuilt as the
  orchestrator's **Fixing a finished module** says (a fix branch from `feature/<slug>/main`, the unit
  loop for its reopened units, the merge, the fixed tag), one after another. Briefs add
  `CHANGE: <slug>`, and the rounds' list (from the `tweak(<slug>): …` commits) as the agreed
  scope. Then verify continues with `/bull:feature`.
- **In the first build**: at the prototype stage, continue `/bull:prototype`: nothing is built
  yet, so the reopened units simply wait for stage 5. At verify, the app stays at stage 6:
  1. Rebuild each reopened module as the orchestrator's **Fixing a finished module** says (a fix
     branch from the trunk, the unit loop for its reopened units, the merge, the fixed tag), one
     after another. Briefs have no `CHANGE:` line; give the rounds' list (from the
     `tweak: …` commits) as the agreed scope.
  2. Continue `/bull:verify`.
- **Stand-alone**: accept records `ui-approved` and moves the feature to stage 5.
  1. If accept reopened no unit (only files outside the modules), skip the Stage 5 loop and go on
     to the short verify. Otherwise run the Stage 5 loop for the reopened units, as `/bull:build` does. Briefs add
     `CHANGE: <slug>`, and the rounds' list (from the `tweak(<slug>): …` commits) as the agreed
     scope.
  2. Then run a short verify:
     1. Run `bull status stage 6`.
     2. Run `bull gates --journeys`. It runs every journey; failures go to the owning module.
     3. Brief the **reviewer** with `SCOPE: feature <slug>`: the feature's diff from the trunk, in
        the context of the whole app.
     4. There is no hands-on: the human already tried the look in the rounds.
     5. Run `bull status checkpoint accepted`.
     6. Add the tweak's Features line to the memo's Features section.
     7. Commit `docs: feature <slug> accepted`.
     8. Run `bull feature accept`. It puts the branch in the merge queue and ends on the trunk.
        Tell the human the queue position (from `bull queue`), and that `bull queue run <slug>`
        merges it now.

## 4. Discard

When the human drops the idea:

1. Run `bull status usage-check`.
2. Run `bull tweak discard`. It puts every look file back as it was when the rounds started, closes
   the rounds and commits.
3. Inside a feature, the feature goes on at its stage with `/bull:feature`. Stand-alone, the
   feature is abandoned: `bull tweak discard` switches to the trunk and commits the abandon there.
   The feature branch stays.
