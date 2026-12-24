# BullOfKrete outline

<!--
Built by pipeline v1 (`ios-pipeline`) with the python_cli stack. Module names are lowercase
(stack rule); each module is `src/bull/Modules/<module>/` with tests in `tests/<module>/`.
Read docs/bull-v2-brief.md first: its decisions are settled. docs/discussion-notes.md holds the
reasons behind the choices summarized here.
-->

## Purpose
BullOfKrete (`bull`) is version 2 of the agent pipeline: a Python command plus a Claude Code plugin
that builds software in six staged steps (discuss → outline → setup → skeleton → prototype → modules
→ verify), plus a feature cycle and adoption of existing apps, using specialized subagents,
automated gates and human checkpoints. It does everything v1 does, rewritten from this spec, with a
stack-neutral core: every platform (Python, iOS, shell, …) is a **stack**, a self-contained folder
of a TOML manifest, Python readers, agent rules and a self-test, and stacks themselves are built
through a staged workflow like apps. It is for developers who use Claude Code and want it to build
and extend apps through a disciplined, test-first, staged process in any language; it is
open-sourced (MIT) after v2.0 is accepted, so it must install and make sense for strangers.

## User journeys
Journeys run `bull` as a real subprocess (the installed console script) against temporary git
repos, the way the orchestrator and the hooks call it. Subagents are not part of the tests: where a
step is an agent's work, the test writes the files that agent would write. Apps in journeys use the
built-in **fixture stacks** (`fixture`, `fixture_service`; module `stack_fixture`) unless a journey
says otherwise. Hooks are driven by feeding `bull hook <name>` the JSON Claude Code would send.

1. **Install and init** — Dana, new to bull, wants a new app ready for `/bull:discuss`. She runs
   `bull doctor` (reports uv, git and claude found with versions; lists stacks and which toolchains
   are missing), then `bull init ~/apps/tally`: bull creates the folder, `git init` on `main`,
   `.bull/config.toml`, `.bull/status.json` at stage 0, `.bull/backlog.json`, `.gitignore`,
   `.claude/settings.json` and `CLAUDE.md`, and commits `chore: bull init`. `bull open ~/apps/tally
   --print-command` prints the `claude` command line it would launch with the plugin rendered from
   the installed package. Ends when `bull status` says stage 0, next `/bull:discuss`.
   - Failure path: `bull init` on a non-empty folder that isn't a bull app refuses (exit 1) and says
     why (and that `--adopt` exists); on an existing bull app it relinks (rewrites the provider
     files) without touching `.bull/status.json`, `backlog.json` or `config.toml`; inside a
     subfolder of an app it refuses before creating anything.
   - Failure path: `bull doctor` with `claude` missing from `PATH` exits non-zero and names the fix.
2. **Build a small app end to end** — Dana builds `tally` with the `fixture` stack: `bull stack
   select fixture`, stage changes 1→6, a memo with two modules (`Store`, then `Counter` depending on
   it), `bull status init-modules`, `bull stack check` passes → checkpoint and tag `setup`, skeleton
   gates pass → tag `skeleton`, checkpoint `ui-approved`; for each module: branch from `bull status
   ref module <M>`, unit states tests → code (after `gates <M> --fast` passes) → done, `bull gates
   <M> --coverage-report` clean, `bull gates <M>` records a pass, `git merge --no-ff`, `bull gates
   --after-merge <branch>` records without rerunning, `bull api <M> --write`, tag `done/<M>` (from
   `bull status ref tag done/<M>`; a finished module's tag never shares its branch's name); then
   `bull gates --all` and checkpoint `app-accepted` → tag. Ends when `bull status --json` shows every
   unit done and `bull status tags --json` lists every checkpoint and module tag.
   - Failure path: `bull status module Counter in_progress` before `Store` is done is refused, naming
     `Store`.
   - Failure path: a unit's 4th attempt (`bull status attempt Counter 1` after three) is refused and
     the unit is `blocked` until `bull status unblock Counter 1`.
3. **Pause on usage and resume** — mid-build the status line (`bull statusline`, fed Claude Code's
   status JSON) records 5-hour usage at 92% and shows the session's context use (`ctx 38%`; an input
   without a context figure shows `ctx –`). `bull status usage-check` prints `PAUSE` with the reset
   time; `bull hook before-agent` blocks the next subagent launch with the same reason. Dana commits
   and runs `bull status pause "usage"` (the app's config sets `usage.auto_resume = false`, so
   it prints "automatic resume is off"; journey 23 covers the restart). In a fresh session, `bull hook session-start` prints the
   stage, the paused unit and "run `/bull:resume`"; usage is back at 10%, `usage-check` prints `OK`,
   `bull status resume` clears the pause. Ends when `bull status next` names the same unit.
   - Failure path: no usage data yet → `UNKNOWN` (exit 0) with a warning; agent launches are allowed.
4. **Features from a file; build one, abandon one** — after `app-accepted`, Dana writes `ideas.md`
   with three ideas and runs `bull feature import ideas.md`: three backlog entries, each with a brief
   in `docs/features/`. `bull feature start reset-button` commits on `main` and switches to
   `feature/reset-button/main`; she edits the memo to mark `Counter` with `Changes (reset-button)`
   and `Contract changes (reset-button)`; `bull feature plan` reopens only the unit holding the
   changed file. The unit runs the loop; the contract change passes `bull api Counter --write` as
   pre-approved; verify; `bull feature accept` puts the branch in the merge queue (feature
   merge-queue-and-night-run); `bull queue run reset-button` merges it to `main` and tags
   `feature/reset-button/accepted`. Meanwhile she queued a fourth idea on `main`; the merge has no
   conflict (bull merges the backlog file). She starts `dark-mode`, changes her mind, and runs `bull feature
   abandon` on `main`. Ends when `main` has no `dark-mode` code and the backlog marks it abandoned.
   - Failure path: starting a second feature while one is active is refused; so is any feature
     before `app-accepted` and any feature during an adoption.
   - Module-only pass (feature faster-gates-for-low-risk-changes): on `feature/reset-button/main`,
     a test in `Store`'s folder is made to fail. `bull gates Counter` runs only `Counter`'s tests,
     passes, and records a module pass ("recorded", note "module tests only"); `git merge --no-ff
     feature/reset-button/module/Counter` into `feature/reset-button/main` is allowed. On `main`,
     `git merge --no-ff feature/reset-button/main` is refused while the feature head has only a
     module pass (`bull gates --after-merge` copied it); `bull gates --all` on the feature branch
     fails on `Store`'s test until it is fixed, and once it passes the merge to `main` is allowed.
     The one-line `git switch main && git merge --no-ff feature/reset-button/main`, run from the
     feature branch, is refused the same way while only a module pass is recorded.
5. **Adopt an existing app** — Sam has a small app built without bull (fixture stack files and
   tests, a git repo with commits on `main`). `bull init --adopt .` detects the stack (the stack's
   `detect`), prints the detection report, writes the config, commits, records the adoption and
   switches to `adopt/main`. The memo lists one module with `Legacy files:`, `Legacy tests:` and
   `Callers to repoint:`; baseline journey tests pass against the app as it is → checkpoint and tag
   `adopt/baseline`; scaffold → `adopt/scaffold`. The module's last unit is the switch-over (`bull
   status next` names it): legacy files deleted, callers repointed; full gates with journey tests
   pass; merge into `adopt/main`. Ends when `bull adopt finish` records `adopted` and `app-accepted`
   and the app is an ordinary accepted app (`bull status --json` shows no adoption).
   - Failure path: `bull adopt finish` while a legacy file listed in the memo still exists is refused
     and lists the file.
6. **Add a stack through the stack workflow** — Lee wants a `go_cli` stack (in the test, files the
   test writes stand in for the agents' work). `bull init --stack ~/stacks/go_cli` creates a stack
   repo with `stack.toml` placeholders, `DESIGN.md` and its own status at stage 1. Checkpoint
   `design-approved` → tag `stack/design-approved`; scaffold; fixture and `cases.json` written;
   `bull stack test . --static` passes; gate code written; `bull stack test .`: every case gives its
   expected verdict; `rules-approved` → tag; `accepted`. `bull stack install ~/stacks/go_cli` makes
   it selectable. Ends when `bull stacks` lists `go_cli` as experimental.
   - Failure path: a gate that passes everything → the `failing-test` case reports the wrong verdict
     and `stack test` fails; a case whose tool is missing reports "not run" and also fails.
7. **An app with two parts** — Ana's app has `cli` (stack `fixture`) and `web` (stack
   `fixture_service`): `bull part add cli fixture --dir cli`, `bull part add web fixture_service
   --dir web`. Each module has a `Part:` line; `bull gates <M>` runs from its part folder with that
   part's stack; `setup` is recorded only when both parts pass `bull stack check --part <p>`; `bull
   gates --all` runs each part, then interfaces, then journeys. Ends when `--all` passes.
   - Failure path: a memo where a `web` module depends on a `cli` module is refused by
     `init-modules`; overlapping part folders are reported by `bull part check`.
   - Interface: the memo's `## Interfaces` names `interfaces/tally-events.json` (json-schema),
     provider `cli / Export`, consumer `web / Import`. `bull api --interface TallyEvents --write`
     snapshots it; the `interface` gate checks each side with its own stack; `web / Import` is built
     and gated before `cli / Export` exists (each side is checked against the file on its own).
   - Cross-part journey: a second interface `interfaces/tally-api.json` (json-schema), provider
     `web / Import`, consumer `cli / Export`. Before `cli`'s journeys bull starts the `web` part
     (start/ready, because a `cli` module consumes an interface `web` provides), passes its address
     (`BULL_URL_WEB`), and stops it afterwards even when the journey fails, leaving no process.
   - Failure path: the provider declares a field the schema doesn't have → the `interface` gate fails
     on the provider side; editing the interface file fails the `api` gate until approved.
8. **A contract change stops the pipeline** — during `Counter` unit 2 a contract declaration in
   `Counter/Contracts/` changes. `bull gates Counter --fast` fails the `api` gate with a diff against
   `docs/api/Counter.md`. The orchestrator runs `bull status wait Counter "contract change"`;
   `bull status next` reports the wait and `bull hook before-agent` blocks agent launches. Dana
   approves: `bull status approve Counter "<note>"` logs the decision; `bull api Counter --write`
   updates the snapshot; gates pass. Ends when `next` names the unit again.
   - Failure path: `bull api Counter --write` without an approval is refused.
   - Variant: inside a feature whose memo lists `Contract changes (<slug>)` for `Counter`, the write
     passes without an approval once; a further change after that still needs one.
9. **An unverified merge is blocked** — Dana (or the orchestrator) runs `git merge --no-ff
   module/Counter` on `main` after only `gates --fast`. `bull hook before-shell` refuses: no recorded
   full pass for the branch head. After `bull gates Counter` passes on a clean tree, the same merge
   is allowed. Ends when the merge goes through.
   - Failure path: a dirty working tree makes `bull gates Counter` pass without recording, and says
     why.
   - Failure path: a tag `module/Counter` also exists (bull named finished modules' tags that way
     before feature module-tag-and-branch-share-a-name), so `module/Counter` names both a branch and
     a tag. The merge guard refuses `git merge --no-ff module/Counter`, naming both and suggesting
     `refs/heads/module/Counter`; `git merge --no-ff refs/heads/module/Counter` is allowed once the
     branch head has its pass. `bull gates --after-merge module/Counter` refuses the same way, and
     `--after-merge refs/heads/module/Counter` works.
10. **Settings** — Dana runs `bull config set max_attempts 5` in her app; `bull config show` lists
    `max_attempts = 5 (app)`, `review_mode = combined (bull default)`,
    `coverage.auto_approve_defensive = true (bull default)` and `models.reviewer` from her user layer
    (`~/.config/bull/config.toml`). Ends when `bull status attempt` allows a 4th attempt.
    - Failure path: `bull config set max_attempts many` is refused with the expected type; a
      hand-edited `config.toml` with an unknown key makes `bull status` fail naming the file, line and
      key.
11. **Format versions** — an app whose `.bull/status.json` has a newer `format` than the installed
    bull: every `bull` command in it (except `doctor` and `--version`) stops with "this app's files
    are format 2; this bull reads format 1: upgrade bull". `bull migrate` on a current app says
    "already format 1" and commits nothing. Ends when commands work again after the file is restored.
    (Migrating an older format is unit-tested with a registered test migration: v2.0's format 1 is
    the first.)
12. **Reference tests for a rewrite** — Dana rewrites an old tool with bull. Her memo gives module
    `Store` a `Reference tests:` line naming two old test files and lists one old test under `##
    Unmapped reference tests` with a reason. After `Store`'s last unit, `bull status next` names the
    reference-test scan before coverage triage; `bull status refscan Store --covered 3 --missed 1
    --contradicts 0 --not-in-spec 0` records it (all four counts are required). Ends when the merge of `module/Store` is allowed.
    - Failure path: before the scan is recorded, `bull hook before-shell` blocks the merge of
      `module/Store`, naming the scan.
    - Failure path: `bull hook before-agent` launching `bull:test-writer` or `bull:code-writer` with a
      prompt that mentions the reference folder is blocked; so is a `Read` by those agents inside it.
13. **A web frontend and a Python service** — Ana builds `tally-web` with the real stacks (not the
    fixture ones): part `api` (stack `python_service`, `--dir api`) and part `web` (stack
    `react_web`, `--dir web`), joined by `interfaces/tally-api.json` (openapi), provider
    `api / counts`, consumer `web / board` (in the test, files stand in for the agents' work: a
    FastAPI route `GET /counts` returning `{"total": 3}`, and a React board that shows it). `bull
    stack check --part api` and `--part web` pass; `bull gates counts` and `bull gates board` pass,
    each running the `interface` gate on its own side (the service's generated OpenAPI matches the
    file; the board's types generated by `openapi-typescript` match its committed ones). `bull gates
    --all` runs the web part's journeys with `api` started (start/ready on a free port,
    `BULL_URL_API`): a Playwright journey opens the board in a browser and sees "3", the count the
    service returned; then bull stops the service, leaving no process. Ends when `--all` passes.
    - Failure path: the board calls `DELETE /counts`, which the interface doesn't declare, and its
      generated types are hand-edited so the call compiles. `bull gates board` fails the `interface`
      gate, naming the edited types and the call `DELETE /counts`.
    - Failure path: the service's route changes its response field to `count`. `bull gates counts`
      fails the `interface` gate on the provider side, naming `GET /counts` and the field.
    - Skips (like the python_cli stack tests) when `uv`, `node`, `npm` or Playwright's Chromium is
      missing; it runs `uv sync` and `npm install`, so it needs the network and a few minutes.
14. **Several apps at a glance** — Dana works on two apps, `tally` and `notes` (the user config
    folder is a temporary `XDG_CONFIG_HOME`). `bull init ~/apps/tally` records `tally`; `notes` was
    made before the registry existed (the test removes it from the registry) and appears once Dana
    runs `bull open --print-command` in it. `bull apps --json` lists both (name, absolute path,
    kind `app`, `exists` true, a tmux session name `bull-<folder>-<hash>`, `running` false); running
    `bull open` again changes nothing. In `tally` the orchestrator runs `bull status asking "approve
    the memo"`: `bull status --json` shows `schema_version` 1, `session.asking.what` "approve the
    memo" and the latest usage sample (from a `bull statusline` input). `bull hook human-reply`
    (Claude Code's reply JSON) clears `asking` and records `working`; `bull hook stop` records
    `idle` with its time. Ends when `bull status --json` shows no question and activity `idle`.
    - Failure path: Dana deletes the `notes` folder; `bull apps` lists it with `exists` false;
      `bull apps forget <path>` removes it, and forgetting it again is refused ("not registered").
    - Failure path: with no `tmux` on `PATH`, `bull open --tmux` is refused with the install fix
      and launches nothing; `bull doctor` lists tmux as optional and still passes.
    - With tmux installed: `bull open --tmux --print-command` prints a `tmux new-session` command for
      the session name `bull apps` gave; once the test starts a stand-in session of that name, `bull
      apps --json` shows `running` true and `--print-command` prints `tmux attach-session` instead
      (the test kills its session). This part skips when tmux isn't installed.
15. **The merge queue** (feature merge-queue-and-night-run) — after `app-accepted`, Dana builds
    `reset-button` and accepts it: `bull feature accept` commits on the feature branch and on
    `main`, ends the feature and leaves the branch in the merge queue; `bull queue` lists it and
    `main` has none of its code. She starts `undo` with `bull feature start undo --from
    reset-button` (its branch begins at `feature/reset-button/main`), then `dark-mode` from the
    trunk, each changing a module's memo block and decisions log; she accepts both. `bull queue move
    undo 1` puts `undo` first, yet `bull queue run` merges `reset-button` before `undo` (its base),
    then `dark-mode`: each is merged onto `queue/<date>/<slug>` made from `main`, `bull gates --all`
    passes, `main` is fast-forwarded and tagged `feature/<slug>/accepted`. The clashes in
    `.bull/status.json`, `.bull/backlog.json` and the memo's decisions log and Features section are
    resolved by bull; every item reads `merged`. Ends when `main` holds all three features, `bull
    feature list` shows them `merged` and `bull queue` is empty.
    - Failure path: `dark-mode` fails a gate (a test or coverage) once merged after
      `reset-button`. `bull queue run` merges `reset-button`, reports `dark-mode` failed (the gate
      and its labels, the branch `queue/<date>/dark-mode`) and leaves it queued; `main` stays at the reset-button
      merge; exit 1. `bull queue fix dark-mode` makes it the active feature at stage 6 on
      `feature/dark-mode/main` with `main` merged in; after the fix and `bull feature accept`,
      `bull queue run dark-mode` merges it.
    - Failure path: two queued features change the same line of a code file; the second is reported
      as a conflict naming the file, stays queued, and `main` is unchanged by it.
    - Failure path: `reset-button` fails, so `undo` is held ("waits for reset-button"); after `bull
      queue remove reset-button`, `undo` is held because its base left the queue.
    - Failure path: `bull queue fix` while a feature is active is refused; so is `bull feature start
      --from` a feature that isn't in the merge queue.
16. **A verify fix reopens a finished unit** (feature reopen-finished-units) — Dana's `tally`
    (fixture stack) is at stage 6 of its first build: every module done and tagged `done/<M>`.
    A journey shows a `Counter` bug. She runs `bull status reopen Counter 1 "reset leaves the
    count"`: unit 1 is `pending` with attempts 1, `Counter` is `in_progress`, the stage stays 6
    with its checkpoints, and the reason is logged as a `decision` event. `bull status ref fix
    Counter` prints `fix/Counter/1`; on `main`, `bull status next` says "create fix/Counter/1
    from main, then" the unit's test-writer step. She runs `git switch -c fix/Counter/1 main`; the unit runs
    the loop (`bull status unit Counter 1 tests|code|done`, `bull gates Counter --fast`); `next`
    then names coverage triage, full gates, the merge of `fix/Counter/1` into `main` and the tag
    `fixed/Counter/1`. `git merge --no-ff fix/Counter/1` on `main` is refused until `bull gates
    Counter` records a full pass on the fix branch, then allowed; `bull gates --after-merge
    fix/Counter/1`; `bull status module Counter done`; `git tag $(bull status ref tag
    fixed/Counter/1)`. Ends when `next` names `/bull:verify` again, `bull status tags` lists both
    `done/Counter` (where it was) and `fixed/Counter/1`, `bull status ref fix Counter` prints
    `fix/Counter/2`, and `bull gates --journeys` passes.
    - Failure path: reopening a unit that isn't `done`, an unknown unit, or an unknown module
      (with "did you mean") is refused; so is a reopen with an empty reason, and one while another
      module is in progress. `bull status checkpoint app-accepted` while `Counter` is in progress
      is refused, naming it.
    - Failure path: after `app-accepted`, with no feature active, `bull status reopen` is refused
      and points to `/bull:feature`.
    - Variant (a feature): on `feature/reset-button/main` at stage 6, a reopen of a module the
      feature finished uses `feature/reset-button/fix/Counter/1`; its module pass is enough for the
      merge into `feature/reset-button/main`; the tag is `feature/reset-button/fixed/Counter/1`.
17. **Resume a set-aside feature** (feature reopen-finished-units) — Dana set `dark-mode` aside at
    stage 6 (`bull feature abandon` on `main`; its branch kept) to fix something else, and `main`
    has moved on since. On a clean `main`, `bull feature resume dark-mode`: the trunk's item is
    `active` again and its status has `dark-mode` at the stage and checkpoints of the branch's own
    `.bull/status.json` (stage 6, `outline-approved` … `ui-approved`), committed `chore: resume
    feature dark-mode`; bull switches to `feature/dark-mode/main` and merges `main` into it,
    merging the bookkeeping files itself as `bull queue fix` does. It prints the branch and the
    stage. Ends when `bull status next` names `/bull:feature` at stage 6 on that branch, the branch
    holds `main`'s new commit and `bull feature list` shows `dark-mode` active.
    - Variant: a feature set aside at stage 2 resumes at stage 2 with no checkpoints.
    - Failure path: resuming when `feature/<slug>/main` is missing, when the item is not
      `abandoned` (queued → "start it with `bull feature start`"), when the branch's own backlog
      has it `accepted` ("use `bull queue fix`"), while another feature or an adoption is active,
      or on a dirty tree or another branch is refused before any change.
    - Failure path: a code file changed on both `main` and the branch → the merge is left in
      progress, the conflicting paths are listed with "resolve these through their modules, then
      commit the merge", exit 1.
18. **A tweak** (feature tweak-flow) — after `app-accepted` on a fixture app whose `display` module
    has the view `Views/board.fx` (its own unit in the app's memo), Dana runs `bull tweak start
    "Bolder board"`: a backlog item marked as a tweak becomes the active feature at stage 4 on
    `feature/bolder-board/main`, with `outline-approved`, `setup` and `skeleton` recorded, and `bull
    tweak status --json` shows the rounds open with none yet. The test plays the screen-builder: it
    changes `board.fx` and runs `bull tweak round "bold title"`, then changes it again and runs `bull
    tweak round "wider margins"` (one commit each). `bull tweak undo` puts `board.fx` back as round 1
    left it, in a new commit (the two round commits stay in the history). Fed an edit of
    `src/Modules/counter/counter.fx`, `bull hook before-edit` blocks with "a tweak edits only view and
    style files"; an edit of `board.fx` is allowed. `bull tweak accept` reopens the `display` unit
    holding `Views/board.fx`, adds `- Changes (bolder-board): Views/board.fx` to the memo, records
    `ui-approved` and moves to stage 5; `bull status next` names that unit. The test plays the Stage 5
    steps for `display` (tests, code, `bull gates display`, merge, `done/display` tag), then stage 6
    (`bull gates --journeys`, `bull status checkpoint accepted`, `bull feature accept`), and `bull
    queue run` merges it. Ends when `main` has round 1's `board.fx` and `bull feature list` shows
    `bolder-board` merged.
    - Failure path: in an app on the `fixture_service` stack (no `tweak_glob`), `bull tweak start
      "x"` is refused naming the stack, and nothing is written.
    - Failure path: while a feature is active, `bull tweak start "x"` is refused ("a feature is
      active"); so is `bull tweak start` without a title at that feature's stage 5.
    - Failure path: a round that adds the new view `Views/legend.fx`; `bull tweak accept` is refused
      naming it ("list it in a new unit of display in docs/outline.md"). After the memo gains `|
      Views/legend.fx` and `bull feature plan` runs, accept reopens both units.
    - Failure path: `bull tweak discard` in a stand-alone tweak puts every look file back as it was
      at the start, ends the feature as abandoned, and leaves `main` untouched.
    - Variant inside a feature: at the feature's stage 4, `bull tweak start` (no title) opens rounds
      on `feature/<slug>/main`; accept reopens the units and leaves the feature at stage 4.
    - Variant in the first build (widened 2026-12-03): a fixture app at stage 4 (before
      `app-accepted`); `bull tweak start "x"` is refused ("a stand-alone tweak needs an accepted
      app"); `bull tweak start` (no title) opens rounds on `main`; a round commits `tweak: <what>`;
      accept writes no `Changes` line, leaves the stage at 4 and the units pending. Moved to stage 5,
      `bull tweak start` is refused ("tweaks run at the prototype stage (4) or verify (6)").
    - Variant at verify (verify review 2026-12-04): a fixture app at stage 6 of its first build,
      `display` done and tagged `done/display`. `bull tweak start`, one round on `board.fx`, `bull
      tweak accept`: the stage stays 6, `display` is `in_progress` with the unit holding `board.fx`
      pending, and `bull status next` names `create fix/display/1 from main, then` its test-writer
      step. The test plays the fix (unit loop, `bull gates display`, merge, `bull status module
      display done`, tag `fixed/display/1`); `next` then names `/bull:verify` again.
    - Failure path: while a module is `in_progress` (a reopened unit), `bull tweak start` is
      refused ("finish <M> first") and nothing is written.
19. **Park and unpark a feature** (feature park-and-unpark) — after `app-accepted` on a fixture app,
    Dana's feature `dark-mode` is at stage 5 on `feature/dark-mode/module/Counter`, with an edited
    tracked file and a new untracked file not yet committed; `big-font` is accepted and waits in the
    merge queue. She runs `bull feature park`: bull stashes both files (`git stash list` shows `bull
    park dark-mode`), switches to `main`, where `.bull/status.json` has no active feature and a
    `parked` record (slug `dark-mode`, stage 5 and the checkpoints of the branch's own status, branch
    `feature/dark-mode/module/Counter`, stash `bull park dark-mode`), committed `chore: park feature
    dark-mode`; the feature branches are unchanged. `bull status` shows the parked feature, and
    `bull status next` and `bull hook session-start` say it is parked and that `bull feature
    unpark` brings it back. `bull queue run big-font` merges `big-font` onto `main`. Then `bull
    feature unpark`: on `main` the track is active again (stage 5), committed `chore: unpark
    feature dark-mode`; bull switches to `feature/dark-mode/module/Counter` and pops the stash.
    Ends when both files are back as they were, `git stash list` is empty, the branch does not hold
    `big-font`'s merge (nothing was merged in), and `bull status next` names Counter's step as it
    did before parking.
    - Variant: parking with nothing uncommitted makes no stash (`stash` null) and unpark pops
      nothing.
    - Failure path: `bull feature park` with no active feature, while a merge is in progress, while
      tweak rounds are open, or on `main` with uncommitted changes is refused before any change (no
      stash, same branch).
    - Failure path: while `dark-mode` is parked, `bull feature start big-font-2` starts normally;
      `bull feature park` then is refused ("dark-mode is already parked") and `bull feature unpark`
      is refused ("accept or abandon big-font-2 first"); nothing changes.
    - Failure path: the stash was dropped by hand → `bull feature unpark` is refused naming the
      missing stash, before any change; `bull feature unpark --no-stash` then brings the feature
      back without it.
    - Failure path: the stash doesn't apply (a file it changes was edited on the branch meanwhile)
      → unpark has committed on `main` and switched, then exits 1 saying the stash `bull park
      dark-mode` is kept and how to apply it by hand.
20. **The night run** (feature night-run) — after `app-accepted` on a fixture app `tally` (the user
    config folder is a temporary `XDG_CONFIG_HOME`, `HOME` a temporary folder, and stand-ins for
    `launchctl` and `claude` come first on `PATH`; the stand-in `claude` does what the
    `/bull:night` session would, by running bull commands and writing the fix). Dana has accepted
    `reset-button` and `dark-mode`; `dark-mode` fails a test once merged. Her own feature `undo` is
    active at stage 5 on `feature/undo/module/Counter`, with an uncommitted edit, and the app's
    latest usage sample checks OK. `bull queue schedule on` records `tally` in the night list,
    writes `~/Library/LaunchAgents/bull.night.plist` (hour 1, running `<bull> night --scheduled`) and
    calls `launchctl bootstrap` once; `bull queue schedule` shows `01:00`, stop `06:00` and `tally`.
    Then `bull night` (by hand): in a new worktree outside the app folder, on a new branch
    `night/<date>` from `main`, the queue run merges `reset-button` and fails `dark-mode`; the
    stand-in `claude` is started headless with `/bull:night` in that worktree and runs `bull night
    budget` (`GO`), `bull night fix dark-mode`, commits a fix, `bull feature accept` and `bull night
    merge dark-mode`. `main` is not checked out in the app folder (Dana is on her feature branch),
    so bull fast-forwards `main` to the night branch and tags `feature/reset-button/accepted` and
    `feature/dark-mode/accepted`; the worktree is removed. Ends when `main` holds both features and
    still has `undo` as its active feature, the app folder is untouched (same branch, the edit still
    uncommitted, `git stash list` empty), `.bull/run/night/<date>.md` says 2 merged and 1 fixed, `bull
    status` and `bull hook session-start` show the night's summary line, `bull night report` lists
    `tally`, `bull apps --json` carries the line in `night`, and after `bull night seen` none of
    them shows it.
    - Variant: a night where every branch passes starts no `claude` (the stand-in records no call).
    - Failure path: `main` checked out in the app folder with an uncommitted change (or the app's
      `session.json` activity `working`) → the night merges on `night/<date>` but leaves `main` and
      the tags alone; the report says why and to finish with `bull queue run` on `main`, which then
      merges both.
    - Failure path: `bull night --scheduled` started outside the hours from `night.hour` to
      `night.stop_at` → nothing runs; the report says the night was missed.
    - Failure path: the latest usage sample checks PAUSE → the app is skipped, nothing changes, and
      the report says why.
    - Failure path: the fixture stack's `prepare` fails (a marker file in the app) → the app is
      skipped, the worktree removed, and the report names the part and the output.
    - Failure path: a leftover night worktree with an uncommitted file → the app is skipped and the
      worktree kept, and the report asks what to do with it; a clean leftover is removed and the
      night runs.
    - Failure path: the session runs `bull night ask dark-mode` with a question → `dark-mode` stays
      in the merge queue (accepted on `main`), its question is in the report; `reset-button` still
      merges.
    - Failure path: `night.max_fixes` 0 → no session starts and the report says the fix cap was
      reached; past `night.stop_at`, `bull night budget` prints `STOP: …` and exits 1.
    - Failure path: while a night holds the queue lock, `bull queue run` in the app is refused ("a
      night run is merging …"); a lock left by a process that no longer runs is taken over.
    - Failure path: `bull queue schedule on` with no `launchctl` on `PATH` is refused; `bull queue
      schedule off` for the last opted-in app calls `launchctl bootout` and removes the plist.
21. **Push after merge** (feature push-after-merge) — after `app-accepted` on a fixture app `tally`
    whose `main` has an upstream on a bare repo `origin` (a temporary `git init --bare`, pushed to
    once with `git push -u origin main`), Dana runs `bull config set push.enabled true`. She builds
    and accepts `reset-button`; `bull queue run` merges it and pushes: its output ends with "pushed
    main and 1 tag to origin". Ends when `origin`'s `main` equals the local `main`, `origin` has the
    tag `feature/reset-button/accepted`, and none of the other tags (`app-accepted`,
    `feature/reset-button/done/…`, …) nor any `feature/…` or `queue/…` branch.
    - Variant: `push.enabled` unset (the default) → `bull queue run` merges and tags as before,
      prints no push line, and `origin` is unchanged.
    - Variant: the night run (journey 20's setup with `origin` and `push.enabled` true) moves `main`
      and tags it, then pushes; the report's "Pushed" line names `origin`, `main` and both tags.
    - Failure path: no remote at all (no upstream, no `origin`) → "not pushed: no remote"; the merge
      and tag stay; exit 0.
    - Failure path: `origin`'s `main` has a commit the local `main` lacks → the push is rejected:
      "push to origin failed: main (rejected: …); the merge and tags stay local, `bull queue push`
      retries"; `main` and the tag stay local; exit 1. After Dana pulls the extra commit in by hand,
      `bull queue push` pushes `main` and the tag the failed push left behind.
    - Failure path: a remote that asks for a password (an `http://` remote with a stand-in
      credential prompt) → the push fails at once with git's message instead of waiting.
    - Failure path: a night whose push is rejected → the report says "push to origin failed" with
      git's message, the unseen line adds ", push failed", and `bull night` exits 1.

22. **Phone notifications** (feature phone-notifications) — on a fixture app `tally` (temporary
    `XDG_CONFIG_HOME` and `XDG_DATA_HOME`), with a stand-in Telegram Bot API (an HTTP server on
    127.0.0.1 that the test controls; `BULL_TELEGRAM_API` points bull at it). Dana runs `bull
    notify setup` and gives the bot token on stdin; the stand-in answers `getMe` with the bot's
    name and, on `getUpdates`, a message from Dana's account (id 42) in a supergroup with topics
    (chat -100, `is_forum` true) where the bot is an admin allowed to manage topics. The setup
    shows Dana as the owner with the group and asks "use these? [y/N]"; Dana answers `y` on
    stdin. The setup prints the bot, the group and the owner, and the stand-in receives "bull is connected" in the
    group's main thread. `bull notify status --json` shows `configured` true, `relay` null and
    `outbox` 0. Without a relay, `bull hook stop` sends nothing and the outbox stays empty. The test
    starts `bull notify relay` in the background (it prints "relay running; Ctrl-C stops") and a
    tmux session named as `bull apps` gives for `tally`, running `cat`. In `tally`, `bull status
    asking "approve the memo"` and then `bull hook stop` (Claude Code's Stop JSON with
    `last_assistant_message` "Here is the memo diff…"): the stand-in receives `createForumTopic`
    "tally", then a message in that topic starting "tally — asks: approve the memo" and holding
    the last message. The stand-in then delivers Dana's "approved" in that topic: the tmux pane
    shows "approved", and the topic gets "sent to tally". Ends when the test sends the relay
    SIGINT: it exits 0, and `bull notify status --json` shows `relay` null again.
    - Failure path: the same text from another account (id 7) gets no answer and types nothing.
    - Replies "-1 apples" and "done;" are typed into the pane exactly as written (a leading `-`,
      a trailing `;`), each answered "sent to tally".
    - Failure path: `/compact` in the topic is refused: "only plain text, /clear, /bull:resume
      and /bull:status"; so is `!ls` ("text starting with ! is a shell command: not allowed").
    - Failure path: after `bull hook human-reply` (the session is working), Dana's "yes" gets
      "queued: tally is busy; it goes in when tally is idle" and nothing is typed; after `bull hook
      stop` it is typed and the topic gets "sent to tally".
    - Failure path: with the tmux session stopped, a reply gets "tally isn't running in tmux: open
      it with `bull open --tmux`".
    - `bull hook notification` (Claude Code's Notification JSON for a permission prompt, message
      "Claude needs your permission to use Bash") → a message "tally — needs you at the Mac" with
      that text; the session counts as working, so a reply then is queued, never typed.
    - `/status` in the main thread → one line for `tally` (its stage, next step and "asks: …",
      "working" or "idle").
    - Failure path: the stand-in answers a send with "message thread not found" (Dana deleted
      the topic) → the relay creates a new "tally" topic and sends the message there.
    - Failure path: the stand-in stops answering → the relay prints "Telegram unreachable,
      retrying" and keeps the notice in the outbox (`bull notify status` counts it); once the
      stand-in is back, it is sent.
    - Failure path (feature relay-waits-out-telegram-rate-limits): the stand-in answers a send
      with 429 "Too Many Requests: retry after 1" (`parameters.retry_after` 1) → the relay prints
      "Telegram asks to wait 1 s (too many requests)", keeps running, the notice stays in the
      outbox, and is sent on the next pass.
    - Failure path: a second `bull notify relay` is refused: "a relay is already running (pid
      <n>)".
    - Failure path: at setup, the stand-in refuses the token (401) → "the bot token was refused",
      and nothing is written; `bull notify relay` before any setup → "phone notifications aren't
      set up", fix "run `bull notify setup`".
    - Failure path: at setup, Dana answers `n` to "use these?" → "setup cancelled; nothing
      written", exit 1, and no notify.json or token file exists.
    - Skips the tmux parts when tmux isn't installed.

23. **Automatic session restarts** (feature auto-resume-after-usage-pause) — on a fixture app
    `tally` at stage 5 with `Counter` unit 1 in progress (`HOME`, `XDG_CONFIG_HOME` and
    `XDG_DATA_HOME` temporary; stand-ins for `launchctl` and `claude` come first on `PATH` and
    record their arguments), with a tmux session named as `bull apps` gives for `tally`, running
    `cat`, and the test's commands run with `TMUX` set and inside that session's pane (so
    `bull restart handoff` sees the app's own session).
    - Boundary restart: after `Counter`'s merge and tag, `bull restart handoff "Counter merged"`
      prints "RESTART: Counter merged" and `bull restart --json` shows a pending `boundary`
      restart. `bull hook stop` (the turn ends) starts the restart in the background: the pane
      shows `/clear`; the test then runs `bull hook session-start` (as the cleared session
      would); the pane shows `/bull:resume`, and `bull restart --json` shows nothing pending. With
      a relay marked running, the outbox holds one `restarted` notice "restarted: Counter merged"
      and no `stopped` notice for that turn.
    - Usage restart: `.bull/usage.json` holds a sample with 5-hour 92% resetting at T (a few
      minutes ahead). `bull status pause "usage"` prints the pause and "restarts by itself at
      <T + 1 min, local time>"; `~/Library/LaunchAgents/bull.restart.<session>.plist` runs
      `<bull> restart run --app <root>` at T + 1 min, and the stand-in `launchctl` got one
      `bootstrap`. The test writes a sample whose reset time has passed and runs `bull restart run
      --app <root>` (as launchd would): the pane shows `/clear`, then (after `bull hook
      session-start`) `/bull:resume`; the plist is gone (`launchctl bootout` called); nothing is
      pending.
    - Variant: with the tmux session stopped, `bull restart run --app <root>` starts it detached,
      running the stand-in `claude` with `/bull:resume` as its first prompt; `bull apps` shows
      `tally` running.
    - Failure path: `bull status resume` before T removes the plist and the pending restart; a
      later `bull restart run` prints "nothing to restart" and types nothing.
    - Failure path: when `bull restart run` fires while the sample still checks PAUSE (the weekly
      limit is over too, resetting at W), it types nothing, prints "still over a limit: restarts
      at <W + 1 min>" and rewrites the plist for that time.
    - Failure path: `bull restart handoff` with `session.auto_restart = false`, or outside the
      app's tmux session (`TMUX` unset) → "STOP: …" naming why, plus "Good point to start a fresh
      session; run `/bull:resume` there."; nothing pending, and `bull hook stop` types nothing.
    - Failure path: `bull status pause "usage"` with no reset time in the sample → "no reset time
      known: resume by hand with `/bull:resume`" and no plist; with `usage.auto_resume = false` →
      "automatic resume is off".
    - Skips the tmux parts when tmux isn't installed; there, `bull restart handoff` prints "STOP:
      tmux is not installed" and `bull status pause "usage"` "tmux is not installed: resume by
      hand with `/bull:resume`".

24. **Open starts the relay** (feature bull-open-starts-the-telegram-relay) — on a fixture app
    `tally` (temporary `XDG_CONFIG_HOME` and `XDG_DATA_HOME`), with journey 22's stand-in Telegram
    API, after `bull notify setup` as in journey 22. Dana runs `bull open --print-command` in
    `tally`: stdout holds only the command, as before; stderr says "Telegram relay started (pid
    <n>); log: <user data dir>/notify/relay.log". `bull notify status --json` shows `relay` with
    that pid, and relay.log holds "relay running; Ctrl-C stops". A second `bull open
    --print-command` prints nothing on stderr and the pid is unchanged. In `tally`, `bull status
    asking "approve the memo"` and `bull hook stop`: the stand-in receives the message in the
    "tally" topic, as in journey 22. `bull notify stop` prints "relay stopped (pid <n>)"; `bull
    notify status --json` shows `relay` null and `last_log` "relay stopped".
    - `bull notify stop` with no relay → "no relay is running", exit 0.
    - Failure path: before any setup, `bull open --print-command` prints nothing on stderr and no
      relay runs (`relay` null).
    - Failure path: the stand-in refuses the token (401) once the relay runs → the relay stops on
      its own; `bull notify status` shows "relay: none (last log: … the bot token was refused …)";
      the next `bull open --print-command` (the stand-in accepting again) starts a new relay.
    - Failure path: a `bull open --print-command` that fails its checks (a folder that isn't a bull
      app) starts no relay.

## Screens and navigation
- No screens: bull is a command-line tool and a Claude Code plugin. Its user-facing surfaces are the
  `bull` command (see **Commands**) and the plugin's slash commands (`/bull:discuss`, `/bull:outline`,
  `/bull:setup`, `/bull:skeleton`, `/bull:prototype`, `/bull:build`, `/bull:verify`,
  `/bull:adopt`, `/bull:feature`, `/bull:tweak`, `/bull:resume`, `/bull:status`, `/bull:stack`, and
  `/bull:night`, which only the night run starts), whose text the
  `plugin_text` module holds. Stage 4 (prototype) is skipped for this tool (see decisions log); the
  command surface is first checked by the cli module's tests and the Stage 6 journey tests.

## Commands
Each command is wired in the named module's `cli.py`; the `cli` module composes them. Every command
takes `--help`; the ones marked *json* take `--json`. Every command run inside an app folder first
checks file formats (module `formats`) and settings (module `settings`).

| Command | Does | Module `cli.py` |
| --- | --- | --- |
| `bull init [path] [--adopt] [--stack]` | New app, relink, adoption start, or stack repo | appinit |
| `bull open [path] [--tmux] [--print-command] [-- <claude args>]` | Render the plugin, launch Claude Code (in a tmux session with `--tmux`); records the app in the registry | appinit |
| `bull apps` *json*, `apps forget <path>` | The registry of apps on this machine | appinit |
| `bull doctor` *json* | Check install and toolchains | appinit |
| `bull status` *json* (summary), `status next`, `status stage <n>`, `status checkpoint <name>`, `status init-modules [--replace]`, `status module <M> <state>`, `status unit <M> <n> <state>`, `status attempt <M> <n>`, `status unblock <M> <n>`, `status pause "<reason>"`, `status resume`, `status wait <M> "<what>"`, `status approve <M> "<note>"`, `status refscan <M> --covered n --missed n --contradicts n --not-in-spec n`, `status plan <label> <item>… / --clear`, `status tick <item>`, `status ref trunk|base|module <M>|fix <M>|tag <label>`, `status reopen <M> <n> "<reason>"`, `status tags` *json*, `status asking "<what>" / --clear` | Pipeline state; `status asking` sets the session's open question | status |
| `bull status usage-check` *json* | OK / PAUSE / UNKNOWN | status (uses `usage`) |
| `bull feature add "<Title>: <desc>" [--top]`, `import <file> [--section <heading>] [--dry-run]`, `list` *json*, `move <slug> <pos>`, `drop <slug>`, `start [<slug>] [--from <queued slug>]`, `plan`, `accept`, `abandon`, `resume <slug>`, `park`, `unpark [--no-stash]` | Backlog and feature cycle (`resume`: implemented in mergequeue, wired in features; `park`/`unpark`: feature park-and-unpark) | features |
| `bull queue` *json*, `queue move <slug> <pos>`, `queue remove <slug>`, `queue run [<slug>] [--no-tag]` *json*, `queue fix <slug>`, `queue push` *json*, `queue schedule [on\|off]` *json* | The merge queue: accepted features waiting to merge; `push`: push the trunk and its accepted tags (feature push-after-merge); `schedule`: opt the app in or out of the night run (feature night-run; implemented in night) | mergequeue |
| `bull night [--app <path>] [--scheduled]`, `night report` *json*, `night seen`; inside a night run only: `night budget`, `night fix <slug>`, `night merge <slug>`, `night ask <slug>` | The night run and its morning report (feature night-run) | night |
| `bull restart` *json*, `restart handoff "<reason>"`, `restart run [--app <path>]` | Automatic session restarts: show the pending restart; record a handoff at a boundary (prints `RESTART` or `STOP`); the restart itself (the stop hook and the timer run it) (feature auto-resume-after-usage-pause) | restart |
| `bull notify setup`, `notify relay`, `notify stop`, `notify test [path]`, `notify status` *json* | Phone notifications through a Telegram bot: guided setup, the relay (foreground; sends the outbox, types replies into tmux sessions; `bull open` also starts it in the background, feature bull-open-starts-the-telegram-relay), stopping it, a test message, the state (feature phone-notifications) | notify |
| `bull tweak start ["<Title>"] [--part p]`, `tweak round "<what>"`, `undo`, `restart`, `accept`, `discard`, `status` *json* | Look-only rounds with no gates between them (feature tweak-flow) | tweak |
| `bull adopt start`, `legacy` *json*, `finish`, `abandon` | Adoption | adoption |
| `bull stack detect [--apply [<stack>]]` *json* | Detection report for an existing project | adoption |
| `bull gates <M> [--fast\|--coverage-report\|--skip-coverage]`, `--failed`, `--all [--skip-coverage]`, `--after-merge <branch>`, `--journeys` (all *json*) | Gates | gates |
| `bull coverage <M>` *json* | Triage report from the last full run's data | gates |
| `bull api <M> [--write [--approved "<note>"]] [--check]`, `bull api --interface <Name> [...]` | Contract snapshots | api |
| `bull stacks [--all]` *json*; `bull stack select <name>`, `rules <agent> [--part p]`, `setup [--section s] [--part p]`, `check [--part p]` *json*, `run <command> [--part p]`, `install <path>` | Stacks | stacks |
| `bull stack test <name\|path> [--static] [--case <id>]` *json* | Stack self-test | stacktest |
| `bull part add <name> <stack> [--dir <folder>]`, `part list` *json*, `part check` | Parts | parts |
| `bull config show [--part p]` *json*, `bull config set <key> <value> [--user\|--part p]` | Settings | settings |
| `bull migrate` | Upgrade the app's files to the current format | formats |
| `bull template outline\|backlog\|design` | Print a template | memo (design: stackflow) |
| `bull hook <session-start\|before-agent\|before-shell\|before-edit\|before-read\|agent-end\|human-reply\|stop\|notification>` | Hook entry points (stdin JSON from the provider) | hooks (I/O: claude_code) |
| `bull statusline` | Status line: record usage, print the line | cli (input: claude_code) |
| `bull help`, `bull --version` | | cli |

In a stack repo (`bull init --stack`), `bull status` and `status stage|checkpoint|next|ref` act on
the stack workflow (module `stackflow`); other app commands refuse with "this is a stack repo".

## Constraints
- Stack: python_cli (one part). Package and console script `bull` (`APP_PACKAGE="bull"`,
  `APP_SOURCE_DIR="src/bull"`, `APP_TEST_DIR="tests"`; set in `.pipeline/config.sh` during
  `/setup`). PyPI distribution name `bullofkrete` (`bull` is taken; settled in `/setup`).
- App shell (not a module): `src/bull/__init__.py` (`__version__`), `src/bull/__main__.py`
  (`python -m bull` → `bull.Modules.cli.main.main`); console script `bull =
  "bull.Modules.cli.main:main"`. Written by skeleton-builder.
- Composition root: `bull.Modules.cli.wiring` is the only file that imports other modules'
  implementation files; every other file uses other modules only through their `Contracts` (and
  tests through `mocks`). Modules receive collaborators as constructor arguments typed by protocol.
- Built-in stacks are folders `src/bull/Modules/stack_*/<stack name>/` holding `stack.toml`. Their
  `fixture/` and `app/` folders are test data: excluded from bull's own mypy, ruff, pytest
  collection and coverage (configured in `pyproject.toml` during `/setup`).
- Python 3.11+ (stdlib `tomllib`); uv for install and development. No runtime dependencies beyond the
  standard library (none is justified in v2.0).
- macOS and Linux; the iOS stack needs macOS with Xcode. Paths go through `pathlib` and the
  `foundation` layout helper; no shell strings (`subprocess` with argument lists only) so Windows
  can come later without rework.
- Needs git and Claude Code on the user's Claude plan; never uses an API key or pay-as-you-go usage.
  tmux is optional: only `bull open --tmux` needs it (`bull doctor` lists it as optional).
- Tools outside bull (the planned GUI) read bull's state only through `bull apps --json` and
  `bull status --json`, whose formats are public and versioned by `schema_version` (see **Data
  models**).
- Offline: yes, except the optional phone notifications. Accounts: none. Sync: none. No server
  of its own (the only network listeners are service parts bound to 127.0.0.1 during tests: the
  fixture service, the python_service and Vite servers of the real stacks' self-tests and journey
  13, and journey 22's stand-in Telegram API). The one network client is the relay (`bull notify
  relay`, feature phone-notifications): outbound HTTPS to Telegram's Bot API only, started by
  hand or in the background by `bull open` once set up (feature bull-open-starts-the-telegram-relay),
  standard library only (`urllib`). Hooks never touch the network.
- Third-party: none at runtime. Development: pytest, coverage.py, ruff, mypy (python_cli stack).
- Every file bull writes in an app is written atomically (temp file + rename) and carries a `format`
  version; committed state is JSON (written only by bull) or TOML (human-edited, validated).
- Everything Claude Code-specific (plugin files' rendering, hook JSON, status-line JSON, launching,
  model names) lives in `claude_code`; the core speaks neutral types (`hooks`, `usage` contracts).
- Nothing outside `Modules/stack_*` names a language, toolchain or platform (checked by a test in
  `cli`; banned words listed there).
- License MIT. README, CONTRIBUTING, LICENSE and the user and stack-author guides are written in
  Stage 6 (see Decisions log).

## Out of scope
- Reading v1 app files or formats automatically: only three v1 apps; migrated by hand
  (`bull-v1-migration.md`).
- Changes to v1 beyond bug fixes: v1 is frozen from memo approval on.
- Adopting a multi-part app: not needed yet; adoption of one-part apps comes first.
- Splitting a part into its own app: not needed yet.
- Interfaces shared between apps (an interface whose provider is another app): needs a way to point
  at another repo's file; not needed yet.
- Describing websockets or other streams in interface files (AsyncAPI): the GUI's one terminal
  websocket is documented and covered by journeys instead (stack-for-the-gui).
- openapi interfaces in other roles: `python_service` only provides them and `react_web` only
  consumes them; a service consuming another service's API waits for a need.
- Adoption support (`detect`) for `python_service` and `react_web`; maturity beyond `experimental`.

## Later features
- Windows support: hooks, paths and git behave differently; macOS and Linux first. v2.0 avoids needless POSIX-only assumptions.
- Time report: `bull status time` totals by stage, module, unit, agent and gate step, from the event log (roadmap item 4). Before it ships, reading the log must survive a torn non-UTF-8 write: today foundation's strict `read_text` makes `EventLog.read` fail on the whole file instead of skipping the damaged line (found in events review, 2026-11-08).
- Settings page: GUI or screen for settings, beyond `bull config show/set` (roadmap item 5).
- Other AI providers: implementations behind the provider seam (roadmap item 6).
- Store readiness: optional stack release hook plus the iOS checks (privacy manifest, icons, permission strings, store-guidelines review) (roadmap item 7).
- Token report: tokens per stage, module, unit and agent (roadmap item 8).
- Automatic orchestrator restarts at module boundaries: bull drives `claude` from outside; needs its own design.
- Quieter iOS test runs (in limbo): remaining experiments: shut down simulators after every run, report orphaned simulators at start, keep screenshots out of Photos and Spotlight; open questions on clean-state launches and the speed cost of no parallel testing (roadmap item 2).
- python_cli adoption support: `detect`/`inventory` for adopting existing Python apps (journey 5 uses the fixture stack).
- bash_shell stack: rebuilt through the stack workflow after Stage 6 (see Decisions log); moves here for good if it isn't done when the rest of v2.0 is.

## Features
- context-use-in-the-status-line (accepted 2026-11-20): the status line ends with `· ctx N%`, the
  session's context-window use from Claude Code's `context_window.used_percentage`, or `ctx –` when
  the input has none; recorded in usage.json as an optional `context` field (format stays 1).
- accept-tests-for-defensive-error (accepted 2026-11-23): coverage triage auto-approves defensive
  error handling that meets five no-downside rules (coverage-analyst class `defensive`, confirmed by
  the reviewer first); each case is specified, tested and logged "auto-approved (defensive)", and
  listed for review at acceptance. Setting `coverage.auto_approve_defensive` (default true) turns
  it off.
- module-tag-and-branch-share-a-name (accepted 2026-11-23): a finished module's tag is `done/<M>`
  (with the mode prefix, from `bull status ref tag done/<M>`), so it never shares its branch's name;
  `bull status tags` lists `done/*`. The merge guard and `bull gates --after-merge` refuse a name
  that is both a branch and a tag and accept `refs/heads/<name>`. Existing `module/<M>` tags are
  left alone.
- stack-for-the-gui (accepted 2026-11-27): two new built-in stacks, both `experimental`.
  `react_web` (module `stack_react_web`; kind `app`): npm, strict TypeScript, Vite, Vitest with
  React Testing Library and v8 coverage, ESLint, Playwright journeys; prototype screens on mocks
  with `bull stack run dev`; calls APIs through `openapi-typescript` types and an `openapi-fetch`
  client. `python_service` (module `stack_python_cli`, sharing python_cli's gates; kind
  `service`): FastAPI, `[run]` start/ready/stop, HTTP journeys, provides the `openapi` interface
  format. Journey 13: a two-part app joined by an OpenAPI interface, run across both parts.
- gui (accepted 2026-11-28): the prerequisites for a local GUI (the GUI app itself is a follow-on
  feature). A per-user app registry (`apps.json` in the user config folder): `bull init` and `bull
  open` record the app, `bull apps [--json]` lists each with its tmux session and whether it runs,
  `bull apps forget <path>` removes one. Machine-local session state in `.bull/run/session.json`:
  the open question from `bull status asking`, cleared by the `human-reply` hook, and activity
  idle/working from the `stop` and `human-reply` hooks. `bull status --json` and `bull apps --json`
  are public formats with `schema_version` 1. `bull open --tmux` runs the session in tmux
  `bull-<folder>-<hash>` (attaches if running; tmux optional, listed by `doctor`). Journey 14.
- faster-gates-for-low-risk-changes (accepted 2026-11-29): during a feature, `bull gates <M>` runs
  only the module's own tests plus coverage (with lint, api, interface) on a clean tree, and the
  merge guard accepts that module pass for a merge into the feature branch. The first build and
  adoptions keep the full-suite rule. The full suite runs once, at the feature's acceptance
  (`bull gates --all` on the feature branch), before the merge to the trunk.
- merge-queue-and-night-run (accepted 2026-12-02): accepting a feature no longer runs the full
  suite or merges. `bull feature accept` commits on the feature branch and the trunk and leaves the
  branch in the merge queue. `bull queue` lists it; `queue move`/`remove` reorder and take entries
  out (`queue fix` brings a removed one back); `queue run [<slug>]` merges each branch onto
  `queue/<date>/<slug>` from the trunk, merges the bookkeeping files itself, runs `bull gates
  --all`, and on a pass fast-forwards the trunk and tags `feature/<slug>/accepted`; a failure or
  conflict stays queued and is reported. `bull queue fix <slug>` reopens a failed branch at stage 6
  with the trunk merged in. `bull feature start --from <queued slug>` builds on a queued branch;
  bases run first and their dependents are held when they fail. New module mergequeue; new
  `Git.stage`. Journeys 4 (changed) and 15 (new). The night run is its own feature, `night-run`.
- help-lists-tmux (accepted 2026-12-02): `bull help`'s `open` line lists `--tmux`
  (`bull open [path] [--tmux] [--print-command] [-- <provider args>]`), matching `bull open --help` and
  the Commands table. cli help.py only; no contract change.
- reopen-finished-units (accepted 2026-12-04): `bull status reopen <M> <n> "<reason>"` sends one
  done unit back to `pending` (attempts 1, module `in_progress`, reason logged as a decision; the
  stage never moves) while a stage runs; the fix runs on `bull status ref fix <M>`
  (`<prefix>fix/<M>/<k>`) and is tagged `<prefix>fixed/<M>/<k>`, `done/<M>` kept.
  `bull feature resume <slug>` resumes an abandoned feature from its branch at its own stage, with
  the trunk merged in. Plugin text (orchestrator, build, verify, feature) uses both. Contract
  changes in status (`reopen_unit`, fix refs) and features (`FeatureResumer`, `ResumeResult`).
  Journeys 16 and 17 (new); journey 13 pins `opentelemetry-api<1.46` until unpin-opentelemetry.
- tweak-flow (accepted 2026-12-07): `/bull:tweak` and `bull tweak start|round|undo|restart|accept|
  discard|status`: quick rounds of look-only changes (the stack's `tweak_glob` look files), one
  commit per round, no gates between rounds; a `before-edit` hook blocks edits outside the look
  files while rounds are open. Usable stand-alone (`bull tweak start "<Title>"`: a tweak feature at
  stage 4, then the Stage 5 loop, a short verify and the merge queue), inside the active feature
  (stage 4 or 6), or in the first build (stage 4 or 6). Accept reopens the units holding the touched
  files; at verify the stage stays 6 and each module is rebuilt through **Fixing a finished
  module**; no tweak starts while a module is `in_progress`. Contract changes in gitrepo
  (`dirty_paths`), stacks (`tweak_glob`), status (`Tweak`, `TweakRound`, tweak transitions),
  features (`BacklogItem.tweak`) and tweak (new module). Journey 18 (new).
- park-and-unpark (accepted 2026-12-08): `bull feature park` sets the active feature aside as it
  is (uncommitted and untracked work stashed as `bull park <slug>`, switch to the trunk, the track
  moved to a committed `parked` record with its branch and stash); another feature can start
  meanwhile. `bull feature unpark [--no-stash]` brings it back on its branch without merging the
  trunk in, once no feature is active. `bull status`, `next` and `feature list` show the parked
  feature; `queue fix` and `feature resume` take `parked` from the trunk. Contract changes in
  gitrepo (`operation_in_progress`, stash calls), status (`Parked`, park/unpark transitions) and
  features (`FeatureParker`). Journey 19 (new).
- night-run (accepted 2026-12-10): `bull queue schedule on|off` opts an app in or out of a nightly
  run (one machine-wide launchd job; settings `night.hour`, `night.stop_at`, `night.max_fixes`,
  `night.after_merge`). `bull night [--app <path>]` takes each opted-in app in a fresh worktree
  outside the app folder: `bull queue run`, then for failed branches a headless `claude -p
  /bull:night` session that fixes them as verify fixes (capped, never asks; anything needing a
  decision goes back to the queue with its question), `night.after_merge` once, the worktree
  removed. `main` moves only when the app folder isn't busy; a lock in git's shared folder stops two
  queue runs at once; a fix the session left open is closed like `night ask`. Morning reports per
  app and machine-wide: `bull night report|seen`, the session start, `bull status`, `bull apps
  --json`. New module night; contract changes in settings, stacks, gitrepo (worktrees,
  `common_dir`), claude_code, mergequeue (lock), status (set-aside feature), hooks and appinit.
  Journey 20 (new).
- push-after-merge (accepted 2026-12-11): with `push.enabled` on (default off), a `bull queue run`
  or night run that moved the trunk pushes it and every `feature/*/accepted` tag to the trunk's
  remote (its configured remote, else `origin`) in one atomic, never-forced, non-interactive push
  (120 s timeout; ssh BatchMode unless the user set an ssh command). `bull queue push` pushes by
  hand. A failed push undoes nothing, is reported (queue run output and `--json`, night report and
  unseen line) and makes `queue run` / `bull night` exit 1. Also: `bull gates --journeys` counts
  journey tests (python stacks). Contract changes in gitrepo, mergequeue, night; changes in
  settings, plugin_text, cli, gates, stack_python_cli. Journey 21 (new).
- phone-notifications (accepted 2026-12-13): a session that stops and won't go on by itself
  (question, contract wait, blocked unit, pause, stage or checkpoint reached, feature accepted,
  queue run done), a permission prompt ("needs you at the Mac") and a night run's end each add a
  notice to a per-user outbox. `bull notify relay` (started by hand, outbound polling only) sends
  them through a Telegram bot to a private group, one forum topic per app (created on first use),
  and types the owner's replies (plain text, `/clear`, `/bull:resume`, `/bull:status`) into the
  app's tmux session only while it is idle, holding them otherwise. `/status` in the main thread
  summarizes every app. `bull notify setup` (guided; confirms the owner before writing; token
  file 0600), `notify test`, `notify status`. New module notify; contract change in hooks
  (`HookKind.NOTIFICATION`); changes in claude_code, night, cli, appinit. Journey 22 (new).
- auto-resume-after-usage-pause (accepted 2026-12-18): automatic session restarts. bull restarts
  the orchestrator session from outside, through the app's tmux session (`/clear`, then
  `/bull:resume` once idle; or starts the session detached). A `bull status pause "usage"`
  schedules a one-shot launchd job for the reset plus `usage.resume_delay_minutes`
  (`usage.auto_resume`, on by default); `bull restart handoff` at each boundary restarts at once
  (`session.auto_restart`, on by default); the pipeline goes on by itself and stops only for a
  human decision. `bull restart [run|handoff]`; one phone notice per restart. New module restart;
  contract changes in notify and appinit; changes in settings, status, hooks, cli, plugin_text.
  Journeys 3 (changed) and 23 (new).
- relay-waits-out-telegram-rate-limits (accepted 2026-12-24): a 429 from Telegram no longer stops
  the relay or drops a notice. It becomes `NotifyRateLimited` (a `NotifyUnreachable` with
  `retry_after`); the relay prints "Telegram asks to wait <n> s (too many requests)", waits (at
  most 300 s), keeps the notice and the reply, and carries on. Contract change in notify; changes
  in telegram.py and relay.py. Journey 22 (changed).
- bull-open-starts-the-telegram-relay (accepted 2026-12-24): once phone notifications are set up,
  `bull open` (plain, `--tmux`, `--print-command`) starts `bull notify relay` in the background when
  none runs (detached, never Claude Code's child; output to `<user data dir>/notify/relay.log`) and
  says so on stderr; a failed start is a warning naming the cause. New `bull notify stop`; `bull
  notify status` shows the log's last line (fix lines skipped) when no relay runs. Contract change in
  notify (`RelayControl`); new background.py; changes in notify cli.py, appinit cli.py, cli
  wiring.py and help.py. Journey 24 (new).

## Data models
In-memory types are `@dataclass(frozen=True)` and enums in each module's `Contracts` (see the
protocol drafts under **Modules**). This section fixes the **file formats** bull reads and writes;
they are v2's own (no v1 compatibility). All JSON is UTF-8, `indent=2`, keys sorted, trailing
newline, written atomically. Times are ISO 8601 UTC with `Z`.

### App folder
| Path | Committed | Written by | Contents |
| --- | --- | --- | --- |
| `.bull/config.toml` | yes | human, `bull config set`, `stack select`, `part add` | app layer settings; `format = 1` |
| `.bull/parts/<part>.toml` | yes | human, `part add`, `config set --part` | part layer: `format`, `stack`, `dir`, the stack's settings |
| `.bull/status.json` | yes | `bull` only | pipeline state (below) |
| `.bull/backlog.json` | yes | `bull` only | feature queue (below) |
| `.bull/usage.json` | no | `bull statusline` | latest usage sample |
| `.bull/run/session.json` | no | `bull status asking`, `bull hook session-start\|human-reply\|stop` | the session's open question and activity (below) |
| `.bull/run/restart.json`, `.bull/run/restart.log` | no | `bull restart`, `bull status pause\|resume`, `bull hook stop` | feature auto-resume-after-usage-pause: the pending restart (below); the background restart's output |
| `.bull/events.jsonl` | no | every state change, gate step, agent hook | event log |
| `.bull/passes/<sha>.json` | no | recording gate runs | gate-pass records |
| `.bull/results/<part>/` | no | gates | stack results, coverage data, `failed.txt` (one test id per line) |
| `.bull/plugin/` | no | `bull open` | rendered plugin and orchestrator instructions |
| `.bull/run/night/` | no | `bull night` and the `night` commands | feature night-run: night records `<name>.json`, reports `<name>.md`, `seen.json` (below); inside the already-ignored `.bull/run/`, so no `.gitignore` change |
| `docs/outline.md` | yes | orchestrator | the memo |
| `docs/api/<Module>.md`, `docs/api/interfaces/<Name>.md` | yes | `bull api --write` | snapshots |
| `docs/features/<slug>.md` | yes | `bull feature add/import`, orchestrator | feature briefs |
| `interfaces/` | yes | orchestrator / agents | interface files |

Machine-local `.gitignore` lines bull adds: `.bull/usage.json`, `.bull/events.jsonl`,
`.bull/passes/`, `.bull/results/`, `.bull/plugin/`, `.bull/run/`.

### status.json
| Field | Type | Notes |
| --- | --- | --- |
| format | int | 1 |
| kind | str | `"app"` (a stack repo has `"stack"`, see stackflow) |
| stage | int | 0–6 for the app's own track |
| checkpoints | list[str] | app track: `outline-approved`, `setup`, `skeleton`, `ui-approved`, `app-accepted` |
| modules | list[Module] | build order |
| pause | {reason: str, since: time, unit: str \| null} \| null | |
| waiting | {module: str, what: str, since: time} \| null | contract change awaiting approval |
| approvals | list[{module: str, note: str, time: time}] | unconsumed contract approvals |
| plan | {label: str, items: list[{name: str, done: bool}]} \| null | progress gauge |
| feature | {slug: str, stage: int, checkpoints: list[str], applied_contracts: list[str], standalone_tweak: bool} \| null | active feature; `standalone_tweak` (feature tweak-flow) is written only when true |
| adoption | {stage: int, checkpoints: list[str]} \| null | active adoption; checkpoints `outline-approved`, `setup`, `baseline`, `scaffold`, `adopted` |
| tweak | {start: str, part: str, rounds: list[{before: str, what: str}]} \| null | feature tweak-flow: open tweak rounds; `start` = the head when they opened, each round's `before` = the head before it |
| parked | {slug: str, stage: int, checkpoints: list[str], applied_contracts: list[str], standalone_tweak: bool, branch: str, stash: str \| null} \| null | feature park-and-unpark: the parked feature's track (as its branch's status had it when parked), the branch it was parked from, and the stash label (`bull park <slug>`; null when nothing was stashed) |

Feature tweak-flow: a missing `tweak` reads as null and a missing `standalone_tweak` as false
(format stays 1). Feature park-and-unpark: a missing `parked` reads as null (format stays 1).

Module: `{name: str, part: str, depends: list[str], state: "pending"|"in_progress"|"done"|"blocked",
reference_tests: bool, scan: null | {time, covered: int, missed: int, contradicts: int,
not_in_spec: int}, units: list[Unit]}`.
Unit: `{number: int, files: list[str], kind: "code"|"switch-over", state:
"pending"|"tests"|"code"|"done"|"blocked", attempts: int}` (attempts starts at 1: the attempt in
progress).

### backlog.json
| Field | Type | Notes |
| --- | --- | --- |
| format | int | 1 |
| items | list[Item] | queue order |

Item: `{slug: str, title: str, description: str, state: "queued"|"active"|"accepted"|"abandoned"|"dropped"|"merged",
added: time, brief: str, from: str | null}` (`brief` = `docs/features/<slug>.md`).
Feature merge-queue-and-night-run: `merged` marks a feature that reached the trunk through the merge
queue; `from` names the queued feature a feature started from (`bull feature start --from`), and a
missing `from` reads as null (format stays 1). The **merge queue** is the `accepted` items, in file
order, that have no `feature/<slug>/accepted` tag (features accepted before the merge queue existed
were merged and tagged by hand, so they are not in it). "The backlog" means ideas; "the merge queue"
means accepted branches.
Feature tweak-flow: an item may carry `tweak: true` (a stand-alone tweak, from `bull tweak start
"<Title>"`); a missing `tweak` reads as false and it is written only when true (format stays 1).

### config.toml (all layers)
Flat keys; dotted keys (`models.reviewer = "sonnet"`) or tables (`[models]`) both accepted.

| Key | Type | Default (layer) | Layers allowed |
| --- | --- | --- | --- |
| format | int | 1 | every file (not a setting) |
| base_branch | str | `main` (bull) | user, app |
| review_mode | choice combined\|split | `combined` | all |
| max_attempts | int ≥ 1 | 3 | all |
| max_files_per_unit | int ≥ 1 | 4 | all |
| usage.pause_5h | int 1–100 | 85 | user, app |
| usage.pause_weekly | int 1–100 | 95 | user, app |
| usage.auto_resume | bool | `true` | user, app |
| usage.resume_delay_minutes | int 0–60 | 1 | user, app |
| session.auto_restart | bool | `true` | user, app |
| coverage.exclude | list[str] (globs) | from the stack | stack, app, part |
| coverage.exclude_extra | list[str] | `[]` | app, part |
| coverage.auto_approve_defensive | bool | `true` | user, app |
| reference_dir | str | `reference` | app |
| bookkeeping_paths | list[str] | `[".bull/", "docs/"]` | app |
| night.hour | int 0–23 | 1 | user |
| night.stop_at | int 0–23 | 6 | user, app |
| night.max_fixes | int ≥ 0 | 3 | user, app |
| night.after_merge | str | none | app |
| push.enabled | bool | `false` | user, app |
| models.<agent> | str | `sonnet` for test-writer, reviewer, coverage-analyst, journey-test-writer, surveyor, legacy-test-scanner; `inherit` for the rest | user, app |
| stack | str | — | app (one-part), part |
| dir | str | `.` | part |
| *stack keys* | per the stack's `[settings]` | stack | stack, app, part; every stack declares `source_dir` and `test_dir` |

Layer order (later wins): bull default → stack → user (`$XDG_CONFIG_HOME/bull/config.toml`, else
`~/.config/bull/config.toml`) → app (`.bull/config.toml`) → part (`.bull/parts/<part>.toml`).
(Feature night-run) The night keys: the night runs from `night.hour` (the launchd job's hour,
machine-wide, so user layer only) to `night.stop_at`, both whole hours on the local clock,
wrapping past midnight when `stop_at` ≤ `hour`; `night.max_fixes` caps the branches the night's
session fixes per app; `night.after_merge` is a command line (split like a shell would, run
without a shell) run once in the night worktree after the night moved `main`, e.g. `uv tool
install --reinstall .` for an app that is bull itself. One more layer, above all files, for
`base_branch` only: the environment variable `BULL_BASE_BRANCH`, when set and not empty (layer
`environment`); the night run sets it to its night branch inside the night worktree.
(Feature auto-resume-after-usage-pause) `usage.auto_resume`: a usage pause schedules a restart at
the reset time plus `usage.resume_delay_minutes`; `session.auto_restart`: the orchestrator's
handoffs at boundaries restart the session (module restart). Both need tmux.
(Feature push-after-merge) `push.enabled`: when true, a `bull queue run` or night run that moved
the trunk pushes it and its accepted tags to the remote (module mergequeue, `TrunkPusher`).

### usage.json
`{format: 1, time, five_hour: float|null, weekly: float|null, five_hour_resets: time|null,
weekly_resets: time|null, context: float|null}` (percentages 0–100; `context` is the session's
context-window use and may be absent, which reads as null).

### session.json (`.bull/run/session.json`)
`{format: 1, asking: {what: str, since: time} | null, activity: "idle"|"working"|null,
activity_since: time|null}`. Machine-local (`.bull/run/` is already git-ignored), so writing it
never dirties the tree mid-step. Missing or unreadable → no question, activity null.

### restart.json (`.bull/run/restart.json`, feature auto-resume-after-usage-pause)
`{format: 1, kind: "boundary"|"usage", reason: str, since: time, at: time|null}`: the one pending
restart (`at`: when the usage timer fires; null for a boundary restart, which runs when the turn
ends). Missing → nothing pending; unreadable → nothing pending, with one line on stderr. The usage
timer's job is `~/Library/LaunchAgents/bull.restart.<tmux session name>.plist` (see module
restart).

### apps.json (the per-user app registry)
Lives in the user config folder (`Layouts.user_config_dir()`, e.g. `~/.config/bull/apps.json`); its
location is internal: tools read the registry through `bull apps --json`.
`{format: 1, apps: list[{path: str (absolute), kind: "app"|"stack", added: time}]}`, one entry per
path.

### Public JSON: `bull status --json` and `bull apps --json`
Both carry `schema_version: 1`. A field may be added without a new `schema_version`; renaming,
removing or retyping one needs a new version.
- `bull status --json` (an app; a stack repo's output is stackflow's, unchanged): the status.json
  fields, `mode`, `next`, `units_done`, `units_total`, plus `usage` (the latest usage sample as in
  usage.json without `format`, or null) and `session` (`{asking, activity, activity_since}` as in
  session.json, never null: missing file → `{asking: null, activity: null, activity_since: null}`).
- `bull apps --json`: `{schema_version: 1, apps: list[{name: str (folder name), path: str, kind:
  "app"|"stack", exists: bool, tmux_session: str, running: bool}]}`, sorted by name, then path.
  `running` is false when tmux isn't installed. (Feature night-run) Each entry also has `night`:
  the one-line summary of the app's latest night record when it is not seen yet, else null.
- (Feature night-run) `bull status --json` also has `night`: `{name, line, seen: bool}` for the
  app's latest night record (`line` = `NightReports.summary_line`, the same whether seen or not),
  or null when there is none or the record can't be read (a warning naming the problem goes to
  stderr; `bull status --json` still succeeds).

### night.json (the night list, feature night-run)
In the user config folder, next to apps.json; machine-local. `{format: 1, apps: list[str]}`
(absolute paths, in the order they opted in). Missing → no app opted in.

### Night record (`.bull/run/night/<name>.json`) and report (`.bull/run/night/<name>.md`)
`<name>` is the night's date `YYYY-MM-DD` (local), `-2`, `-3`, … for another run the same day.
`{format: 1, name, app: str (absolute path; missing → the app the file sits in), started: time, finished: time|null, outcome: "ran"|"nothing-queued"|"missed"|
"skipped", reason: str, night_branch: str|null, main_moved: bool, main_reason: str, merged:
list[{slug, sha, tag}], fixed: list[str], fixes_used: int, waiting: list[{slug, outcome:
"failed"|"conflict"|"held"|"asks", detail: list[str]}], questions: list[{slug, text}], session:
null|{outcome: "finished"|"usage-limit"|"cut-off"|"failed", detail: str}, worktree_kept: str|null,
after_merge: null|{argv: list[str], exit_code: int, output: str}, set_aside: null|<status.json's
feature object>, push: null|{outcome: "pushed"|"up-to-date"|"no-remote"|"failed", remote:
str|null, refs: list[str], detail: list[str]}}` (feature push-after-merge; `push` missing → null,
format stays 1). Written by the runner and, during the session, by the `night` commands (found
through `BULL_NIGHT_RECORD`). The report is Markdown rendered from it. `seen.json`: `{format: 1,
seen: <name>}`, the last record `bull night seen` marked.

### Queue lock (`<git common dir>/bull-queue.lock`, feature night-run)
`{format: 1, token: str, holder: "night"|"queue run", pid: int, host: str, since: time}`, in the
folder git shares between the app folder and its worktrees, so one lock covers both.

### notify.json, the bot token and the outbox (feature phone-notifications)
- `<user config dir>/notify.json`: `{format: 1, bot: str (its @name), chat: int (the group),
  owner: int (the owner's Telegram account id), topics: list[{app: str (absolute path), thread:
  int}]}`. Missing → not set up.
- `<user config dir>/notify-token`: the bot token, one line, mode 0600 (written so; a file
  readable by others is refused with the fix `chmod 600 <path>`). Never printed or logged.
- `<user data dir>/notify/outbox/<time>-<random>.json`: one notice per file, `{format: 1, app:
  str, kind: "stopped"|"at-the-mac"|"night"|"restarted", reason: str, detail: str, time: time}`, written
  atomically by whichever hook or night adds it (no lock needed); sent in name order and deleted
  once Telegram accepted it.
- `<user data dir>/notify/relay.pid`: the running relay's pid; a pid whose process is gone
  counts as no relay.
- `<user data dir>/notify/relay.log` (feature bull-open-starts-the-telegram-relay): the output
  (stdout and stderr) of relays started in the background, appended; each start first adds a line
  "<local time, ISO 8601 to the second> starting the relay". At a start, a log over 1 MB is first
  renamed `relay.log.1` (replacing it). Never holds the token.

### events.jsonl
One JSON object per line: `{time, kind, ...data}`; kinds `status`, `gate_step`, `agent_start`,
`agent_end`, `hook_block`, `pause`, `resume`, `decision`. Data values are str, int, float, bool or
null.

### Gate-pass record (`.bull/passes/<sha>.json`)
`{format: 1, sha, branch: str|null, command: str, time, parts: list[str], scope: "full"|"module"}`.
`scope` (feature faster-gates-for-low-risk-changes): `"module"` when the run tested only one
module's tests, else `"full"`; a record without it reads as `"full"` (format stays 1).

### stack.toml (a stack folder's manifest)
```toml
format = 1
[stack]
name = "python_cli"            # ^[a-z][a-z0-9_]*$, not "_template"
title = "Python CLI tool"
description = "…"
language = "python"
kind = "tool"                  # app | service | tool
maturity = "experimental"      # experimental | verified | test (test: hidden unless `stacks --all`)
source_glob = "*.py"
test_glob = ["test_*.py", "*_test.py"]
# tweak_glob = ["Modules/*/Views/*.swift"]  # optional (feature tweak-flow; python_cli has none)
comment = "#"                  # line-comment prefix for coverage-exempt markers
scaffold = ["src", "tests"]    # folders `stack select` creates (relative to the part folder)
gitignore = [".venv/", "__pycache__/"]
agents = ["skeleton-builder", "test-writer", "code-writer", "reviewer", "coverage-analyst", "journey-test-writer"]
[[stack.requires]]             # tools `doctor`, `stack check` and `stack test` look for
tool = "uv"
hint = "https://docs.astral.sh/uv/getting-started/installation/"
[settings.source_dir]          # the stack's settings: type, default, description
type = "str"
default = "src/myapp"
description = "…"
[settings.test_dir]
type = "str"
default = "tests"
description = "…"
[settings."coverage.exclude"]  # a stack may give defaults for bull's own keys
default = ["*/mocks/*"]
[gates]                         # argv lists; placeholders below; journeys optional
preflight = ["{python}", "{stack_dir}/gates.py", "preflight"]
setup = ["{python}", "{stack_dir}/gates.py", "setup"]
build_test = ["{python}", "{stack_dir}/gates.py", "build-test"]
build_test_fast = ["{python}", "{stack_dir}/gates.py", "build-test-fast", "{module}"]
lint = ["{python}", "{stack_dir}/gates.py", "lint", "{module}"]
rerun_failed = ["{python}", "{stack_dir}/gates.py", "rerun", "{failed_ids}"]
journeys = ["{python}", "{stack_dir}/gates.py", "journeys"]
[run]                           # optional (service stacks)
start = ["…", "{port}"]
ready = ["…", "{port}"]
stop = ["…", "{port}"]
ready_timeout = 30
[interfaces]                    # optional
formats = ["json-schema"]
[commands]                      # optional extra commands for `bull stack run <name>`
prune = ["{python}", "{stack_dir}/gates.py", "prune"]
```
Placeholders: `{python}` (bull's interpreter), `{stack_dir}`, `{app_root}`, `{part_root}`,
`{results}` (the part's results folder, absolute), `{module}`, `{module_src}`, `{module_tests}`,
`{failed_ids}` (expands to one argument per id), `{port}`. Environment for every step:
`BULL_PART`, `BULL_PART_ROOT`, `BULL_APP_ROOT`, `BULL_RESULTS`, `BULL_STACK_DIR`, `BULL_ADOPT_MODE`
(`0`/`1`), `BULL_SCOPE_MODULE` (module or empty), `BULL_SETTINGS` (the part's resolved settings as
JSON), `BULL_URL_<PART>` (journeys only, one per running service part). A step passes on exit 0;
a non-zero exit fails it; each stdout line `bull-fail: <label>` adds a failure label; exit 2 from
`preflight` aborts the whole run.
`tweak_glob` (feature tweak-flow): the stack's look files (views and styles), as patterns relative
to the part's `source_dir`; `*` matches within one path segment, `**` any number of segments (none
included). A stack without it can't be tweaked (`bull tweak start` refuses). A stack that sets it
must list `screen-builder` in `agents`.

A stack folder also holds `readers.py` (Python functions bull imports; may import sibling files
relatively and `bull.Modules.stacks.Contracts`), `rules.md` (`## common`, one `## <agent>` per
entry in `agents`, `## outline`), `setup.md` (steps, then `## For a feature`, and with `detect`
`## For an adoption` and `## Final switch`), `DESIGN.md`, `cases.json`, `fixture/`.

### cases.json (a stack's self-test)
```json
{
  "format": 1,
  "layout": {"app/": "."},
  "settings": {"source_dir": "src/fx", "test_dir": "tests"},
  "cases": [
    {"id": "clean", "run": ["gates", "counter"],
     "expect": {"verdict": "pass", "recorded": true}},
    {"id": "failing-test", "change": {"replace": {"tests/counter/a.test": "fail one\n"}},
     "run": ["gates", "counter"], "expect": {"verdict": "fail", "gate": "tests", "output": "one"},
     "then": {"run": ["gates", "--failed"], "expect": {"verdict": "fail", "ran": 1}}}
  ]
}
```
`layout` maps fixture folders into a fresh app; `change` has `add`/`replace` (path → text) and
`delete` (paths); `run` is a `bull` argument list (gates runs add `--json`); `expect` keys:
`verdict` (`pass`/`fail`), `gate` (the failing gate), `output` (substring of the failure labels or
check items), `recorded` (bool), `ran` (tests run). Required ids: `clean`, `fast`, `no-tests`,
`failing-test` (with `then`), `build-warning`, `lint`, `contract-change`, `uncovered`,
`exemption`, `setup-broken`; plus `journey`, `journey-failing` when `[gates] journeys` is set;
`interface-drift` when `[interfaces]` is set; `run-lifecycle` when `[run]` is set; `adopt-mode`
when `readers.py` defines `detect`.

## Build order
1. foundation (depends on: none)
2. gitrepo (depends on: foundation)
3. events (depends on: foundation)
4. settings (depends on: foundation)
5. formats (depends on: foundation, gitrepo)
6. memo (depends on: foundation)
7. usage (depends on: foundation, settings)
8. stacks (depends on: foundation, settings)
9. parts (depends on: foundation, settings, stacks)
10. status (depends on: foundation, gitrepo, events, settings, memo, parts, usage)
11. features (depends on: foundation, gitrepo, memo, status)
12. coverage (depends on: foundation, stacks)
13. api (depends on: foundation, memo, stacks, parts, status)
14. interfaces (depends on: foundation, settings, memo, stacks, parts, api)
15. adoption (depends on: foundation, gitrepo, settings, memo, stacks, parts, status, features)
16. gates (depends on: foundation, gitrepo, events, settings, memo, stacks, parts, status, coverage, api, interfaces)
17. mergequeue (depends on: foundation, gitrepo, settings, memo, status, features, gates)
18. tweak (depends on: foundation, gitrepo, memo, stacks, parts, status, features)
19. stacktest (depends on: foundation, gitrepo, stacks)
20. stackflow (depends on: foundation, gitrepo, stacks, stacktest)
21. notify (depends on: foundation, settings, status)
22. restart (depends on: foundation, settings, usage, status, notify)
23. night (depends on: foundation, gitrepo, settings, usage, stacks, status, features, mergequeue, notify)
24. hooks (depends on: foundation, gitrepo, events, settings, memo, usage, stacks, parts, status, gates, tweak, night, notify, restart)
25. plugin_text (depends on: foundation)
26. claude_code (depends on: foundation, gitrepo, settings, usage, stacks, hooks, plugin_text, night)
27. appinit (depends on: foundation, gitrepo, settings, formats, stacks, status, adoption, stackflow, claude_code, night)
28. cli (depends on: foundation, gitrepo, events, settings, formats, memo, usage, stacks, parts, status, features, coverage, api, interfaces, adoption, gates, mergequeue, tweak, stacktest, stackflow, night, notify, restart, hooks, plugin_text, claude_code, appinit)
29. stack_fixture (depends on: stacks)
30. stack_python_cli (depends on: stacks)
31. stack_ios (depends on: stacks)
32. stack_react_web (depends on: stacks)

(The four stack modules depend only on `stacks`; they come last because each one's self-test runs
`bull stack test` end to end, which needs the whole command. stack_react_web comes after
stack_python_cli because its self-test's `interface-drift` case puts the interface's provider on
the `python_service` stack.)

## Modules

### foundation
- Purpose: errors, the app's file layout (the one place paths are built), atomic file I/O, the
  process runner and the clock, so everything else is testable with fakes.
- Depends on: none
- Files: Contracts/__init__.py, mocks/__init__.py | layout.py, files.py, runner.py, clock.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class BullError(Exception):
      """An error bull reports to the user: what went wrong and, when known, how to fix it."""

      def __init__(self, message: str, fix: str = "") -> None: ...

      message: str
      fix: str


  class ToolMissing(BullError): ...  # an executable isn't on PATH


  class FileFormatError(BullError): ...  # unreadable JSON/TOML; message names the path


  @dataclass(frozen=True)
  class AppLayout:
      root: Path
      bull_dir: Path
      config_file: Path
      parts_dir: Path
      status_file: Path
      backlog_file: Path
      usage_file: Path
      events_file: Path
      passes_dir: Path
      results_dir: Path
      plugin_dir: Path
      run_dir: Path
      memo_file: Path
      api_dir: Path
      features_dir: Path
      interfaces_dir: Path


  class Layouts(Protocol):
      def at(self, root: Path) -> AppLayout: ...
      def find(self, start: Path) -> AppLayout | None: ...
      def user_config_dir(self) -> Path: ...
      def user_data_dir(self) -> Path: ...
      def machine_local_ignores(self) -> list[str]: ...


  class Files(Protocol):
      def read_text(self, path: Path) -> str | None: ...
      def write_atomic(self, path: Path, text: str) -> None: ...
      def read_json(self, path: Path) -> object | None: ...
      def write_json(self, path: Path, data: object) -> None: ...
      def append_line(self, path: Path, line: str) -> None: ...


  @dataclass(frozen=True)
  class RunResult:
      argv: tuple[str, ...]
      returncode: int
      stdout: str
      stderr: str
      seconds: float


  class Spawned(Protocol):
      pid: int

      def alive(self) -> bool: ...
      def stop(self, grace: float = 5.0) -> None: ...


  class Runner(Protocol):
      def run(
          self,
          argv: Sequence[str],
          cwd: Path,
          env: Mapping[str, str] | None = None,
          timeout: float | None = None,
      ) -> RunResult: ...
      def spawn(
          self,
          argv: Sequence[str],
          cwd: Path,
          env: Mapping[str, str] | None = None,
          log: Path | None = None,
      ) -> Spawned: ...
      def which(self, tool: str) -> Path | None: ...


  class Clock(Protocol):
      def now(self) -> datetime: ...
  ```
- Behavior spec:
  - Layouts.at(root): every path per the **App folder** table (`run_dir` = `.bull/run`); `root`
    resolved to an absolute path.
  - Layouts.find(start): nearest folder at or above `start` holding `.bull/status.json` → its
    layout; none up to the filesystem root → None.
  - user_config_dir: `$XDG_CONFIG_HOME/bull` if set and absolute, else `~/.config/bull`;
    user_data_dir: `$XDG_DATA_HOME/bull`, else `~/.local/share/bull`.
  - machine_local_ignores → the six `.gitignore` lines in **App folder**, in that order.
  - Files.read_text: missing file → None. write_atomic: creates parent folders; writes a temp file
    in the same folder then `os.replace`; an interrupted write never leaves a partial target. The
    temp file is created exclusively under a random name; if the name is taken it retries with a
    new one (up to 100 times, then raises). A new file gets the process umask; an existing file
    keeps its mode.
  - Files.read_json: missing → None; invalid JSON → `FileFormatError` naming the path and line.
    write_json: `indent=2`, `sort_keys=True`, trailing newline, atomic.
  - append_line: appends `line + "\n"`, creating the file and folders.
  - Runner.run: merges `env` over the current environment; captures stdout/stderr as text;
    executable not found → `ToolMissing` naming it; a missing `cwd` is not `ToolMissing` (the
    original not-found error, naming the folder, is raised); timeout → returncode 124 and stderr
    ends with "timed out after <n>s" (the whole process group is killed, so a grandchild holding
    the output can't delay it); never uses a shell.
  - Runner.spawn: starts the process in its own process group, output to `log` (or discarded);
    `stop` sends SIGTERM to the group, waits `grace`, then SIGKILL; `alive` false after stop.
    `stop` is idempotent: on a process that already exited, or a second call, it signals nothing
    (its pid may have been reused). Executable not found, or missing `cwd` → as Runner.run.
  - Runner.which: `shutil.which` → Path or None.
  - Clock.now: timezone-aware UTC.
- Anticipated operations (not built yet): Windows path and process-group handling.
- Reference tests: none (helpers only).
- Contract: see `docs/api/foundation.md` (generated; do not edit by hand)

### gitrepo
- Purpose: every git operation bull needs, through the runner.
- Depends on: foundation
- Files: Contracts/__init__.py, mocks/__init__.py, git.py
- Changes (merge-queue-and-night-run): Contracts/__init__.py, mocks/__init__.py, git.py
- Changes (tweak-flow): Contracts/__init__.py, mocks/__init__.py, git.py
- Contract changes (tweak-flow): `Git` gains `dirty_paths`; `mocks` follows. Existing declarations
  unchanged.
- Changes (park-and-unpark): Contracts/__init__.py, mocks/__init__.py, git.py
- Contract changes (park-and-unpark): `Git` gains `operation_in_progress`, `stash_push`,
  `find_stash` and `stash_pop`; `mocks` follows. Existing declarations unchanged.
- Contract changes (merge-queue-and-night-run): `Git` gains `merge`, `abort_merge`,
  `merge_text`, `fast_forward`, `is_ancestor` and `merge_base`; `mocks` follows. Existing
  declarations unchanged. (Verify) `Git` gains `stage`; `mocks` follows.
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, git.py
- Changes (push-after-merge): Contracts/__init__.py, mocks/__init__.py, git.py
- Contract changes (push-after-merge): new `PushedRef` dataclass; `Git` gains `push_remote`,
  `remotes` and `push`; `mocks` follows. Existing declarations unchanged.
- Contract changes (night-run): new `Worktree` dataclass; `Git` gains `common_dir`, `worktrees`,
  `worktree_add` and `worktree_remove`; `mocks` follows. Existing declarations unchanged
  (`fast_forward` keeps its signature; its behavior for a branch checked out in another worktree is
  new).
- Protocol (draft; lives in `Contracts/`):
  ```python
  class GitError(BullError): ...


  class Git(Protocol):
      def is_repo(self, path: Path) -> bool: ...
      def toplevel(self, path: Path) -> Path | None: ...
      def init(self, path: Path, branch: str) -> None: ...
      def current_branch(self, root: Path) -> str | None: ...
      def head(self, root: Path, ref: str = "HEAD") -> str | None: ...
      def is_clean(self, root: Path) -> bool: ...
      def branch_exists(self, root: Path, name: str) -> bool: ...
      def create_branch(
          self, root: Path, name: str, start: str, switch: bool = True
      ) -> None: ...
      def switch(self, root: Path, name: str) -> None: ...
      def commit_all(self, root: Path, message: str) -> str | None: ...
      def tag(self, root: Path, name: str, ref: str = "HEAD") -> None: ...
      def tags(self, root: Path, pattern: str = "*") -> list[str]: ...
      def changed_paths(self, root: Path, a: str, b: str) -> list[str]: ...
      def show_file(self, root: Path, ref: str, path: str) -> str | None: ...
      def parents(self, root: Path, ref: str) -> list[str]: ...
      def submodules(self, root: Path) -> list[str]: ...
      def active_hooks(self, root: Path) -> list[str]: ...
      # feature merge-queue-and-night-run:
      def merge(self, root: Path, ref: str) -> list[str]: ...
      def abort_merge(self, root: Path) -> None: ...
      def merge_text(
          self, root: Path, base: str, ours: str, theirs: str
      ) -> tuple[str, bool]: ...
      def fast_forward(self, root: Path, branch: str, to: str) -> None: ...
      def is_ancestor(self, root: Path, a: str, b: str) -> bool: ...
      def merge_base(self, root: Path, a: str, b: str) -> str | None: ...
      def stage(self, root: Path, paths: Sequence[str]) -> None: ...  # verify
      def dirty_paths(self, root: Path) -> list[str]: ...  # feature tweak-flow
      # feature park-and-unpark:
      def operation_in_progress(self, root: Path) -> str | None: ...
      def stash_push(self, root: Path, message: str) -> bool: ...
      def find_stash(self, root: Path, message: str) -> str | None: ...
      def stash_pop(self, root: Path, ref: str) -> None: ...
      # feature night-run:
      def common_dir(self, root: Path) -> Path: ...
      def worktrees(self, root: Path) -> list[Worktree]: ...
      def worktree_add(self, root: Path, path: Path, start: str) -> None: ...
      def worktree_remove(self, root: Path, path: Path) -> None: ...
      # feature push-after-merge:
      def remotes(self, root: Path) -> list[str]: ...
      def push_remote(self, root: Path, branch: str) -> str | None: ...
      def push(
          self, root: Path, remote: str, refs: Sequence[str], timeout: float
      ) -> list[PushedRef]: ...


  @dataclass(frozen=True)
  class Worktree:  # feature night-run
      path: Path
      head: str | None
      branch: str | None  # branch None: detached


  @dataclass(frozen=True)
  class PushedRef:  # feature push-after-merge
      ref: str  # as given, e.g. "refs/heads/main"
      status: str  # "new" | "updated" | "up-to-date" | "rejected"
      detail: str  # git's reason for a rejection, else ""
  ```
- Behavior spec:
  - head: full sha; unknown ref → None. current_branch: detached HEAD → None.
  - is_clean: false with staged, unstaged or untracked (not ignored) changes; ignored files don't
    count.
  - commit_all: stages everything (`git add -A`) and commits; nothing to commit → None. (Feature
    merge-queue-and-night-run, verify) With a merge in progress it always commits, concluding the
    merge as a merge commit even when the merged tree equals HEAD.
  - tag on an existing tag name → `GitError` naming it. tags(pattern) sorted.
  - changed_paths(a, b): paths that differ between two commits (`--name-only`), sorted.
  - show_file: content of `path` at `ref`; missing → None.
  - parents(ref): parent shas in order (two for a merge commit).
  - active_hooks: names of executable files in the repo's hooks folder not ending `.sample`.
  - (Feature merge-queue-and-night-run) merge(ref): `git merge --no-ff --no-commit <ref>` into the
    current branch; returns the paths git left conflicted (unmerged), sorted, `[]` when it merged
    cleanly; either way the merge stays in progress and `commit_all` concludes it as a merge
    commit. A ref already contained in HEAD → `GitError` "already merged". abort_merge: `git merge
    --abort`; no merge in progress → no-op.
  - merge_text(base, ours, theirs): a three-way merge of three texts (`git merge-file -p` on
    temporary files outside the repo, labels `ours`/`base`/`theirs`) → (merged text, True when
    clean); on a conflict the text carries git's conflict markers and the flag is False.
  - fast_forward(branch, to): moves `branch` to the commit `to` names, only when the branch's head
    is an ancestor of it (else `GitError` "not a fast-forward", nothing moved); works whether or not
    `branch` is checked out (checked out: `git merge --ff-only`, so the working tree follows).
    Never a reset or a forced move.
    A `branch` that doesn't exist or a `to` that doesn't resolve → `GitError` ("no branch …" /
    "unknown ref …"), checked before anything moves. (auto-approved, defensive)
  - is_ancestor(a, b): `git merge-base --is-ancestor`; an unknown ref → `GitError`.
    merge_base(a, b): the merge base's sha; none → None.
  - (Verify) stage(paths): `git add -- <paths>`, which also marks a conflicted path resolved
    during a merge; an empty list → no-op.
  - (Feature tweak-flow) dirty_paths: the paths `is_clean` looks at (staged, unstaged and untracked,
    not ignored; `git status --porcelain=v1 -z --untracked-files=all`), relative to the root, POSIX,
    sorted, without duplicates; a rename lists both paths. Clean → `[]`.
  - (Feature park-and-unpark) operation_in_progress: `"merge"` when `MERGE_HEAD` exists, `"rebase"`
    when a `rebase-merge` or `rebase-apply` folder exists, `"cherry-pick"` / `"revert"` for
    `CHERRY_PICK_HEAD` / `REVERT_HEAD`, else None (the files looked up in the repo's git folder,
    `git rev-parse --git-path`). Output with a line count other than the markers asked for →
    `GitError` "… gave unexpected output". (auto-approved, defensive)
  - (Feature park-and-unpark) stash_push(message): `git stash push --include-untracked -m
    <message>`: staged, unstaged and untracked (not ignored) changes are stashed and the tree is left
    clean; returns True, or False (no stash made) when the tree was already clean. find_stash(message):
    the ref (`stash@{n}`) of the newest stash entry whose message is exactly `message` (git shows it
    as `On <branch>: <message>`), or None. stash_pop(ref): `git stash pop --index <ref>`; when it
    fails (it doesn't apply, a file it would write is in the way, an unknown ref) → `GitError` and
    the entry stays in the stash list.
  - (Feature night-run) common_dir: the folder git shares between a repo and its worktrees (`git
    rev-parse --git-common-dir`, made absolute); git printing nothing → `GitError` "… gave unexpected output". (auto-approved, defensive) worktrees: `git worktree list --porcelain`, the
    main folder first; `branch` without `refs/heads/`. worktree_add(path, start): `git worktree add
    --detach <path> <start>`; a `path` that exists → `GitError` before anything runs.
    worktree_remove(path): `git worktree remove <path>` (never `--force`: a worktree with changes →
    `GitError`, nothing removed), then `git worktree prune`; a path git doesn't list → no-op.
  - (Feature night-run) fast_forward(branch, to) when `branch` is checked out in another worktree
    of the repo (as `worktrees` lists it): `git merge --ff-only <to>` run in that worktree's folder,
    so its files follow; that folder not clean → `GitError` "<branch> is checked out with changes
    in <path>", nothing moved. Not checked out anywhere: the ref moves as before.
  - (Feature push-after-merge) remotes: `git remote`, sorted. push_remote(branch): the value of
    `branch.<branch>.remote` when it is set (`.` → None), as it is: a remote name or a URL, listed
    in `remotes` or not (a name git doesn't know makes the push fail with git's message); unset →
    `origin` when it exists, else None.
    push(remote, refs, timeout): `git push --porcelain --atomic <remote> <ref>:<ref>…` for each ref (full
    names, `refs/heads/…` or `refs/tags/…`; never `--force`, never a `+` refspec), with
    `GIT_TERMINAL_PROMPT=0` and, unless the environment already sets `GIT_SSH_COMMAND` or
    `GIT_SSH` or the repo's config sets `core.sshCommand` (`git config --get core.sshCommand`;
    exit 1 means unset, any other failure → `GitError`), `GIT_SSH_COMMAND="ssh -o BatchMode=yes"`, so a push that would ask for a password or a key's
    passphrase fails instead of waiting; run with `timeout` seconds. `--atomic`: the remote takes
    every ref or none, so one rejected ref leaves every other ref rejected too (git's reason
    "atomic push failed"); a remote without atomic support fails the push with no ref lines. Returns one `PushedRef` per
    ref line of the porcelain output, in git's order: flag `*` → `new`, ` `/`+` → `updated`, `=` →
    `up-to-date`, `!` → `rejected` with git's reason (`detail`). A rejection is returned, not
    raised. A rejected ref line with no parenthesised reason → `rejected`, `detail` = the summary
    text, or "rejected" when the summary is empty. (auto-approved, defensive) Git failing with no ref lines (no network, authentication, an unknown remote) →
    `GitError` with git's stderr; the timeout → `GitError` "push to <remote> timed out after
    <n>s". An empty `refs` → `[]`, nothing run.
  - Any failing git command → `GitError` with git's stderr (first lines) and the command.
- Reference tests: none.
- Contract: see `docs/api/gitrepo.md` (generated; do not edit by hand)

### events
- Purpose: the machine-local, append-only event log (`.bull/events.jsonl`).
- Depends on: foundation
- Files: Contracts/__init__.py, mocks/__init__.py, event_log.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  EventValue = str | int | float | bool | None


  class EventKind(Enum):
      STATUS = "status"
      GATE_STEP = "gate_step"
      AGENT_START = "agent_start"
      AGENT_END = "agent_end"
      HOOK_BLOCK = "hook_block"
      PAUSE = "pause"
      RESUME = "resume"
      DECISION = "decision"


  @dataclass(frozen=True)
  class Event:
      time: datetime
      kind: EventKind
      data: Mapping[str, EventValue]


  class EventLog(Protocol):
      def append(self, kind: EventKind, **data: EventValue) -> None: ...
      def read(self) -> list[Event]: ...
  ```
- Behavior spec:
  - append: one JSON line `{"time", "kind", ...data}`; `time` from the clock.
  - append when the file can't be written: one warning on stderr per process, never raises.
  - read: events in file order; blank or unparseable lines skipped (not JSON, not an object, missing
    or invalid `time`/`kind`, or a data value that isn't str/int/float/bool/null); missing file → `[]`.
- Anticipated operations (not built yet): time report queries.
- Reference tests: none.
- Contract: see `docs/api/events.md` (generated; do not edit by hand)

### settings
- Purpose: layered, validated TOML settings with an extensible schema; `bull config show/set`.
- Depends on: foundation
- Files: Contracts/__init__.py, mocks/__init__.py | schema.py, toml_edit.py | loader.py, settings.py, cli.py
- Changes (accept-tests-for-defensive-error): schema.py
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, schema.py, loader.py, settings.py
- Changes (push-after-merge): schema.py
- Changes (auto-resume-after-usage-pause): schema.py
- Contract changes (night-run): `Layer` gains a last member `ENV = "environment"`. Existing
  declarations unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  SettingValue = int | bool | str | tuple[str, ...]


  class SettingType(Enum):
      INT = "int"
      BOOL = "bool"
      STR = "str"
      CHOICE = "choice"
      STR_LIST = "list"


  class Layer(Enum):
      BULL = "bull default"
      STACK = "stack"
      USER = "user"
      APP = "app"
      PART = "part"
      ENV = "environment"  # feature night-run: `BULL_BASE_BRANCH` only


  @dataclass(frozen=True)
  class Setting:
      key: str
      type: SettingType
      default: SettingValue | None
      description: str
      choices: tuple[str, ...] = ()
      minimum: int | None = None
      maximum: int | None = None
      layers: frozenset[Layer] = frozenset(Layer)


  @dataclass(frozen=True)
  class Resolved:
      key: str
      value: SettingValue
      layer: Layer
      source: Path | None


  @dataclass(frozen=True)
  class ConfigProblem:
      file: Path
      line: int
      key: str
      message: str


  class ConfigError(BullError):
      problems: list[ConfigProblem]


  @dataclass(frozen=True)
  class StackLayer:
      """A stack's own settings (schema) and its defaults for any key."""

      schema: tuple[Setting, ...]
      values: Mapping[str, SettingValue]


  class Settings(Protocol):
      def schema(self) -> list[Setting]: ...
      def get(self, key: str, part: str | None = None) -> SettingValue: ...
      def show(self, part: str | None = None) -> list[Resolved]: ...
      def set(
          self, key: str, raw: str, layer: Layer = Layer.APP, part: str | None = None
      ) -> Resolved: ...


  class SettingsLoader(Protocol):
      def load(
          self, app: AppLayout | None, stack_layer: Callable[[str], StackLayer]
      ) -> Settings: ...
  ```
- Behavior spec:
  - schema: bull's keys per the **config.toml** table, plus each loaded stack's `[settings]`.
    `coverage.auto_approve_defensive` (bool, default true, user and app layers) has the
    description "Coverage triage auto-approves defensive error handling (logged, listed at
    acceptance)"; it is read by the orchestrator through `bull config show`, not by bull's code.
  - (Feature night-run) schema: `night.hour` (int 0–23, default 1, user layer only; "Hour the
    night run starts (launchd job, machine-wide)"), `night.stop_at` (int 0–23, default 6, user and
    app; "No new night work starts at or after this hour"), `night.max_fixes` (int ≥ 0, default 3,
    user and app; "Failed branches the night session may fix per app"), `night.after_merge` (str,
    no default, app layer only; "Command run once after a night moved the trunk"). A layer may not
    set `night.hour` outside the user file (the existing layer problem).
  - (Feature auto-resume-after-usage-pause) schema: `usage.auto_resume` (bool, default true, user
    and app; "Restart the session by itself after a usage pause"), `usage.resume_delay_minutes`
    (int 0–60, default 1, user and app; "Minutes after the usage reset before the restart"),
    `session.auto_restart` (bool, default true, user and app; "Restart the session at each
    boundary the orchestrator hands off at").
  - (Feature push-after-merge) schema: `push.enabled` (bool, default false, user and app; "Push the
    trunk and its accepted tags after a queue or night run moved it").
  - (Feature night-run) load: when the environment variable `BULL_BASE_BRANCH` is set and not empty,
    `get("base_branch")` returns it and `show` lists it with layer `ENV` (source None), above every
    file; it is not a file layer: `set` never writes it and no file may name it. Other keys ignore
    the environment.
  - load: reads user, app and part files; the stack named by `stack` in the app file (one-part) or
    each part file supplies the stack layer through `stack_layer`; any problem in any file → one
    `ConfigError` listing every problem (file, line, key, message).
  - Unknown key in a file → problem "unknown setting `<key>`" with its line (line found by scanning
    the file for the key's assignment or its table; 0 if not found).
  - A value of the wrong type or out of range → problem naming the expected type, range or choices.
  - A key set in a layer it isn't allowed in (e.g. `stack` in the user file) → problem.
  - Missing `format` in an app or part file → problem; `format` handled by `formats`, not a setting.
  - get(key, part): the last layer that sets it wins; part layer only when `part` given (one-part
    app: the implicit part `app` reads the app file); unknown key → `BullError`.
  - show(part): every schema key with its value and the layer it came from, sorted by key.
  - set(key, raw, layer): parses `raw` by type (`int`, `true/false`, list as comma-separated), validates
    (`max_attempts many` → "max_attempts must be an integer ≥ 1"), writes the file for that layer
    (user / app / `parts/<part>.toml`), creating it with `format = 1` if missing. The edit keeps
    other lines and comments: replaces the key's existing line, else appends `key = value` as a
    dotted key; TOML strings and lists quoted correctly.
  - cli: `config show [--part p] [--json]` prints `key = value (layer)` lines; `config set <key>
    <value> [--user | --part p]` prints the resolved line.
- Anticipated operations (not built yet): settings page; per-part overrides of user keys.
- Reference tests: v1-tests/test_config.py::test_layers_pipeline_stack_app; v1-tests/test_parts.py::test_gates_read_the_part_file
- Contract: see `docs/api/settings.md` (generated; do not edit by hand)

### formats
- Purpose: `format` versions of the app's files and `bull migrate`.
- Depends on: foundation, gitrepo
- Files: Contracts/__init__.py, mocks/__init__.py, formats.py, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class FormatTooOld(BullError): ...


  class FormatTooNew(BullError): ...


  @dataclass(frozen=True)
  class FileFormat:
      path: Path
      found: int | None
      current: int


  class Migration(Protocol):
      source: int  # migrates files from `source` to `source + 1`

      def apply(self, app: AppLayout) -> list[Path]: ...


  class Formats(Protocol):
      def current(self) -> int: ...
      def inspect(self, app: AppLayout) -> list[FileFormat]: ...
      def check(self, app: AppLayout) -> None: ...
      def migrate(self, app: AppLayout) -> list[Path]: ...
  ```
- Behavior spec:
  - current(): 1 in v2.0.
  - inspect: `format` of `status.json`, `backlog.json`, `config.toml`, each `parts/*.toml`
    (missing files skipped; a file without `format` → found None).
  - check: any file newer → `FormatTooNew` "this app's files are format N; this bull reads format
    C: upgrade bull" (fix: `uv tool upgrade <package>`); else any older or None →
    `FormatTooOld` "this app's files are format N; run `bull migrate`".
  - migrate: newer → `FormatTooNew`; all current → returns `[]` and prints "already format C";
    otherwise applies the registered migrations in order from the oldest found format, each
    returning the files it changed, then commits `chore: migrate bull files to format C` and
    returns the paths. A missing migration step → `BullError` naming it. Migrations are
    constructor-injected (empty registry in v2.0).
- Reference tests: none.
- Contract: see `docs/api/formats.md` (generated; do not edit by hand)

### memo
- Purpose: parse the memo (`docs/outline.md`), report its problems, and hold the memo and backlog
  templates.
- Depends on: foundation
- Files: Contracts/__init__.py, mocks/__init__.py | parser.py, problems.py | templates.py, templates/outline.md, templates/backlog.md, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class ModuleEntry:
      name: str
      line: int
      part: str | None
      depends: tuple[str, ...]
      units: tuple[tuple[str, ...], ...]
      legacy_files: tuple[str, ...]
      legacy_tests: tuple[str, ...]
      callers: tuple[str, ...]
      reference_tests: tuple[str, ...]
      changes: Mapping[str, tuple[str, ...]]  # slug → files
      contract_changes: Mapping[str, str]  # slug → description


  @dataclass(frozen=True)
  class BuildEntry:
      name: str
      depends: tuple[str, ...]
      line: int


  @dataclass(frozen=True)
  class Journey:
      number: int
      title: str
      part: str | None


  @dataclass(frozen=True)
  class SideRef:
      part: str
      module: str


  @dataclass(frozen=True)
  class InterfaceEntry:
      name: str
      file: str
      format: str
      provider: SideRef
      consumers: tuple[SideRef, ...]
      contract_changes: Mapping[str, str]


  @dataclass(frozen=True)
  class LegacySection:
      app_shell: tuple[str, ...]
      app_shell_tests: tuple[str, ...]
      legacy_folders: tuple[str, ...]
      renames: Mapping[str, str]


  @dataclass(frozen=True)
  class Memo:
      build_order: tuple[BuildEntry, ...]
      modules: tuple[ModuleEntry, ...]
      journeys: tuple[Journey, ...]
      interfaces: tuple[InterfaceEntry, ...]
      parts: tuple[str, ...]
      unmapped_reference_tests: tuple[str, ...]
      legacy: LegacySection | None
      parse_problems: tuple[
          MemoProblem, ...
      ] = ()  # found while parsing (e.g. duplicate sections)


  @dataclass(frozen=True)
  class MemoProblem:
      line: int
      message: str


  class MemoReader(Protocol):
      def parse(self, text: str) -> Memo: ...
      def section_items(self, text: str, heading: str) -> list[str]: ...
      def problems(
          self, memo: Memo, known_parts: Sequence[str], max_files: int
      ) -> list[MemoProblem]: ...


  class Templates(Protocol):
      def names(self) -> list[str]: ...
      def text(self, name: str) -> str: ...
  ```
- Behavior spec:
  - parse `## Build order`: lines `<n>. <Name> (depends on: none | A, B)`.
  - parse `## Modules`: each `### <Name>` block's `- Key: value` lines: `Part`, `Depends on`
    (`none` → empty), `Files` (units split on `|`, files on `,`, trimmed, empty entries dropped),
    `Legacy files`, `Legacy tests`, `Callers to repoint`, `Reference tests` (comma-separated;
    `none` → empty, also when followed by `.` or a parenthesized note, e.g. `none (helpers only).`), `Changes (<slug>)`, `Contract changes (<slug>)`. Fenced code blocks inside a
    block are skipped. Lines keep their 1-based line numbers.
  - parse `## User journeys`: `<n>. **<Title>** — …` with an optional indented `- Part: <p>`.
  - parse `## Interfaces`: `### <Name>` blocks with `- File: <path> (<format>)`, `- Provider:
    <part> / <Module>`, `- Consumers: <part> / <Module>, …`, `- Contract changes (<slug>): …`.
  - parse `## Constraints`: `- Parts: a (stack), b (stack)` → parts; absent → `()`.
  - parse `## Unmapped reference tests` and `## Legacy code` (`App shell:`, `App shell tests:`,
    `Legacy folders:`, `Renames: A → LegacyA, …`; other lines, including slugged keys such as
    `Changes (<slug>)`, are ignored); a missing section → empty / None.
  - A `## <heading>` that appears twice: the first section wins; the second is recorded in
    `parse_problems` as "duplicate section `## <heading>`" on its line.
  - An interface side without `/` parses as an empty part; a `- File:` without `(<format>)` parses as
    an empty format.
  - section_items(text, heading): top-level `- ` items under `## <heading>` (heading matched ignoring case; text after `- `,
    continuation lines joined); missing heading → `[]`.
  - problems, each with its line: module in build order without a `###` block or the reverse;
    duplicate module names (case-insensitive); a dependency that is unknown, not earlier in the
    build order, or (module block's `Depends on`) different from the build order line; a module
    without `Files`; a unit with more than `max_files` files; with parts: a module or journey part
    not in `known_parts`, a module without `Part` when there are several parts, a dependency on a
    module of another part ("`web / Import` depends on `cli / Export` in another part; use an
    interface"); an interface side naming an unknown module or part, or written without `<part> / ` ("`<Module>`
    needs `<part> / <Module>`"); an interface `File` without `(<format>)`; `Changes (<slug>)` naming a
    file not in the module's `Files`; every entry of `memo.parse_problems`. Interface problems use line
    0 (InterfaceEntry carries no line).
  - Templates: names `outline`, `backlog`; text returns the file; unknown name → `BullError` listing
    names. The outline template documents every line format above (stack-neutral wording).
  - cli: `bull template <name>` prints the template.
- Reference tests: v1-tests/test_parts.py::test_memo_part_problems; v1-tests/test_cli_misc.py::test_sections_and_lists
- Contract: see `docs/api/memo.md` (generated; do not edit by hand)

### usage
- Purpose: record plan usage samples and decide OK / PAUSE / UNKNOWN.
- Depends on: foundation, settings
- Files: Contracts/__init__.py, mocks/__init__.py, usage.py
- Changes (context-use-in-the-status-line): Contracts/__init__.py, usage.py
- Contract changes (context-use-in-the-status-line): `UsageSample` gains a last field
  `context: float | None = None` (the session's context-window use, 0–100).
- Protocol (draft; lives in `Contracts/`):
  ```python
  class UsageVerdict(Enum):
      OK = "OK"
      PAUSE = "PAUSE"
      UNKNOWN = "UNKNOWN"


  @dataclass(frozen=True)
  class UsageSample:
      time: datetime
      five_hour: float | None
      weekly: float | None
      five_hour_resets: datetime | None
      weekly_resets: datetime | None
      context: float | None = None


  @dataclass(frozen=True)
  class UsageCheck:
      verdict: UsageVerdict
      reason: str
      resets_at: datetime | None


  class Usage(Protocol):
      def record(self, sample: UsageSample) -> None: ...
      def latest(self) -> UsageSample | None: ...
      def check(self) -> UsageCheck: ...
  ```
- Behavior spec:
  - record: writes `usage.json` (format 1) atomically, `context` included.
  - latest: missing or unreadable file → None. A file without a `context` key (written before the
    field existed), or with an unreadable one, → `context` None.
  - check: no sample, or both percentages None → UNKNOWN "no usage data yet" (`context` is
    ignored). A window whose reset time has passed counts as 0%. 5-hour ≥ `usage.pause_5h` → PAUSE "5-hour usage 92% ≥ 85%",
    `resets_at` = its reset; else weekly ≥ `usage.pause_weekly` → PAUSE likewise; else OK with both
    percentages in `reason`.
- Reference tests: none.
- Contract: see `docs/api/usage.md` (generated; do not edit by hand)

### stacks
- Purpose: find, load and validate stacks (built-in and installed), load their readers, and the
  per-app stack commands (select, rules, setup, check, run, install).
- Depends on: foundation, settings
- Files: Contracts/__init__.py, mocks/__init__.py | manifest.py, loader.py, registry.py | select.py, docs.py, cli.py
- Changes (tweak-flow): Contracts/__init__.py, mocks/__init__.py, manifest.py
- Contract changes (tweak-flow): `StackManifest` gains a last field `tweak_glob: tuple[str, ...] =
  ()`; `mocks` follows. Existing declarations unchanged.
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, manifest.py, select.py
- Contract changes (night-run): `GateCommands` gains a last field `prepare: tuple[str, ...] | None
  = None`; `StackOps` gains `prepare_checkout(app, part=None)`; `mocks` follows. Existing
  declarations unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class StackKind(Enum):
      APP = "app"
      SERVICE = "service"
      TOOL = "tool"


  class Maturity(Enum):
      EXPERIMENTAL = "experimental"
      VERIFIED = "verified"
      TEST = "test"


  class IssueLevel(Enum):
      BLOCK = "block"
      FIX = "fix"
      NOTE = "note"


  class Role(Enum):
      PROVIDER = "provider"
      CONSUMER = "consumer"


  class StackError(BullError): ...


  @dataclass(frozen=True)
  class Requirement:
      tool: str
      hint: str


  @dataclass(frozen=True)
  class GateCommands:
      preflight: tuple[str, ...]
      setup: tuple[str, ...]
      build_test: tuple[str, ...]
      build_test_fast: tuple[str, ...]
      lint: tuple[str, ...]
      rerun_failed: tuple[str, ...]
      journeys: tuple[str, ...] | None
      prepare: tuple[str, ...] | None = (
          None  # feature night-run: readies a fresh checkout
      )


  @dataclass(frozen=True)
  class RunCommands:
      start: tuple[str, ...]
      ready: tuple[str, ...]
      stop: tuple[str, ...]
      ready_timeout: float


  @dataclass(frozen=True)
  class StackManifest:
      name: str
      title: str
      description: str
      language: str
      kind: StackKind
      maturity: Maturity
      source_glob: str
      test_glob: tuple[str, ...]
      comment: str
      scaffold: tuple[str, ...]
      gitignore: tuple[str, ...]
      agents: tuple[str, ...]
      requires: tuple[Requirement, ...]
      settings: StackLayer
      gates: GateCommands
      run: RunCommands | None
      interface_formats: tuple[str, ...]
      commands: Mapping[str, tuple[str, ...]]
      tweak_glob: tuple[
          str, ...
      ] = ()  # feature tweak-flow: look files, relative to source_dir


  @dataclass(frozen=True)
  class CheckItem:
      ok: bool
      item: str
      fix: str


  @dataclass(frozen=True)
  class TestRun:
      count: int
      failed: tuple[str, ...]


  @dataclass(frozen=True)
  class CoverageData:
      uncovered: Mapping[Path, tuple[int, ...]]
      no_data: tuple[Path, ...]


  @dataclass(frozen=True)
  class Issue:
      level: IssueLevel
      item: str
      fix: str


  @dataclass(frozen=True)
  class Detection:
      confidence: float
      summary: str
      settings: Mapping[str, str]
      issues: tuple[Issue, ...]


  class StackReaders(Protocol):
      """Functions every stack's readers.py defines."""

      def contract_declarations(self, path: Path) -> list[str]: ...
      def test_results(self, results: Path) -> TestRun | None: ...
      def uncovered(
          self, part_root: Path, sources: Sequence[Path], results: Path
      ) -> CoverageData: ...
      def check(
          self, part_root: Path, settings: Mapping[str, SettingValue], adopting: bool
      ) -> list[CheckItem]: ...


  @dataclass(frozen=True)
  class OptionalReaders:
      detect: Callable[[Path], Detection] | None
      inventory: Callable[[Path, Mapping[str, SettingValue]], str] | None
      legacy_declarations: Callable[[Path], list[str]] | None
      interface_check: (
          Callable[
              [Path, Mapping[str, SettingValue], Path, str, Role, str], list[CheckItem]
          ]
          | None
      )


  @dataclass(frozen=True)
  class Stack:
      manifest: StackManifest
      home: Path
      builtin: bool
      readers: StackReaders
      optional: OptionalReaders


  class StackRegistry(Protocol):
      def all(self, include_test: bool = False) -> list[Stack]: ...
      def get(self, name: str) -> Stack: ...
      def load_path(self, path: Path) -> Stack: ...
      def install(self, path: Path) -> Stack: ...


  class StackOps(Protocol):
      def select(self, app: AppLayout, name: str) -> None: ...
      def rules(self, stack: Stack, agent: str) -> str: ...
      def setup_guide(self, stack: Stack, section: str | None = None) -> str: ...
      def check(self, app: AppLayout, part: str | None = None) -> list[CheckItem]: ...
      def run_command(
          self, app: AppLayout, command: str, part: str | None = None
      ) -> int: ...
      def prepare_checkout(
          self, app: AppLayout, part: str | None = None
      ) -> list[CheckItem]: ...  # night-run
  ```
- Behavior spec:
  - manifest: parses `stack.toml` per **Data models**; missing required key, bad enum value, a
    `TODO` placeholder, `[run]` without `start/ready/stop`, `name` not matching the folder or not a
    valid name, `_template`, missing `source_dir`/`test_dir` settings, or `agents` missing a
    required agent (skeleton-builder, test-writer, code-writer, reviewer, coverage-analyst; plus
    journey-test-writer when `journeys` is set; surveyor when `detect` exists) → `StackError`
    listing every problem.
  - (Feature tweak-flow) manifest: optional `tweak_glob`, a list of strings (missing → `()`). A
    value that isn't a list of non-empty strings, a pattern that is absolute, has a `..` segment
    or a backslash, or a non-empty `tweak_glob` without `screen-builder` in `agents` → a problem in
    the same `StackError` list.
  - loader: imports the folder's `readers.py` as a package `bull_stack_<name>` so it can import
    siblings; missing a required function → `StackError` naming it; optional functions absent →
    None in `OptionalReaders`.
  - registry.all: built-in stacks (folders with `stack.toml` under the built-in roots given to the
    constructor) plus installed ones (`<user_data_dir>/stacks/<name>/`), sorted by name; `test`
    maturity only with `include_test`. Stack folders listed in the environment variable
    `BULL_EXTRA_STACKS` (`os.pathsep`-separated, set by `stack test` for its child runs) are added
    too (each entry is a stack folder; entries without `stack.toml` are skipped); on a name clash
    a built-in wins over an extra one, and an extra one over an installed one. get(unknown) → `StackError` listing known names.
  - install(path): loads and validates the folder; name of a built-in → refused; copies it to
    `<user_data_dir>/stacks/<name>/` (replacing an earlier install of the same name); returns it.
    (`stack install` in the CLI also runs `stack test --static` first; see stacktest.)
  - select(app, name): one-part app only (with parts → `StackError` "use `bull part add`"); writes
    `stack` and the stack's `source_dir`/`test_dir` defaults into `config.toml`, merges the stack's
    `gitignore` lines into `.gitignore` (no duplicates), creates its `scaffold` folders; a
    `config.toml` it cannot edit safely (invalid TOML, or a key set in a form a line edit can't
    change) → `StackError` and nothing written.
  - rules(stack, agent): `## common` plus `## <agent>` from `rules.md` (heading match
    case-insensitive; no `## common` → the agent's section alone; `common` → that section once); `outline` → `## outline` only; agent not in the file → `StackError`.
  - setup_guide: whole `setup.md`, or one `## <section>`.
  - check(app, part): the stack's `check` for that part's folder and settings, `adopting` true while
    an adoption is active (read from `status.json`), plus bull's own items: each `requires` tool on
    PATH, source and test folders exist.
  - run_command: runs a `[commands]` entry with placeholders and environment as for gate steps;
    unknown → `StackError` listing the commands.
  - (Feature night-run) manifest: optional `[gates] prepare`, an argv list like the other steps
    (missing → None): what a fresh checkout of the app needs before its gates can run (installing
    packages, for example); a stack whose gates ready themselves leaves it out.
  - (Feature night-run) prepare_checkout(app, part): for each part (or the one named), the part's
    stack `prepare` run in the part folder with placeholders and environment as for gate steps (no
    module: `{module}` empty) → one `CheckItem` per part: `item` "prepare <part> (<stack>)", ok on
    exit 0, else not ok with `fix` = the step's last 20 output lines. A stack without `prepare` →
    an ok item "nothing to prepare". Never raises for a failing step: a step whose program isn't
    installed (the runner's `ToolMissing`) is a not-ok item too, with `fix` naming the program.
  - cli: `bull stacks [--all] [--json]` lists name, kind, maturity, title (and "installed"); `stack
    select|rules|setup|check|run|install` as above; `check` exits 1 if any item fails, printing
    `✗ item — fix` lines; `check` without `--part` in an app with part files checks every part,
    each under a `part <name> (<stack>)` heading, and exits 1 if any part has a failing item; any
    `--part` naming a part the app doesn't have → `StackError` naming the known parts.
- Anticipated operations (not built yet): installing from a package name; `stack uninstall`.
- Reference tests: v1-tests/test_stack_new.py::test_template_is_not_a_stack; v1-tests/test_parts.py::test_stack_commands_take_part
- Contract: see `docs/api/stacks.md` (generated; do not edit by hand)

### parts
- Purpose: an app's parts (folder + stack each), the implicit one-part case, and part checks.
- Depends on: foundation, settings, stacks
- Files: Contracts/__init__.py, mocks/__init__.py | parts.py, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class Part:
      name: str
      stack: str
      dir: str
      root: Path
      source_dir: Path
      test_dir: Path


  class Parts(Protocol):
      def all(self, app: AppLayout) -> list[Part]: ...
      def get(self, app: AppLayout, name: str | None = None) -> Part: ...
      def add(
          self, app: AppLayout, name: str, stack: str, dir: str | None = None
      ) -> Part: ...
      def check(self, app: AppLayout) -> list[str]: ...
      def module_src(self, part: Part, module: str) -> Path: ...
      def module_tests(self, part: Part, module: str) -> Path: ...
      def is_test_path(self, app: AppLayout, path: Path) -> bool: ...
  ```
- Behavior spec:
  - all: one file per part in `.bull/parts/`, sorted; none and a `stack` in `config.toml` → one
    implicit part `app`, dir `.`; neither → `[]`.
  - get(None): the only part; several → `BullError` "say which part: a, b".
  - add: name must match `^[a-z][a-z0-9_]*$` and be new; stack must exist; `dir` defaults to the
    name, must be relative, inside the app, and not overlap another part (a root part `.` is
    allowed when its source and test folders don't contain the other part's folder); on an app
    with the implicit part, first moves `stack` and the stack keys from `config.toml` into
    `parts/app.toml`; writes `parts/<name>.toml` (`format`, `stack`, `dir`, stack defaults),
    merges the stack's gitignore lines prefixed with the folder (comments and blank lines kept
    as they are), creates its scaffold folders; `dir` may not be or lie inside bull's own app
    folders (`.bull`, `.git`, `docs`, `interfaces`). A one-part app never gets a `.bull/parts/`
    folder until `part add`.
  - check: overlapping folders, unknown stacks, missing folders → one message each.
  - module_src: `<root>/<source_dir>/Modules/<module>`; module_tests: `<root>/<test_dir>/<module>`.
  - is_test_path: inside any part's test folder, or matching any part's stack `test_glob`.
  - cli: `part add|list [--json]|check` (check prints each problem and exits 1, or prints `no problems`).
- Reference tests: v1-tests/test_parts.py::test_implicit_part, test_add_moves_the_implicit_part, test_existing_modules_still_resolve_after_the_move, test_rejects_bad_names_and_folders, test_check, test_stack_select_refused_once_parts_exist, test_anchored_patterns_move_under_the_part
- Contract: see `docs/api/parts.md` (generated; do not edit by hand)

### status
- Purpose: the pipeline state in `.bull/status.json`: stages and checkpoints (for the app, the
  active feature or the adoption), modules and units, attempts, pause, approval waits, the
  progress gauge, branch and tag names, and the next step.
- Depends on: foundation, gitrepo, events, settings, memo, parts, usage
- Files: Contracts/__init__.py, mocks/__init__.py | model.py, store.py, refs.py | transitions.py, modules.py, next_step.py | summary.py, cli.py | session.py
- Changes (module-tag-and-branch-share-a-name): summary.py
- Changes (auto-resume-after-usage-pause): cli.py
- Changes (gui): Contracts/__init__.py, mocks/__init__.py, summary.py, cli.py
- Changes (merge-queue-and-night-run): Contracts/__init__.py, mocks/__init__.py, store.py, transitions.py
- Contract changes (merge-queue-and-night-run): `StatusStore` gains `resume_feature(slug)`; `mocks`
  follows. Existing declarations unchanged.
- Changes (reopen-finished-units): Contracts/__init__.py, mocks/__init__.py, store.py, refs.py, transitions.py, modules.py, next_step.py, summary.py, cli.py
- Contract changes (reopen-finished-units): `StatusStore` gains `reopen_unit(module, number,
  reason)`; `StatusStore.resume_feature` gains a last parameter `track: Track | None = None`;
  `Refs` gains `fix_branch(module)` and `work_branch(module)`. `mocks` follows. Existing
  declarations otherwise unchanged.
- Changes (tweak-flow): Contracts/__init__.py, mocks/__init__.py, model.py, store.py, transitions.py, next_step.py, modules.py
- Contract changes (tweak-flow): new `TweakRound` and `Tweak` dataclasses; `Status` gains a last
  field `tweak: Tweak | None = None`; `ActiveFeature` gains a last field `standalone_tweak: bool =
  False`; `StatusStore.start_feature` gains a last parameter `tweak: bool = False`; `StatusStore`
  gains `open_tweak`, `set_rounds` and `close_tweak`; `mocks` follows. Existing declarations
  otherwise unchanged.
- Changes (park-and-unpark): Contracts/__init__.py, mocks/__init__.py, model.py, store.py, transitions.py, next_step.py, summary.py
- Contract changes (park-and-unpark): new `Parked` dataclass; `Status` gains a last field `parked:
  Parked | None = None`; `StatusStore` gains `park_feature(feature, branch, stash)` and
  `unpark_feature()`; `mocks` follows. Existing declarations unchanged.
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, store.py, transitions.py, summary.py
- Contract changes (night-run): `StatusStore` gains `set_aside_feature()` and
  `restore_feature(feature)`; `mocks` follows. Existing declarations unchanged.
- Contract changes (gui): new `Activity` enum, `Asking` and `SessionState` dataclasses and the
  `SessionStore` protocol (the session's open question and activity, in `.bull/run/session.json`);
  `mocks` gains a `MockSessionStore`. Existing declarations unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class Mode(Enum):
      APP = "app"
      FEATURE = "feature"
      ADOPT = "adopt"


  class UnitState(Enum):
      PENDING = "pending"
      TESTS = "tests"
      CODE = "code"
      DONE = "done"
      BLOCKED = "blocked"


  class ModuleState(Enum):
      PENDING = "pending"
      IN_PROGRESS = "in_progress"
      DONE = "done"
      BLOCKED = "blocked"


  class UnitKind(Enum):
      CODE = "code"
      SWITCH_OVER = "switch-over"


  class StatusError(BullError): ...


  @dataclass(frozen=True)
  class Unit:
      number: int
      files: tuple[str, ...]
      kind: UnitKind
      state: UnitState
      attempts: int


  @dataclass(frozen=True)
  class ScanRecord:
      time: datetime
      covered: int
      missed: int
      contradicts: int
      not_in_spec: int


  @dataclass(frozen=True)
  class ModuleStatus:
      name: str
      part: str
      depends: tuple[str, ...]
      state: ModuleState
      units: tuple[Unit, ...]
      reference_tests: bool
      scan: ScanRecord | None


  @dataclass(frozen=True)
  class Track:
      stage: int
      checkpoints: tuple[str, ...]


  @dataclass(frozen=True)
  class Pause:
      reason: str
      since: datetime
      unit: str | None


  @dataclass(frozen=True)
  class Waiting:
      module: str
      what: str
      since: datetime


  @dataclass(frozen=True)
  class Approval:
      module: str
      note: str
      time: datetime


  @dataclass(frozen=True)
  class PlanItem:
      name: str
      done: bool


  @dataclass(frozen=True)
  class Plan:
      label: str
      items: tuple[PlanItem, ...]


  @dataclass(frozen=True)
  class ActiveFeature:
      slug: str
      track: Track
      applied_contracts: tuple[str, ...]
      standalone_tweak: bool = False  # feature tweak-flow


  @dataclass(frozen=True)
  class TweakRound:  # feature tweak-flow
      before: str
      what: str  # before: the head sha before the round


  @dataclass(frozen=True)
  class Tweak:  # feature tweak-flow: open tweak rounds
      start: str
      part: str
      rounds: tuple[TweakRound, ...]


  @dataclass(frozen=True)
  class Parked:  # feature park-and-unpark
      feature: ActiveFeature
      branch: str
      stash: str | None  # stash: its label, None when nothing was stashed


  @dataclass(frozen=True)
  class Status:
      format: int
      app: Track
      modules: tuple[ModuleStatus, ...]
      pause: Pause | None
      waiting: Waiting | None
      approvals: tuple[Approval, ...]
      plan: Plan | None
      feature: ActiveFeature | None
      adoption: Track | None
      tweak: Tweak | None = None  # feature tweak-flow
      parked: Parked | None = None  # feature park-and-unpark


  @dataclass(frozen=True)
  class NextStep:
      text: str
      mode: Mode


  class StatusStore(Protocol):
      def load(self) -> Status: ...
      def create(self) -> Status: ...
      def mode(self) -> Mode: ...
      def set_stage(self, stage: int) -> Status: ...
      def checkpoint(self, name: str) -> Status: ...
      def init_modules(self, memo: Memo, replace: bool = False) -> Status: ...
      def set_module(self, name: str, state: ModuleState) -> Status: ...
      def set_unit(self, name: str, number: int, state: UnitState) -> Status: ...
      def attempt(self, name: str, number: int) -> Unit: ...
      def unblock(self, name: str, number: int) -> Status: ...
      def pause(self, reason: str) -> Status: ...
      def resume(self) -> Status: ...
      def wait(self, module: str, what: str) -> Status: ...
      def approve(self, module: str, note: str) -> Status: ...
      def take_approval(self, module: str) -> Approval | None: ...
      def record_scan(
          self, module: str, covered: int, missed: int, contradicts: int, not_in_spec: int
      ) -> Status: ...
      def set_plan(self, label: str, items: Sequence[str]) -> Status: ...
      def tick(self, item: str) -> Status: ...
      def clear_plan(self) -> Status: ...
      # used by features and adoption:
      def start_feature(self, slug: str, tweak: bool = False) -> Status: ...
      def end_feature(self) -> Status: ...
      def resume_feature(
          self, slug: str, track: Track | None = None
      ) -> Status: ...  # merge-queue-and-night-run; track: reopen-finished-units
      def reopen_unit(
          self, module: str, number: int, reason: str
      ) -> Status: ...  # feature reopen-finished-units
      def mark_contract_applied(self, module: str) -> Status: ...
      def reopen(self, module: str, files: Sequence[str]) -> Status: ...
      def add_modules(self, entries: Sequence[ModuleEntry]) -> Status: ...
      def start_adoption(self) -> Status: ...
      def finish_adoption(self) -> Status: ...
      def abandon_adoption(self) -> Status: ...
      # feature tweak-flow, used by tweak:
      def open_tweak(self, start: str, part: str) -> Status: ...
      def set_rounds(self, rounds: Sequence[TweakRound]) -> Status: ...
      def close_tweak(self) -> Status: ...
      # feature park-and-unpark, used by features:
      def park_feature(
          self, feature: ActiveFeature, branch: str, stash: str | None
      ) -> Status: ...
      def unpark_feature(self) -> Status: ...
      # feature night-run, used by night:
      def set_aside_feature(self) -> ActiveFeature | None: ...
      def restore_feature(self, feature: ActiveFeature) -> Status: ...


  class Refs(Protocol):
      def trunk(self) -> str: ...
      def base(self) -> str: ...
      def module_branch(self, module: str) -> str: ...
      def tag(self, label: str) -> str: ...
      def module_for_branch(self, branch: str) -> str | None: ...
      def fix_branch(self, module: str) -> str: ...  # feature reopen-finished-units
      def work_branch(self, module: str) -> str: ...  # feature reopen-finished-units


  class Progress(Protocol):
      def next_step(self) -> NextStep: ...
      def summary(self) -> str: ...
      def as_json(self) -> dict[str, object]: ...
      def tags(self) -> list[str]: ...


  # feature gui: the session's state, machine-local (`.bull/run/session.json`)
  class Activity(Enum):
      IDLE = "idle"
      WORKING = "working"


  @dataclass(frozen=True)
  class Asking:
      what: str
      since: datetime


  @dataclass(frozen=True)
  class SessionState:
      asking: Asking | None
      activity: Activity | None
      activity_since: datetime | None


  class SessionStore(Protocol):
      def load(self) -> SessionState: ...
      def ask(self, what: str) -> SessionState: ...
      def clear_asking(self) -> SessionState: ...
      def set_activity(
          self, activity: Activity, clear_asking: bool = False
      ) -> SessionState: ...
  ```
- Behavior spec:
  - Every change: validate, write `status.json` atomically, append a `status` event (`what`,
    module, unit, state…). A refused change raises `StatusError` with the reason and writes nothing.
  - create: format 1, kind app, stage 0, no checkpoints, no modules; refuses if the file exists.
  - load: missing file → `StatusError` "not a bull app (no .bull/status.json)"; `kind` "stack" →
    `StatusError` "this is a stack repo".
  - mode: adoption active → ADOPT; feature active → FEATURE; else APP. Stage and checkpoint changes
    apply to that mode's track.
  - set_stage(n): 0–6; moving forward needs the checkpoints that close earlier stages — stage 3
    needs `outline-approved` and `setup`, 4 needs `skeleton`, 5 needs `ui-approved` (adopt:
    3 needs `outline-approved` and `setup`, 4 needs `baseline`, 5 needs `scaffold`), 6 needs every
    module done; moving back is allowed.
  - checkpoint(name): name must belong to the mode's list (app: `outline-approved`, `setup`,
    `skeleton`, `ui-approved`, `app-accepted`; feature: the same plus `accepted`; adopt:
    `outline-approved`, `setup`, `baseline`, `scaffold`, `adopted`); `app-accepted`/`accepted`/
    `adopted` need stage 6; recording twice is a no-op.
  - init_modules(memo): no `docs/outline.md`, or a memo with no modules → refused
    ("docs/outline.md has no modules", fix "write the memo first"); memo problems (with the app's parts and `max_files_per_unit`) → refused
    listing every problem with its line; modules in build order with part (the only part when the
    memo has none), depends, one unit per `Files` group (state pending, attempts 1),
    `reference_tests` true when the memo line is non-empty; while adopting, a module with
    `Legacy files` gets a final switch-over unit (no files); existing modules past pending →
    refused unless `replace`. With `replace`, a module still in the memo keeps each unit whose
    number, kind and files are unchanged (state and attempts kept); other units start pending with
    attempts 1; the module keeps its state (and scan record) when every unit was kept, else becomes `in_progress` if
    any unit is past pending, else `pending`. Modules no longer in the memo are dropped.
  - set_module(M, in_progress): every dependency must be done, else refused naming them; unknown
    module → refused with "did you mean `Counter`?" for a case-insensitive match, else the list of
    modules. done: every unit done.
  - set_unit: pending → tests → code → done in order (tests may be set again from code for a
    retry: `code → tests` allowed); blocked unit → refused until unblocked.
  - attempt(M, n): attempts < `max_attempts` → attempts + 1, back to `tests` state's successor
    (`code` work redone: state `tests`); attempts = `max_attempts` → unit `blocked`, refused with
    "unit n blocked after 3 attempts; ask the human".
  - unblock: state back to `tests`, attempts 1.
  - pause(reason): records reason, time and the unit in progress ("Counter unit 2") and a `pause`
    event; resume clears it (`resume` event); resume when not paused → no-op.
  - wait(M, what) / approve(M, note): approve clears a matching wait, appends an approval and a
    `decision` event; take_approval returns and removes the oldest approval for the module.
  - record_scan: only for a module with `reference_tests`; counts ≥ 0.
  - set_plan / tick / clear_plan: tick of an unknown item → refused.
  - start_feature(slug): refused unless `app-accepted`, no adoption, no active feature; feature
    track stage 1. end_feature clears it. (Feature merge-queue-and-night-run) resume_feature(slug):
    the same refusals as start_feature; the feature track starts at stage 6 with checkpoints
    `outline-approved`, `setup`, `skeleton`, `ui-approved` (not `accepted`) and no applied
    contracts, so a queued feature can be fixed as a verify fix (`bull queue fix`). reopen(M, files): units holding those files → pending,
    attempts 1; module → pending, except at stage 6 (the current track's stage), where it is
    rebuilt the way a reopened finished unit is (feature tweak-flow, verify review 2026-12-04):
    module → `in_progress` (its scan record kept), the stage unchanged, so `next` names its work
    branch (a fix branch once `<prefix>done/<M>` exists) and the fixed tag; several modules
    reopened this way are worked one after another, in build order. add_modules: appends new modules from memo entries.
  - Reopen a finished unit (feature reopen-finished-units). It is the same backward step a failed
    attempt takes inside a unit, taken from `done`; the stage never moves.
    - reopen_unit(M, n, reason): `reason` trimmed. Refused (nothing written) when: `reason` is
      empty ("say why the unit is reopened"); mode APP with `app-accepted` recorded ("the app is
      accepted: a change now is a feature", fix "`/bull:feature`"); the module is unknown (as
      set_module: "did you mean" or the list); unit n is unknown; unit n is not `done` ("<M> unit n
      is <state>; only a done unit can be reopened"); another module is `in_progress` ("finish <other>
      first"). Otherwise unit n → `pending` with attempts 1 (other units unchanged), the module →
      `in_progress` (its scan record kept); the stage and checkpoints are unchanged. Events: the
      `status` event (`what` reopen_unit, module, unit) and a `decision` event (module, unit,
      `note` = reason). Reopening a second unit of the module while it is `in_progress` is allowed
      (the other conditions still apply).
    - checkpoint: `app-accepted`, `accepted` and `adopted` are refused while a module is not `done`
      ("<M> is <state>: finish it first").
    - resume_feature(slug, track): without `track`, as before (stage 6 with the four checkpoints).
      With `track` (feature resume): the feature track is that track, after the same refusals as
      start_feature; a track holding `accepted`, a stage outside 1–6, or a checkpoint not in the
      feature list → refused. No applied contracts.
    - Refs.fix_branch(M) = `<prefix>fix/<M>/<k>`, where k = 1 + the highest k among the git tags
      `<prefix>fixed/<M>/<k>` (k a positive integer; other tags ignored, including any tag
      `git.tags` returns that doesn't start with `<prefix>fixed/`), so the name stays the same
      until the fix is tagged. Its tag is `tag("fixed/<M>/<k>")`. work_branch(M) = fix_branch(M)
      when the tag `<prefix>done/<M>` exists, else module_branch(M). module_for_branch also parses
      `<prefix>fix/<M>/<k>` (k digits, not 0) to `M`, so the merge guard and gates treat a fix
      branch as that module's branch.
    - next_step: at stage 5 and at stage 6, a module `in_progress` is named before the stage's own
      text, as at stage 5 today, with work_branch(M) where the module branch was named. When its
      branch is a fix branch, the all-units-done text is "coverage triage, full gates, merge <fix
      branch> into <base>, `bull status module <M> done`, tag <fixed tag>"; with no module in
      progress, stage 6 gives `/bull:verify` (or its mode's command) as before. On the base, while
      the work branch of the module in progress does not exist yet (a fresh reopen), the text
      starts "create <work branch> from <base>, then"; once it exists, the base gets no prefix (the
      post-merge steps run there), as today.
    - tags also lists `fixed/*` (with the mode prefix).
    - cli: `bull status reopen <M> <n> "<reason>"` prints "reopened <M> unit <n>: run `bull status
      next`"; `bull status ref fix <M>` prints fix_branch(M).
  - Tweaks (feature tweak-flow):
    - start_feature(slug, tweak=True): the same refusals; the feature track starts at stage 4 with
      checkpoints `outline-approved`, `setup` and `skeleton`, and `standalone_tweak` true.
    - open_tweak(start, part): refused during an adoption, while a tweak is open ("tweak rounds
      are already open"), and while a module is `in_progress` ("finish <M> first"; verify review
      2026-12-04); a feature, when active, must be at stage 4, or at stage 6 without
      `accepted` ("tweaks run at a feature's prototype stage (4) or verify (6)"). With no feature
      active: before `app-accepted` (the first build; widened 2026-12-03) the app track must be at
      stage 4 or 6 ("tweaks run at the prototype stage (4) or verify (6)", naming the stage); after
      `app-accepted` a tweak needs a feature (a stand-alone tweak starts one first; "start a
      stand-alone tweak with `bull tweak start \"<Title>\"`"). Sets `tweak` to
      `{start, part, rounds: []}`.
    - set_rounds(rounds): replaces the open tweak's rounds; close_tweak: `tweak` → null. Both
      refused when no tweak is open ("no tweak rounds are open").
    - end_feature also refuses while a tweak is open ("accept or discard the tweak first").
    - model.py reads a missing `tweak` as null and a missing `standalone_tweak` as false, writes
      `standalone_tweak` only when true and `tweak` always; a malformed `tweak` (not an object,
      a non-string `start`/`part`, `rounds` not a list of `{before, what}` strings) →
      `FileFormatError` naming the field.
    - next_step: after the paused, waiting and blocked checks, an open tweak → "<prefix>tweak rounds
      open (<n> rounds): continue /bull:tweak (accept or discard them to go on)". A stand-alone
      tweak's feature uses `/bull:tweak` wherever another feature uses `/bull:feature`.
  - Park and unpark (feature park-and-unpark). A parked feature is not active: `mode`, Refs, the
    merge guard and the stage commands ignore it, so start_feature, resume_feature (feature resume
    and `bull queue fix`) and end_feature work as without it.
    - park_feature(feature, branch, stash): run on the trunk by features' parker, with the track as
      the feature branch's own status had it. Refused (nothing written) when: no feature is active
      ("no feature is active"); the active feature's slug isn't `feature.slug` ("the active feature
      is <slug>"); a feature is already parked ("<p> is already parked"); tweak rounds are open
      ("accept or discard the tweak first"); `branch` is empty. Otherwise `parked` = `Parked(feature,
      branch, stash)` and `feature` → null.
    - unpark_feature(): refused when nothing is parked ("no feature is parked"), a feature is active
      ("accept or abandon <slug> first") or an adoption is active. Otherwise `feature` = the parked
      feature (its track and applied contracts as recorded) and `parked` → null.
    - model.py reads a missing `parked` as null and writes it always (null or the record, its
      `standalone_tweak` only when true); a malformed one (not an object, a non-string `slug` or
      `branch`, a `stash` neither string nor null, a bad track) → `FileFormatError` naming the field.
    - next_step: after the paused, waiting and blocked checks, with `parked` set: no feature active
      → "feature <p> is parked (on <branch>): run `bull feature unpark` to bring it back, or `bull
      feature start` to start another feature" (hands-on: start is as valid); a feature
      active → that feature's text, then " (feature <p> is parked: `bull feature unpark` brings it
      back once <slug> is accepted or abandoned)".
    - summary: a line "Parked: feature <p> at stage <n> on <branch>, stash `<label>` (or "nothing
      stashed"): `bull feature unpark` brings it back". as_json carries `parked` as status.json
      holds it (a field added; `schema_version` stays 1).
    - Events: the `status` event of each change (`what` park_feature / unpark_feature, `feature` the
      slug).
  - Night run (feature night-run):
    - set_aside_feature(): clears `feature` and returns what it held (None when no feature was
      active; nothing written then). Refused while tweak rounds are open ("accept or discard the
      tweak first") or a pause or approval wait is recorded (these refusals come first, even with no
      feature active). Used only inside a night worktree,
      where the night keeps the returned feature in its record.
    - restore_feature(feature): `feature` = the given one exactly (track, applied contracts,
      standalone tweak). Refused when a feature is active ("<slug> is active").
    - Events: the `status` event of each change (`what` set_aside_feature / restore_feature).
    - summary.py (internal): `LiveProgress` gains last keyword arguments `notices: Callable[[],
      Sequence[str]] = lambda: ()` and `extra_json: Callable[[], Mapping[str, object]] = lambda:
      {}`; summary prints the notices' lines after the next step, and as_json adds the extra keys
      (cli's wiring passes the night report's line and `night` object; a field added,
      `schema_version` stays 1). A notice source that raises `BullError` or `OSError` is skipped (summary still prints);
      any other error is not caught.
  - start_adoption: refused if any module exists or the app track is past stage 0; adoption track
    stage 1. finish_adoption: needs adoption stage 6; adds `adopted` to the adoption track, records
    `app-accepted` on the app track with stage 6, and clears the adoption.
  - Refs: trunk = `base_branch`; prefix: none (APP), `feature/<slug>/` (FEATURE), `adopt/` (ADOPT);
    base = trunk, `feature/<slug>/main`, `adopt/main`; module_branch = `<prefix>module/<M>`;
    tag(label) = `<prefix><label>` except `adopted` (always unprefixed); module_for_branch parses
    a module branch of the current mode.
  - next_step, by priority: paused → "paused (<reason>): run /bull:resume"; waiting → "waiting for
    the human to approve the <M> contract change"; a blocked unit → "<M> unit n is blocked: ask the
    human"; then by stage: 0–1 → `/bull:discuss`; 2 → `/bull:outline` or, after
    `outline-approved`, `/bull:setup`, or, after `setup` too, `/bull:skeleton`; 3 → `/bull:skeleton`
    or, after `skeleton`, `/bull:prototype`; 4 → `/bull:prototype` or, after `ui-approved`,
    `/bull:build`; 5 → the module
    in progress: first unfinished unit (pending → "unit n: test-writer", tests → "unit n:
    code-writer, then gates --fast", code → "unit n: reviewer"; switch-over units say
    "switch-over"); all units done → "reference-test scan for <M>" when `reference_tests` and no
    scan, else "coverage triage, full gates, merge <branch> into <base>"; no module in progress →
    "start <M> on <branch>" for the first pending module whose dependencies are done; all done →
    "`bull gates --all`, then /bull:verify"; 6 → `/bull:verify`, or after `app-accepted`
    `/bull:feature`. FEATURE and ADOPT prefix "feature <slug>:" / "adoption:" and use their
    commands (`/bull:feature`, `/bull:adopt`). When the current git branch is neither the base nor
    the module branch in progress, the text starts "switch to <branch>, then".
  - summary: stage (and mode), checkpoints, units done/total, each module's state and units,
    pause/wait, the open question ("Asking: <what> (since <time>)") when there is one, plan, next
    step.
  - as_json: the status file's content plus `mode`, `next`, `units_done`, `units_total`, and
    (feature gui) `schema_version` 1, `usage` (`Usage.latest()` as usage.json's fields without
    `format`, or null) and `session` (`SessionStore.load()`: `{asking: {what, since} | null,
    activity: "idle"|"working"|null, activity_since}`), as **Public JSON** in Data models fixes.
  - SessionStore (feature gui; never touches status.json, never appends events, never needs a clean
    tree): load: missing file, invalid JSON, a `format` other than 1 or a malformed field → the empty
    state (no question, activity None); never raises for the file's content. ask(what): `what`
    trimmed; empty → `StatusError` "say what you are asking"; sets `asking` to it with the clock's
    time, replacing an earlier question; activity unchanged. clear_asking: `asking` None (already
    None → writes nothing). set_activity(a, clear_asking): activity `a` with the clock's time, and
    `asking` None when `clear_asking`. Every write goes through `Files.write_json` (format 1,
    atomic), keeping the fields it doesn't change.
  - cli (feature gui): `bull status asking "<what>"` → `SessionStore.ask`, prints "asking: <what>";
    `--clear` → clear_asking, prints "no open question"; both, or neither → usage error "give a
    question or --clear (not both)", exit 2.
  - tags: git tags matching the pipeline's names (checkpoints, `done/*`, `module/*`, `feature/*`,
    `adopt/*`, `adopted`), sorted. A finished module's tag is `<prefix>done/<M>` (the orchestrator
    asks `ref tag done/<M>`); `module/*` stays listed for tags made before that.
  - cli: every `bull status …` command in **Commands**; refusals exit 1 with the reason; `usage-check`
    prints `OK|PAUSE|UNKNOWN: <reason>` (exit 0 for all three; `--json` gives the fields).
  - cli (feature auto-resume-after-usage-pause): `bull status pause "usage"` (that reason only)
    prints, after its own output, the line `after_pause()` returns; a pause with any other reason
    calls nothing and prints what it did before the feature. `bull status resume` then calls
    `after_resume()`.
    Both callables are `register` arguments (below); a `BullError` from them is one line on
    stderr and never undoes the pause or the resume.
- Construction (internal; not contracts):
  - model.py: `status_from_json(data: object) -> Status` (malformed → `FileFormatError` naming
    the field) and `status_to_json(status: Status) -> dict[str, object]`; times are ISO 8601 UTC
    with `Z`.
  - store.py: `LiveStatusStore(app: AppLayout, files: Files, events: EventLog, clock: Clock,
    settings: Settings, parts: Parts, memo_reader: MemoReader)`. It owns create, load, mode and the
    write path (load → apply → validate → atomic write → one `status` event, whose `what` is the
    method name). Every other change method delegates to a pure function in transitions.py or
    modules.py with the same name and arguments, taking the current `Status` first and keyword-only
    context (`now: datetime`, `max_attempts: int`, `known_parts`, `max_files`, `problems`) as it
    needs, returning the new `Status` (`attempt` → `tuple[Status, Unit]`, `take_approval` →
    `tuple[Status, Approval | None]`) and raising `StatusError` on refusal. modules.py holds
    init_modules, set_module, reopen, add_modules; transitions.py holds the rest. Unit 2 may add
    those functions as `NotImplementedError` stubs; unit 3 implements and tests them (directly and
    through the store).
  - attempt at the limit: `transitions.attempt` returns the new `Status` with the unit `blocked`;
    the store writes it and logs the `status` event, then raises `StatusError` "unit n blocked
    after <max_attempts> attempts; ask the human" (the one refusal that saves its change).
  - Unit 3 also finishes the store side (it may edit store.py and model.py): attempt at the limit
    as above; a no-op change (checkpoint recorded twice, resume when not paused, take_approval with
    none) writes nothing and logs nothing; `pause` logs `status` + `pause`, `resume` `status` +
    `resume`, `approve` `status` + `decision` (tests pin the exact event set); init_modules and
    add_modules pass `known_parts` and `problems` through; `status_from_json` refuses stage
    outside 0–6, attempts or unit number < 1 and negative scan counts, naming the field.
  - next_step.py: pure `next_step(status: Status, mode: Mode, refs: Refs, branch: str | None) ->
    NextStep` (`branch` = current git branch, None when unknown). (Feature reopen-finished-units)
    a last keyword argument `work_branch_exists: bool = True`; summary.py passes
    `git.branch_exists(app.root, refs.work_branch(M))` for the module in progress. summary.py (unit 4) holds
    `LiveProgress(store: StatusStore, refs: Refs, git: Git)`, which calls it.
  - summary.py: `LiveProgress(app: AppLayout, store: StatusStore, refs: Refs, git: Git, usage:
    Usage, session: SessionStore)` (feature gui adds the last two); each call loads the status once
    and derives the mode from it; next_step uses `git.current_branch(app.root)`; tags uses
    `git.tags(app.root, …)`.
  - session.py (feature gui): `LiveSessionStore(app: AppLayout, files: Files, clock: Clock)`;
    the file is `app.run_dir / "session.json"`. cli.py's `register` gains a keyword argument
    `session: Callable[[], SessionStore]`. (Feature auto-resume-after-usage-pause) `register`
    gains keyword arguments `after_pause: Callable[[], str] | None = None` and `after_resume:
    Callable[[], None] | None = None` (None → nothing extra; cli's wiring passes restart's).
  - cli.py (decisions-log convention): `register(commands, store: Callable[[], StatusStore], refs:
    Callable[[], Refs], progress: Callable[[], Progress], usage: Callable[[], Usage], memo:
    Callable[[], Memo]) -> None` (`memo` = the parsed `docs/outline.md`, built by `cli.wiring`).
    Routing `status` to stackflow in a stack repo is `cli.wiring`'s job; here a stack repo is
    refused through `store.load()`.
  - refs.py: `LiveRefs(settings: Settings, store: StatusStore)`; mode and feature slug come from
    one `store.load()` (mode derived from that status, as `mode` does), the trunk from `settings.get("base_branch", None)`.
    (Feature reopen-finished-units) `LiveRefs(settings, store, git: Git, root: Path)`: fix_branch
    and work_branch read tags with `git.tags(root, …)`; the cli module's wiring updates its call
    sites. In next_step.py, `refs.work_branch` replaces `refs.module_branch` for the module in
    progress.
  - Guards (coverage triage, approved 2026-11-08): a naive time (e.g. from the clock) is treated as UTC, so the change saves; a module with
    no part when the app has no parts → refused ("add a part with `bull part add`"); reopen with no
    unit holding any of the files → refused (files no unit holds are otherwise ignored);
    add_modules with an existing name → refused; build-order names match module blocks case-insensitively (as memo problems do; the block's name is used); a build-order entry with no module block → refused; no module in progress, none can start, not all
    done → "no module can start (not done: <M>, …): ask the human"; `base_branch` empty or not a
    string → refused; `max_attempts` / `max_files_per_unit` not an integer → refused; end_feature
    and mark_contract_applied with no active feature → refused; mark_contract_applied twice →
    no-op; start_adoption while an adoption or a feature is active → refused; abandon_adoption
    clears the adoption, leaves the app track as it was, and is refused when none is active.
- Anticipated operations (not built yet): time totals from the event log.
- Reference tests: v1-tests/test_adopt_status.py (all cases except test_start_needs_a_clean_tree_on_the_trunk, test_finish_waits_for_verify, test_abandon_keeps_the_trunk_and_carries_the_backlog, test_app_shell_tests_are_not_old_tests, which map to adoption); v1-tests/test_parts.py::test_modules_get_their_part; v1-tests/test_gate_speed.py::test_wrong_case_suggests_the_module, test_unknown_module_lists_the_modules
- Contract: see `docs/api/status.md` (generated; do not edit by hand)

### features
- Purpose: the feature backlog (`.bull/backlog.json`), idea import, briefs, and the feature cycle
  commands.
- Depends on: foundation, gitrepo, memo, status
- Files: Contracts/__init__.py, mocks/__init__.py | backlog.py, ideas.py, briefs.py | cycle.py, cli.py | park.py
- Changes (park-and-unpark): Contracts/__init__.py, mocks/__init__.py, cli.py
- Contract changes (park-and-unpark): new `ParkResult` dataclass and `FeatureParker` protocol (park
  and unpark the active feature; implemented in the new park.py); `mocks` gains
  `MockFeatureParker`. Existing declarations unchanged.
- Changes (merge-queue-and-night-run): Contracts/__init__.py, mocks/__init__.py, backlog.py, cycle.py, cli.py
- Changes (reopen-finished-units): Contracts/__init__.py, mocks/__init__.py, cli.py
- Contract changes (reopen-finished-units): new `ResumeResult` dataclass and `FeatureResumer`
  protocol (resume a set-aside feature; implemented by mergequeue, which can merge the trunk's
  bookkeeping files); `mocks` gains `MockFeatureResumer`. Existing declarations unchanged.
- Contract changes (merge-queue-and-night-run): `ItemState` gains `MERGED = "merged"`;
  `BacklogItem` gains a last field `base: str | None = None` (JSON `from`); `Backlog` gains
  `set_state` and `place`; `FeatureCycle.start` gains a last parameter `base: str | None = None`;
  `FeatureCycle` gains `merge_queue`. `mocks` follows. Existing declarations otherwise unchanged.
- Changes (tweak-flow): Contracts/__init__.py, mocks/__init__.py, backlog.py, cycle.py, cli.py
- Contract changes (tweak-flow): `BacklogItem` gains a last field `tweak: bool = False`;
  `Backlog.add` gains a last parameter `tweak: bool = False`; `FeatureCycle.start` gains a last
  parameter `tweak: bool = False`. `mocks` follows. Existing declarations otherwise unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class ItemState(Enum):
      QUEUED = "queued"
      ACTIVE = "active"
      ACCEPTED = "accepted"
      ABANDONED = "abandoned"
      DROPPED = "dropped"
      MERGED = "merged"  # feature merge-queue-and-night-run


  @dataclass(frozen=True)
  class BacklogItem:
      slug: str
      title: str
      description: str
      state: ItemState
      added: datetime
      brief: str
      base: str | None = (
          None  # feature merge-queue-and-night-run: the queued feature it started from
      )
      tweak: bool = False  # feature tweak-flow: a stand-alone tweak


  @dataclass(frozen=True)
  class Idea:
      title: str
      description: str


  @dataclass(frozen=True)
  class FeaturePlan:
      reopened: Mapping[str, tuple[int, ...]]
      new_modules: tuple[str, ...]
      contract_changes: tuple[str, ...]
      skeleton_needed: bool


  class Backlog(Protocol):
      def items(self) -> list[BacklogItem]: ...
      def add(
          self, idea: Idea, top: bool = False, tweak: bool = False
      ) -> BacklogItem: ...
      def import_ideas(self, ideas: Sequence[Idea]) -> list[BacklogItem]: ...
      def move(self, slug: str, position: int) -> None: ...
      def drop(self, slug: str) -> None: ...
      # feature merge-queue-and-night-run:
      def set_state(
          self, slug: str, state: ItemState, base: str | None = None
      ) -> BacklogItem: ...
      def place(self, slug: str, after: str | None) -> None: ...


  class IdeaReader(Protocol):
      def read(self, text: str, section: str | None = None) -> list[Idea]: ...
      def slug(self, title: str, taken: Collection[str]) -> str: ...


  class FeatureCycle(Protocol):
      def start(
          self, slug: str | None = None, base: str | None = None, tweak: bool = False
      ) -> BacklogItem: ...
      def plan(self) -> FeaturePlan: ...
      def accept(self) -> BacklogItem: ...
      def abandon(self) -> BacklogItem: ...
      def merge_queue(self) -> list[BacklogItem]: ...  # feature merge-queue-and-night-run


  # feature reopen-finished-units
  @dataclass(frozen=True)
  class ResumeResult:
      slug: str
      branch: str
      stage: int
      conflicts: tuple[str, ...]


  class FeatureResumer(Protocol):
      def resume(self, slug: str) -> ResumeResult: ...


  # feature park-and-unpark
  @dataclass(frozen=True)
  class ParkResult:
      slug: str
      branch: str
      stage: int
      stash: str | None  # stash: the label, None when nothing was stashed


  class FeatureParker(Protocol):
      def park(self) -> ParkResult: ...
      def unpark(self, without_stash: bool = False) -> ParkResult: ...
  ```
- Behavior spec:
  - IdeaReader.read: a file with `## <Title>` sections → one idea per section (body, trimmed, is the
    description); otherwise one idea per top-level `- <Title>: <description>` item (no colon → whole
    text is the title); with `section`, only the items under `## <section>` (heading matched
    case-insensitively); nothing found → `[]`. An indented continuation line under a list item is
    joined to its description with a newline; checkbox items: `- [x] …` (checked) is skipped,
    `- [ ] B` is read as `- B`.
  - slug: lowercase, runs of non-alphanumerics → `-`, trimmed, at most 40 characters cut at a `-`;
    taken → suffix `-2`, `-3`, …
  - add: new item `queued` at the end (or top), writes `docs/features/<slug>.md` from the brief
    template (`# <Title>`, `## Idea`, `## Discussion notes`, `## Agreed scope`).
  - import_ideas: skips ideas whose slug (or title, case-insensitive) is already in the backlog;
    returns the added items. CLI `--dry-run` lists them without writing.
  - move(slug, position): 1-based among queued items; drop: `queued` → `dropped` (brief kept).
  - start(slug): first queued when None; refused unless on a clean trunk, `app-accepted`, no
    adoption (message says it can start after the adoption finishes), no active feature, and no
    existing `feature/<slug>/main` branch (all checked before any write); add and import work
    during an adoption; marks the item active, `status.start_feature`, commits `chore: start feature
    <slug>`, creates and switches to `feature/<slug>/main`.
  - plan: on the feature branch; reads the memo and runs `status.init_modules(memo, replace=True)`:
    the memo's `Files` groups decide where a file new to an existing module goes (an existing `|`
    group → that unit; a new group, added at the end → a new unit); unchanged units keep their
    progress, changed or new units start pending, modules not yet in status are added in build
    order. Then modules with `Changes (<slug>)` → `status.reopen` with those files. `new_modules`
    are the memo modules that were not in status before; contract changes listed;
    `skeleton_needed` when there are new modules or contract changes. Memo problems → refused
    before any change (from init_modules).
  - accept: refused unless the feature track is at stage 6 with `accepted` recorded; then the item
    is marked accepted and `status.end_feature` runs. Only backlog and status change; the
    orchestrator edits the memo. (Replaced by the merge-queue accept below.)
  - Merge queue (feature merge-queue-and-night-run):
    - Backlog.set_state(slug, state, base): sets the item's state (and `from`, when `base` is given);
      unknown slug → refused. place(slug, after): moves the item to just after `after` in the file
      (`None` → first); either slug unknown → refused.
    - backlog.json reads a missing `from` as null and writes `from` only when it is set; `merged` is
      a valid state (format stays 1).
    - merge_queue(): the merge queue as **Data models** defines it, read from the trunk's
      `.bull/backlog.json` (`git show <trunk>:.bull/backlog.json`, so it is the same from any
      branch): the `accepted` items, in file order, without a `feature/<slug>/accepted` tag.
    - start(slug, base): with `base`, `base` must be in the merge queue and its branch
      `feature/<base>/main` must exist, else refused ("<base> is not in the merge queue", hint `bull
      queue`), checked with the other refusals before any write. On the trunk as before (the item
      also records `from`), then `feature/<slug>/main` is created from `feature/<base>/main`
      (instead of the trunk) and switched to; there the same item and status changes are made (the
      queued branch's own backlog and status don't have them) and committed `chore: start feature
      <slug> from <base>`.
    - accept: refused unless the feature track is at stage 6 with `accepted` recorded, the current
      branch is `feature/<slug>/main` and the tree is clean. On the feature branch: the item becomes
      `accepted`, `status.end_feature`, commit `docs: feature <slug> accepted`. Then it switches to
      the trunk and does the same on the trunk's files (`end_feature` only when the trunk's active
      feature is `<slug>`), placing the item just after the trunk's last `accepted` item, so the
      merge queue keeps acceptance order. (Merge-queue verify) It goes before the first queued
      item built on it (`from` is `<slug>`, directly or through other queued items) when that item
      is earlier, so a feature fixed with `bull queue fix` and accepted again stays ahead of its
      dependents; commit `docs: feature <slug> queued for merge`. It runs no
      gates and merges nothing; it ends on the trunk and prints "<slug> is in the merge queue at
      position <n>; run `bull queue run <slug>` to merge it now".
    - cli: `bull feature start [<slug>] [--from <queued slug>]`; `list` shows `merged` items with
      `-` as their position; `list --json` objects add `from` (null when not set).
    - Guards: `place` that would leave the file unchanged writes nothing; `set_state` of `from` to
      the item's own slug → refused.
  - Tweaks (feature tweak-flow):
    - add(idea, tweak=True): the item carries `tweak: true` (written only when true; a missing
      `tweak` reads as false).
    - start(slug, tweak=True): refused unless the item is a tweak item ("<slug> is not a tweak");
      `base` with `tweak` → refused. Otherwise as start, except that it calls
      `status.start_feature(slug, tweak=True)`. A tweak item started without `tweak` is refused
      ("<slug> is a tweak: start it with `bull tweak start`"); a plain `bull feature start` with no
      slug skips queued tweak items (a stand-alone tweak's item never waits queued anyway).
    - cli: `list` shows `tweak` after the state of a tweak item (`active tweak`); `list --json`
      objects add `tweak` (bool).
  - abandon: run on the trunk; item abandoned, `status.end_feature`; items present in the feature
    branch's `backlog.json` (read with `git show`) but missing on the trunk are added (queued).
    The feature branch keeps its own files, so it can be resumed (`bull feature resume`).
  - Resume (feature reopen-finished-units): cli `bull feature resume <slug>` calls
    `FeatureResumer.resume(slug)` (mergequeue implements it) and prints "resumed <slug> at stage
    <n> on <branch>"; with conflicts, it prints them with "resolve these through their modules,
    then commit the merge" and exits 1. `cli.register` gains a keyword argument `resumer:
    Callable[[], FeatureResumer]`, called only when `resume` runs.
  - Park and unpark (feature park-and-unpark): park.py's `LiveFeatureParker` implements
    `FeatureParker`. The stash label is `bull park <slug>`.
    - park(): refused before any change (no stash, no switch, nothing written) when: no feature is
      active in the current branch's status ("no feature is active", plus " (<p> is parked)" when
      that status has a parked feature; hands-on); HEAD is detached ("check out
      a branch first"); `git.operation_in_progress` names one ("a <merge> is in progress: finish or
      abort it first"); tweak rounds are open ("accept or discard the tweak first"); the current
      branch is the trunk and the tree isn't clean ("commit first"); the trunk's own status (`git
      show <trunk>:.bull/status.json`) already has a parked feature ("<p> is already parked"; one at
      a time) or doesn't have `<slug>` active ("the trunk's status doesn't show <slug> active"; an
      unreadable file → the same refusal). Then: the feature (track, applied contracts,
      `standalone_tweak`) is taken from the current branch's status, as the working tree holds it;
      `git.stash_push(label)` (False → stash None); switch to the trunk (no switch when on it);
      `status.park_feature(feature, branch, stash)`; commit `chore: park feature <slug>`. The feature
      branches and the queue are not touched. An error after the stash was made → re-raised with
      "your uncommitted work is in the stash `bull park <slug>`" added (a `BullError` keeps its fix;
      any other error becomes a `BullError` with the fix "switch back to <branch> (`git switch
      <branch>`), then `git stash pop` restores it"; unit 4 review). The cli prints "parked
      <slug> from <branch> (stash `bull park <slug>`|nothing to stash): `bull feature unpark`
      brings it back".
    - unpark(without_stash): refused before any change, checked in this order: a feature active in
      the trunk's own status (`git show <trunk>:.bull/status.json`) → "accept or abandon <slug>
      first", from any branch (hands-on: the real blocker comes first); unless on the trunk with a
      clean tree ("switch to <trunk>" / "commit first"); nothing parked → "no feature is parked"
      (an unreadable trunk status file → the trunk checks decide, as before); the recorded branch missing → "branch <branch> is
      missing"; a recorded stash that `git.find_stash` doesn't find → "the stash `bull park <slug>`
      is missing" with the fix "`bull feature unpark --no-stash` brings the feature back without
      it" (with `without_stash` the stash is neither looked up nor popped). Then:
      `status.unpark_feature()`; commit `chore: unpark feature <slug>`; switch to the recorded
      branch; `git.stash_pop` of the stash found. It never merges the trunk into the branch. A pop
      that fails → `BullError` "the stash `bull park <slug>` didn't apply: <git's message>" with
      the fix "it is kept: apply it with `git stash apply` and resolve, then `git stash drop`" (the
      unpark commit and the switch stay). Returns `ParkResult(slug, branch, stage, stash)`; the cli
      prints "unparked <slug>: on <branch> at stage <n>".
    - cli: `bull feature park`, `bull feature unpark [--no-stash]`; `cli.register` gains a keyword
      argument `parker: Callable[[], FeatureParker]`, called only when `park` or `unpark` runs.
    - Construction: `LiveFeatureParker(app: AppLayout, git: Git, files: Files, refs: Refs, store:
      StatusStore)`.
  - cli: `bull feature …` per **Commands**; `list` shows position, slug, state, title in file
    order; position is the 1-based queued position (the number `move` takes), `-` for items not
    queued; `list --json` objects carry `position` (null when not queued), `slug`, `state`, `title`.
    (Feature park-and-unpark, hands-on) The parked feature's item (its slug = the status's
    `parked.feature.slug`) shows its state as `active (parked)`; `list --json` objects add `parked` (bool).
    `cli.register` gains a keyword argument `parked: Callable[[], str | None]` (the parked slug from
    the current status, or None), called only when `list` runs; cli's wiring.py provides it.
  - plan output: one `Reopened <Module>: unit <n>, …` line per reopened module, then `New modules:
    …` and `Contract changes: …` when non-empty, or `Nothing to reopen or add.` when all three are
    empty; last line `Skeleton needed: yes|no`.
  - Guards (coverage triage): a `backlog.json` that is not an object with `format` 1 and a list
    `items`, or an item missing a field, with a non-string field, an unknown state or a bad time →
    `FileFormatError` naming the file; `move`/`drop` of a slug that is not queued → refused ("No
    queued feature <slug>", hint `bull feature list`); `move` to a position outside 1…(queued
    count) → refused; `import` of a file that exists but can't be read → refused naming the path;
    `plan` with no memo file → refused ("write the memo first"); `accept`/`abandon` when the active
    feature's slug is not in the backlog → refused; `abandon` when the feature branch's
    `backlog.json` is invalid JSON → `FileFormatError` naming `<branch>:<path>`; `slug` of a title
    with no letters or digits → refused.
- Reference tests: v1-tests/test_cli_misc.py::test_sections_and_lists, test_slugs_are_unique; v1-tests/test_adopt_status.py::test_features_queue_during_adoption_but_start_only_after_it
- Contract: see `docs/api/features.md` (generated; do not edit by hand)

### coverage
- Purpose: turn a stack's coverage data into the triage report, honoring `coverage-exempt`
  markers.
- Depends on: foundation, stacks
- Files: Contracts/__init__.py, mocks/__init__.py, markers.py, triage.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class Exemption:
      path: Path
      lines: tuple[int, ...] | None
      reason: str  # None: whole file (no-data only)


  @dataclass(frozen=True)
  class MarkerScan:
      exemptions: tuple[Exemption, ...]
      invalid: tuple[str, ...]


  @dataclass(frozen=True)
  class CoverageReport:
      module: str
      uncovered: Mapping[Path, tuple[int, ...]]
      no_data: tuple[Path, ...]
      exempted: tuple[Exemption, ...]
      invalid_markers: tuple[str, ...]

      @property
      def clean(self) -> bool: ...


  class CoverageTriage(Protocol):
      def markers(self, path: Path, comment: str) -> MarkerScan: ...
      def sources(
          self,
          module_dir: Path,
          part_root: Path,
          source_glob: str,
          exclude: Sequence[str],
      ) -> list[Path]: ...
      def report(
          self, module: str, sources: Sequence[Path], data: CoverageData, comment: str
      ) -> CoverageReport: ...
      def render(self, report: CoverageReport) -> str: ...
  ```
- Behavior spec:
  - markers: `<comment> coverage-exempt: <reason>` at a line's end exempts that line;
    `coverage-exempt-begin: <reason>` … `coverage-exempt-end` exempts every line between them,
    inclusive; `coverage-exempt-file: <reason>` within the first 10 lines exempts the file from
    "no data" only. Missing reason, an unclosed begin, a stray end, or a begin inside an open
    block (`<path>:<line>: coverage-exempt-begin inside an open block`; the open block continues)
    → an invalid marker (`<path>:<line>: …`) that exempts nothing.
  - sources: files under `module_dir` matching `source_glob`, minus those matching any `exclude`
    glob (matched against the path relative to `part_root`, or the full path for a file outside
    `part_root`), sorted; directories whose names match `source_glob` are not sources.
  - report: for each source, uncovered lines minus exempted lines; a file without data is reported
    unless it has a file marker; a file marker never hides uncovered lines in a file that has data,
    and on a file that has data it is reported as an invalid marker (`<path>:<line>: unnecessary
    file marker`) so it gets removed;
    data for files outside `sources` ignored; `clean` = no uncovered lines, no reported no-data
    files, no invalid markers.
  - render: "coverage clean for <M>" or per file `path: lines 3, 7-9` (ranges collapsed), then
    "without coverage data: …" and invalid markers.
- Reference tests: v1-tests/test_gates_and_coverage.py::test_declaration_only_file_with_marker_passes, test_file_without_data_and_without_marker_fails, test_marker_does_not_hide_uncovered_code, test_line_and_block_markers
- Contract: see `docs/api/coverage.md` (generated; do not edit by hand)

### api
- Purpose: contract snapshots (`docs/api/<Module>.md`, `docs/api/interfaces/<Name>.md`), the `api`
  check, and the approval rule for writing a changed snapshot.
- Depends on: foundation, memo, stacks, parts, status
- Files: Contracts/__init__.py, mocks/__init__.py | snapshots.py, approval.py, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class ApprovalNeeded(BullError): ...


  @dataclass(frozen=True)
  class Snapshot:
      name: str
      files: Mapping[str, tuple[str, ...]]  # relative path → declarations


  @dataclass(frozen=True)
  class ApiCheck:
      name: str
      ok: bool
      stored: bool
      diff: str


  class ApiSnapshots(Protocol):
      def current(self, app: AppLayout, module: str) -> Snapshot: ...
      def check(self, app: AppLayout, module: str) -> ApiCheck: ...
      def write(
          self, app: AppLayout, module: str, approved: str | None = None
      ) -> Path | None: ...
      def check_interface(self, app: AppLayout, name: str) -> ApiCheck: ...
      def write_interface(
          self, app: AppLayout, name: str, approved: str | None = None
      ) -> Path | None: ...
      def render(self, snapshot: Snapshot) -> str: ...
      def parse(self, text: str) -> Snapshot: ...
  ```
- Behavior spec:
  - current: every file under the module's `Contracts/` matching the part stack's `source_glob`
    (sorted), each read with the stack's `contract_declarations`; missing `Contracts/` →
    `BullError`.
  - render: `# <Name> contract`, a "generated by `bull api`; do not edit" comment, then per file
    `## <path>` and a fenced block of its declarations; parse is its inverse, and refuses damaged
    text with `BullError`: no `# <Name> contract` first line ("not a contract snapshot: missing the
    `# <Name> contract` heading"), a `## <path>` not followed by a fence ("contract snapshot: `##
    <path>` has no fenced block"), a block never closed ("contract snapshot: unclosed block for
    `<path>`").
  - check: no stored snapshot → not ok, `stored` false, diff "no snapshot: run `bull api <M>
    --write`"; else ok when equal, otherwise a unified diff (stored → current).
  - write: no stored snapshot or equal → writes (or no-op, returns None when equal). Changed → needs
    one of: `approved` note (logged as a `decision` event), an approval from `status.take_approval`,
    or — in FEATURE mode — the module has `Contract changes (<slug>)` in the memo and is not yet in
    `applied_contracts` (then `status.mark_contract_applied`); none → `ApprovalNeeded` "the <M>
    contract changed; the human must approve (bull status approve <M> "<note>")".
  - interfaces: same rules for the interface file named in the memo's `## Interfaces` (snapshot is
    the file's text in one fenced block; the memo entry's `Contract changes (<slug>)` pre-approves;
    the named file missing → `BullError` "interface <Name>: file <file> not found").
  - cli: `bull api <M>` prints the check (exit 1 when not ok); `--check` same quietly; `--write`
    per the rules.
- Construction (internal; not contracts):
  - snapshots.py: `LiveApiSnapshots(files: Files, parts: Parts, stacks: StackRegistry, memo:
    Callable[[], Memo], store: StatusStore)`. A module's `Contracts/` is
    `parts.module_src(parts.get(app, entry.part), M) / "Contracts"` (entry = the memo's module
    block; no block → `BullError` "unknown module <M>"); the stack is `stacks.get(part.stack)`, its
    `manifest.source_glob` and `readers.contract_declarations`. Snapshot paths are relative to the
    module folder (e.g. `Contracts/__init__.py`), POSIX. Stored files: `app.api_dir / "<M>.md"`
    and `app.api_dir / "interfaces" / "<Name>.md"` (interface name not in the memo's
    `## Interfaces` → `BullError` "unknown interface <Name>"; its file is `app.root / entry.file`;
    its snapshot has one entry keyed by `entry.file`). check compares the stored text with
    `render(current)`; the diff is `difflib.unified_diff` over lines with `fromfile="stored"`,
    `tofile="current"`. All reads and writes go through `files` (`read_text`, `write_atomic`).
  - approval.py: `authorize(name: str, approved: str | None, store: StatusStore,
    contract_changes: Mapping[str, str]) -> None`, called by write only when the snapshot changed,
    checked in order: an `approved` note → `store.approve(name, note)` (which logs the `decision`
    event) then `store.take_approval(name)`; else `store.take_approval(name)` returning an
    approval; else FEATURE mode (`store.mode()`), the active feature's slug in
    `contract_changes` and `name` not in its `applied_contracts` → `store.mark_contract_applied(name)`;
    else `ApprovalNeeded` with the spec's message (`<M>` = name).
  - cli.py (decisions-log convention): `register(commands, snapshots: Callable[[], ApiSnapshots],
    app: Callable[[], AppLayout]) -> None`. `bull api <M>` / `bull api --interface <Name>` (exactly
    one): ok → "api: <M> matches its snapshot", exit 0; not ok → "api: <M> differs from its
    snapshot" then the diff, exit 1. `--check`: nothing printed, same exit. `--write [--approved
    "<note>"]`: "wrote <path>" or "api: <M> unchanged", exit 0 (`ApprovalNeeded` propagates).
    `--approved` without `--write`, or `--check` with `--write` → `BullError`.
- Reference tests: none mapped (v1's api scanner tests were inside the stack scanners).
- Contract: see `docs/api/api.md` (generated; do not edit by hand)

### interfaces
- Purpose: interfaces between parts: memo entries, which modules provide or consume them, the
  per-side check through each side's stack, and which parts must run for a part's journeys.
- Depends on: foundation, settings, memo, stacks, parts, api
- Files: Contracts/__init__.py, mocks/__init__.py, interfaces.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class InterfaceResult:
      interface: str
      part: str
      module: str
      role: Role
      items: tuple[CheckItem, ...]

      @property
      def ok(self) -> bool: ...


  class Interfaces(Protocol):
      def for_module(
          self, memo: Memo, module: str
      ) -> list[tuple[InterfaceEntry, Role]]: ...
      def problems(self, app: AppLayout, memo: Memo) -> list[str]: ...
      def check_module(
          self, app: AppLayout, memo: Memo, module: str
      ) -> list[InterfaceResult]: ...
      def parts_to_run(self, memo: Memo, part: str) -> list[str]: ...
  ```
- Behavior spec:
  - for_module: each interface where the module is the provider or a consumer, with its role.
  - problems: interface file missing; its format not in the side's stack `interface_formats`; the
    side's stack has no `interface_check`.
  - check_module: for each of the module's interfaces, the side's stack `interface_check(part_root,
    settings, interface file, format, role, module)`; a module with none → `[]`.
  - parts_to_run(part): providers' parts of every interface any module of `part` consumes, whose
    stack has `[run]`, in build order, without duplicates and without `part` itself.
- Construction (internal; not contracts):
  - interfaces.py: `LiveInterfaces(parts: Parts, stacks: StackRegistry, settings: Settings)`
    (`settings` is the app's loaded settings). A side is a `SideRef`; its part is
    `parts.get(app, side.part)`, its stack `stacks.get(part.stack)` (in `parts_to_run`, which has
    no app: `stacks.get(settings.get("stack", side.part))`), its settings
    `{r.key: r.value for r in settings.show(side.part)}`. The interface file is
    `app.root / entry.file`. Modules match `SideRef.module` by exact name.
  - for_module: in memo order; provider role when the module is the provider, else consumer.
  - problems, one line each, in memo order, without duplicates: "interface <Name>: file <file>
    not found" (once per interface); then per side (provider, then consumers in order): "interface
    <Name>: format <format> is not supported by the <stack> stack (part <part>)" and "interface
    <Name>: the <stack> stack has no interface check (part <part>)".
  - check_module: one `InterfaceResult` per (interface, role) from for_module; `part` is the
    module's side's part; `items` are interface_check's return. A stack without `interface_check`
    → one item `CheckItem(False, "interface check for <format>", "the <stack> stack has no
    interface check")`, no exception. `InterfaceResult.ok`: every item ok (no items → True).
  - parts_to_run: interfaces with a consumer whose part is `part`; their providers' parts ordered
    by the provider module's position in `memo.build_order` (a provider not in the build order goes
    last, in memo order); stack `manifest.run is not None`. A part whose `stack` setting is not a
    string → `BullError` "part <part>: the stack setting is not a name" (fix "set the part's stack
    to a stack name").
- Reference tests: none (new in v2).
- Contract: see `docs/api/interfaces.md` (generated; do not edit by hand)

### adoption
- Purpose: adopting an existing one-part app: detection report, start / finish / abandon, and the
  legacy check.
- Depends on: foundation, gitrepo, settings, memo, stacks, parts, status, features
- Files: Contracts/__init__.py, mocks/__init__.py | detect.py, adopt.py, legacy.py, cli.py
- Changes (module-tag-and-branch-share-a-name): detect.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class DetectionReport:
      stack: str | None
      detection: Detection | None
      issues: tuple[Issue, ...]

      @property
      def blocked(self) -> bool: ...


  @dataclass(frozen=True)
  class LegacyLeft:
      files: tuple[str, ...]
      declarations: tuple[str, ...]
      tests: tuple[str, ...]
      memo_files: tuple[str, ...]

      @property
      def empty(self) -> bool: ...


  class Adoption(Protocol):
      def detect(self, root: Path) -> DetectionReport: ...
      def apply(
          self, app: AppLayout, report: DetectionReport, stack: str | None = None
      ) -> None: ...
      def start(self, app: AppLayout) -> None: ...
      def legacy(self, app: AppLayout) -> LegacyLeft: ...
      def finish(self, app: AppLayout) -> None: ...
      def abandon(self, app: AppLayout) -> None: ...
  ```
- Behavior spec:
  - detect: runs every stack's `detect` (stacks without one skipped) and picks the highest
    confidence above 0.5; adds bull's own issues: git submodules (block), nested git repositories
    (fix), branches or tags that
    clash with `module/*`, `feature/*`, `adopt/*` (fix), active git hooks (note), dirty tree (fix),
    not the root of its own repo (block). No stack found → issue (block) "no stack recognizes this
    project".
  - apply(stack): writes the detected (or chosen) stack and its settings into `config.toml`.
  - start: refused unless on a clean trunk and no module exists (an app the pipeline already built
    is refused); `status.start_adoption`, commits `chore: start adoption`, creates and switches to
    `adopt/main`.
  - legacy: files in the part's source folder outside `Modules/` and not in the memo's `App shell`
    list; declarations named `Legacy…` from the stack's `legacy_declarations` (if any); test files
    in the test folder outside module test folders and not in `App shell tests` (an `App shell` or
    `App shell tests` entry ending in `/` covers everything under that folder); files named in any
    module's `Legacy files` or `Legacy tests` that still exist.
  - finish: refused unless the adoption track is at stage 6 and `legacy` is empty (listing what is
    left); then `status.finish_adoption`.
  - abandon: on the trunk; clears the adoption; carries over backlog items queued on `adopt/main`
    (as features.abandon does).
  - cli: `bull adopt start|legacy|finish|abandon`; `bull stack detect [--apply [<stack>]] [--json]`
    prints the report (issues as `block|fix|note: item — fix`), exit 1 when blocked.
- Construction (internal; not contracts):
  - adopt.py: `LiveAdoption(files: Files, git: Git, runner: Runner, stacks: StackRegistry, ops:
    StackOps, parts: Parts, memo: MemoReader, settings: Callable[[AppLayout], Settings], store:
    Callable[[AppLayout], StatusStore], refs: Callable[[AppLayout], Refs])`; the callables are
    called after any write that changes what they read (e.g. `settings(app)` after `ops.select`).
    detect.py and legacy.py hold the logic as functions taking those collaborators.
  - detect: stacks from `stacks.all(include_test=True)` (journey 5 adopts with the fixture stack)
    with `optional.detect`; a stack whose detect raises is skipped. The winner's
    `Detection.issues` come first, then bull's in this order and wording (`Issue(level, item, fix)`):
    not the root of its own repo (`git.toplevel(root) != root`, incl. not a repo) → block
    "not the root of its own git repository", "run bull from the repository root, or `git init`";
    each submodule → block "git submodule <path>", "remove the submodule or vendor its files";
    each nested git repository (a folder below `root` holding a `.git` file or folder, found by
    walking the tree without entering `.git` folders, `__pycache__` or a found nested repo, and
    leaving out the submodule paths), sorted POSIX relative paths → fix "nested git repository at
    <path>", "remove its `.git` or vendor its files";
    each clashing branch (`git for-each-ref --format=%(refname:short) refs/heads/module/
    refs/heads/feature/ refs/heads/adopt/` through `runner`; a non-zero exit raises `GitError`
    "git for-each-ref failed: <stderr>", "check that git works in this repository") → fix "branch <name> clashes with
    bull's branch names", "rename or delete it"; each clashing tag (`git.tags` for `done/*`, `module/*`,
    `feature/*`, `adopt/*`) → fix "tag <name> clashes with bull's tag names", "rename or delete
    it"; each `git.active_hooks` entry → note "active git hook <name>", "bull's gates do not run
    it"; not `git.is_clean` → fix "uncommitted changes", "commit or stash them". Repo checks other
    than the first are skipped when the first fails. No stack → `stack`/`detection` None and the
    block issue "no stack recognizes this project", "pick one with `bull stack detect --apply
    <stack>` or `bull stack select`" placed first.
  - apply(app, report, stack): `stack or report.stack` (neither → `BullError`); `ops.select(app,
    name)`; then, only when that name is `report.stack`, each `report.detection.settings` entry
    via `settings(app).set(key, value, Layer.APP, None)` in mapping order. No commit.
  - start: trunk is `refs(app).trunk()`; refused (`BullError`) when not on it, the tree is not
    clean, or `store(app).load()` has any module, checked in that order, each message naming the
    problem and its fix: "adopt start runs on the trunk <trunk>; you are on <branch>" with fix
    "git switch <trunk>"; "adopt start needs a clean tree" with fix "commit or stash your
    changes"; "this app already has modules; adoption is for apps built outside bull"; then `start_adoption`, `git.commit_all(root,
    "chore: start adoption")`, `git.create_branch(root, "adopt/main", trunk, switch=True)`.
  - legacy: the app's one part (`parts.get(app, None)`); paths relative to `app.root`, POSIX,
    sorted, no duplicates. `files`: under `part.source_dir`, outside `Modules/`, not in
    `App shell`; `declarations`: the stack's `legacy_declarations(part.root)` names starting with
    `Legacy`; `tests`: under `part.test_dir`, outside module test folders (`parts.module_tests`
    of each memo module) and not in `App shell tests`; `memo_files`: `Legacy files`/`Legacy
    tests` entries of any module that exist. No memo file → no App shell lists and no memo_files.
    `__pycache__` folders and dotfiles are ignored.
  - finish: refused unless an adoption is active at stage 6 ("finish needs stage 6 (verify)")
    and `legacy` is empty (message lists each left path, grouped by field); then
    `finish_adoption` and commit "chore: adoption finished".
  - abandon: refused when no adoption is active or not on the trunk; reads `backlog.json` from
    `adopt/main` with `git.show_file` (format per **Formats**; missing → nothing to carry);
    items whose slug is not on the trunk are appended with state `queued`, other fields kept, and
    the trunk's backlog is written with `files.write_json` only if something was added; then
    `abandon_adoption` and commit "chore: abandon adoption". The `adopt/main` branch is kept.
  - cli.py: `register(commands, adoption: Callable[[], Adoption], layouts: Layouts)` adds `adopt`;
    `register_detect(stack_leaves, adoption, layouts)` adds `detect` to the subcommands action of
    the `stack` command that stacks.cli owns (how cli hands it over is the cli module's wiring)
    (the root is `layouts.find(Path.cwd())`'s root, or the cwd outside an
    app); refusals are raised as `BullError` for `cli.main`. `legacy` prints one `<field>: <path>`
    line per entry or "Nothing left to replace."; `--json` prints the four lists. `stack detect`
    prints `stack: <name> (<confidence>) — <summary>` or `stack: none`, then one issue line each;
    `--json` is `{stack, confidence, summary, settings, issues: [{level, item, fix}], blocked}`;
    `--apply [<stack>]` calls `apply` after printing, unless blocked (then it writes "blocking
    issues; nothing applied" to stderr); `--apply` with no name applies the detected stack
    (`apply(app, report, None)`); an unblocked `--apply` outside a bull app raises `BullError`
    "`--apply` needs a bull app here", "run `bull init` in the app's folder, or cd into a bull app".
- Reference tests: v1-tests/test_adopt_status.py::test_start_needs_a_clean_tree_on_the_trunk, test_finish_waits_for_verify, test_abandon_keeps_the_trunk_and_carries_the_backlog, test_app_shell_tests_are_not_old_tests; v1-tests/test_adopt_detect.py::test_trunk_clashes_hooks_and_dirty_tree, test_submodules_block_and_nested_repos_need_fixing, test_apply_writes_the_detected_settings, test_json_and_blocking_issues
- Contract: see `docs/api/adoption.md` (generated; do not edit by hand)

### gates
- Purpose: the gate driver: runs a stack's gate steps per part, adds bull's own gates (`api`,
  `coverage`, `interface`, zero tests), records passes, reruns failed tests, decides after-merge
  skips, and runs journeys with service parts started and stopped.
- Depends on: foundation, gitrepo, events, settings, memo, stacks, parts, status, coverage, api, interfaces
- Files: Contracts/__init__.py, mocks/__init__.py | steps.py, passes.py, failed.py | driver.py, after_merge.py | journeys.py, report.py, cli.py
- Changes (module-tag-and-branch-share-a-name): after_merge.py
- Changes (faster-gates-for-low-risk-changes): Contracts/__init__.py, mocks/__init__.py, passes.py, driver.py, after_merge.py
- Changes (push-after-merge): driver.py, report.py
- Mocks (feature faster-gates-for-low-risk-changes, verify fix): `MockPassRecords.record` logs
  `("record", (app, sha, branch, command, parts, scope))`, so tests can see the scope recorded.
- Contract changes (faster-gates-for-low-risk-changes): new `PassScope` enum (`FULL = "full"`,
  `MODULE = "module"`); `PassRecord` gains `scope: PassScope`; `PassRecords.record` gains a last
  parameter `scope: PassScope = PassScope.FULL`.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class Gate(Enum):
      PREFLIGHT = "preflight"
      SETUP = "setup"
      BUILD = "build"
      TESTS = "tests"
      LINT = "lint"
      API = "api"
      COVERAGE = "coverage"
      INTERFACE = "interface"
      JOURNEYS = "journeys"


  class Verdict(Enum):
      PASS = "pass"
      FAIL = "fail"
      ABORTED = "aborted"


  class GateMode(Enum):
      MODULE = "module"
      FAST = "fast"
      FAILED = "failed"
      COVERAGE_REPORT = "coverage-report"
      ALL = "all"
      AFTER_MERGE = "after-merge"
      JOURNEYS = "journeys"


  @dataclass(frozen=True)
  class GateRequest:
      mode: GateMode
      module: str | None = None
      branch: str | None = None
      skip_coverage: bool = False


  @dataclass(frozen=True)
  class StepResult:
      gate: Gate
      part: str
      module: str | None
      verdict: Verdict
      labels: tuple[str, ...]
      seconds: float
      output_tail: str


  @dataclass(frozen=True)
  class GateRun:
      request: GateRequest
      verdict: Verdict
      steps: tuple[StepResult, ...]
      tests_run: int
      failed_ids: Mapping[str, tuple[str, ...]]
      coverage: tuple[CoverageReport, ...]
      recorded: bool
      note: str


  class PassScope(Enum):
      FULL = "full"
      MODULE = "module"  # feature faster-gates-for-low-risk-changes


  @dataclass(frozen=True)
  class PassRecord:
      sha: str
      branch: str | None
      command: str
      time: datetime
      parts: tuple[str, ...]
      scope: PassScope = PassScope.FULL


  class Gates(Protocol):
      def run(self, app: AppLayout, request: GateRequest) -> GateRun: ...
      def coverage(self, app: AppLayout, module: str) -> CoverageReport: ...
      def render(self, run: GateRun) -> str: ...


  class PassRecords(Protocol):
      def record(
          self,
          app: AppLayout,
          sha: str,
          branch: str | None,
          command: str,
          parts: Sequence[str],
          scope: PassScope = PassScope.FULL,
      ) -> None: ...
      def get(self, app: AppLayout, sha: str) -> PassRecord | None: ...
  ```
- Behavior spec:
  - steps: a gate step = the manifest argv with placeholders filled and the step environment from
    **Data models**; run from the part folder; labels from `bull-fail:` lines; non-zero without
    labels → label "<step> failed (exit N)"; each step appends a `gate_step` event (gate, part,
    module, verdict, seconds); output kept in `.bull/results/<part>/<step>.log`, last 40 lines in
    `output_tail`.
  - Unknown module → refused before running ("did you mean …" / module list); a module branch
    whose module isn't in status → refused.
  - MODULE (`gates <M>`), on the module's part: preflight (exit 2 → ABORTED, nothing else runs),
    setup, build_test (full suite with coverage), then for the module: lint, api, coverage (unless
    `--skip-coverage`), interface; while adopting (stages 1–5) also journeys and
    `BULL_ADOPT_MODE=1`, `BULL_SCOPE_MODULE=<M>`.
  - Module-only runs (feature faster-gates-for-low-risk-changes): while a feature is active (any
    feature stage), MODULE and COVERAGE_REPORT also get `BULL_SCOPE_MODULE=<M>`, so build_test runs
    only the module's tests (with coverage), not the full suite; `BULL_ADOPT_MODE` stays `0` and no
    journeys run. The module's coverage then comes from its own tests only. The first build (no
    feature, no adoption) keeps the full suite.
  - build_test results: the stack's `test_results(results)`; None or count 0 → fail `tests` "no
    tests ran" (even on exit 0); failed ids → fail `tests` (labels = ids); non-zero exit with no
    failed tests → fail `build`. Failed ids replace `.bull/results/<part>/failed.txt`; a passing run
    empties it.
  - FAST: preflight, build_test_fast(M), lint, api; never coverage; never records.
  - FAILED: for each part with ids in `failed.txt`, rerun_failed with them (tests_run = the number
    of ids); nothing to rerun → fail `tests`, label "no failed tests recorded; run `bull gates <M> --fast`" (nothing
    is rerun); never records.
  - COVERAGE_REPORT: as MODULE but stops after coverage and prints the report; never records.
  - ALL: per part in name order: preflight, setup, build_test once, then for each of the part's
    modules in build order lint, api, coverage, interface; then interface snapshots
    (`check_interface`) and `interfaces.problems`; then journeys for each part whose stack has
    `journeys`. With `--skip-coverage`, coverage is skipped and nothing is recorded.
  - JOURNEYS: journeys only, for every part whose stack has them; a part without them is reported
    "no journey tests" and skipped.
  - Journeys of a part: first starts each of `interfaces.parts_to_run(part)` (spawn `start` with a
    free 127.0.0.1 port, poll `ready` every 0.5 s until exit 0 or `ready_timeout` → fail `journeys`
    "<part> not ready"), passes `BULL_URL_<PART>=http://127.0.0.1:<port>`, runs `journeys`, then
    always runs `stop` and stops the spawned process (also when the journeys fail or raise); no
    process is left.
  - Pass recording (MODULE, ALL, AFTER_MERGE without skips): only when every step passes and the
    tree was clean before and after the run; writes `.bull/passes/<sha>.json`; a dirty tree →
    `recorded` false, note "not recorded: working tree has changes"; a failing run records nothing.
    A MODULE run scoped to the module (a feature active, or adopting) records scope `module` and,
    when recorded, the note "module tests only"; every other recorded run has scope `full`.
  - AFTER_MERGE(branch), on the base after a merge: when the branch head has a pass record and the
    paths changed between the branch head and HEAD all lie under `bookkeeping_paths`, record a pass
    for HEAD without running, with the branch record's scope (note "merge holds the gated code",
    plus "; module tests only" for a module scope); otherwise run ALL (scope `full`).
  - coverage(M): report from the last full run's data in `.bull/results/<part>/` (none → error "run
    `bull gates <M>` first"). The exclude list passed to coverage is the resolved `coverage.exclude`
    followed by `coverage.exclude_extra` (extras add to the defaults, never replace them).
  - render: one line per step (`✓`/`✗ gate part [module] — labels`), failing output tails, the
    coverage report (when it lists files without coverage data, followed by one hint line naming the
    marker in the part's stack comment syntax, e.g. `add "# coverage-exempt-file: <reason>" in the
    first 10 lines of a file that only declares types`), failed ids, then "recorded" or the note. `--json` gives `GateRun` as JSON.
    Exit 0 on pass, 1 on fail, 2 on aborted.
- Construction (internal; not contracts):
  - steps.py (unit 2): `PLACEHOLDERS` = python, stack_dir, app_root, part_root, results, module,
    module_src, module_tests, port, failed_ids. `fill(argv: Sequence[str], values: Mapping[str,
    str], failed_ids: Sequence[str] = ()) -> list[str]`: an argument that is exactly
    `{failed_ids}` becomes one argument per id (none → removed); every other `{name}` of
    `PLACEHOLDERS` inside an argument is replaced from `values` (a name missing from `values` →
    empty string); any other text, braces included, is kept as is. `step_env(base:
    Mapping[str, str], app: AppLayout, part: Part, stack: Stack, results: Path, settings_json:
    str, adopt: bool, scope_module: str | None) -> dict[str, str]`: `base` (normally
    `os.environ`) plus `BULL_PART`, `BULL_PART_ROOT`, `BULL_APP_ROOT`, `BULL_RESULTS`,
    `BULL_STACK_DIR` (`stack.home`), `BULL_ADOPT_MODE` (`1`/`0`), `BULL_SCOPE_MODULE` (module or
    ""), `BULL_SETTINGS`; paths absolute. `settings_json(settings: Settings, part: str | None) ->
    str`: `{r.key: r.value for r in settings.show(part)}` as JSON, keys sorted, tuples as lists.
    `StepOutput` (frozen): `exit: int, labels: tuple[str, ...], tail: str, seconds: float`.
    `LiveSteps(runner: Runner, events: EventLog, files: Files)`:
    `execute(step: str, argv: Sequence[str], cwd: Path, env: Mapping[str, str], results: Path) ->
    StepOutput` runs `runner.run(argv, cwd, env, None)`, writes stdout then stderr to
    `results/<step>.log` (`files.write_atomic`; a line break goes between them when both are
    non-empty and stdout doesn't end in one), labels = each stdout line starting `bull-fail:`
    with the prefix and surrounding spaces removed, in order; non-zero exit and no labels →
    `("<step> failed (exit N)",)`; `tail` = the log's last 40 lines. `result(gate: Gate, part: str,
    module: str | None, verdict: Verdict, labels: Sequence[str], seconds: float, tail: str) ->
    StepResult` builds the result and appends one `gate_step` event (data: gate value, part,
    module or None, verdict value, seconds); every step bull reports, its own gates included,
    goes through it.
  - passes.py (unit 2): `LivePassRecords(files: Files, clock: Clock)`; record writes
    `app.passes_dir / "<sha>.json"` per **Data models** (time = `clock.now()`, naive treated as
    UTC; `scope` written by value); get: missing file, invalid JSON, not an object, `format` ≠ 1, or a missing/mistyped
    field → None (never raises), else the `PassRecord` (time timezone-aware UTC). A missing
    `scope` reads as `FULL`; a `scope` that isn't `"full"` or `"module"` → None.
  - failed.py (unit 2): `read_failed(files: Files, results: Path) -> tuple[str, ...]` (lines of
    `results/failed.txt`, blanks and surrounding spaces dropped; missing → `()`),
    `write_failed(files: Files, results: Path, ids: Sequence[str]) -> None` (one id per line with
    a trailing newline; no ids → empty file).
  - driver.py (unit 3): `LiveGates(files: Files, git: Git, runner: Runner, events: EventLog,
    clock: Clock, stacks: StackRegistry, parts: Parts, triage: CoverageTriage, api: ApiSnapshots,
    passes: PassRecords, journeys: JourneyRunner, settings: Callable[[AppLayout], Settings],
    store: Callable[[AppLayout], StatusStore], refs: Callable[[AppLayout], Refs], memo:
    Callable[[AppLayout], Memo], interfaces: Callable[[AppLayout], Interfaces], python: str =
    sys.executable, environ: Mapping[str, str] | None = None)` (`environ` None → `os.environ`);
    it builds its own `LiveSteps(runner, events, files)`.
    - Modules come from `store(app).load().modules` (build order); a module's part is
      `parts.get(app, status.part or None)`, its stack `stacks.get(part.stack)`; the settings part
      argument is None for the implicit part (no `app.parts_dir / "<name>.toml"`), else the name.
      Results folder `app.results_dir / part.name`, created (parents too) before the part's
      first step. Placeholder values: python, `stack.home`, `app.root`, `part.root`, results,
      module, `parts.module_src`/`module_tests` (absolute; "" without a module).
    - Unknown module: a name matching one case-insensitively → `BullError("unknown module <m>",
      "did you mean <M>?")`; else fix "modules: a, b, c" (none → "this app has no modules
      yet"). MODULE/FAST/COVERAGE_REPORT without a module, or other modes with one → `BullError`;
      AFTER_MERGE without a branch → `BullError("gates --after-merge needs a branch", "run
      `bull gates --after-merge <branch>`")`.
      Module branch: `refs(app).module_for_branch(git.current_branch(root))` naming a module
      not in status → `BullError("branch <b> is for module <m>, which is not in status", "run
      `bull status init-modules` or switch branch")`; a detached HEAD (no current branch) skips
      this check.
    - Adopting = `status.adoption` set with stage ≤ 5. MODULE, FAST and COVERAGE_REPORT steps get
      `adopt=True, scope_module=M` only while adopting; ALL, JOURNEYS and FAILED steps get `adopt`
      while adopting and never a scope. (Feature faster-gates-for-low-risk-changes) While a feature
      is active (`status.feature` set), MODULE, FAST and COVERAGE_REPORT steps get
      `scope_module=M` with `adopt=False`; journeys stay adoption-only.
    - Step verdicts: exit 0 → pass, else fail; preflight exit 2 → `ABORTED` and nothing more runs
      (in ALL: no later part either). A setup failure stops that part's remaining steps, its
      journeys included (ALL goes on with the next part). build_test (and build_test_fast) gives a `TESTS` step and, on a
      non-zero exit with no failed ids, a `BUILD` fail step first; when it passes, one `BUILD`
      pass then `TESTS`; the `TESTS` step's seconds are the run's, `BUILD` 0. Failed ids
      (`TestRun.failed`) are written with `write_failed` after every build_test and
      build_test_fast (none → emptied). `tests_run` sums `TestRun.count`; `failed_ids` holds only
      parts with ids. Coverage is skipped (no step) when that part's build or tests failed. Every
      other step still runs after a fail, so one run shows every problem.
    - Bull's own steps: `API` from `api.check(app, M)` (not ok → labels ("contract differs from
      docs/api/<M>.md",), tail = the diff's last 40 lines); `COVERAGE` from `coverage(app, M)`
      (not clean → labels ("coverage not clean for <M>",); the report goes into `GateRun.coverage`
      whether clean or not); `INTERFACE` (module) from `interfaces(app).check_module(app,
      memo(app), M)` (labels "<interface>: <item> — <fix>" per failed item; no results → pass).
      ALL's app-wide `INTERFACE` step (part "", module None) collects `api.check_interface` of
      every `memo.interfaces` entry (labels "interface <Name> differs from its snapshot") and
      `interfaces(app).problems(memo)` as labels. seconds = measured wall time.
    - Journeys go through `journeys.run(...)` (journeys.py); a part whose stack has no
      `gates.journeys` gets no step (JOURNEYS mode adds "no journey tests: <part>" to the note).
      (Feature push-after-merge) Before each journeys step the driver removes `<results>/journeys/`
      (the part's results folder); after it, `stack.readers.test_results(<results>/journeys)`, when
      not None, adds its `count` to `tests_run` (its failed ids are not written: `--failed` doesn't
      rerun journeys). A stack whose journeys leave nothing there adds no count.
    - Verdict: ABORTED if any step aborted, else FAIL if any failed, else PASS. Recording (MODULE,
      ALL, AFTER_MERGE, not `skip_coverage`): `git.is_clean(root)` before the first step and after
      the last, verdict PASS → `passes.record(app, git.head(root, "HEAD"), current branch,
      command, parts run, scope)` (scope `MODULE` for a MODULE run with a scope module, else
      `FULL`; a recorded `MODULE`-scope run's note is "module tests only") (no commit at HEAD → `BullError("no commit at HEAD", "commit before
      recording a gate pass")`) with command "gates <M>", "gates --all" or "gates --after-merge
      <branch>"; notes, the first that applies: failed/aborted → "not recorded: gates failed";
      skip_coverage → "not recorded: coverage skipped"; dirty → "not recorded: working tree has
      changes"; FAST, FAILED,
      COVERAGE_REPORT, JOURNEYS → "not recorded: partial run (<mode value>)" (FAILED with nothing
      to rerun: verdict FAIL, one `TESTS` fail step (part "", module None, seconds 0) with that label, note
      "no failed tests recorded"; JOURNEYS notes joined with "; ").
    - FAILED: parts in `parts.all` order; a part with ids → one `TESTS` step from rerun_failed
      (`fill(..., failed_ids=ids)`); pass → `failed.txt` emptied; fail → replaced by
      `test_results(results).failed` when that returns ids, else kept; tests_run = number of ids.
    - coverage(app, M): no `test_results(results)` for the module's part → `BullError("no coverage
      data for <M>", "run `bull gates <M>` first")`; exclude = `coverage.exclude` +
      `coverage.exclude_extra` (part's settings; for these and `bookkeeping_paths` a string value
      counts as a one-item list, "" as empty, any other non-list → `BullError("setting <key> must
      be a list of strings")`); `triage.sources(parts.module_src(part, M),
      part.root, manifest.source_glob, exclude)`, `stack.readers.uncovered(part.root, sources,
      results)`, `triage.report(M, sources, data, manifest.comment)`. LiveGates remembers each
      reported module's stack comment for render.
    - render delegates to `report.render(run, triage, comments)` (`comments`: module → comment
      remembered by this instance; unknown → "#").
  - after_merge.py (unit 3): `after_merge_skip(app: AppLayout, branch: str, git: Git, passes:
    PassRecords, bookkeeping: Sequence[str]) -> PassRecord | None`: a `branch` that names both a
    branch (`git.branch_exists`) and a tag (`git.tags(root, branch)` holds it exactly) →
    `BullError("<branch> names both a branch and a tag", "use `refs/heads/<branch>`")`, since git
    would pick the tag; `refs/heads/<name>` is explicit and never refused. Branch head
    (`git.head(root, branch)`; None → `BullError("no branch <branch>")`) has a record and every
    `git.changed_paths(root, head, "HEAD")` path is bookkeeping → that record, else None. A
    bookkeeping entry ending in `/` matches paths under it; otherwise the exact path or paths
    under `<entry>/`. LiveGates: a record → `passes.record` for HEAD with the record's parts and
    scope and command "gates --after-merge <branch>", a `GateRun` with no steps, tests_run 0,
    recorded True, note "merge holds the gated code" (plus "; module tests only" when the scope is
    `MODULE`); None → an ALL run whose request stays AFTER_MERGE.
  - journeys.py (unit 4): `JourneyRunner(runner: Runner, steps: LiveSteps, clock: Clock, sleep:
    Callable[[float], None] = time.sleep, free_port: Callable[[], int] = <bind 127.0.0.1:0>)`;
    `run(part: Part, stack: Stack, env: Mapping[str, str], values: Mapping[str, str], results:
    Path, providers: Sequence[Provider], adopt: bool) -> StepResult` where `Provider` (frozen) =
    `part: Part, stack: Stack, env: Mapping[str, str], values: Mapping[str, str], results:
    Path`, built by the driver from `interfaces(app).parts_to_run(memo, part.name)`. Per
    provider in order: port = `free_port()`, `runner.spawn(fill(run.start, values+port),
    provider.part.root, provider.env, results/"run.log")`, then `runner.run(fill(run.ready, …))`
    every 0.5 s (`sleep`) until exit 0 or `clock.now()` passes start + `ready_timeout` → `JOURNEYS`
    fail, labels ("<provider> not ready",), journeys not run. Then `execute("journeys", …)` with
    `BULL_URL_<PROVIDER UPPER>=http://127.0.0.1:<port>` added to `env`. In a `finally`, for each
    started provider (reverse order): `runner.run(fill(run.stop, …))` (errors ignored) and
    `spawned.stop(5.0)`. The step's part is `part.name`, module None.
  - report.py (unit 4): `render(run: GateRun, triage: CoverageTriage, comments: Mapping[str, str])
    -> str`: per step `✓`/`✗`/`!` (aborted) `<gate> <part>[ <module>]` (empty part left out) and
    ` — <labels joined by "; ">` when it has labels; then per failed/aborted step with a tail
    `--- <gate> <part> output ---` and the tail; then each coverage report with `triage.render`,
    followed (when it has no_data) by the hint `add "<comment> coverage-exempt-file: <reason>" in
    the first 10 lines of a file that only declares types`; then `failed tests (<part>):` and one
    id per line; then "<n> tests run" (feature push-after-merge: a JOURNEYS run that counted no
    tests says "journey tests not counted" instead); last "recorded" (plus the note on the next line when
    non-empty) or the note. `run_json(run: GateRun) -> dict[str, object]`: dataclass fields,
    enums by value, paths POSIX strings, coverage reports with `clean` added, exemption `lines`
    null for whole-file.
  - cli.py (unit 4; decisions-log convention): `register(commands, gates: Callable[[], Gates],
    app: Callable[[], AppLayout], triage: Callable[[], CoverageTriage]) -> None` adds `gates` and
    `coverage`. `gates`: exactly one of `<M>`, `--failed`, `--all`, `--after-merge <branch>`,
    `--journeys`; `--fast`/`--coverage-report` only with `<M>` (not together); `--skip-coverage`
    only with `<M>` or `--all` (not with `--fast`/`--coverage-report`); else `BullError`. Prints
    `render(run)` or, with `--json`, `run_json(run)`; exit 0 pass, 1 fail, 2 aborted. `coverage
    <M> [--json]`: `triage.render(report)` or the report as JSON; exit 0 clean, else 1.
- Reference tests: v1-tests/test_gate_speed.py::test_skips_when_the_merge_holds_the_gated_code, test_ungated_bookkeeping_commits_on_the_base_still_skip, test_runs_everything_when_the_base_moved, test_runs_everything_without_an_earlier_gated_commit, test_runs_everything_when_another_module_changed, test_runs_everything_when_the_branch_head_was_not_gated, test_reruns_only_what_failed, test_a_passing_run_clears_the_list, test_module_runs_are_scoped_only_while_adopting, test_zero_tests_fail_the_run; v1-tests/test_gates_and_coverage.py::test_only_full_runs_record_a_pass, test_dirty_tree_records_nothing, test_failures, test_exclude_extra_adds_to_default; v1-tests/test_parts.py::test_gates_run_the_module_part, test_gates_all_covers_every_part, test_failed_tests_rerun_in_their_part, test_unknown_module_names_the_right_one, test_ui_tests_only_where_the_stack_defines_them; v1-tests/test_adopt_gates.py::test_full_runs_add_journey_tests_while_adopting, test_normal_app_and_stage_6_use_the_normal_gates, test_failing_journey_test_fails_the_run, test_no_modules_yet
- Contract: see `docs/api/gates.md` (generated; do not edit by hand)

### mergequeue
- Purpose: the merge queue (feature merge-queue-and-night-run): accepted features wait here instead
  of merging at acceptance; `bull queue run` tests and merges them onto the trunk in order, and
  `bull queue fix` reopens one that failed. Plain bull: no agents, no usage checks.
- Depends on: foundation, gitrepo, settings, memo, status, features, gates
- Files: Contracts/__init__.py, mocks/__init__.py | bookkeeping.py | queue.py, fix.py, cli.py | lock.py | push.py
- Changes (reopen-finished-units): fix.py
- Changes (park-and-unpark): fix.py
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, queue.py, cli.py, lock.py
- Changes (push-after-merge): Contracts/__init__.py, mocks/__init__.py, queue.py, cli.py, push.py
- Contract changes (push-after-merge): new `PushOutcome`, `PushResult` and the `TrunkPusher`
  protocol; `QueueRun` gains a last field `push: PushResult | None = None`; `mocks` gains
  `MockTrunkPusher`. Existing declarations otherwise unchanged.
- Contract changes (night-run): `MergeQueue.run` gains a last parameter `tag: bool = True`; new
  `QueueLockedError`, `LockInfo`, `ScheduleInfo`, and the `QueueLock` and `QueueSchedule`
  protocols (`QueueSchedule` is implemented by night); `mocks` gains `MockQueueLock` and
  `MockQueueSchedule`. Existing declarations otherwise unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class Outcome(Enum):
      MERGED = "merged"
      FAILED = "failed"
      CONFLICT = "conflict"
      HELD = "held"


  @dataclass(frozen=True)
  class QueueEntry:
      position: int
      slug: str
      title: str
      branch: str
      base: str | None


  @dataclass(frozen=True)
  class EntryResult:
      slug: str
      outcome: Outcome
      queue_branch: (
          str | None
      )  # the queue/<date>/<slug> branch it was merged and tested on
      sha: str | None  # MERGED: the trunk's new head
      detail: tuple[
          str, ...
      ]  # FAILED: "<gate>: <label>" lines; CONFLICT: paths; HELD: the reason


  @dataclass(frozen=True)
  class QueueRun:
      results: tuple[EntryResult, ...]
      push: PushResult | None = None  # feature push-after-merge


  @dataclass(frozen=True)
  class FixResult:
      slug: str
      branch: str
      conflicts: tuple[str, ...]


  @dataclass(frozen=True)
  class MergedFile:
      text: str
      conflicts: tuple[str, ...]  # empty when clean; memo: "docs/outline.md § <heading>"


  class Bookkeeping(Protocol):
      def paths(self) -> tuple[str, ...]: ...
      def merge(
          self,
          path: str,
          base: str | None,
          ours: str | None,
          theirs: str | None,
          memo: str | None = None,
      ) -> MergedFile: ...


  class MergeQueue(Protocol):
      def entries(self) -> list[QueueEntry]: ...
      def move(self, slug: str, position: int) -> None: ...
      def remove(self, slug: str) -> list[str]: ...
      def run(
          self, slug: str | None = None, tag: bool = True
      ) -> QueueRun: ...  # tag: night-run
      def fix(self, slug: str) -> FixResult: ...
      def render(self, run: QueueRun) -> str: ...


  # feature night-run
  class QueueLockedError(BullError): ...


  @dataclass(frozen=True)
  class LockInfo:
      holder: str
      pid: int
      host: str
      since: datetime  # holder: "night" | "queue run"


  class QueueLock(Protocol):
      def acquire(self, root: Path, holder: str) -> str: ...  # the token
      def release(self, root: Path, token: str) -> None: ...
      def holder(self, root: Path) -> LockInfo | None: ...


  @dataclass(frozen=True)
  class ScheduleInfo:
      hour: int
      stop_at: int
      apps: tuple[Path, ...]
      installed: bool


  class QueueSchedule(Protocol):
      def on(self, app: Path) -> ScheduleInfo: ...
      def off(self, app: Path) -> ScheduleInfo: ...
      def show(self) -> ScheduleInfo: ...


  # feature push-after-merge
  class PushOutcome(Enum):
      PUSHED = "pushed"
      UP_TO_DATE = "up-to-date"
      NO_REMOTE = "no-remote"
      FAILED = "failed"


  @dataclass(frozen=True)
  class PushResult:
      outcome: PushOutcome
      remote: str | None
      refs: tuple[str, ...]  # PUSHED: short names the remote gained or moved
      detail: tuple[str, ...]  # FAILED: "<ref> (rejected: <reason>)" lines or git's message


  class TrunkPusher(Protocol):
      def enabled(self) -> bool: ...
      def push(self, root: Path) -> PushResult: ...
      def render(self, result: PushResult) -> str: ...
  ```
- Behavior spec:
  - entries: `features.merge_queue()` as `QueueEntry`s, positions 1…n, `branch` =
    `feature/<slug>/main`, `base` = the item's `from`.
  - move(slug, position): on the trunk with a clean tree (else refused: "switch to <trunk>" / "commit
    first"); the slug must be in the merge queue ("<slug> is not in the merge queue", hint `bull
    queue`) and the position within 1…n; the item is placed so that it holds that position among the
    queue's items (`Backlog.place`); commit `docs: merge queue: <slug> to position <n>`. The run
    order still puts a base first (below), whatever the positions.
  - remove(slug): same refusals; the item becomes `abandoned` (its branch is kept; the trunk is
    untouched); commit `docs: merge queue: remove <slug>`; returns the queued features whose base
    (directly or through others) was `<slug>`; the cli prints them as now held.
  - run(slug): refused unless the tree is clean, the app is accepted and no adoption is active (a
    feature may be active: run returns to the branch it started on). Order: the queue's order,
    except that an entry whose base is still in the queue runs right after that base (stable). With
    `slug`, only that entry and its bases still in the queue (bases first); a slug not in the queue
    → refused. Nothing queued → an empty run (render: "The merge queue is empty."). For each entry:
    - Held, not tried: its base failed, conflicted or was held earlier in this run → "waits for
      <base>"; its base is neither in the queue nor merged (abandoned, dropped) → "its base <base>
      left the queue".
    - Its branch missing → FAILED "branch feature/<slug>/main is missing".
    - Creates `queue/<YYYY-MM-DD>/<slug>` (today's date from the clock; `-2`, `-3`, … when taken)
      from the trunk's head and switches to it; `git.merge(feature/<slug>/main)`. bull then writes
      each bookkeeping path (`Bookkeeping.paths()`) from `Bookkeeping.merge` (base = the merge base's
      version, ours = the queue branch's, theirs = the feature branch's), the memo first and status
      with the merged memo, conflicted by git or not, and marks the item `merged` in the merged
      backlog. Any other conflicted path, or a bookkeeping conflict → `abort_merge`, CONFLICT with
      the paths. Else commit `Merge feature/<slug>/main (merge queue)`.
    - `Gates.run(app, GateRequest(GateMode.ALL))` on the queue branch (it records a full pass). Not
      PASS → FAILED, detail = each failing step's `<gate>: <label>` (at most 10, then "… and n
      more"); the queue branch is kept to look at; the trunk doesn't move.
    - PASS → `git.fast_forward(<trunk>, <queue branch>)`, tag `feature/<slug>/accepted` at the new
      head, MERGED with that sha. The next entry's queue branch starts from it.
    - Queue branches are never deleted.
    - (Verify) An error inside one entry (a `BullError`, e.g. its branch already merged, a failing
      branch creation or gates that can't run) → that entry FAILED with the error message as its
      detail (any merge aborted, the trunk unmoved); later entries still run or are held as above.
  - render: one line per result: "merged <slug> (<short sha>, tag feature/<slug>/accepted)",
    "failed <slug> on <queue branch>: <detail>; fix with `bull queue fix <slug>`", "conflict <slug>:
    <paths>; fix with `bull queue fix <slug>`", "held <slug>: <reason>"; then "<n> merged, <m> left
    in the queue".
  - fix(slug): refused unless on the trunk with a clean tree, the app accepted, no adoption, no
    active feature ("finish or accept <active> first") and the slug in the merge queue. On the
    trunk: the item becomes `active`, `status.resume_feature(slug)`, commit `chore: fix queued
    feature <slug>`. Switches to `feature/<slug>/main`, makes the same changes there and commits
    the same message, then merges the trunk into it (`git.merge(<trunk>)`, bookkeeping paths as in
    run, with ours = the feature branch's). Clean → commit `Merge <trunk> into feature/<slug>/main`,
    `conflicts` empty. Other conflicts → the merge is left in progress, the bookkeeping files
    already written, and `conflicts` lists the paths; the cli prints them with "resolve these
    through their modules, then commit the merge" and exits 1. (Verify) Each bookkeeping file bull
    wrote without a bookkeeping conflict of its own is staged (`git.stage`), so git no longer shows
    it conflicted and `conflicts` lists only what is left to resolve. The feature is then fixed as
    a verify fix and accepted again (`bull feature accept`; its place in the queue: features
    `accept`).
    (Verify) A feature `queue remove` took out can be fixed too: fix also takes a slug whose trunk
    item is `abandoned` when `feature/<slug>/main` exists and that branch's own backlog has the
    item `accepted` (a feature abandoned during its cycle has it `active` there, and stays
    refused). It is reopened the same way. The refusal for any other slug stays "<slug> is not in
    the merge queue".
  - Bookkeeping.paths: `.bull/status.json`, `.bull/backlog.json`, `docs/outline.md`. merge(path, …):
    a missing side counts as empty; for `.bull/status.json` and `.bull/backlog.json` it works on the
    JSON as **Data models** fixes it, writing it as bull writes JSON:
    - `.bull/backlog.json`: items by slug; an item changed on one side only → that side's; changed
      on both → ours; order: ours, then items only theirs has, in their order.
    - `.bull/status.json`: every field except `modules` from ours (`format` is 1 even when ours is
      missing). Modules by name: changed on one
      side only → that side's; changed on both → rebuilt from the merged memo (`memo`): one unit per
      `Files:` group, every unit `done` with attempts 1, the module `done`, its scan kept from
      ours, which needs both sides' entries `done` (else a conflict "module <M> is not done on both
      sides"); module order = the merged memo's build order, then modules the memo doesn't list in
      ours' order.
    - `docs/outline.md`: split into the text before the first `## ` heading and one section per `## `
      heading. `## Decisions log` and `## Features`: base's lines, then the lines ours added, then
      the lines theirs added that ours doesn't have (both append; nothing is dropped). Every other
      section: `git.merge_text(base, ours, theirs)` on that section; a conflict → `docs/outline.md §
      <heading>` (the text keeps git's markers). A section only one side has → kept.
    A `## ` line inside a ``` fenced block is not a heading (it stays in its section); when the
    merged memo is put back together, a part that doesn't end in a newline gets one, so a heading
    always starts its own line.
  - Guards (coverage triage; auto-approved, defensive): Bookkeeping.merge of a path not in
    `paths()` → BullError "not a bookkeeping file"; a JSON side that doesn't parse, isn't an object,
    has `items`/`modules` that isn't a list, or a record without a string `slug`/`name` →
    `FileFormatError` naming the path; a module changed on both sides with no `memo` given, or missing
    from the merged memo → ours' entry kept and a conflict naming the module. run: a cycle in bases
    stops the walk (each entry once); gates not PASS with no labelled failing step → detail "gates
    aborted" / "gates failed"; the merged backlog not valid JSON or without an `items` list →
    `FileFormatError`; any error after `git.merge` on a queue branch → `abort_merge`, the error
    re-raised, and run still returns to its starting branch. fix: `feature/<slug>/main` missing →
    BullError "branch … is missing" before any change; an error from the bookkeeping merge (not a
    conflict) → `abort_merge` and the error re-raised (the two reopen commits stay).
  - cli: `bull queue` lists position, slug, `from` (or `-`) and title; empty → "The merge queue is
    empty."; `--json` → `{"entries": [{position, slug, title, branch, from}]}`. `queue move`,
    `queue remove`, `queue fix` print what they did. `queue run [<slug>] [--json]` prints `render`
    (or the run as JSON: results with `slug`, `outcome`, `queue_branch`, `sha`, `detail`); exit 0
    when every entry merged (or none was queued), else 1.
    (Verify) After `queue move`, the cli also prints a line for each queued feature now listed
    before a base still in the queue: "<slug> still runs after its base <base>" (from `entries()`;
    `move` itself is unchanged). After `queue remove`, it also prints "bring it back with `bull
    queue fix <slug>`".
  - Resume a set-aside feature (feature reopen-finished-units): fix.py's `LiveFeatureResumer`
    implements features' `FeatureResumer`. resume(slug): refused before any change unless on the
    trunk with a clean tree, the app accepted, no adoption, no active feature ("finish or accept
    <active> first"), the trunk's item `abandoned` (unknown → "no feature <slug>"; `queued` → "start
    it with `bull feature start <slug>`"; any other state → "<slug> is <state>, not set aside"),
    `feature/<slug>/main` existing ("branch … is missing"), the branch's own backlog item `active`
    (`accepted` → "<slug> was accepted: use `bull queue fix <slug>`") and the branch's own
    `.bull/status.json` (read with `git show`) holding active feature `<slug>` (its track is the
    one resumed). A damaged branch file is refused the same way, before any change: invalid JSON in
    the branch's `.bull/status.json` or `.bull/backlog.json`, a backlog `items` that is not a list
    or an item `state` that is not a string (read as "not `active`"), or a malformed feature track
    (stage not an integer, checkpoints not a list of strings) → "… has an unreadable feature
    track". On the trunk: the item becomes `active`, `status.resume_feature(slug, track)`,
    commit `chore: resume feature <slug>`. Switches to `feature/<slug>/main` (its own files already
    say active; nothing to commit there) and merges the trunk into it exactly as fix does
    (bookkeeping paths, staging, clean → commit `Merge <trunk> into feature/<slug>/main`, other
    conflicts left in progress and listed). Returns `ResumeResult(slug, branch, track.stage,
    conflicts)`. `LiveMergeQueue.fix` and the resumer share the trunk-merge code in fix.py.
  - The night run (feature night-run):
    - run(slug, tag=False): exactly as run, except that a passing entry gets no
      `feature/<slug>/accepted` tag (the night tags once the trunk itself moved; its night branch
      is the trunk inside the night worktree, through `BULL_BASE_BRANCH`). render then says
      "merged <slug> (<short sha>, not tagged yet)".
    - The queue lock (lock.py): run takes it (holder `queue run`) before anything else and gives
      it back when it ends, error or not. acquire(root, holder): the file `<common_dir>/bull-queue.lock`
      (Data models) created exclusively with a new random token. When it already exists: a lock
      whose `host` is this machine and whose `pid` no longer runs is stale and taken over (replaced);
      otherwise → `QueueLockedError` "a night run is merging (since <time>, pid <n>)" (holder
      `night`) or "a queue run is in progress (since <time>, pid <n>)", fix "wait for it to finish".
      Reentry: when the environment variable `BULL_QUEUE_LOCK` equals the lock's token, acquire
      returns that token and release leaves the file alone (the night holds the lock while its own
      `bull queue run` and `bull night merge` run inside it). release(root, token): removes the file
      only when it holds that token. holder: the lock's info, or None (no file, or a stale one).
      A lock file that doesn't parse counts as held, with holder "unknown" and the file's
      modification time; the error's fix names the file to delete once no run is going.
      (Coverage triage; auto-approved, defensive) When the exclusive create finds a file and the
      re-read then finds none (another run took and released the lock in between) →
      `QueueLockedError` "the queue lock was taken and released by another run", fix "try again".
      An unparseable lock file that is gone by the time its modification time is read counts as no
      lock.
    - cli: `queue run [<slug>] [--no-tag]` passes `tag=False` with `--no-tag` (what the night
      uses). `queue schedule` prints the schedule (`QueueSchedule.show`): "night run at HH:00, no
      new work from HH:00", then each opted-in app's path, or "no app takes part"; plus "launchd job
      not installed" when no app does. `queue schedule on|off` (in an app) calls `on`/`off` with the
      app root and prints the same; `--json` → `{hour, stop_at, apps, installed}`. The schedule is
      given to `register` as `schedule: Callable[[], QueueSchedule]`.
  - Push after merge (feature push-after-merge; push.py `LiveTrunkPusher`):
    - enabled(): the `push.enabled` setting.
    - push(root): the trunk (`Refs.trunk`) and its remote (`git.push_remote(root, <trunk>)`; None →
      NO_REMOTE, nothing run). Pushes in one `git.push` (timeout 120 s), never forced:
      `refs/heads/<trunk>`, then every local tag matching `feature/*/accepted` (`git.tags`), in
      order (tags the remote already has come back `up-to-date`; this is how tags an earlier
      failed push left behind go too). No other branch or tag is ever pushed. Every ref `new` or
      `updated` → their short names in `refs` (the trunk first), PUSHED; none changed →
      UP_TO_DATE; any `rejected` → FAILED, `detail` one "<short name> (rejected: <reason>)" per
      rejected ref, leaving out refs rejected only with the reason "atomic push failed" (all of them
      when every rejection has that reason), `refs` empty (the push is atomic, so nothing went); a `GitError` → FAILED with its message
      (first line) as `detail`. Nothing is undone: the trunk and the tags stay as they are
      locally. push never raises a `GitError`.
    - render: PUSHED → "pushed <trunk> and <n> tags to <remote>" (no tags pushed → "pushed
      <trunk> to <remote>"; only tags → "pushed <n> tags to <remote>"; "1 tag" for one);
      UP_TO_DATE → "<remote> already has <trunk> and its tags"; NO_REMOTE → "not pushed: no
      remote"; FAILED → "push to <remote> failed: <detail joined by '; '>; the merge and tags stay
      local, `bull queue push` retries" ("the remote" for <remote> when the result has none).
    - run(slug, tag=True): after the last entry, only when at least one entry is MERGED and
      `pusher.enabled()`: `push = pusher.push(app root)` (after run is back on its starting
      branch; the lock still held). Otherwise `push` is None. run(tag=False) (the night) never
      pushes: the night pushes once its trunk moved. A failed push changes no entry's outcome.
      render adds the pusher's line after the results, before the "<n> merged" line, when `push`
      is set.
    - cli: `queue run`'s exit code is also 1 when `push` is FAILED; `--json` gains `"push": null |
      {outcome, remote, refs, detail}`. `bull queue push [--json]` (new): `pusher.push(app root)`
      whatever `push.enabled` says (asking is the opt-in), with no lock, from any branch and with
      a dirty tree (it pushes refs, not the working tree); prints `render` (or the result as
      JSON); exit 1 when FAILED, else 0.
  - Parking follows the trunk (feature park-and-unpark): when fix or resume merges the trunk into
    a feature branch, the merged `.bull/status.json` takes `parked` from the trunk's (theirs')
    file, not the branch's: the trunk's value when it has one, else `null` (a missing field or a
    missing file counts as `null`). The rest of the bookkeeping merge is unchanged. So a feature
    started while another was parked doesn't keep showing that one as parked after it was
    unparked. `queue run` is unchanged (there ours is already the trunk).
    (Coverage triage; auto-approved, defensive) A merged status text that isn't JSON (e.g. it
    still holds conflict markers) or isn't a JSON object is written as merged, with no `parked`
    change; when the merged `parked` already equals the trunk's, the merged text is kept as is.
- Construction (internal; not contracts): queue.py `LiveMergeQueue(app: AppLayout, git: Git,
  files: Files, clock: Clock, refs: Refs, store: StatusStore, backlog: Backlog, cycle:
  FeatureCycle, gates: Gates, bookkeeping: Bookkeeping)` holds entries, move, remove, run and
  render; fix.py holds `fix` as a function `fix_queued(...)` that `LiveMergeQueue.fix` calls with
  its collaborators; bookkeeping.py `LiveBookkeeping(git: Git, root: Path, memo_reader:
  MemoReader)`. cli.py `register(commands, queue: Callable[[], MergeQueue])`.
  (Feature reopen-finished-units) fix.py `LiveFeatureResumer(app: AppLayout, git: Git, files:
  Files, refs: Refs, store: StatusStore, backlog: Backlog, bookkeeping: Bookkeeping)`.
  (Feature night-run) lock.py `LiveQueueLock(git: Git, files: Files, clock: Clock, env:
  Mapping[str, str], pid_alive: Callable[[int], bool], host: str)`; `LiveMergeQueue` gains a last
  argument `lock: QueueLock`. cli.py `register(commands, queue, schedule, app_root: Callable[[], Path]
  = Path.cwd)` (`app_root`: the app found, for `schedule on|off`).
  (Feature push-after-merge) push.py `LiveTrunkPusher(git: Git, settings: Settings, refs: Refs)`;
  `LiveMergeQueue` gains a last argument `pusher: TrunkPusher`; cli.py `register` gains a last
  argument `pusher: Callable[[], TrunkPusher] | None = None` (`queue push` registered only when
  given).
- Reference tests: none.
- Contract: see `docs/api/mergequeue.md` (generated; do not edit by hand)

### tweak
- Purpose: tweak rounds (feature tweak-flow): quick, look-only changes (views and styles, the files
  a stack's `tweak_glob` names) committed one round at a time with no gates between them; on accept
  the touched files' units are reopened for the normal Stage 5 loop. Inside the active feature (its
  stage 4, or stage 6 before acceptance), stand-alone as a short feature, or in the first build (its
  stage 4, or stage 6 before `app-accepted`; widened 2026-12-03). Plain bull: no agents.
- Depends on: foundation, gitrepo, memo, stacks, parts, status, features
- Files: Contracts/__init__.py, mocks/__init__.py | look_files.py, memo_changes.py | tweaks.py, cli.py
- Changes (tweak-flow): Contracts/__init__.py, mocks/__init__.py, tweaks.py, cli.py
- Contract changes (tweak-flow): `TweakInfo.slug` and `TweakAccepted.slug` become `str | None`, and
  `Tweaks.discard` returns `str | None` (None in the first build, which has no feature slug).
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class TweakInfo:
      slug: str | None
      part: str
      standalone: bool
      start: str  # slug None: the first build
      rounds: tuple[TweakRound, ...]  # status.Contracts.TweakRound
      touched: tuple[str, ...]  # look files changed since start, app-relative POSIX


  @dataclass(frozen=True)
  class TweakAccepted:
      slug: str | None
      touched: tuple[str, ...]
      reopened: Mapping[str, tuple[int, ...]]  # module -> reopened unit numbers
      outside_modules: tuple[str, ...]  # touched look files in no module folder (no unit)
      stage: int  # the feature's (first build: the app's) stage afterwards


  class LookFiles(Protocol):
      def patterns(self, app: AppLayout, part: str) -> tuple[str, ...]: ...
      def is_look_file(self, app: AppLayout, path: Path, part: str) -> bool: ...


  class Tweaks(Protocol):
      def start(self, title: str | None = None, part: str | None = None) -> TweakInfo: ...
      def round(self, what: str) -> TweakInfo: ...
      def undo(self) -> TweakInfo: ...
      def restart(self) -> TweakInfo: ...
      def accept(self) -> TweakAccepted: ...
      def discard(self) -> str | None: ...  # the slug (None in the first build)
      def info(self) -> TweakInfo | None: ...
  ```
- Behavior spec:
  - LookFiles.patterns(app, part): the part's stack manifest `tweak_glob` (one-part app: the app's
    stack; unknown part → `BullError` naming the known parts). is_look_file(path): `path`
    (absolute, or relative to the app root) is inside the part's `source_dir` and its path relative
    to `source_dir` matches a pattern: `*` matches within one segment, `**` any number of segments
    (none included), matched segment by segment, case-sensitive; paths with `..` are resolved
    against the app root first; outside the app or outside `source_dir` → False; no patterns →
    False.
  - Every command except `info` runs in an app (`status.load()`), refuses during an adoption, and
    commits what it changes (git `commit_all`). Every command except `start` needs open rounds ("no
    tweak rounds are open", fix "`bull tweak start`") and the current branch: `feature/<slug>/main`
    of the active feature, or in the first build the trunk ("switch to <branch> first").
  - First build (no feature active, before `app-accepted`; widened 2026-12-03): commit messages
    carry no slug (`chore: tweak rounds open`, `tweak: <what>`, `tweak: undo <what>`, `tweak: start
    over`, `chore: tweak accepted`, `tweak: discard`); `slug` is None and `standalone` false.
  - A repository with no commit (`git.head` → None) → refused ("the repository has no commit
    yet", fix: commit once), nothing written (auto-approved, defensive).
  - start(title, part): the part: `part`, or the only part; in an app with parts and no `part` →
    refused ("say which part: `--part <name>`"); a `part` that isn't a part of the app → refused
    ("no part named …", listing the known parts) (auto-approved, defensive). Its stack has no
    `tweak_glob` → refused ("the <stack> stack declares no look files (`tweak_glob`), so it can't
    be tweaked"). Tree not clean → refused ("commit first"). All refusals are checked before any write.
    - A feature is active: `title` given → refused ("a feature is active (<slug>): run `bull
      tweak start` without a title to tweak inside it"); else on `feature/<slug>/main`,
      `status.open_tweak(head, part)` (its stage refusal applies) and commit `chore(<slug>): tweak
      rounds open`.
    - No feature active, before `app-accepted` (the first build): `title` given → refused ("a
      stand-alone tweak needs an accepted app", fix: "run `bull tweak start` without a title at the
      prototype stage (4) or verify (6)"); else on the trunk, `status.open_tweak(head, part)` (its
      stage refusal applies) and commit `chore: tweak rounds open`.
    - No feature active, after `app-accepted`: no `title` → refused ("give a title for a stand-alone
      tweak"). Else on the trunk, all refusals checked before any write (a clean trunk, no branch
      `feature/<slug>/main` for the slug the title will get, which is `IdeaReader.slug(title,
      <every backlog item's slug>)`, the same rule `Backlog.add` uses, `-2` suffix included; a
      title giving an empty slug → refused, "give the tweak a title with letters or digits"):
      `Backlog.add(Idea(title, "Stand-alone
      tweak."), tweak=True)`, commit `docs: queue feature <slug>` (the item and its brief, so the
      tree is clean again; verify fix 2026-12-03), then `FeatureCycle.start(slug, tweak=True)` (it
      commits on the trunk and switches to `feature/<slug>/main`); then `status.open_tweak(head,
      part)` (head read then, on the feature branch) and commit `chore(<slug>): tweak rounds open`.
    - Rounds already open → refused ("tweak rounds are already open: accept or discard them
      first").
  - round(what): `what` trimmed, empty → refused ("say what the round changed"). The changed
    paths (`git.dirty_paths`) must all be look files of the tweak's part (else refused listing the
    others: "a tweak round holds only view and style files: <paths>", with the hint "commit memo or
    brief edits first; undo other changes, or make them in a feature (`bull feature add`)"); none →
    refused ("nothing
    changed since the last round"). Then `status.set_rounds(rounds + [TweakRound(head, what)])` and
    commit `tweak(<slug>): <what>` (the look files and status.json in one commit).
  - undo: no rounds → refused ("no round to undo"); tree not clean → refused ("commit the round
    with `bull tweak round` first"). Puts every look file back as it was at the last round's
    `before` (for each look file in `git.changed_paths(before, HEAD)`: its text at `before` from
    `show_file`, or deleted when it didn't exist there), drops that round, commits `tweak(<slug>):
    undo <what>`. No history is rewritten.
  - restart: the same with `start` and every round; rounds → `[]`; commit `tweak(<slug>): start
    over`. No rounds → refused ("nothing to start over").
  - touched (in `info` and accept): the look files of the part in `git.changed_paths(start, HEAD)`.
  - accept: tree not clean → refused (as undo); nothing touched → refused ("nothing changed since
    the tweak started: run `bull tweak discard`"). Each touched file under `<source_dir>/Modules/<M>/`
    maps to module `<M>` (exact name, from the status) and the unit whose `files` hold its
    module-relative path. A file in a module folder that no unit holds, or in a folder that is not a
    module in the status → refused, nothing written, listing each ("<path>: list it in a new unit
    of <M> in docs/outline.md (`| <file>`), run `bull feature plan`, then accept again"; in the
    first build "run `bull status init-modules --replace`" instead of `bull feature plan`). Touched
    files outside every module folder (e.g. shared assets) need no unit: listed in
    `outside_modules`. A part whose source folder resolves outside the app root → refused
    (`BullError` "the <part> part's source folder is outside the app"), nothing written
    (auto-approved, defensive). A memo file that can't be read → refused ("<memo> is missing",
    fix: restore it from git), nothing written (auto-approved, defensive). Then, for each module:
    `status.reopen(M, files)`; inside a feature the memo
    (`memo_changes.py`) gets `- Changes (<slug>): <files>` in that module's block (after its last
    `- Changes (` line, else after `- Files:`; an existing line for `<slug>` gains the new files,
    sorted, without duplicates); in the first build the memo is not changed (no slug; the commit
    and the status record it). `status.close_tweak()`. Stage: stand-alone → checkpoint
    `ui-approved`, stage 5; at stage 6 (inside a feature, or the first build's verify) the stage
    stays 6: the reopened modules are `in_progress` and each is rebuilt as **Fixing a finished
    module** says (fix branch, the unit loop, merge, `fixed/<M>/<k>` tag), then verify continues
    (verify review 2026-12-04; was "→ stage 5"); at stage 4 → unchanged.
    Commit `docs(<slug>): tweak accepted` (first build: `chore: tweak accepted`). The cli prints the touched files, the reopened units (`<M>: unit <n>, …`) and the
    files outside modules (`/bull:tweak` says what comes next).
  - discard: tree not clean → refused (as undo). Puts every look file back as it was at `start` (as
    restart does), `status.close_tweak()`, commits `tweak(<slug>): discard`. Stand-alone: then
    switches to the trunk, runs `FeatureCycle.abandon()` and commits `chore: abandon feature
    <slug>` there (the feature branch stays). Returns the slug (None in the first build).
  - info: the open rounds as `TweakInfo` (`standalone` from the active feature's
    `standalone_tweak`), or None when none are open (also outside a feature).
  - cli: `bull tweak start ["<Title>"] [--part p]`, `round "<what>"`, `undo`, `restart`,
    `accept`, `discard` print what they did (start: the slug, branch and part, or in the first
    build "the first build" and the trunk in place of the slug and branch; round/undo: the
    round count and touched files); `status` prints the slug, part, start sha (short), one line
    per round (`<n>. <what>`) and the touched files, or "No tweak rounds are open."; `status
    --json` → `{open: bool, slug, part, standalone, start, rounds: [{before, what}], touched}`
    (null fields when not open; `slug` null in the first build). Refusals exit 1 with the reason and fix.
- Construction (internal; not contracts): look_files.py `LiveLookFiles(registry: StackRegistry,
  parts: Parts, settings: Settings)`; memo_changes.py pure `add_changes(memo_text: str, slug:
  str, files: Mapping[str, Sequence[str]]) -> str` (a module block missing from the memo →
  `BullError` naming it; a module mapped to an empty file list is skipped, no line added; a module
  block with neither a `- Files:` nor a `- Changes (` line → `BullError` naming the module, fix:
  add a `- Files:` line (auto-approved, defensive)); tweaks.py `LiveTweaks(app: AppLayout, git: Git, files: Files, store:
  StatusStore, refs: Refs, backlog: Backlog, cycle: FeatureCycle, look: LookFiles, parts: Parts,
  settings: Settings, ideas: IdeaReader)` (`ideas` added by the 2026-12-04 verify fix; the cli
  wiring passes its `IdeaReader`); cli.py `register(commands, tweaks: Callable[[], Tweaks])`.
- Reference tests: none.
- Contract: see `docs/api/tweak.md` (generated; do not edit by hand)

### stacktest
- Purpose: a stack's self-test: the static shape check and the real run of `cases.json` against its
  fixture.
- Depends on: foundation, gitrepo, stacks
- Files: Contracts/__init__.py, mocks/__init__.py | cases.py, static.py | runner.py, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class CaseVerdict(Enum):
      PASS = "pass"
      FAIL = "fail"
      NOT_RUN = "not run"


  @dataclass(frozen=True)
  class Case:
      id: str
      change: Mapping[str, object]
      run: tuple[str, ...]
      expect: Mapping[str, object]
      then: "Case | None"


  @dataclass(frozen=True)
  class CaseResult:
      id: str
      verdict: CaseVerdict
      expected: str
      got: str


  @dataclass(frozen=True)
  class StackTestReport:
      stack: str
      static: bool
      problems: tuple[str, ...]
      cases: tuple[CaseResult, ...]

      @property
      def ok(self) -> bool: ...


  class StackTester(Protocol):
      def load_cases(self, stack: Stack) -> list[Case]: ...
      def static(self, stack: Stack) -> StackTestReport: ...
      def run(self, stack: Stack, case: str | None = None) -> StackTestReport: ...
      def render(self, report: StackTestReport) -> str: ...
  ```
- Behavior spec:
  - load_cases: parses `cases.json` (**Data models**); malformed → `StackError` with the reason.
  - static: required files (`stack.toml`, `readers.py`, `rules.md`, `setup.md`, `cases.json`,
    `fixture/`, which must not be empty), the manifest loads (no `TODO`), `readers.py` defines the required functions
    (checked with `ast`, without importing; a top-level `def`, import or assignment counts), `rules.md` has `## common`, `## outline` and one section
    per manifest agent, `setup.md` has `## For a feature`, `cases.json` has every required id;
    each miss is one problem. Needs no toolchain.
  - run: any `requires` tool missing → every case NOT_RUN ("missing uv: <the requirement's hint>"); a fixture file the layout
    names missing → NOT_RUN. For each case: copy the fixture into a fresh temp folder by `layout`,
    write `.bull/` with `bull init`-equivalent files for the stack (status at stage 5 with modules
    from the fixture memo), commit, apply `change` (a change whose `replace`/`delete` path doesn't
    exist → FAIL "change does not apply"), commit unless the case says `"dirty": true`, run
    `bull <run…> --json` as a subprocess (the bull command is a constructor argument) with
    `BULL_EXTRA_STACKS` set to the stack's own folder (absolute; any existing entries kept after it), so a stack that is not installed
    yet can be self-tested, compare with
    `expect`; `then` runs in the same folder afterwards. Temp folders removed afterwards.
  - run: a `layout` that is not a folder→folder object, or `settings` that is not an object →
    `StackError`; an `expect` key other than verdict/gate/output/recorded/ran → the case FAILs
    ("unsupported expect key `<key>`").
  - ok: no problems and every case PASS; NOT_RUN counts as failure.
  - render: each problem, each case with its verdict (expected/got for a failure, the reason for
    NOT_RUN), then a summary line "N passed, N failed, N not run".
  - cli: `bull stack test <name|path> [--static] [--case <id>] [--json]`; exit 1 unless ok; a path
    (relative ones like `.` included) is resolved to an absolute folder and loaded with
    `registry.load_path`.
- Reference tests: v1-tests/test_stack_test.py (all except test_the_real_ios_stack_passes)
- Contract: see `docs/api/stacktest.md` (generated; do not edit by hand)

### stackflow
- Purpose: the staged workflow for building a stack in its own repo, its template, and `stack
  install`'s checks.
- Depends on: foundation, gitrepo, stacks, stacktest
- Files: Contracts/__init__.py, mocks/__init__.py | workflow.py, template/DESIGN.md, template/stack.toml, template/cases.json | install.py, cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class StackStage(IntEnum):
      DISCUSS = 1
      SCAFFOLD = 2
      FIXTURE = 3
      GATE_CODE = 4
      REVIEW = 5
      ACCEPTED = 6


  @dataclass(frozen=True)
  class StackRepoStatus:
      format: int
      name: str
      stage: StackStage
      checkpoints: tuple[str, ...]
      static_pass: str | None
      test_pass: str | None  # sha of the last passing run


  class StackWorkflow(Protocol):
      def init(self, path: Path) -> StackRepoStatus: ...
      def load(self, path: Path) -> StackRepoStatus: ...
      def set_stage(self, path: Path, stage: int) -> StackRepoStatus: ...
      def checkpoint(self, path: Path, name: str) -> StackRepoStatus: ...
      def record_test(self, path: Path, report: StackTestReport) -> StackRepoStatus: ...
      def next_step(self, path: Path) -> str: ...
      def ref(self, kind: str, name: str) -> str: ...


  class StackInstaller(Protocol):
      def install(self, path: Path) -> Stack: ...
  ```
- Behavior spec:
  - init(path): name = folder name; refused when inside a bull app, the folder is non-empty, the
    name is invalid, `_template`, or a built-in stack's name; creates the folder, `git init`,
    `stack.toml` from the template with `name` filled and `TODO` placeholders, `DESIGN.md` titled
    `# <name> stack: design`, `cases.json` from the template,
    `.bull/status.json` `{format: 1, kind: "stack", name, stage: 1, checkpoints: []}`,
    `.gitignore`, commits `chore: bull init --stack`. It writes no provider files (`CLAUDE.md`,
    settings): `appinit` does that after calling it.
  - Stage rules: 2 needs `design-approved`; 4 needs a static pass at HEAD; 5 needs a full test pass
    recorded; checkpoint `rules-approved` needs stage 5; `accepted` needs `rules-approved` and a full
    test pass at HEAD on a clean tree; checkpoints: `design-approved`, `rules-approved`,
    `accepted`.
  - record_test: called by `bull stack test .` inside a stack repo; stores HEAD's sha as
    `static_pass` or `test_pass` when the report is ok and the tree is clean.
  - next_step: per stage ("discuss the design and fill DESIGN.md; then `bull status checkpoint
    design-approved`", "write the fixture and cases.json until `bull stack test . --static`
    passes", …).
  - ref: tags `stack/<checkpoint>`; branches `stack/<stage name>` (`stack/fixture`,
    `stack/gate-code`, …).
  - Template: `DESIGN.md` (sections: Language and tools, Contracts, Modules, Kind, Human setup,
    Adoption support, Interfaces and running, Decisions log; no build checklist — the status file
    tracks progress), `stack.toml` (every key, `TODO` values except `maturity = "experimental"`), `cases.json` (every required id with
    empty `change`). `bull template design` prints DESIGN.md.
  - install(path): `stack test --static` must pass (else refused listing problems), then
    `registry.install`; the installed stack keeps its manifest maturity.
  - cli: in a stack repo, `bull status [next|stage|checkpoint|ref]` act on the workflow;
    `bull stack install <path>`.
- Reference tests: v1-tests/test_stack_new.py::test_scaffolds_from_the_template, test_refuses_an_existing_name, test_refuses_an_invalid_name, test_refuses_the_reserved_template_name, test_refuses_inside_an_app
- Contract: see `docs/api/stackflow.md` (generated; do not edit by hand)

### notify
- Purpose: phone notifications (feature phone-notifications): the outbox hooks and the night run
  add notices to, and the relay the human starts by hand, which sends them to a Telegram group
  (one forum topic per app, created on first use) and types the owner's replies into the app's
  tmux session while it is idle. Its guided setup, test message and state.
- Depends on: foundation, settings, status
- Note: status is used for its contract only (`Activity`, `SessionState`). The app registry and
  tmux are appinit's, which comes later in the build order: the relay gets them through
  `AppDirectory`, which cli's wiring implements.
- Files: Contracts/__init__.py, mocks/__init__.py | store.py, outbox.py | telegram.py, setup.py | relay.py, replies.py | cli.py | background.py
- Changes (auto-resume-after-usage-pause): Contracts/__init__.py, outbox.py
- Contract changes (auto-resume-after-usage-pause): `NoticeKind` gains a last member `RESTARTED =
  "restarted"` (the session was restarted by bull). Existing declarations unchanged.
- Changes (relay-waits-out-telegram-rate-limits): Contracts/__init__.py, telegram.py, relay.py
- Contract changes (relay-waits-out-telegram-rate-limits): a new error type
  `NotifyRateLimited(NotifyUnreachable)` with `retry_after: int` (seconds Telegram asks to
  wait), declared after `NotifyUnreachable`.
  Existing declarations unchanged.
- Changes (bull-open-starts-the-telegram-relay): Contracts/__init__.py, mocks/__init__.py, cli.py
- Contract changes (bull-open-starts-the-telegram-relay): a new protocol `RelayControl`
  (`start_background() -> int | None`, `stop() -> int | None`, `last_log_line() -> str | None`),
  declared last; `mocks` gains `MockRelayControl`. Existing declarations unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class NotifyRateLimited(NotifyUnreachable):  # feature relay-waits-out-telegram-rate-limits
      retry_after: int  # seconds Telegram asks to wait (a 429's parameters.retry_after)


  class NoticeKind(Enum):
      STOPPED = "stopped"  # the session finished its turn and waits (stop hook)
      AT_THE_MAC = "at-the-mac"  # a permission or choice prompt waits (notification hook)
      NIGHT = "night"  # the night run ended for the app
      RESTARTED = "restarted"  # feature auto-resume-after-usage-pause


  @dataclass(frozen=True)
  class Notice:
      app: Path  # the app's root
      kind: NoticeKind
      reason: str  # one line, e.g. "asks: approve the memo"
      detail: str  # the session's last message, the prompt's text, or ""
      time: datetime


  class Outbox(Protocol):
      def relay_running(self) -> bool: ...
      def add(self, notice: Notice) -> bool: ...  # False, nothing written, when no relay runs
      def pending(self) -> list[tuple[str, Notice]]: ...  # (id, notice), oldest first
      def remove(self, notice_id: str) -> None: ...


  @dataclass(frozen=True)
  class NotifyApp:
      name: str  # the folder name
      path: Path
      tmux_session: str
      running: bool  # its tmux session runs


  class AppDirectory(Protocol):  # implemented in cli's wiring (appinit registry, status)
      def apps(self) -> list[NotifyApp]: ...  # registered apps (kind app) whose folder exists
      def session(self, path: Path) -> SessionState: ...
      def summary(self, path: Path) -> str: ...  # one line for `/status`


  class RelayControl(Protocol):  # feature bull-open-starts-the-telegram-relay
      def start_background(self) -> int | None: ...  # the started relay's pid; None: not set up, or one runs
      def stop(self) -> int | None: ...  # the stopped relay's pid; None: no relay ran
      def last_log_line(self) -> str | None: ...  # relay.log's last non-empty line, fix lines skipped
  ```
  `mocks` holds `MockOutbox` (an in-memory list; `relay_running` settable) and
  `MockAppDirectory`; (feature bull-open-starts-the-telegram-relay) `MockRelayControl` (settable
  `configured`, `running_pid`, `log_line` and `fail_start`; records its calls).
- Behavior spec:
  - Files and formats: see **Data models** (notify.json, the token file, the outbox, relay.pid).
    The Telegram API base is `https://api.telegram.org`; `BULL_TELEGRAM_API` replaces it (for
    tests; never documented as a user setting).
  - Outbox (outbox.py): relay_running → relay.pid names a live process (`os.kill(pid, 0)`); a
    missing, empty or non-numeric file, or a dead pid → false. add → when no relay runs, writes
    nothing and returns False (so nothing piles up while the human is at the Mac); else writes one
    file atomically and returns True. pending → the files in name order; a file that doesn't
    parse is moved aside as `<name>.bad` with one line on stderr and skipped. remove → deletes the
    file; already gone → nothing.
  - (Feature auto-resume-after-usage-pause) pending reads a notice of kind `restarted` like the
    others; it is sent by the same rule.
  - Message text (one rule, for every send): `<app folder name> — <reason>`, then, when
    `detail` isn't empty, a blank line and the detail. Plain text (no parse mode). A detail longer
    than 3000 characters keeps its last 3000, starting with "…".
  - LiveChatApi (telegram.py), over `urllib` with a 40 s timeout (long polls 25 s):
    `get_me` → the bot's `@name`; `updates(offset)`; `send(chat, thread | None, text)`;
    `create_topic(chat, name)` → thread id; `chat_member(chat, user)` → status and
    `can_manage_topics`. Telegram's answer `ok: false` → `NotifyError` (a `BullError`) with its
    `description` and `error_code`; 401 → "the bot token was refused", fix "run `bull notify
    setup` again"; no connection, timeout or a 5xx → `NotifyUnreachable` (retryable); a 429
    (HTTP status or `error_code`) → `NotifyRateLimited` (retryable), `retry_after` from the
    answer's `parameters.retry_after` (missing, non-integer or below 1 → 5), message "Telegram
    asks to wait <n> s (too many requests)" (feature relay-waits-out-telegram-rate-limits). The token
    appears in no message, log line or exception text (URLs in errors are shown with
    `bot<token>` replaced by `bot…`).
  - Setup (setup.py, `bull notify setup`): prints the steps, then:
    1. The token: read with `getpass` when stdin is a terminal, else one line from stdin; empty →
       "no token given". `get_me` checks it; refused → "the bot token was refused", nothing
       written.
    2. Prints: make a Telegram group, turn on Topics, add `@<bot>` as an admin allowed to manage
       topics, then send any message in the group. Polls `updates` for up to 5 minutes for a
       message in a chat of type `supergroup`; none → "no message reached the bot in 5 minutes",
       nothing written. The chat isn't a forum (`is_forum` false) → "turn on Topics in the group,
       then run `bull notify setup` again", nothing written. `chat_member` for the bot isn't an
       administrator with `can_manage_topics` → "make `@<bot>` an admin allowed to manage topics",
       nothing written.
    3. The sender of that message is proposed as the owner: prints "owner: <name> (id <n>), group:
       <title>" and asks "use these? [y/N]" (read from the terminal when stdin is one, else the
       next line of stdin). Anything but `y` or `yes` (any case), or no answer → "setup cancelled;
       nothing written", exit 1; the updates read are still confirmed, so the next setup waits for
       a new message. On yes, the sender becomes the owner. Writes the token file (0600) and notify.json
       (bot, chat, owner; topics kept when the chat is the same as before, else empty), sends "bull
       is connected" to the group's main thread, and prints the bot, the group's title and the
       owner's name. Updates read during setup are confirmed (the next offset), so the relay never
       replays them.
  - `bull notify test [path]` (setup.py): sends `<app> — test message from bull` to the app's
    topic (the app found from `path`, default the current folder; outside an app → `NotifyError`
    "not inside a bull app"), creating the topic as the relay does; works without a relay.
  - `bull notify status` *json*: `{configured: bool, bot: str|null, chat: int|null, relay:
    {pid: int}|null, outbox: int, topics: int}`; the text form says the same in four lines.
    `outbox` counts what the outbox's `pending` returns, so a notice file that doesn't parse is
    moved aside there too (the token is never read).
  - Relay (relay.py, `bull notify relay`): not set up → `NotifyError` "phone notifications aren't
    set up", fix "run `bull notify setup`". Another relay runs → "a relay is already running (pid
    <n>)". Else writes relay.pid, prints "relay running; Ctrl-C stops", and loops:
    1. Sends each pending notice, oldest first: the app's topic from notify.json; none → creates
       a topic named after the app's folder and records it. A send answered "message thread not
       found" (a deleted topic) → creates a new topic, records it, sends there (once per notice).
       A notice whose app has no folder any more → sent to the main thread. Sent → removed.
    2. Polls `updates` from the last offset (25 s long poll) and handles each, as below.
    3. Types held replies, as below.
    `NotifyRateLimited`, from any call of the pass (send, poll, answer) → one line "Telegram
    asks to wait <n> s (too many requests)", a wait of `retry_after` s capped at 300 (the line
    shows the capped wait), the outbox untouched and
    the reply kept; the unreachable backoff count neither grows nor resets (feature
    relay-waits-out-telegram-rate-limits). Any other
    `NotifyUnreachable` → one line "Telegram unreachable, retrying in <n> s" (5, 10, 20, 40,
    then every 60 s), the outbox untouched; "the bot token was refused" stops the relay (exit 1).
    Any other `NotifyError` keeps the relay running: one line on stderr naming the app and
    Telegram's reason; a notice that can't be sent is removed from the outbox (never retried),
    and a failed answer to a reply is dropped.
    SIGINT or SIGTERM → removes relay.pid, prints how many held replies were dropped (naming their
    apps), exit 0.
  - Replies (replies.py): an update counts only when its chat is notify.json's `chat` and its
    sender is `owner`; anything else is ignored without an answer. Text only (photos, stickers,
    edits → ignored). Each answer goes to the same thread.
    - In the main thread: `/status` (also `/status@<bot>`) → one line per app from
      `AppDirectory.apps()` and `summary`, or "no apps registered"; anything else → "type in an
      app's topic; here only /status".
    - In a topic: the topic's app (from notify.json); unknown or no longer registered → "this
      topic's app isn't registered any more". Allowed: plain text (not starting with `/` or `!`),
      `/clear`, `/bull:resume`, `/bull:status` (a trailing `@<bot>` dropped). Text starting with
      `!` → "text starting with ! is a shell command: not allowed"; any other `/…` → "only plain
      text, /clear, /bull:resume and /bull:status". Newlines become spaces.
    - Delivery: the app's tmux session not running → "<app> isn't running in tmux: open it with
      `bull open --tmux`". Idle (session activity `idle`, and no reply typed since that
      `activity_since`) → typed now: `tmux send-keys -t =<session>: -l -- <text>`, then `Enter`;
      answer "sent to <app>". The `--` keeps text starting with `-` from being read as tmux
      options; a trailing `;` is passed as `\;` (tmux reads a final `;` as a command separator and
      would drop it; the escaped form types the text unchanged). Otherwise (working, or activity
      unknown) → held, in order, answer "queued: <app> is busy; it goes in when <app> is idle". A
      held reply typed later is answered the same way, in its own thread: "sent to <app>", or the
      tmux failure below. The relay types at most one reply per
      idle period: after typing, the app counts as busy until `activity_since` is later than the
      typing time. A tmux command failing → "couldn't type into <app>: <tmux's message>".
  - A permission or choice prompt leaves the session `working` (no Stop has come), so a reply
    sent then is held, never typed into the prompt.
  - Defensive (auto-approved, coverage triage): a pid of 0 or below, or one too large to exist,
    counts as no relay; a notice file removed while `pending` runs is skipped, and a bad file
    already gone when moved aside is skipped silently; `remove` ignores an id that isn't a plain
    file name; when relay.pid can't be read the "already running" message says "pid ?"; updates
    are ignored and nothing is typed when notify.json is gone; setup replaces an unreadable
    notify.json with one stderr line (its topics are not kept); malformed updates are skipped
    while setup waits for the group message; a token without a numeric bot id is refused ("the
    bot token was refused"); a notify.json that isn't valid raises foundation's `FileFormatError`
    (fix "run `bull notify setup` again"); a token file removed while being read counts as
    missing; a failed token write removes its own temp file and keeps the old token; an `ok: true`
    answer of the wrong shape raises `NotifyError` "Telegram sent an answer to <method> bull can't
    read"; an unreadable HTTP error body counts as empty; a URL that can't be formed raises
    "the bot token was refused", quoting no URL; a non-JSON answer raises `NotifyError`
    ("Telegram refused <method> (HTTP <n>)" for a status of 400 or more, else the "can't read"
    error).
  - Background relay (background.py, `LiveRelayControl`; feature
    bull-open-starts-the-telegram-relay):
    - start_background → not set up (no notify.json or no token file) → None, nothing started; a
      relay already runs (the outbox's `relay_running`) → None. Else prepares relay.log (see
      **Data models**: the 1 MB roll-over, then the "starting the relay" line), and starts
      `<bull argv> notify relay` with stdin from `/dev/null`, stdout and stderr appended to
      relay.log, the environment inherited, in a new session (no terminal), through an
      intermediate process that exits at once, so the relay is never a child of the caller
      (`bull open` becomes Claude Code, which would never reap it, and a dead relay would still
      count as running). It then waits up to 5 s, polling, for relay.pid to name a live process
      and returns that pid. None does within 5 s → `NotifyError` "the Telegram relay didn't start:
      <relay.log's last line that isn't a fix line, as for last_log_line>" (or "…didn't start" alone with an empty log), fix "see <relay.log
      path>". A spawn that fails (OSError) → the same error with the OS's reason.
    - stop → no relay runs → None. Else sends SIGTERM to relay.pid's process (the relay then
      removes relay.pid and prints "relay stopped", as for Ctrl-C) and waits up to 5 s, polling,
      for the process to be gone; returns its pid. Still alive → `NotifyError` "the relay (pid <n>)
      didn't stop in 5 s", fix "kill <n>". Works the same on a relay started by hand.
    - last_log_line → relay.log's last non-empty line that isn't a fix line (stripped, starting
      `fix:`), stripped; no file or no such line → None. So a relay that stopped on an error shows
      the error, not its fix (verify decision).
    - Defensive (auto-approved, coverage triage): the relay gone by the time SIGTERM is sent →
      stop returns its pid; SIGTERM refused (permission) → `NotifyError` "the relay (pid <n>)
      can't be stopped: <reason>", fix "kill <n>"; relay.pid unreadable, or not plain ASCII
      digits, after the liveness check → no live pid (stop says no relay; start goes on); a
      liveness probe refused for permission counts as alive (stop then ends in the "didn't stop in
      5 s" error).
  - `bull notify stop` (cli.py; feature bull-open-starts-the-telegram-relay): "relay stopped (pid
    <n>)", or "no relay is running"; exit 0 either way.
  - `bull notify status` (feature bull-open-starts-the-telegram-relay): the JSON gains a last key
    `last_log: str|null`: `last_log_line()` when no relay runs, else null. The text form's relay
    line, with no relay and a last log line, reads "relay: none (last log: <line>)".
- Construction (internal; not contracts): `LiveOutbox(layouts, files, clock)`; `NotifyStore(layouts,
  files)` (store.py: notify.json and the token file); `LiveChatApi(base_url, token)`;
  `NotifySetup(store, api_for, outbox, directory, out, err, stdin)`; `Relay(store, api, outbox,
  directory, runner, clock, out, err)`; `notify_cli.register(...)` in cli.py. `NotifyError` and
  `NotifyUnreachable` live in `Contracts/` (subclasses of foundation `BullError`) since cli
  prints them. (Feature bull-open-starts-the-telegram-relay) `LiveRelayControl(layouts, files,
  clock, bull_argv: Sequence[str])` in background.py; `notify_cli.register` gains a keyword-only
  `bull_argv: Callable[[], Sequence[str]]` for `stop` and `status` to build it.
- Reference tests: none.
- Contract: docs/api/notify.md

### restart
- Purpose: automatic session restarts (feature auto-resume-after-usage-pause): the handoff the
  orchestrator records at a boundary, the timer a usage pause sets, and the restart itself, which
  types `/clear` and then `/bull:resume` into the app's tmux session (or starts that session), so
  a usage pause ends by itself and each stretch of work starts with a small context.
- Depends on: foundation, settings, usage, status, notify
- Note: tmux and the provider's launch are appinit's, which comes later in the build order: the
  module reaches them through `SessionDriver`, which cli's wiring implements. status is used for
  its contracts (`StatusStore` for the pause, `SessionStore` for the activity); notify for
  `Outbox` and `Notice`.
- Files: Contracts/__init__.py, mocks/__init__.py | store.py, timer.py | handoff.py, restarter.py | cli.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  class RestartKind(Enum):
      BOUNDARY = "boundary"  # a handoff: runs when the turn ends
      USAGE = "usage"  # a usage pause: runs when the timer fires


  @dataclass(frozen=True)
  class PendingRestart:
      kind: RestartKind
      reason: str
      since: datetime
      at: datetime | None  # USAGE: when the timer fires; BOUNDARY: None


  class HandoffVerdict(Enum):
      RESTART = "RESTART"
      STOP = "STOP"


  @dataclass(frozen=True)
  class Handoff:
      verdict: HandoffVerdict
      reason: str  # RESTART: the handoff's reason; STOP: why it can't restart


  class SessionDriver(Protocol):  # implemented in cli's wiring (appinit's Tmux and AppInit)
      def available(self) -> bool: ...  # tmux is installed
      def running(self, root: Path) -> bool: ...  # the app's tmux session runs
      def inside(self, root: Path) -> bool: ...  # this process runs inside that session
      def type_line(self, root: Path, text: str) -> None: ...  # BullError on failure
      def start(self, root: Path, prompt: str) -> None: ...  # detached; BullError on failure


  class Restarts(Protocol):
      def pending(self) -> PendingRestart | None: ...
      def handoff(self, reason: str) -> Handoff: ...
      def after_pause(self) -> str: ...  # one line for `bull status pause`
      def after_resume(self) -> None: ...
      def on_stop(self) -> bool: ...  # True when it started a boundary restart
      def run(self) -> str: ...  # the restart itself; one line
  ```
  `RestartError` (a foundation `BullError`) lives in `Contracts/`. `mocks` holds
  `MockSessionDriver` (records typed lines and starts; `available`, `running`, `inside`
  settable) and `MockRestarts`.
- Behavior spec:
  - Files and formats: restart.json and the job's plist (see **Data models**). The plist's job
    label is `bull.restart.<tmux session name>` (appinit's `session_name`, which the driver gives
    through `SessionDriver`; the module asks the wiring for it as `name_for(root)`, a construction
    argument). store.py reads and writes restart.json atomically; a missing file → None; an
    unreadable one → None with one line on stderr "bull: restart.json unreadable, ignored:
    <error>". Clearing it when removing fails (`OSError`) → one line on stderr "bull: couldn't
    remove restart.json: <error>", and the caller goes on.
  - handoff(reason) (`bull restart handoff "<reason>"`): STOP, nothing written, when the first of
    these holds: `session.auto_restart` false → "automatic restarts are off
    (`session.auto_restart`)"; tmux not available → "tmux is not installed"; not inside the
    app's tmux session → "this session doesn't run in the app's tmux session (open it with `bull
    open --tmux`)"; inside a night run (`BULL_NIGHT_RECORD` set) → "inside a night run". Else
    writes a BOUNDARY restart (replacing any pending one) and returns RESTART. The CLI prints
    "RESTART: <reason>" and, on the next line, "End your turn now: the session restarts with
    `/clear` and `/bull:resume`."; or "STOP: <why>" and "Good point to start a fresh session; run
    `/bull:resume` there."; exit 0 for both. An empty reason → usage error, exit 2.
  - on_stop() (the stop hook): a pending BOUNDARY restart, and the stopping session runs inside
    the app's tmux session (`SessionDriver.inside(root)`) → starts `bull restart run --app
    <root>` detached (its own process group; stdin from /dev/null; output appended to
    `.bull/run/restart.log`) and returns True; otherwise (none, USAGE, or a stop from a session
    outside the app's tmux session, which leaves the pending restart for that session's own stop)
    → False. Inside a night run → False.
  - after_pause() (after `bull status pause`): returns the line the pause prints, and does
    nothing else, when the first of these holds: `usage.auto_resume` false → "automatic resume
    is off"; `Usage.check()` isn't PAUSE or has no `resets_at` → "no reset time known: resume by
    hand with `/bull:resume`"; tmux not available → "tmux is not installed: resume by hand with
    `/bull:resume`"; no `launchctl` on `PATH` → "automatic resume needs launchd (macOS): resume by
    hand with `/bull:resume`". Else: `at` = `resets_at` + `usage.resume_delay_minutes`; installs
    the job (timer.py, below) and writes a USAGE restart (reason = the check's reason, `at`);
    returns "restarts by itself at <at, local HH:MM; with the date when not today>". A failing
    `launchctl` → "couldn't schedule the restart: <its output>: resume by hand with
    `/bull:resume`", nothing pending.
  - The job (timer.py): `ProgramArguments` = [*`bull_argv` (the command that runs bull; see
    cli's wiring), `restart`, `run`, `--app`, <root>], `StartCalendarInterval` `{Month, Day, Hour, Minute}` of
    `at` on the local clock, `EnvironmentVariables` `PATH` (at the time of the pause) and
    `XDG_CONFIG_HOME`/`XDG_DATA_HOME` when set; output appended to `.bull/run/restart.log`.
    Installing writes the plist atomically and runs `launchctl bootstrap gui/<uid> <plist>` (after
    `launchctl bootout gui/<uid>/<label>` when one was loaded); removing runs the bootout and
    deletes the plist (no plist → nothing). launchd runs a job missed while the Mac slept when it
    wakes, so a late run is normal.
  - after_resume() (after `bull status resume`): a pending USAGE restart → removes the job and
    the pending restart. A BOUNDARY one stays.
  - run() (`bull restart run [--app <path>]`; `--app` defaults to the current folder's app):
    1. Nothing pending → "nothing to restart" (and removes a leftover job).
    2. USAGE: the status isn't paused any more → removes the job and the pending restart, "the
       pause was already cleared". `Usage.check()` still PAUSE with a `resets_at` → reinstalls
       the job for that reset plus the delay, rewrites `at`, "still over a limit: restarts at
       <time>" (no `resets_at` → as "no reset time known" above, nothing pending). OK or UNKNOWN
       → goes on.
    3. The app's tmux session runs: waits until the session's activity is `idle` (polling
       `SessionStore.load()` every 2 s, for at most 10 minutes; still busy → `RestartError` "the
       session stayed busy for 10 minutes"); types `/clear`; waits until `activity_since` is later
       than the typing time (the session-start hook records it) for at most 30 s, then types
       `/bull:resume` either way. Not running → `SessionDriver.start(root, "/bull:resume")`.
    4. Removes the job (USAGE) and the pending restart, adds one notice (`Outbox.add`, kind
       `restarted`, reason "restarted: <reason>", detail ""), returns "restarted <app folder
       name>: <reason>".
    A `BullError` from the driver → the pending restart and the job are removed, a notice
    "restart failed: <error>" is added, and `RestartError` with the error goes to the CLI (exit
    1). Adding a notice is best effort (`BullError`, `OSError` → one line on stderr).
    A session still busy after 10 minutes: a BOUNDARY restart clears nothing (it is tried again
    at the next stop); a USAGE restart removes the job and the pending restart, adds a notice
    "restart failed: the session stayed busy for 10 minutes; resume by hand with `/bull:resume`",
    and `RestartError` with that text goes to the CLI (exit 1). A failing re-install in step 2 clears the pending restart and returns
    "couldn't schedule the restart: <its output>: resume by hand with `/bull:resume`". Removing
    the job in step 4 or in after_resume is best effort (a `RestartError` → one line on stderr;
    the pending restart is cleared anyway). A time that isn't today shows as `YYYY-MM-DD HH:MM`.
  - Defensive (auto-approved, coverage triage): `HOME` unset or empty → `RestartError` "HOME is
    not set" (fix "run bull from a login shell") before any plist or launchctl call; a
    `usage.resume_delay_minutes` that isn't an int (settings' type narrowing) counts as 0.
  - `bull restart` *json*: `{pending: {kind, reason, since, at} | null}`; the text form prints
    "nothing pending" or "<kind> restart pending: <reason>" (plus "at <time>").
- Construction (internal; not contracts): `LiveRestarts(root: Path, files: Files, clock:
  Clock, settings: Settings, usage: Usage, store: StatusStore, session: SessionStore, driver:
  SessionDriver, outbox: Outbox, runner: Runner, env: Mapping[str, str], bull_argv:
  Sequence[str], name_for: Callable[[Path], str], sleep: Callable[[float], None])`;
  `restart_cli.register(commands, restarts: Callable[[Path | None], Restarts], out, err)` in
  cli.py.
- Reference tests: none.
- Contract: docs/api/restart.md

### night
- Purpose: the night run (feature night-run): a scheduled, plain-bull run that, for each app that
  opted in, tests and merges the merge queue in a fresh git worktree outside the app folder,
  starts a headless provider session running `/bull:night` only when a branch failed, moves the
  trunk only when that is safe, and leaves a morning report. The app folder is never touched: no
  parking, no stash, no branch switch (the one exception: a fast-forward of a clean, idle trunk
  checked out there). Git's shared folder (`.git`) is written, as any worktree needs: the
  worktree's entry, the queue lock and `info/exclude`.
- Depends on: foundation, gitrepo, settings, usage, stacks, status, features, mergequeue, notify
- Files: Contracts/__init__.py, mocks/__init__.py | schedule.py, launchd.py | record.py, report.py | worktree.py, runner.py | session_cmds.py, cli.py
- Changes (phone-notifications): runner.py
- Changes (push-after-merge): Contracts/__init__.py, mocks/__init__.py, record.py, report.py, runner.py, cli.py
- Contract changes (push-after-merge): `NightRecord` gains a last field `push: PushResult | None =
  None` (mergequeue's `PushResult`). Existing declarations otherwise unchanged.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class NightOutcome(Enum):
      RAN = "ran"
      NOTHING = "nothing-queued"
      MISSED = "missed"
      SKIPPED = "skipped"


  class SessionOutcome(Enum):
      FINISHED = "finished"
      USAGE_LIMIT = "usage-limit"
      CUT_OFF = "cut-off"
      FAILED = "failed"


  class NightError(BullError): ...


  @dataclass(frozen=True)
  class Merged:
      slug: str
      sha: str
      tag: str


  @dataclass(frozen=True)
  class Waiting:
      slug: str
      outcome: str
      detail: tuple[str, ...]  # failed | conflict | held | asks


  @dataclass(frozen=True)
  class Question:
      slug: str
      text: str


  @dataclass(frozen=True)
  class SessionRun:
      outcome: SessionOutcome
      detail: str


  @dataclass(frozen=True)
  class AfterMerge:
      argv: tuple[str, ...]
      exit_code: int
      output: str


  @dataclass(frozen=True)
  class NightRecord:
      name: str
      app: Path
      started: datetime
      finished: datetime | None
      outcome: NightOutcome
      reason: str
      night_branch: str | None
      main_moved: bool
      main_reason: str
      merged: tuple[Merged, ...]
      fixed: tuple[str, ...]
      fixes_used: int
      waiting: tuple[Waiting, ...]
      questions: tuple[Question, ...]
      session: SessionRun | None
      worktree_kept: Path | None
      after_merge: AfterMerge | None
      set_aside: ActiveFeature | None  # status.Contracts; held during a fix
      push: PushResult | None = None  # feature push-after-merge (mergequeue.Contracts)


  class HeadlessLauncher(Protocol):  # implemented by the provider (claude_code)
      def prepare(self, app: Path, worktree: Path) -> None: ...
      def run(
          self, worktree: Path, command: str, env: Mapping[str, str], timeout: float
      ) -> SessionRun: ...


  class NightReports(Protocol):
      def latest(self, app: Path) -> NightRecord | None: ...
      def unseen_line(self, app: Path) -> str | None: ...
      def summary_line(self, app: Path) -> str | None: ...  # seen or not
      def mark_seen(self, app: Path) -> str | None: ...  # the record's name, None if none
      def machine_summary(self) -> list[str]: ...


  class Night(Protocol):
      def run(
          self, apps: Sequence[Path] | None = None, scheduled: bool = False
      ) -> list[NightRecord]: ...


  class NightSession(Protocol):  # the commands /bull:night runs in the worktree
      def budget(self) -> str | None: ...  # None: go on; else why to stop
      def fix(self, slug: str) -> FixResult: ...  # mergequeue.Contracts
      def merge(self, slug: str) -> QueueRun: ...  # mergequeue.Contracts
      def ask(self, slug: str, text: str) -> None: ...
  ```
- Behavior spec:
  - The night list and the job (schedule.py, launchd.py; `QueueSchedule`): the night list is
    `night.json` in the user config folder (Data models). on(app): `app` must be a bull app (not a
    stack repo), accepted (`app-accepted`) and with no adoption active; adds its resolved path
    (once); installs the job when it isn't installed or its hour differs from `night.hour`. off:
    removes it (a path not listed → `NightError` "<path> does not take part in the night run");
    the job is removed when the list becomes empty. show: `night.hour` and `night.stop_at` (user
    and bull layers; app values show only inside an app), the list, `installed` = the plist exists.
  - The job: `~/Library/LaunchAgents/bull.night.plist` (`HOME` from the environment): label
    `bull.night`, `ProgramArguments` = [the absolute path of the running `bull` script,
    `night`, `--scheduled`], `StartCalendarInterval` `{Hour: night.hour, Minute: 0}`,
    `EnvironmentVariables` `PATH` (the `PATH` at the time of `on`) and `XDG_CONFIG_HOME` when set,
    standard output and error appended to `<user data dir>/night/launchd.log`. Installing writes
    the plist atomically and runs `launchctl bootstrap gui/<uid> <plist>` (after `launchctl bootout
    gui/<uid>/bull.night` when one was loaded); removing runs the bootout and deletes the plist.
    No `launchctl` on `PATH` → `NightError` "the night run needs launchd (macOS)" before anything is
    written; a failing `launchctl` → `NightError` with its output (the list is written only once
    the job is in place). launchd runs a job missed while the Mac slept when it wakes; the missed
    check below handles that.
  - run(apps, scheduled) (runner.py): the apps given (`bull night --app <path>`), else the night
    list; those whose `night.after_merge` is set run last (the key has no default: unset, which
    `Settings.get` reports as "has no value", means none — it is no settings problem); one after
    another, never in parallel;
    one `NightRecord` each. `scheduled` (what launchd runs): the window is from `night.hour` to
    the app's `night.stop_at` (wrapping past midnight); started outside it → outcome MISSED,
    reason "started at HH:MM, after the night's stop at HH:00" (the Mac was asleep), and nothing
    else. By hand (`scheduled` False) there is no window and no stop time. Per app, in order:
    1. The folder missing, not a bull app, not accepted, or an adoption active → SKIPPED with
       that reason. A `formats` or settings problem → SKIPPED naming it.
    2. Usage: this app's own sample (`Usage.check()` for the app; nothing is written), with its
       thresholds: PAUSE → SKIPPED "usage <reason>";
       UNKNOWN → the night runs without a session (the report says "no usage sample: no fixes
       tried").
    3. The merge queue on the trunk empty → NOTHING (no worktree).
    4. The queue lock (`QueueLock.acquire(root, "night")`); held → SKIPPED with the lock's
       message. Released when the app's night ends, whatever happens.
    5. The worktree folder `<user data dir>/night/<folder>-<hash>` (the hash as appinit's tmux
       session name). A leftover from a night that was cut off: clean → removed
       (`worktree_remove`); with changes → SKIPPED, `worktree_kept` = it, reason "a night worktree
       from an earlier night has uncommitted work"; the report asks whether to keep or remove it.
    6. `worktree_add(root, path, <trunk>)`; in it, branch `night/<YYYY-MM-DD>` (`-2`, … when
       taken) created from the trunk and switched to. Then `HeadlessLauncher.prepare(app,
       worktree)` and `StackOps.prepare_checkout` for every part; any not-ok item → SKIPPED
       "preparing the checkout failed: <item>" with the output, and the worktree removed.
    7. In the worktree, with the environment `BULL_BASE_BRANCH=<night branch>`,
       `BULL_NIGHT_RECORD=<the record's path>`, `BULL_QUEUE_LOCK=<token>` (and, when scheduled,
       `BULL_NIGHT_STOP=<the stop time, ISO>`, which the session's `budget` reads): `bull queue run --no-tag
       --json` (a subprocess, the same `bull`). MERGED entries go to `merged` (tag
       `feature/<slug>/accepted`, not made yet); the others to `waiting`.
    8. A session only when a FAILED or CONFLICT entry is waiting, there was a usage sample, fixes
       are left (`fixes_used` < `night.max_fixes`; else the report says "fix cap reached") and,
       when scheduled, the stop hour hasn't come: `HeadlessLauncher.run(worktree, "/bull:night",
       env, timeout)`, the timeout ending one hour after the stop hour (by hand: 5 hours). Its
       outcome goes to `session`. When the session merged anything (its records, below), the
       queue run of step 7 runs once more for the entries still waiting (held ones may now pass).
       A fix the session left open (`night fix <slug>` closed by neither `merge` nor `ask`: cut
       off at the timeout, a usage limit, a crash) is closed by the runner the way `ask` closes
       it, without a question: work left on the feature branch committed `wip(night): <slug> cut
       off mid-fix`, the worktree switched to the night branch, the feature ended if active there
       (its backlog item back to `accepted`), the set-aside feature restored, commit `chore: night:
       <slug> cut off mid-fix`, `set_aside` cleared; the slug goes to `waiting` with the detail
       "the night session ended mid-fix", and the report says so. The trunk then moves as step 9
       says, so a cut-off fix never costs the human's active feature or the night's other merges.
       When the session's record can't be read and the worktree still shows an open fix (off the
       night branch, or a feature active there), the set-aside feature can't be known: the trunk
       is not moved ("the night session ended mid-fix and its record can't be read").
       With `set_aside` still held but no fix named (the worktree on the night branch, no other
       feature active there), only the set-aside feature is restored, with `merge`'s commit
       `chore: night: restore <slug of it>`, and nothing goes to `waiting`.
       (Coverage triage; auto-approved, defensive) A cut-off slug the queue rerun merged is left
       in `merged`; the worktree with no `.bull/backlog.json` → the item isn't requeued (no write);
       a `.bull/backlog.json` that isn't a backlog → `FileFormatError` naming it ("fix or delete
       the file"), before any write, and the app's night ends SKIPPED.
    9. Moving the trunk, when the night branch's head differs from the trunk's: not when the
       trunk's head is no longer an ancestor of the night branch ("<trunk> moved during the
       night"); not when the trunk is checked out (`worktrees`) in a folder that has changes
       ("<trunk> is checked out with uncommitted changes in <path>") or is the app folder and its
       `session.json` says `working` ("a session is working in the app folder"). Otherwise
       `fast_forward(<trunk>, <night branch>)`, then each `merged` entry's tag at its sha;
       `main_moved` True. When it doesn't move, `main_reason` says why and the report says to
       finish with `bull queue run` on the trunk (it tests and merges them again; nothing was
       tagged, so they are still queued there).
       (Feature push-after-merge) After the tags, when the trunk moved and the app's
       `TrunkPusher.enabled()`: `push = pusher.push(<app root>)` (the app repo; its refs are the
       worktree's). A trunk that didn't move → no push, `push` None.
    10. `night.after_merge` once, only when the trunk moved: split like a shell would (no shell),
       run in the worktree; its exit code and last 20 output lines go to `after_merge`.
    11. The worktree removed (`worktree_remove`); with changes (a session cut off mid-fix) → kept,
       `worktree_kept` set, and the report asks. Night and queue branches are never deleted.
    12. The record finished and written, and its report.
    An error inside one app (a `BullError`) ends that app's night as SKIPPED with the message;
    the next app still runs, and what the night already did (merged, the trunk moved) stays in the
    record. Step 1 is checked before the app's settings are read. (Feature push-after-merge) A push
    never raises (FAILED is recorded) and doesn't change the outcome. Removing the worktree (step 11)
    that fails keeps it (`worktree_kept`, the failure noted) without hiding the earlier reason. A
    record the session left unreadable is noted, and the night carries on with what it knew. A tag
    that fails after the trunk moved is noted by name; the other tags are still made.
    Exit code of `bull night`: 0 when every app RAN with nothing waiting,
    or was NOTHING; else 1. (Feature push-after-merge) Also 1 when an app's `push` is FAILED.
  - The session's commands (session_cmds.py; `NightSession`): each needs `BULL_NIGHT_RECORD` set
    (else `NightError` "only the night run uses this"), and loads and saves that record.
    - budget(): "the night's stop hour has come" (`BULL_NIGHT_STOP` set and the clock at or past it), "the fix
      cap (<n>) is reached" (`fixes_used` ≥ `night.max_fixes`), else None. cli: `GO` (exit 0) or
      `STOP: <reason>` (exit 1).
    - fix(slug): budget must allow it (else `NightError` with the reason); `fixes_used` + 1; the
      active feature, if any, set aside (`StatusStore.set_aside_feature`, kept in `set_aside`) and
      committed on the trunk (the night branch) as `chore: night: set aside <slug of it>`; then
      `MergeQueue.fix(slug)`. Returns its result (the cli prints it as `queue fix` does).
    - merge(slug): after the session fixed and accepted the feature (`bull feature accept`, which
      ends on the trunk): `MergeQueue.run(slug, tag=False)`; MERGED entries added to `merged`, the
      slug to `fixed`, others to `waiting`; then the set-aside feature restored
      (`restore_feature`, commit `chore: night: restore <slug of it>`) and `set_aside` cleared.
    - ask(slug, text): the fix needs the human (a contract change, code not in the spec, the
      attempt cap, a call that would prompt). Any uncommitted work on the feature branch is
      committed `wip(night): <slug> waits for a decision`; switch to the trunk; when the feature
      is active there, it ends (`end_feature`) and its backlog item goes back to `accepted`;
      the set-aside feature restored; commit `chore: night: <slug> waits for a decision`. The
      question text (written by the session in **Asking the human**'s shape) goes to
      `questions`, and the slug to `waiting` as `asks`. Its branch stays in the merge queue.
  - Reports (record.py, report.py; `NightReports`): records are read and written as Data models
    fixes them (a record that doesn't parse → `FileFormatError` naming it). The report
    (`<name>.md`): a title with the app and the night's name; the outcome and reason; "Merged"
    (slug, short sha (7 characters), tag or "not tagged: the trunk not moved"; empty sections left
    out); "Fixed"; whether the trunk moved and
    why not; "Waiting" (each entry with its detail and what to run: `bull queue fix <slug>`);
    "Questions" (each question as written); the session's outcome ("stopped: usage limit", "cut
    off at the stop hour"); a kept worktree (its path and "remove it with `git worktree remove
    <path>` once you have kept what you need"); the after-merge command's result.
    (Feature push-after-merge) "Pushed": when `push` is set (left out when None), a line written
    from the record in the pusher's `render` wording: the trunk is the pushed name that isn't a
    `feature/*/accepted` tag; UP_TO_DATE says "<remote> already has the trunk and its tags" (the
    record holds no trunk name); FAILED says "the remote" when the record has none.
    - latest(app): the newest record (by `started`) in the app's `.bull/run/night/`, or None.
    - unseen_line(app): for the latest record not marked seen: "Night <name>: <n> merged, <m>
      fixed, <k> waiting" (", trunk not moved", ", push failed" (feature push-after-merge),
      ", missed", ", skipped: <reason>" as they apply) " — `.bull/run/night/<name>.md`; `bull night
      seen` when read"; else None.
    - summary_line(app): for the latest record, seen or not, the same text as unseen_line up to
      the " — " tail (so "Night <name>: <n> merged, <m> fixed, <k> waiting" with ", trunk not
      moved", ", push failed" (feature push-after-merge), ", missed", ", skipped: <reason>" as
      they apply); no record → None.
    - mark_seen(app): writes `seen.json` with the latest record's name.
    - machine_summary(): for each app in the night list with an unseen record, in list order,
      "<folder>: <unseen line>"; nothing unseen → [].
  - cli: `bull night [--app <path>] [--scheduled]` runs anywhere (like `bull apps`) and prints one
    line per app (its unseen line). `bull night report [--json]`: the machine summary, or "no
    unread night reports"; `--json` → `{apps: [{path, name, line}]}`. `bull night seen` (in an
    app, from any folder of it: the app root the other commands find; night's `register` takes
    `app_root: Callable[[], Path] = Path.cwd` as mergequeue's does, and cli.wiring passes it): marks it, prints "marked <name> as read" (none → "no night report"). `bull night budget |
    fix <slug> | merge <slug> | ask <slug>` (inside a night only; `ask` reads the question from
    stdin; empty → refused).
  - (Coverage triage; auto-approved, defensive) Bad input fails cleanly and writes nothing:
    `HOME` unset or empty → `NightError` "HOME is not set"; an unreadable plist counts as not
    installed (`on` installs it again); a `night.*` or `base_branch` setting of the wrong type →
    `NightError`; a `night.json` that isn't a night list, a `seen.json` without a string `seen`, a
    record field of the wrong type, a time that isn't ISO or an unknown session outcome →
    `FileFormatError` naming the file or field ("fix or delete the file"); a trunk
    `.bull/backlog.json` that isn't a backlog → `FileFormatError` naming `<trunk>:.bull/backlog.json`;
    `queue run --json` output that isn't JSON, has no `results` list, a malformed result or a MERGED
    one without a sha → `NightError` with the exit code and the last stderr lines; a
    `night.after_merge` that doesn't split, is empty or can't start → `after_merge` with exit code
    -1 and the reason (the night carries on); `BULL_NIGHT_STOP` that isn't ISO → `NightError`, one
    without a timezone read as local time; a record outside `.bull/run/night` without `app` → the
    folder above it; a summary detail without ": " printed as is.
- (Feature phone-notifications) After writing an app's record, `LiveNight` adds one notice to
  the outbox: kind `night`, reason = `NightReports.summary_line(app)` (or "night run finished"
  when it is None), detail "". `Outbox.add` sends nothing when no relay runs; a failure to add
  (`BullError`, `OSError`) is one line on stderr and never changes the night's outcome or exit
  code.
- Construction (internal; not contracts): runner.py `LiveNight(layouts: Layouts, git: Git, files:
  Files, runner: Runner, clock: Clock, settings_for: Callable[[Path], Settings], usage_for:
  Callable[[Path], Usage], store_for: Callable[[Path], StatusStore], session_for: Callable[[Path],
  SessionStore], stacks_for: Callable[[Path], StackOps], lock: QueueLock, launcher:
  HeadlessLauncher, reports: NightReports, bull_argv: Sequence[str], pusher_for: Callable[[Path],
  TrunkPusher] | None = None, outbox: Outbox | None = None)` (feature push-after-merge; None →
  never pushes; feature phone-notifications: notify's `Outbox`, None → no notices); worktree.py holds steps 5, 6
  and 11; schedule.py `LiveQueueSchedule(layouts, files, settings, launchd)`; launchd.py
  `Launchd(runner, files, env, bull_path)`; session_cmds.py `LiveNightSession(app, env, files,
  clock, settings, store, queue: MergeQueue, git, backlog: Backlog)` (`ask` returns the item to
  `accepted` with `Backlog.set_state`); report.py `LiveNightReports(layouts, files)` and
  `render_report(record: NightRecord) -> str` (the Markdown report above); record.py
  `read_record(files, path) -> NightRecord` (a record that doesn't parse → `FileFormatError` naming
  it), `write_record(files, folder, record) -> Path` (writes `<name>.json` and, rendered from it,
  `<name>.md`, each atomically; returns the JSON path) and `record_name(folder, day: date) -> str`
  (`YYYY-MM-DD`, then `-2`, `-3`, … when a record of that name exists).
- Reference tests: none.
- Contract: see `docs/api/night.md` (generated; do not edit by hand)

### hooks
- Purpose: the safeguards as provider-neutral decisions: session start, usage guard, merge guard,
  test protection, reference protection, agent start/end events.
- Depends on: foundation, gitrepo, events, settings, memo, usage, stacks, parts, status, gates, tweak, night, notify, restart
- Files: Contracts/__init__.py, mocks/__init__.py | merge_guard.py, protection.py | usage_guard.py, session.py, dispatch.py | notices.py
- Changes (auto-resume-after-usage-pause): dispatch.py, notices.py
- Changes (phone-notifications): Contracts/__init__.py, dispatch.py
- Contract changes (phone-notifications): `HookKind` gains `NOTIFICATION = "notification"`;
  `HookEvent` gains a last field `message: str | None = None` (STOP: the session's last message;
  NOTIFICATION: the prompt's text). Existing declarations otherwise unchanged.
- Changes (night-run): session.py
- Changes (tweak-flow): protection.py
- Changes (module-tag-and-branch-share-a-name): merge_guard.py
- Changes (gui): Contracts/__init__.py, session.py, dispatch.py
- Changes (faster-gates-for-low-risk-changes): merge_guard.py
- Contract changes (gui): `HookKind` gains `HUMAN_REPLY = "human-reply"` and `STOP = "stop"`.
- Protocol (draft; lives in `Contracts/`):
  ```python
  class HookKind(Enum):
      SESSION_START = "session-start"
      BEFORE_AGENT = "before-agent"
      BEFORE_SHELL = "before-shell"
      BEFORE_EDIT = "before-edit"
      BEFORE_READ = "before-read"
      AGENT_END = "agent-end"
      HUMAN_REPLY = "human-reply"
      STOP = "stop"  # feature gui
      NOTIFICATION = "notification"  # feature phone-notifications


  @dataclass(frozen=True)
  class HookEvent:
      kind: HookKind
      cwd: Path
      agent: str | None  # subagent making the call; None for the orchestrator
      target_agent: str | None  # BEFORE_AGENT: the subagent type being launched
      prompt: str | None
      command: str | None
      paths: tuple[Path, ...]
      message: str | None = None  # feature phone-notifications


  @dataclass(frozen=True)
  class HookDecision:
      allow: bool
      message: str  # block reason, or context text (session start)


  class Hooks(Protocol):
      def handle(self, event: HookEvent) -> HookDecision: ...
      def merge_targets(self, command: str) -> list[str]: ...
  ```
- Behavior spec:
  - Outside a bull app (no layout found from `cwd`), and in a stack repo (its `status.json` has kind
    `"stack"`), every hook allows with an empty message.
  - A safeguard that fails (any exception, e.g. a corrupt `status.json` or a mistyped setting) fails
    closed: BEFORE_AGENT, BEFORE_SHELL, BEFORE_EDIT and BEFORE_READ block with "bull safeguard could
    not run: <reason>" (plus the fix when the error has one); SESSION_START and AGENT_END allow with
    that message.
  - Agent names compare by the part after the last `:` (`bull:code-writer` → `code-writer`).
  - SESSION_START: message = stage and mode, the paused unit and reason if paused ("run
    `/bull:resume`"), the waiting approval if any, and the next step. (Feature gui) It also
    records the session as idle with no open question (`SessionStore.set_activity(IDLE,
    clear_asking=True)`): a question left by an earlier session is gone with it. Recording it is
    best effort: a failure to write the session file (`BullError` or `OSError`) is skipped, and the
    message still goes out in full.
  - (Feature night-run) SESSION_START also ends its message with the app's unseen night line
    (`NightReports.unseen_line`) when there is one, and, when other apps in the night list have
    unseen reports, one line "Night reports for other apps: <folder>, … (`bull night report`)".
    Reading them is best effort, like recording the session: a failure (`BullError`, `OSError`)
    skips those lines, with one line on stderr, `bull: night record unreadable, skipped: <error>`
    (the same warning as `bull status`).
  - HUMAN_REPLY (feature gui; the human answered, by a typed message or an answer to a question
    prompt): `set_activity(WORKING, clear_asking=True)`; allow with an empty message.
  - STOP (feature gui; the session finished its turn and waits for the human):
    `set_activity(IDLE)` (an open question stays); allow with an empty message.
  - HUMAN_REPLY and STOP never block, like SESSION_START and AGENT_END: a failure allows with
    the "could not run" message. Outside an app and in a stack repo they record nothing.
  - (Feature phone-notifications; notices.py) STOP, after recording idle, adds one notice to the
    outbox (`Outbox.add`, which writes nothing when no relay runs): kind `stopped`, detail =
    `event.message` or "", reason = the first that holds: the session's open question → "asks:
    <what>"; `status.pause` → "paused: <reason>"; `status.waiting` → "waits for approval: the <M>
    contract change (<what>)"; a unit `blocked` → "blocked: <M> unit <n>" (the first in build
    order); else "waiting for you". Not inside a night run (`BULL_NIGHT_RECORD` set in the hook's
    environment): the night reports for itself.
  - (Feature auto-resume-after-usage-pause) STOP, after recording idle: `Restarts.on_stop()`;
    when it started a restart, the turn's `stopped` notice is not added (the restart adds its
    own). Otherwise the notice is added as above, and a "paused: <reason>" reason gains "; restarts
    at <HH:MM>" when a USAGE restart is pending (`Restarts.pending()`). Best effort, like the
    notice: a failure (`BullError`, `OSError`) allows with the "could not run" message on stderr.
  - NOTIFICATION (feature phone-notifications; a permission or choice prompt waits): adds a
    notice of kind `at-the-mac`, reason "needs you at the Mac", detail `event.message` or "" (not
    inside a night run either). It records no activity and never blocks.
  - Adding a notice is best effort: a failure (`BullError`, `OSError`) allows with the "could not
    run" message on stderr; the activity is still recorded.
  - BEFORE_AGENT: usage check PAUSE → block with its reason; waiting for an approval → block
    "waiting for the human to approve the <M> contract change"; UNKNOWN → allow with a warning;
    target `test-writer` or `code-writer` whose prompt mentions the reference folder
    (`reference_dir`, as `reference/` or the absolute path) → block "never give the reference folder
    to test-writer or code-writer"; otherwise allow and append `agent_start` (agent).
  - AGENT_END: append `agent_end`; allow.
  - BEFORE_SHELL: merge_targets(command) finds every `git merge` in the command (split on `&&`,
    `||`, `;`, `|`, newlines; redirections and `git -C <dir>` handled; `--abort`, `--continue`,
    `--quit` ignored; option values such as `-m <msg>` skipped; leading `VAR=value` assignments,
    wrapper words `env`, `command`, `exec`, `time`, `nohup`, `sudo` and shell keywords `{`, `!`,
    `then`, `do`, `else` skipped before `git`; `sh -c`/`bash -c` strings parsed in turn; `git merge`
    only inside a quoted argument, `git log --merges` and `git mergetool` are not merges) and returns
    the target refs. For each target: a name that is both a branch (`git.branch_exists`) and a tag
    (`git.tags(root, name)` holds it exactly) → block "<ref> names both a branch and a tag; git
    would merge the tag: use `git merge refs/heads/<ref>`"; a target `refs/heads/<name>` is
    explicit (never ambiguous) and counts as branch `<name>` for the module-branch check; unknown ref → block "unknown ref <ref>"; no pass record for its head sha → block "no recorded full
    gate pass for <ref> at <sha>: run `bull gates …`"; (feature faster-gates-for-low-risk-changes)
    a record whose scope is `module` counts only when the target is a module branch of the active
    feature or adoption: a feature or an adoption is active (`status.feature` or
    `status.adoption` set), `refs.module_for_branch(<branch>)` names a module listed in the status
    (`status.modules`), the branch exists
    (`git.branch_exists`), and the target's sha equals the head of `refs/heads/<branch>` (so
    revision expressions such as `module/Counter~1` or `@{1}`, and a tag-only name, don't count);
    for any other target (a feature or adoption base, the trunk, a tag or a sha) → block
    "<ref> at <sha> has only a module pass; only a module branch can merge on one: run `bull gates
    --all` on <ref>". The rule depends on the target alone, never on the branch checked out when the
    hook runs, so `git switch <trunk> && git merge …`, `git -C <dir> merge …` and a detached HEAD
    are judged the same way; a module branch whose module has reference
    tests and no scan → block "record the reference-test scan for <M> first" (the module's
    `reference_tests` and scan are read from the `.bull/status.json` at the target's head sha, via
    gitrepo `show_file`, because the scan is recorded on the module branch and reaches the base only
    with the merge; no such file there, or one that isn't valid status JSON → the working tree's
    status). Block messages name
    only the ref, never fragments of the shell command (e.g. `2>&1`). Blocks append `hook_block`.
  - BEFORE_EDIT: agent `code-writer` editing a path that `parts.is_test_path` says is a test → block
    "code-writer may not edit tests".
  - BEFORE_EDIT (feature tweak-flow): while tweak rounds are open (`status.tweak` set), an edit by
    anyone (any agent or the orchestrator) of a path that is not a look file
    (`LookFiles.is_look_file`, from the tweak module's contract) → block "a tweak edits only view
    and style files: <path>" (the path relative to the app root when it is inside it), with the
    fix "accept or discard the tweak first (`bull tweak accept` / `bull tweak discard`)". The
    memo `docs/outline.md` and the briefs `docs/features/*.md` stay editable (the orchestrator
    keeps notes during rounds). The code-writer test rule above still applies (and is checked
    first). Like the other protection blocks, it appends no event.
  - BEFORE_READ: agent `test-writer` or `code-writer` reading a path inside the reference folder →
    block.
  - The reference rules apply only when the reference folder exists.
- Construction (internal; not contracts; feature gui): `SessionStart` and `LiveHooks` each gain a
  last argument `session: SessionStore`; `LiveHooks` routes HUMAN_REPLY and STOP to it.
  (Feature tweak-flow) `Protection` gains the arguments `store: StatusStore` and `look_files:
  LookFiles` (cli's wiring builds them for the hook's app, as it builds `Protection` today). cli's
  wiring builds it for the hook's app, as it builds the hooks' other collaborators.
  (Feature night-run) `SessionStart` gains a last argument `night: NightReports`.
  (Feature phone-notifications) `LiveHooks` gains last arguments `notices: StopNotices` (notices.py:
  `StopNotices(app: Path, outbox: Outbox, store: StatusStore, session: SessionStore, clock:
  Clock, env: Mapping[str, str])`, building the notice above; `app` is the app root, the notice's
  `app`) and routes NOTIFICATION to it. Its methods:
  `stopped(event: HookEvent) -> None` (STOP's notice) and `at_the_mac(event: HookEvent) -> None`
  (NOTIFICATION's); each does nothing inside a night run and lets a `BullError` or `OSError`
  from the store or the outbox through, which `LiveHooks` turns into the best-effort rule above.
  (Feature auto-resume-after-usage-pause) `LiveHooks` and `StopNotices` each gain a last argument
  `restarts: Restarts | None = None` (None → no restarts; cli's wiring builds restart's for the
  hook's app).
- Reference tests: v1-tests/test_merge_guard.py (all); v1-tests/test_parts.py::test_code_writer_kept_out_of_every_part_s_tests
- Contract: see `docs/api/hooks.md` (generated; do not edit by hand)

### plugin_text
- Purpose: the plugin's Markdown: orchestrator instructions, slash commands and agent definitions,
  stack-neutral and in `bull` terms.
- Depends on: foundation
- Files: Contracts/__init__.py, mocks/__init__.py, plugin_files.py | orchestrator.md | commands/discuss.md, commands/outline.md, commands/setup.md, commands/skeleton.md | commands/prototype.md, commands/build.md, commands/verify.md, commands/feature.md | commands/adopt.md, commands/resume.md, commands/status.md, commands/stack.md | agents/skeleton-builder.md, agents/screen-builder.md, agents/test-writer.md, agents/code-writer.md | agents/reviewer.md, agents/coverage-analyst.md, agents/journey-test-writer.md | agents/surveyor.md, agents/legacy-test-scanner.md | commands/tweak.md | commands/night.md
- Changes (tweak-flow): orchestrator.md, commands/prototype.md, commands/verify.md, commands/feature.md, commands/resume.md, agents/screen-builder.md, commands/tweak.md
- Changes (accept-tests-for-defensive-error): orchestrator.md, commands/build.md, commands/verify.md, commands/feature.md, agents/reviewer.md, agents/coverage-analyst.md
- Changes (module-tag-and-branch-share-a-name): orchestrator.md
- Changes (gui): orchestrator.md
- Changes (faster-gates-for-low-risk-changes): orchestrator.md, commands/build.md, commands/feature.md
- Changes (merge-queue-and-night-run): orchestrator.md, commands/feature.md, commands/status.md
- Changes (reopen-finished-units): orchestrator.md, commands/build.md, commands/verify.md, commands/feature.md
- Changes (park-and-unpark): commands/feature.md, commands/resume.md
- Changes (night-run): orchestrator.md, commands/status.md, commands/resume.md, commands/night.md
- Changes (push-after-merge): orchestrator.md, commands/feature.md
- Changes (auto-resume-after-usage-pause): orchestrator.md, commands/discuss.md, commands/outline.md, commands/setup.md, commands/skeleton.md, commands/prototype.md, commands/build.md, commands/verify.md, commands/feature.md, commands/adopt.md, commands/resume.md
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class PluginFile:
      path: str
      text: str  # path relative to the plugin root, e.g. "agents/reviewer.md"


  @dataclass(frozen=True)
  class AgentDoc:
      name: str
      description: str
      tools: tuple[str, ...]
      model_setting: str  # "models.<name>"


  class PluginText(Protocol):
      def files(self) -> list[PluginFile]: ...
      def agents(self) -> list[AgentDoc]: ...
      def orchestrator(self) -> str: ...
  ```
- Behavior spec:
  - files: every Markdown file of the module, paths relative to the module (`orchestrator.md`,
    `commands/*.md`, `agents/*.md`), sorted.
  - agents: parsed from each agent file's frontmatter (`name`, `description`, `tools`); `model:`
    is not in the files (the provider adds it from `models.<name>`).
  - Every command file has frontmatter with `description`; every agent file has `name` equal to its
    file name, `description` and `tools`.
  - Text rules (checked by tests): commands and settings named in the text exist (`bull <command>`
    matches the **Commands** table, `/bull:<name>` matches a command file, `models.<agent>` an
    agent); no v1 names (`ios-pipeline`, `.pipeline/`, `pipeline-resume`, `ui-test-writer`); no
    language, toolchain or platform words (the `cli` module's banned list).
  - Content: rewritten from v1's Markdown per **v1 Markdown review** (source: the approved note
    `docs/process/plugin_text.md`): the orchestrator rules (golden rules, briefs, asking the
    human, the Stage 5 loop with the reference-test scan step, feature cycle, adoption, parts and
    interfaces, handing off), one command per stage plus adopt, feature, resume, status and the
    stack workflow (`/bull:stack`, which refuses outside a stack repo), and the nine agents (v1's
    ui-test-writer renamed journey-test-writer).
  - test-writer: before it reports, it runs the stack's formatter and lint on the test files it
    wrote or changed and fixes what they find, so a formatting slip never costs a gate attempt
    (stack-neutral wording; the stack's rules name the tools).
  - Asking state (feature gui): the orchestrator's **Asking the human** section says: before
    asking the human anything (a question, an approval, a blocked unit, a pause that needs a
    decision), run `bull status asking "<one line: what you are asking>"`, so tools watching the
    app can show that it waits for the human; the human's reply clears it by itself (a hook), so
    there is nothing to clear afterwards. `bull status wait` (contract approvals) is still run as
    before, as well.
  - (Feature auto-resume-after-usage-pause) The pipeline goes on by itself:
    - The orchestrator's "Never start the next stage yourself" rule is gone. At a stage's end
      (and in `/bull:resume`) the orchestrator goes on into the next stage that `bull status next`
      names. It stops only when the human must decide: an approval at a checkpoint (the memo, the
      prototype's flow, acceptance), setup's manual steps while `bull stack check` fails, a
      contract change, a blocked unit, a subagent's question, code not in the spec, and which
      feature to start next. The stages table's "Command" column says the command starts the
      stage when run by hand, and `/bull:resume` goes on into it.
    - **Handing off** becomes: at each boundary (after a module's merge and tag, after a fix to
      a finished module is merged and tagged, and at each stage's end) commit, then run `bull
      restart handoff "<what just finished>"`. On `RESTART`, end the turn at once with one line
      saying what finished: bull restarts the session. On `STOP`, tell the human the line it
      prints and stop, as before. Also run it when the context is getting long at any other step
      boundary.
    - Golden rule 8 (usage pause): run `bull status pause "usage"` (that exact reason: only it
      schedules the restart), tell the human the line it printed (the restart time, or why it
      must be resumed by hand) and stop. commands/build.md's usage pause says the same.
    - The stage commands' closing lines and `/bull:resume` follow these rules: build after each
      module and fix, verify after each fix, feature at its stage boundaries, adopt as build.
      A `/bull:build <M>` that names one module stops after that module's tag and reports,
      instead of handing off (a restart would go on to modules the human didn't ask for).
  - Module tags (feature module-tag-and-branch-share-a-name): the orchestrator's stages table says
    each module merged → tag `done/<M>`; Stage 5 step 9 tags with `bull status ref tag done/<M>`.
    Safeguards: the merge guard (and `bull gates --after-merge`) refuses a name that is both a
    branch and a tag, because git would use the tag; merge `refs/heads/<name>` instead.
  - Defensive error handling in coverage triage (feature accept-tests-for-defensive-error):
    - coverage-analyst has four classes: `missed`, `exempt`, `defensive`, `not-in-spec`.
      `defensive` = code the spec doesn't mention that meets all five no-downside rules: (1) it runs
      only when something is already wrong (a damaged or unreadable file, a failing command, a bad
      argument) and normal input behaves as before; (2) it fails cleanly through an error type the
      module already uses (a new message is fine) or skips the broken item; (3) it never writes,
      deletes or overwrites anything; (4) it changes no contract; (5) it is cheap: no retry loops,
      waits or timeouts, no extra programs or network calls, no re-reading or scanning large files.
      Its report line names the bad condition and the error or skip. Unspecified error handling that
      breaks any rule is `not-in-spec`. Tie-break with `exempt`: handling a test could reach is
      `defensive` (it gets a test); handling no test could reach stays `exempt`.
    - orchestrator, Stage 5 loop's coverage triage: when `coverage.auto_approve_defensive` is true
      (the default; read with `bull config show`), the reviewer first confirms each `defensive` case
      meets the five rules (its brief lists the cases, with `SCOPE:` the module's files); each confirmed case is then added to the module's behavior spec, tested
      by test-writer from the spec, and logged in the decisions log marked "auto-approved
      (defensive)"; no question to the human. A case the reviewer rejects, and every case when the
      setting is false, goes to the human as `not-in-spec` does today (nothing specified, tested or
      logged before the answer); a rejection uses no attempt. Reference-test and adoption legacy-test scans are unchanged: their
      `not-in-spec` still asks.
    - reviewer: when its brief lists defensive cases, it checks each against the five rules and
      reports a failing one as a blocker naming the rule. Such a blocker is about the spec addition,
      not the code: the orchestrator takes the case to the human (no code-writer retry, no attempt).
    - build: a `defensive` case is not a stop (unless the setting is false or the reviewer rejects it).
    - verify and feature: before asking for acceptance, the orchestrator lists every
      "auto-approved (defensive)" decisions-log line since the last acceptance (the
      `app-accepted` tag, or the trunk for a feature) and asks whether any should be removed; a
      removal goes back through the owning module (spec line deleted, code and test removed).
  - Module-only passes (feature faster-gates-for-low-risk-changes): the orchestrator's Safeguards
    say the merge guard needs a recorded gate pass for the branch's head, and a full one (from
    `bull gates --all`, or a first-build `bull gates <M>`) to merge into the trunk. Stage 5 step 5
    says `bull gates <M>` runs the whole suite plus coverage in the first build, and only the
    module's own tests plus coverage during a feature (an adoption keeps its scoped run with
    journeys); in both it is the run that records the pass the module's merge needs. The Feature
    cycle section adds that module merges inside a feature need only the module's own pass, and
    the full suite runs later (in the merge queue, since merge-queue-and-night-run).
    `commands/build.md` says the same where it names the pass.
  - The merge queue (feature merge-queue-and-night-run):
    - orchestrator.md: the Files table and Feature cycle say that acceptance puts the feature's
      branch in the merge queue instead of merging it; a new feature can start while branches
      wait; `bull queue run [<slug>]` merges them (each on `queue/<date>/<slug>` from the trunk,
      with `bull gates --all`, then a fast-forward of the trunk and the `feature/<slug>/accepted`
      tag), and bull merges the bookkeeping files itself. The full suite runs in the merge queue,
      not at acceptance. A failed or conflicting branch stays queued; `bull queue fix <slug>`
      reopens it as the active feature at verify, and its fix follows verify's rules. The Never
      list adds: never merge a feature branch into the trunk by hand; use `bull queue run`.
    - commands/feature.md step 2 (start): before starting, compare the idea with the merge queue
      (`bull queue`): when a queued feature looks related (the same files, a contract the queued
      branch changes, a spec that relies on its new behavior), suggest `bull feature start <slug>
      --from <queued slug>` and let the human decide. Stage 6 acceptance: record `accepted`, add the
      feature to the memo's Features section, commit, then `bull feature accept` (it commits on the
      feature branch and the trunk and ends on the trunk); no `bull gates --all`, no merge, no tag.
      Tell the human the queue position, and that `bull queue run <slug>` merges it now. A new step
      **Fix a queued feature**: after a failed `bull queue run`, `bull queue fix <slug>`; code
      conflicts it reports go to the owning module's subagents (code to code-writer, tests to
      test-writer) as a verify fix, then the merge is committed; `bull gates --all` on the feature
      branch, failures to the owning module as in verify; then accept again.
    - orchestrator.md (verify): the merge-queue text says `bull queue move`, `remove`, `run` and
      `fix` run on the trunk with a clean tree.
    - commands/status.md: also shows the merge queue (`bull queue`).
    - Text-rule tests: `queue` is a top-level command, with subcommands `move`, `remove`, `run`,
      `fix`.
  - Reopen and resume (feature reopen-finished-units):
    - orchestrator.md: a section **Fixing a finished module** says a problem found after a module
      is done (a verify journey failure, a review finding, a hands-on fix, a review minor) goes
      back through the owning unit the way a failed attempt does: the stage never moves; if the
      spec changes, the human decides first and the memo and decisions log are updated, then
      `bull status reopen <M> <n> "<reason>"`, committed on the base with any memo edit; the fix
      runs on `bull status ref fix <M>`, cut from the base (`git switch -c <fix branch> <base>`),
      never on the old module branch; it runs the Stage 5 loop's units step for the unit from
      test-writer (attempts, blocking and contract approvals as usual; no new module branch, no
      reference-test scan), then coverage triage, `bull gates <M>`, the merge into the base, `bull
      gates --after-merge`, `bull api <M> --write` when the fix changed a contract, `bull status
      module <M> done` and its commit, then the tag `bull status ref tag fixed/<M>/<k>` (k from the
      fix branch's name); `done/<M>` stays. The fixed tag must exist before that module is reopened
      again (the next fix number comes from the `fixed/<M>/<k>` tags). `bull status next` names
      each step. Reopen only while a stage runs; after acceptance a change is a feature. The Files
      / tags text and Stage 5 step 9 mention the fix tag.
    - commands/verify.md: the step that sends a failure or finding to its owning module, and
      hands-on "fix now", use that section (reopen, fix branch, unit loop, merge, fixed tag), then
      rerun `bull gates --journeys` before going on.
    - commands/build.md: a review minor or problem found after a module is merged in stage 5 uses
      the same section.
    - commands/feature.md: verify fixes use the same section; a new step **Resume a set-aside
      feature**: when the human wants to pause a feature (for example to build a fix to bull or the
      app first), abandon it (its branch stays); later, on a clean trunk with no feature active,
      `bull feature resume <slug>` makes it active again at the stage it stopped, with the trunk
      merged in (conflicts go to the owning modules, then commit the merge); continue at that
      stage. Step 2 (decide) mentions resume for an `abandoned` item whose branch exists.
    - Text-rule tests: `status reopen` and `feature resume` are known subcommands.
  - Park and unpark (feature park-and-unpark):
    - commands/feature.md: a new step **Park**, after **Abandon**: when the active feature must
      wait exactly as it is (for example while queued branches are merged or fixed), `bull feature
      park` stashes the uncommitted work, switches to the trunk and records the feature as parked;
      the merge queue, `bull feature start` and `bull feature resume` then work as with no feature
      active. `bull feature unpark` (on a clean trunk, once any feature started meanwhile is
      accepted or abandoned) brings back its branch, stage and uncommitted work, without merging
      the trunk in; continue at its stage. A missing stash: ask the human before `--no-stash`. A
      stash that didn't apply: tell the human; it is kept.
    - commands/resume.md: when `bull status next` says a feature is parked, tell the human, and
      unpark it only when they say so.
    - Text-rule tests: `feature park` and `feature unpark` are known subcommands.
  - The night run (feature night-run):
    - commands/night.md (new, `/bull:night`): started only by `bull night`, headless, in a night
      worktree; nobody is there to answer, so it never asks: anything that would need the human
      becomes a question for the morning report. For each failed branch the queue run left
      (`bull queue --json` and the night record's waiting list name them), in queue order: `bull
      night budget` (on `STOP`, stop); `bull night fix <slug>`; fix it as a verify fix, the way the
      orchestrator's **Fixing a finished module** and `/bull:feature`'s **Fix a queued feature**
      say (owning subagents, attempts capped, the reviewer checks the fix, `bull gates --all` on
      the feature branch must pass); then `bull status checkpoint accepted`, commit, `bull
      feature accept`, and `bull night merge <slug>`. Whenever the fix would stop an interactive
      run (a contract change not listed in the memo, code not in the spec, the attempt cap, a
      blocked unit) or a tool call is refused: write the question in **Asking the human**'s
      shape and pipe it to `bull night ask <slug>`, then go on with the next branch. Never edits
      the memo's spec or contracts, never uses `bull status approve`, `unblock` or `wait`, never
      merges by hand, never pushes. The worktree has no usage sample, so `bull status
      usage-check` there reports `UNKNOWN` (a warning, not a stop); a usage-limit error from
      Claude ends the session, as do `bull night budget`'s `STOP` and the stop hour.
    - orchestrator.md: a **Night run** paragraph after the Feature cycle's merge queue: `bull
      queue schedule on|off` opts the app in or out of the scheduled night run (settings
      `night.*`); the night tests and merges the queue in its own worktree, fixes failed branches
      through `/bull:night`, and leaves a report that the session start shows; when the session
      start shows an unseen night line, tell the human what the night did before anything else,
      take its questions to them as **Asking the human** says, and run `bull night seen` once they
      have read it. When the report says the trunk wasn't moved, `bull queue run` on the trunk
      finishes the work. Never run `bull night budget|fix|merge|ask` outside a night.
  - Push after merge (feature push-after-merge):
    - orchestrator.md: the Feature cycle's merge-queue bullet adds: "With `push.enabled` on (off by
      default; `bull config set push.enabled true`), a `bull queue run` or night run that moved
      the trunk pushes it and its `feature/<slug>/accepted` tags to the remote, never forced. A
      failed push is reported and nothing is undone; `bull queue push` retries once the cause is
      fixed." The night paragraph adds that the night report says whether the push went.
    - commands/feature.md: acceptance's "`bull queue run <slug>` merges it now" adds "(and pushes
      it, when `push.enabled` is on)"; after a `bull queue run` whose push failed, tell the human
      git's message and that `bull queue push` retries.
    - Text-rule tests: `queue push` is a known subcommand.
    - commands/status.md: also shows the latest night line (`bull status` prints it) and, when
      the session start said other apps have unseen reports, points to `bull night report`
      (`bull status` shows only this app's line).
    - commands/resume.md: an unseen night report comes first, as the orchestrator text says.
    - Text-rule tests: `night`, `night report|seen|budget|fix|merge|ask` and `queue schedule` are
      known subcommands; `/bull:night` is a known command.
  - Tweaks (feature tweak-flow):
    - commands/tweak.md (new, `/bull:tweak`): quick rounds of look-only changes (views and
      styles, the files the stack's `tweak_glob` names) with no gates between them. Start: inside
      the active feature at its stage 4 or 6, `bull tweak start` (no title); in the first build at
      the prototype stage (4) or verify (6), `bull tweak start` (no title, on the trunk); with no
      feature active after `app-accepted`, `bull tweak start "<Title>"` (a stand-alone tweak, which becomes a short feature with
      no discuss, outline or skeleton); `--part <name>` in an app with parts. Each round: the human
      describes a change; the orchestrator briefs the screen-builder with `MODE: tweak` and that
      change; then `bull tweak round "<what>"` commits it; the human tries the app the stack's way
      (`bull stack setup` says how); no gates of any kind. "Undo that" → `bull tweak undo`; "start
      over" → `bull tweak restart`; neither rewrites history. Logic changes are out of scope: say so
      and offer to queue them as a feature (`bull feature add`). When the human accepts the look:
      `bull tweak accept`. A refusal naming a new file → add it to the memo in a new unit of its
      module (`| <file>`), run `bull feature plan`, then accept again. After accept, inside a
      feature: continue `/bull:feature` at its stage (at verify, the stage stays 6 and each
      reopened module is rebuilt as the orchestrator's **Fixing a finished module** says, one after
      another, then verify continues; verify review 2026-12-04). In the first build: at the prototype stage continue
      `/bull:prototype` (nothing is built yet); at verify rebuild each reopened module as **Fixing a
      finished module** says (no `CHANGE:` line; the rounds' list as the agreed scope), then
      continue `/bull:verify`; a new file goes in a new unit, then `bull status init-modules
      --replace`. Stand-alone: the Stage 5 loop for the reopened units
      (briefs add `CHANGE: <slug>` and the rounds' list as the agreed scope), then a short verify:
      `bull status stage 6`, `bull gates --journeys` (every journey), the reviewer with `SCOPE:
      feature <slug>`, no hands-on (the human already tried it), then `bull status checkpoint
      accepted`, the memo's Features line, commit, `bull feature accept` (merge queue). When the
      human drops the idea: `bull tweak discard` (stand-alone: the feature is abandoned).
    - agents/screen-builder.md: `MODE: tweak` — change only the files the requested change needs,
      only look files (a hook blocks the rest), no view models or logic, run no gates and no tests;
      report the files changed; when the change needs logic, return `blocked` with a `QUESTION:`
      saying so instead of working around it.
    - commands/prototype.md (its feedback step) and commands/verify.md (hands-on): for feedback
      that is only about the look, recommend `/bull:tweak` (quicker rounds, the tested loop after),
      in the first build and inside a feature alike (widened 2026-12-03).
    - commands/feature.md: 3.4 and 3.6 name `/bull:tweak` for look-only feedback; a stand-alone
      tweak is continued with `/bull:tweak`, not here.
    - commands/resume.md: a stand-alone tweak, or open tweak rounds, continue with `/bull:tweak`.
    - orchestrator.md: the stages table gains `/bull:tweak`; the Feature cycle section a short
      Tweaks paragraph (what a round is, the three ways to start (inside a feature, stand-alone, the
      first build's stages 4 and 6), that accept reopens the touched
      files' units, and that at verify each reopened module is rebuilt as **Fixing a finished
      module** says, the Never rule below); Safeguards adds the look-file hook ("while tweak rounds
      are open, edits outside the stack's look files are blocked, except the memo and the feature
      briefs"); Never adds: never run a gate between tweak rounds, and never tweak logic.
    - Text-rule tests: `tweak` is a top-level command, with subcommands `start`, `round`, `undo`,
      `restart`, `accept`, `discard`, `status`.
- Construction (internal; not contracts):
  - plugin_files.py: `LivePluginText(root: Path | None = None)`; `root` defaults to the module's own
    folder (`Path(__file__).parent`). files: `orchestrator.md`, `commands/*.md`, `agents/*.md` under
    `root` (nothing else: no `.py`, no other folders), read as UTF-8, paths POSIX relative to `root`,
    sorted by path. orchestrator: the text of `orchestrator.md`. Frontmatter = the lines between a
    first line `---` and the next `---` line; each `key: value`, value trimmed and stripped of one
    pair of surrounding `"` or `'`; `tools` split on `,`, entries trimmed, empty ones dropped.
    agents: one `AgentDoc` per agent file in path order, `model_setting = "models.<name>"`. An agent
    file without frontmatter or missing `name`, `description` or `tools`, or whose `name` differs
    from its file name → `BullError` naming the file (`agents/<file>`) and the problem; a missing
    `orchestrator.md` → `BullError` naming it, from `files()` as well as `orchestrator()`; a file that
    can't be read or isn't UTF-8 → `BullError` naming it; text is returned exactly as written (no
    newline translation); a frontmatter block never closed counts as no frontmatter. Fenced blocks
    in the text-rule tests: a fence line may be indented, and it closes only on a fence of the same
    character and at least the opening length (as CommonMark). v1 file names (`config.sh`, …) match
    as whole names only (`config.show` is fine).
  - Text-rule tests live in `tests/plugin_text/` and run over every real file (they pass on the
    skeleton placeholders and keep holding as units fill the files). Only code spans and fenced
    blocks are checked for commands: the first word after `bull ` is a top-level command of
    **Commands** (`init open doctor apps status feature queue tweak adopt stack stacks gates coverage api part config
    migrate template hook statusline help`, or a flag such as `--version`); for `status`, `feature`,
    `queue`, `tweak`, `adopt`, `stack`, `part`, `config`, `template`, `hook` and `apps` a following bare lowercase word is one
    of that command's subcommands in the table (`status` may also be followed by a flag or nothing). A word starting with `<` (a placeholder such as `bull <command>` or `bull status <sub>`) is skipped, at either position.
- Reference tests: v1-tests/test_cli_misc.py::test_every_agent_has_frontmatter_and_its_stack_rules_exist
- Contract: see `docs/api/plugin_text.md` (generated; do not edit by hand)

### claude_code
- Purpose: the provider seam's one implementation: everything specific to Claude Code.
- Depends on: foundation, gitrepo, settings, usage, stacks, hooks, plugin_text, night
- Note: stacks is used for its contract only, for `CheckItem`; night (feature night-run) for its
  contract only, for `HeadlessLauncher` and `SessionRun`. headless.py is a new unit (feature
  night-run); the contract does not change.
- Files: Contracts/__init__.py, mocks/__init__.py | plugin.py, hooks_json.py, launch.py | hook_io.py, app_files.py | headless.py
- Changes (night-run): headless.py
- Changes (context-use-in-the-status-line): hook_io.py
- Changes (gui): hooks_json.py, hook_io.py
- Changes (phone-notifications): hooks_json.py, hook_io.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class HookOutput:
      stdout: str
      stderr: str
      exit_code: int


  @dataclass(frozen=True)
  class StatusLineInput:
      cwd: Path
      usage: UsageSample | None


  class Provider(Protocol):
      name: str

      def render_plugin(self, dest: Path, settings: Settings, version: str) -> Path: ...
      def launch_argv(self, app: AppLayout, extra: Sequence[str]) -> list[str]: ...
      def tool_check(self) -> CheckItem: ...
      def parse_hook(self, kind: HookKind, raw: str) -> HookEvent: ...
      def hook_output(self, kind: HookKind, decision: HookDecision) -> HookOutput: ...
      def parse_statusline(self, raw: str) -> StatusLineInput: ...
      def app_files(self, app: AppLayout) -> dict[Path, str]: ...
  ```
- Behavior spec:
  - render_plugin(dest): writes `.claude-plugin/plugin.json` (name `bull`, version), `commands/`,
    `agents/` (adding `model: <models.<agent>>` to each frontmatter unless `inherit`),
    `hooks/hooks.json`, and `orchestrator.md`; replaces `dest` completely each time. It builds in a
    temporary sibling folder and swaps it in: on any failure the temporary folder is removed and the
    error re-raised, and a failed swap restores the old `dest`; an old `dest` that is a file or
    symlink is unlinked, not followed. A plugin file path that is empty, absolute or contains `..`
    → ValueError. An agent file without frontmatter (or whose frontmatter never closes) is written
    unchanged.
  - hooks.json maps: SessionStart → `bull hook session-start`; PreToolUse on the agent-launch tool →
    `before-agent`; on Bash → `before-shell`; on Edit/Write/MultiEdit/NotebookEdit → `before-edit`;
    on Read/Grep/Glob → `before-read`; SubagentStop → `agent-end`. (Feature gui) UserPromptSubmit →
    `human-reply`; PostToolUse on `AskUserQuestion` → `human-reply` (an answer to a question
    prompt never passes through UserPromptSubmit); Stop → `stop`.
  - launch_argv: `["claude", "--plugin-dir", <app>/.bull/plugin, *extra]`.
  - tool_check: `claude` on PATH → ok with `claude --version`; missing → fix "install Claude Code:
    https://docs.claude.com/claude-code"; `claude --version` failing to run, timing out or exiting
    non-zero → not ok, saying what failed (exit code and output when it exited), with the same fix.
  - parse_hook: Claude Code's hook JSON → HookEvent (cwd, `agent_type` of the calling subagent if
    present, the launched `subagent_type`, `prompt`, Bash `command`, file paths from `file_path`,
    `path`, `notebook_path`); malformed JSON → an allow-everything event of the kind with cwd `.`.
  - hook_output: block → exit 2 with the message on stderr; allow → exit 0, and an allow that
    carries a message (e.g. the unknown-usage warning) prints it on stderr; session start → the
    message on stdout. (Feature gui) HUMAN_REPLY and STOP always exit 0 with nothing on stdout (on
    UserPromptSubmit stdout would join the conversation; on Stop exit 2 would keep the session
    working), any message on stderr, even for a decision that doesn't allow.
  - parse_hook for HUMAN_REPLY and STOP (feature gui): cwd as for the other kinds; `prompt` from
    UserPromptSubmit's `prompt` when present; the other fields None or empty.
  - (Feature phone-notifications) hooks.json also maps Notification with matcher
    `permission_prompt` → `bull hook notification`, and PreToolUse on `AskUserQuestion` →
    `bull hook notification` (a choice prompt is about to wait). parse_hook for STOP: `message` =
    the Stop JSON's `last_assistant_message` when it is a string, else the text of the last
    assistant entry that has text in the JSONL file at `transcript_path` (entries with no text,
    e.g. tool use only, are skipped; unreadable or none → None). For
    NOTIFICATION: from Notification, `message`; from PreToolUse on `AskUserQuestion`, each
    question of `tool_input.questions` on its own line with its options' labels after it
    ("  - <label>"), then "answer it at the Mac". hook_output for NOTIFICATION: always exit 0,
    nothing on stdout, any message on stderr (as STOP), so the prompt goes ahead.
    (Coverage triage; auto-approved, defensive) A transcript entry whose `message` is not an
    object, or whose `content` is neither a string nor a list, is skipped; an AskUserQuestion
    `questions` item that isn't an object is skipped (the others and the last line still come);
    JSON nested too deeply to parse (hook input or a transcript line) counts as malformed.
  - parse_statusline: reads `cwd` (or `workspace.current_dir`) and the rate-limit fields (5-hour and
    7-day used percentage and reset time) when present → UsageSample; absent → usage None. The
    fields are `rate_limits.five_hour` and `rate_limits.seven_day`, each with `used_percentage` and
    `resets_at` (epoch seconds, or an ISO 8601 time); it also reads the session's context use from
    `context_window.used_percentage` into the sample's `context` (null, absent or not a number →
    None; nothing is worked out from token counts); a sample exists when either window or the
    context has a percentage; an unreadable `resets_at` → that reset None; a `used_percentage`
    that is not a finite number (a string, a boolean, `NaN`, `Infinity`) is unreadable → None, for
    5-hour, 7-day and context alike; `time` is the clock's now.
    Malformed JSON → cwd `.`, usage None. (Building and printing the line is cli's job.)
  - app_files: `.claude/settings.json` (statusLine command `bull statusline`, permissions allowing
    `Bash(bull:*)` and `Bash(git:*)`, env `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`) merged into an
    existing file without dropping the user's keys; `CLAUDE.md` with a marked block
    (`<!-- bull:begin -->…<!-- bull:end -->`) importing `@.bull/plugin/orchestrator.md`, replacing
    only that block in an existing file. No absolute paths. An existing `.claude/settings.json` that
    is not valid JSON, not a JSON object, or whose `permissions`/`env` is not an object or
    `permissions.allow` not a list → foundation `FileFormatError` naming the file (never
    overwritten).
  - (Feature night-run) headless.py `LiveHeadless` implements night's `HeadlessLauncher`:
    - prepare(app, worktree): renders the plugin into `<worktree>/.bull/plugin` (as
      `render_plugin`, with the worktree's settings) and copies the app folder's
      `.claude/settings.local.json`, when there is one, into the worktree, so the session has
      exactly the permissions an interactive session in the app has; when git doesn't already
      ignore that path in the worktree, it is added to the repo's `info/exclude` (shared, local, so
      the copy never dirties the tree).
    - run(worktree, command, env, timeout): `claude -p <command> --plugin-dir
      <worktree>/.bull/plugin --output-format json` in the worktree, with `env` added to the
      environment; no permission flags, so a call that would prompt is refused, not asked
      (`/bull:night` turns that into a question for the report). Outcome: exit 0 and a result whose
      `is_error` is false → FINISHED (detail: the result text's last line; empty when there is no result text); the output naming a
      usage or rate limit ("usage limit", "rate limit", "limit reached", case-insensitive) →
      USAGE_LIMIT; the timeout passed → the process (and its children) stopped, CUT_OFF; anything
      else → FAILED with the exit code and the last 20 output lines. Never raises for the
      session's own failure.
- Construction (internal; not contracts):
  - plugin.py: `LiveProvider(plugin_text: PluginText, clock: Clock | None = None)` (foundation
    `Clock`, for the usage sample's time; system time when None); `name = "claude"`. render_plugin takes the
    plugin's files from `plugin_text.files()`; for each `agents/*.md` it reads `models.<name>` with
    `Settings.get` and inserts `model: <value>` inside the frontmatter (nothing when `inherit`),
    leaving the rest unchanged. launch.py and hooks_json.py hold helpers used by `LiveProvider`.
  - hooks.json uses Claude Code's shape: `{"hooks": {<Event>: [{"matcher": "A|B", "hooks":
    [{"type": "command", "command": "bull hook <kind>"}]}]}}`; the agent-launch matcher names
    `Task` and `Agent`.
  - tool_check looks `claude` up on `PATH` at call time; the `claude --version` output goes in the
    item text.
  - (Feature night-run) headless.py `LiveHeadless(plugin_text: PluginText, runner: Runner, files:
    Files, git: Git, settings_for: Callable[[Path], Settings])`; `claude` is looked up on `PATH`
    at call time.
- Reference tests: none.
- Contract: see `docs/api/claude_code.md` (generated; do not edit by hand)

### appinit
- Purpose: `bull init`, `bull open`, `bull doctor`, and (feature gui) the per-user app registry
  (`bull apps`) and tmux-backed sessions (`bull open --tmux`).
- Depends on: foundation, gitrepo, settings, formats, stacks, status, adoption, stackflow, claude_code, night
- Files: Contracts/__init__.py, mocks/__init__.py | init.py, doctor.py, cli.py | registry.py, tmux.py
- Changes (night-run): Contracts/__init__.py, mocks/__init__.py, cli.py, registry.py
- Changes (auto-resume-after-usage-pause): Contracts/__init__.py, mocks/__init__.py, init.py, tmux.py
- Changes (bull-open-starts-the-telegram-relay): cli.py
- Contract changes (auto-resume-after-usage-pause): `Tmux` gains `current_session() -> str |
  None` and `send_line(name: str, text: str) -> None`; `AppInit` gains `start_detached(path:
  Path, extra: Sequence[str]) -> str`; `mocks` follows. Existing declarations unchanged.
- Contract changes (night-run): `AppEntry` gains a last field `night: str | None = None`; `mocks`
  follows. Existing declarations unchanged.
- Changes (gui): Contracts/__init__.py, mocks/__init__.py, init.py, doctor.py, cli.py
- Contract changes (gui): new `AppKind` enum, `AppEntry` dataclass and the `AppRegistry` and `Tmux`
  protocols; `DoctorReport` gains a last field `optional: tuple[CheckItem, ...] = ()`;
  `AppInit.open_argv` gains a last parameter `tmux: bool = False`; `mocks` gains
  `MockAppRegistry` and `MockTmux`.
- Protocol (draft; lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class InitResult:
      root: Path
      created: bool
      relinked: bool
      adopting: bool


  @dataclass(frozen=True)
  class DoctorReport:
      items: tuple[CheckItem, ...]
      stacks: tuple[tuple[str, tuple[CheckItem, ...]], ...]
      optional: tuple[CheckItem, ...] = ()  # feature gui

      @property
      def ok(self) -> bool: ...


  class AppInit(Protocol):
      def init(self, path: Path, adopt: bool = False) -> InitResult: ...
      def open_argv(
          self, path: Path, extra: Sequence[str], tmux: bool = False
      ) -> list[str]: ...


  class Doctor(Protocol):
      def run(self) -> DoctorReport: ...


  # feature gui
  class AppKind(Enum):
      APP = "app"
      STACK = "stack"


  @dataclass(frozen=True)
  class AppEntry:
      name: str
      path: Path
      kind: AppKind
      exists: bool
      tmux_session: str
      running: bool
      night: str | None = None  # feature night-run: the unseen night line


  class AppRegistry(Protocol):
      def record(self, root: Path, kind: AppKind) -> bool: ...  # True when it wrote
      def entries(self) -> list[AppEntry]: ...
      def forget(self, path: Path) -> None: ...


  class Tmux(Protocol):
      def available(self) -> bool: ...
      def session_name(self, root: Path) -> str: ...
      def running(self, name: str) -> bool: ...
  ```
- Behavior spec:
  - init(path) on a missing or empty folder: creates it, `git init` (branch `main`), `.bull/`
    (`config.toml` with `format = 1`, `status.json` via `status.create`, `backlog.json`), merges the
    machine-local lines into `.gitignore`, writes the provider's app files, commits `chore: bull
    init`.
  - init on an existing bull app (root or `.`) → relink: rewrites the provider's app files and
    `.gitignore` lines only; state files untouched; commits if anything changed.
  - init inside a subfolder of a bull app → refused before creating anything; the fix says to run
    `bull init .` in the app root (naming the root).
  - init on a folder whose only content is an empty git repo (`.git` and nothing else, no commits)
    → treated like an empty folder: skips `git init` and uses the existing repo (whatever its
    branch), then everything above, committing `chore: bull init`.
  - init when the folder can't be created (e.g. its parent is a file or read-only) → `BullError`
    "cannot create <folder>: <reason>", fix: pick a writable folder.
  - init on a non-empty folder that isn't a bull app: without `adopt` → refused ("not empty and not
    a bull app; to bring an existing app under bull use `bull init --adopt`"); with `adopt` → it
    must be a git repo root on a clean tree; adds `.bull/` and the files above, commits, then
    `adoption.detect` (prints the report; blocked → stops there, exit 1), `apply`, commit,
    `adoption.start`.
  - `--stack` → `stackflow.init`, then writes the provider's app files and commits them
    (`chore: bull init --stack provider files`).
  - open_argv(path): path must be a bull app or stack repo; checks formats; renders the plugin into
    `.bull/plugin/`; returns the provider's launch argv. CLI: prints it with `--print-command`,
    otherwise replaces the process with it (`os.execvp`).
  - Doctor.run: items for python ≥ 3.11, `uv`, `git`, the provider's tool check; per stack (all
    non-test stacks) its `requires` tools. `ok` = the core items pass (stack tools are
    informational). CLI exits 1 when not ok and prints each fix.
  - Registry (feature gui):
    - Every successful init (new app, relink, adoption start, stack repo) records the root, and so
      does every open_argv (kind `stack` for a stack repo, else `app`). Recording a path already
      listed with the same kind writes nothing; with another kind it updates the kind. A registry
      that can't be read or written never fails init or open: the command prints "warning: could not
      record this app in the app registry: <reason>" on stderr and goes on.
    - record(root, kind): the absolute, resolved path; a new entry gets the clock's time as `added`.
    - entries: one `AppEntry` per registered path, sorted by name, then path: `name` = the folder's
      name, `exists` = the folder exists, `tmux_session` = `Tmux.session_name(path)`, `running` =
      `Tmux.running(…)` (false when tmux isn't installed). No registry file → empty list.
    - forget(path): `path` made absolute (`~` expanded, normalized; the folder may be gone); when
      that path is not listed, its resolved form (symlinks followed as far as they exist, as
      `record` stores paths) is tried too, so `/tmp/x` finds `/private/tmp/x` on macOS (a path that
      can't be resolved, e.g. a symlink loop, counts as not listed); neither listed → `BullError` "<path> is not registered" (the path as given, made absolute), fix "see
      `bull apps`"; removes the matching entry only, never the folder.
    - The file (apps.json, see Data models) is written atomically; invalid JSON, a wrong shape → a
      `FileFormatError` naming it; a `format` above 1 → `BullError` naming it, fix "upgrade bull".
  - Tmux (feature gui):
    - session_name(root): `bull-<folder>-<hash>`: the folder name with every character outside
      `A–Z a–z 0–9 _ -` replaced by `-`, and the first 6 hex digits of the SHA-256 of the absolute
      path's text (so two folders of the same name differ).
    - available: `tmux` on PATH. running(name): `tmux has-session -t =<name>` exits 0 (`=` matches
      the name exactly); tmux missing or the command failing → false.
  - open_argv(path, extra, tmux=True) (feature gui): checks as plain open does, then: tmux not
    available → `BullError` "tmux is not installed", fix "install tmux (for example `brew install
    tmux` or `apt install tmux`), or run `bull open` without `--tmux`", before rendering anything.
    Then any element of the provider launch argv, or the app's root path, that ends in `;` →
    `BullError` "<arg> ends with `;`, which tmux reads as a command separator", fix "drop the
    trailing `;`, or run `bull open` without `--tmux`", before rendering anything (tmux splits its
    argv into commands at such arguments).
    The session (`Tmux.session_name(root)`) already running → `["tmux", "attach-session", "-t",
    "=<name>"]` without re-rendering the plugin (a running session keeps the plugin it started
    with; one orchestrator per app). Not running → renders the plugin, then `["tmux",
    "new-session", "-s", <name>, "-c", <root>, *<provider launch argv>]`. Inside tmux (`TMUX` set
    in the environment) attach becomes `["tmux", "switch-client", "-t", "=<name>"]`, and a new
    session is started detached and switched to in one tmux command (`new-session -d … ";"
    switch-client -t =<name>`). Plain `bull open` (tmux false) is unchanged.
  - (Feature auto-resume-after-usage-pause) Tmux.current_session: `TMUX` unset → None; else
    `tmux display-message -p '#{session_name}'`'s output (failing → None). send_line(name, text):
    `tmux send-keys -t =<name>: -l -- <text>` (a trailing `;` passed as `\;`, as notify does),
    then `tmux send-keys -t =<name>: Enter`; a failing command → `BullError` "couldn't type into
    <name>: <tmux's message>". AppInit.start_detached(path, extra): the checks of open_argv with
    tmux (same refusals, before rendering); the session already running → `BullError` "<name> is
    already running"; else renders the plugin and runs `tmux new-session -d -s <name> -c <root>
    <provider launch argv with extra>` through its runner, with the app root as the working
    folder, and returns the session name; a non-zero exit → `BullError` with tmux's message (its
    stderr trimmed, or its stdout when stderr is empty). It never attaches or switches.
  - (Feature night-run) entries: `night` = `NightReports.unseen_line(path)` for an app that
    exists (a stack repo, a missing folder, or a failure to read → None; a failure to read
    (`BullError`, `OSError`) also writes one line on stderr per unreadable record, `bull: night record unreadable,
    skipped: <error>`, the same warning as `bull status`; stdout and `--json` are unchanged). cli: `bull apps` adds
    the line under the app's line, indented; `--json` carries `night` (Public JSON).
  - Doctor (feature gui): `optional` holds one item, tmux: found → ok with `tmux -V`'s output;
    missing → not ok, fix as above. `ok` ignores optional items. The CLI prints them under
    "Optional:"; `--json` adds `optional` (items as for `items`).
  - cli (feature gui): `bull apps` prints one line per entry (name, kind, path, "missing" when the
    folder is gone, the tmux session and "running" when it runs), or "no apps registered";
    `--json` prints **Public JSON**'s `bull apps --json`. `bull apps forget <path>` prints "forgot
    <path>". `bull open --tmux` passes `tmux=True`; with `--print-command` it prints the tmux argv
    (one shell-quoted line) and starts nothing (but the relay, below).
  - cli (feature bull-open-starts-the-telegram-relay): `register` gains a keyword-only
    `before_open: Callable[[], str | None]` (default: returns None). `bull open` (plain, `--tmux`
    and `--print-command` alike) calls it once `open_argv` has returned (so an open refused by
    its checks calls nothing), before printing or launching. A returned line goes to stderr
    (stdout stays the command alone under `--print-command`); a `BullError` it raises goes to
    stderr as "warning: <message>" (and its fix on the next line, as cli prints fixes), and the
    open carries on.
- Construction (internal; not contracts; feature gui): registry.py `LiveAppRegistry(layouts:
  Layouts, files: Files, clock: Clock, tmux: Tmux)`, file `layouts.user_config_dir() /
  "apps.json"`. tmux.py `LiveTmux(runner: Runner, env: Mapping[str, str])`. The live `AppInit`
  (keyword-only arguments) gains `registry: AppRegistry`, `tmux: Tmux`, `env: Mapping[str, str]`
  and `err: TextIO` (for the registry warning); `Doctor` builds the tmux item with the runner it
  already has (`which`, then `tmux -V`). (Feature night-run) `LiveAppRegistry` gains a last
  argument `night: NightReports | None = None`. (Feature auto-resume-after-usage-pause) The live
  `AppInit` gains the keyword-only argument `runner: Runner`, which runs `start_detached`'s
  `tmux new-session`; wiring passes its runner.
- Reference tests: v1-tests/test_cli_misc.py::test_subfolder_of_app_is_refused_before_anything_is_created, test_init_dot_relinks_the_current_app
- Contract: see `docs/api/appinit.md` (generated; do not edit by hand)

### cli
- Purpose: the composition root, the argument parser and `main`.
- Depends on: foundation, gitrepo, events, settings, formats, memo, usage, stacks, parts, status, features, coverage, api, interfaces, adoption, gates, mergequeue, tweak, stacktest, stackflow, night, notify, restart, hooks, plugin_text, claude_code, appinit
- Files: Contracts/__init__.py | wiring.py, main.py, help.py, statusline.py
- Changes (auto-resume-after-usage-pause): wiring.py, main.py, help.py
- Changes (phone-notifications): wiring.py, main.py, help.py
- Changes (night-run): wiring.py, main.py, help.py
- Changes (tweak-flow): wiring.py, help.py
- Changes (context-use-in-the-status-line): statusline.py
- Changes (gui): wiring.py, main.py, help.py
- Changes (merge-queue-and-night-run): wiring.py, help.py
- Changes (help-lists-tmux): help.py
- Changes (reopen-finished-units): wiring.py, help.py
- Changes (park-and-unpark): wiring.py, help.py
- Changes (push-after-merge): wiring.py, help.py
- Changes (bull-open-starts-the-telegram-relay): wiring.py, help.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  # Contracts/__init__.py declares nothing: no module depends on cli.
  ```
- Behavior spec:
  - wiring: builds every real implementation once per process (built-in stack roots =
    `Modules/stack_*/*/`), and the command table from each module's `cli.py` registration function.
  - main(argv) → exit code: dispatches; inside an app, every command except `init`, `doctor`,
    `help`, `--version`, `hook`, `statusline` and `migrate` first runs `formats.check` and loads
    settings (a `ConfigError` prints `file:line: key: message` lines, exit 1); hooks and statusline
    never fail the session (errors → allow / a plain line, details on stderr).
  - A `BullError` prints `bull: <message>` and `  fix: <fix>` on stderr, exit 1; any other exception
    prints a one-line summary and "please report this", exit 70.
  - `bull help` / no arguments: the command list grouped as in **Commands**; `--version`: version.
  - Feature gui: wiring builds the session store (status `LiveSessionStore`) for the app found
    (for `bull status asking` and for the hooks, from the hook's `cwd`), the app registry and tmux
    (appinit), and maps `bull hook human-reply` and `bull hook stop` to their hook kinds. `bull
    apps` (like `init` and `doctor`) runs anywhere and skips the format and settings checks, so one
    broken app never hides the list. `bull help` lists `apps` with `init`, `open` and `doctor`.
  - Feature merge-queue-and-night-run: wiring builds `LiveMergeQueue` (and `LiveBookkeeping`) for
    the app found and registers `bull queue …`; `bull help` lists `queue` after `feature`.
  - Feature tweak-flow: wiring builds `LiveTweaks` and `LiveLookFiles` for the app found, registers
    `bull tweak …`, and gives the hooks' `Protection` the status store and the look files; `bull
    help` lists `tweak` after `queue`.
  - Feature phone-notifications: wiring builds `LiveOutbox` (for the hooks' `StopNotices` and
    `LiveNight`), registers `bull notify …`, and maps `bull hook notification` to its kind. It
    implements notify's `AppDirectory` from appinit's registry and tmux and status's stores:
    `apps` = registry entries of kind app whose folder exists; `session` = that app's
    `SessionStore.load()`; `summary` = "<name>: stage <n>, next: <next step>" plus "; asks:
    <what>", "; working" or "; idle" (an app whose status can't be read → "<name>: can't read
    status: <error>"). `bull notify …` (like `apps`) runs anywhere and skips the format and
    settings checks. `bull help` lists `notify` after `night`.
    (Auto-approved, defensive) An app folder that isn't a git repo is summarised with no branch
    known (its next step worked out without one), not as "can't read status".
    The summary's stage is the active track's (the adoption's, else the feature's, else the
    app's); a session with no open question and no recorded activity adds no suffix.
  - Feature auto-resume-after-usage-pause: wiring builds `LiveRestarts` for the app found (and
    for `--app`), passes its `after_pause`/`after_resume` to status's `register` and it to the
    hooks (`LiveHooks`, `StopNotices`), and registers `bull restart …`. It implements restart's
    `SessionDriver` from appinit: `available` = `Tmux.available()`; `running(root)` =
    `Tmux.running(Tmux.session_name(root))`; `inside(root)` = `Tmux.current_session()` equals that
    name; `type_line` = `Tmux.send_line`; `start(root, prompt)` = `AppInit.start_detached(root,
    [prompt])`; `name_for` = `Tmux.session_name`. `bull_argv` = the running `bull` script's
    absolute path when `sys.argv[0]` resolves to an executable file that isn't a `.py` file, else
    `[sys.executable, "-m", "bull"]` (as under `python -m bull`). `bull help` lists `restart`
    after `notify`.
  - Feature bull-open-starts-the-telegram-relay: wiring builds notify's `LiveRelayControl` with
    the same `bull_argv` and passes appinit's `before_open`: `start_background()`; a pid → "Telegram
    relay started (pid <n>); log: <relay.log path>"; None → no line. It passes `bull_argv` to
    `notify_cli.register`. `bull help`'s notify line becomes `bull notify setup | relay | stop |
    test [path] | status [--json]`.
    (Auto-approved, defensive) `--app` naming a folder with no `.bull/` there or above → `BullError`
    "not a bull app: <path> …" (fix: pass the folder of a bull app); naming a stack repo → `BullError`
    "<path> is a stack repo" with the stack-repo fix.
  - Feature help-lists-tmux: `bull help`'s `open` line lists every option of `bull open`:
    `bull open [path] [--tmux] [--print-command] [-- <provider args>]`.
  - Feature reopen-finished-units: wiring builds `LiveRefs` with the git and the app root (every
    call site) and a `LiveFeatureResumer` for the app found, passed to the features cli as
    `resumer`. `bull help` lists `status reopen <M> <n> "<reason>"`, `ref … fix <M>` and `feature
    … resume <slug>`.
  - Feature park-and-unpark: wiring builds a `LiveFeatureParker` for the app found, passed to the
    features cli as `parker`. `bull help` lists `feature … park, unpark [--no-stash]`.
  - Feature night-run: wiring builds the night module (`LiveNight`, `LiveNightSession` for the
    app found, the reports, `LiveQueueSchedule` and `Launchd`), the queue lock (given to
    `LiveMergeQueue`), and claude_code's `LiveHeadless` as the night's launcher; passes the night
    reports to the hooks' `SessionStart`, the app registry, and status's `LiveProgress` (`notices`:
    the app's unseen line; `extra_json`: `night`, its `line` from `summary_line`, null with a
    stderr warning when the record can't be read); registers `bull night …` and gives the queue cli
    its `schedule`. `bull night`, `night report` (like `apps`) run anywhere and skip the format and
    settings checks; `bull night` checks each app itself. `bull help` lists `queue … schedule
    [on|off]` and a `night` line after `queue`.
  - Feature push-after-merge: wiring builds `LiveTrunkPusher` for the app found (its `Git`,
    `Settings` and `Refs`), gives it to `LiveMergeQueue` and to the queue cli (`queue push`), and
    gives `LiveNight` a `pusher_for(app)` built the same way with that app's settings. `bull help`
    lists `queue push` in the `queue` line.
  - statusline (the `bull statusline` command): reads stdin through `Provider.parse_statusline`; in
    the app found from its `cwd` (`Layouts.find`; none outside an app) records the sample with
    `Usage.record` when there is one, and prints one line: `bull · stage N[ · feature <slug>] ·
    units d/t[ · <plan label> i/n] · 5h x% · wk y% · ctx z%` from the status module's progress
    (missing parts omitted; outside an app just `bull`). 5h and wk come from the input's sample,
    else from `Usage.latest()`. An input sample with no 5-hour or weekly figure (context only) is
    recorded with the saved sample's 5-hour, weekly and reset values, so it never erases them. ctx
    comes only from the input (never from the saved sample), rounded like 5h and wk; with no
    context figure in the input the part reads `ctx –` (inside an app it is never omitted).
    statusline.py holds it; wiring builds its collaborators.
  - `--json` output goes to stdout only; nothing else is printed to stdout with it.
  - Neutrality test: no file under `src/bull/` outside `Modules/stack_*/` contains the banned words
    (case-insensitive, whole words): Xcode, Swift, SwiftUI, UIKit, iOS, iPhone, simulator, XCUITest,
    pytest, mypy, ruff, xcodebuild.
- Reference tests: none.
- Contract: see `docs/api/cli.md` (generated; do not edit by hand)

### stack_fixture
- Purpose: two small, fast, toolchain-free stacks for bull's own tests and journeys: `fixture` (a
  tool with journeys, detect and json-schema interfaces) and `fixture_service` (a service part with
  start/ready/stop and the same json-schema interface check). `stop` ending the server is a normal
  stop, never reported as a start failure. Maturity `test` (hidden from `bull stacks` without `--all`).
- Depends on: stacks
- Files: Contracts/__init__.py, tool.py | fixture/stack.toml, fixture/readers.py, fixture/rules.md, fixture/setup.md | fixture/cases.json, fixture/fixture/ | fixture_service/stack.toml, fixture_service/readers.py, fixture_service/serve.py | fixture_service/rules.md, fixture_service/setup.md, fixture_service/cases.json, fixture_service/fixture/
- Changes (tweak-flow): fixture/stack.toml, fixture/rules.md
- Changes (night-run): tool.py, fixture/stack.toml
- Protocol (draft; lives in `Contracts/`):
  ```python
  # Contracts/__init__.py declares nothing: the stacks implement `stacks.Contracts.StackReaders`.
  ```
- Behavior spec (the fixture language):
  - Source files `*.fx`: each non-blank line not starting with `#` is a code line; `pub <decl>` lines
    in `Contracts/` are contract declarations; `field <name>: <type>` lines in `Contracts/` declare
    interface fields; a line containing `WARN` is a build warning; `LINT` a lint error; `pub
    Legacy<Name>` a legacy declaration.
  - Test files `tests/<module>/*.test` (and `tests/journey/*.test`): `pass <name>` / `fail <name>`
    are tests (id `<module>/<file>::<name>`); `covers <path>:<lines>` marks lines executed
    (`3,5-7`).
  - tool.py (`python -m bull.Modules.stack_fixture.tool <step> …`): preflight (exit 2 if
    `fixture.toml` at the part root says `broken_toolchain = true`), setup (`bull-fail: fixture.toml
    missing` when absent), build-test (fails on `WARN` with `bull-fail: warning <file>:<line>`;
    writes `results/tests.json` `{count, failed}` and `results/coverage.json` executed lines; honors
    `BULL_SCOPE_MODULE`; in adopt mode, `WARN` outside `Modules/` is ignored), build-test-fast
    `<module>`, lint `<module>` (`bull-fail: lint <file>:<line>`), rerun `<ids…>`, journeys, and for
    the service: start/ready/stop on a port.
  - readers: contract_declarations, test_results, uncovered (code lines minus covered ones; a file
    with no code lines has no data), check (`fixture.toml` present; `ok = false` in it → failing item
    "fixture.toml says not ok"), detect (confidence 0.9 when `fixture.toml` and `*.fx` files exist),
    legacy_declarations, interface_check (json-schema: provider/consumer `field` lines must equal the
    schema's `properties` names and types — `string`/`integer`/`boolean`; an extra field on the
    provider → item "provider has field `x` not in the schema").
  - readers error handling: `check` on a `fixture.toml` that isn't valid TOML → failing item
    "fixture.toml is valid TOML"; `interface_check` on a schema file that can't be read or isn't JSON,
    or has no `properties` object → failing item "fix the interface file"; a format other than
    json-schema → item "interface format `<x>` is not supported"; a schema field of a type other than
    string/integer/boolean → item "unsupported type"; `uncovered` keys a source outside `part_root`
    by its absolute posix path.
  - serve.py: an HTTP server on 127.0.0.1:`<port>` answering `GET /health` 200; ready polls it; stop
    terminates it via its pid file in `{results}`.
  - Each stack's `cases.json` covers every required id for its capabilities and passes `bull stack
    test fixture` / `fixture_service` (tests run them end to end).
  - (Feature tweak-flow) `fixture` declares `tweak_glob = ["Modules/*/Views/*.fx"]` and lists
    `screen-builder` in `agents`; its rules.md gains a `## screen-builder` section (views are
    `Modules/<module>/Views/<screen>.fx`; in `MODE: tweak` change only those). `fixture_service`
    declares no `tweak_glob` (journey 18's refusal). The self-test's fixture app is unchanged:
    journey 18 builds its own view.
  - (Feature night-run) `fixture`'s `[gates] prepare` runs `tool prepare`: exit 0, printing
    "prepared"; when the part folder holds a file `.fixture-prepare-fails`, prints "prepare failed:
    marker file" and exits 1 (journey 20's failed preparation). `fixture_service` has no
    `prepare`.
- Reference tests: none.
- Contract: see `docs/api/stack_fixture.md` (generated; do not edit by hand)

### stack_python_cli
- Purpose: the python_cli stack (Python 3.11+, uv, pytest + coverage.py, ruff, mypy --strict),
  with json-schema interface support. Maturity `experimental` until bull itself is accepted. Also
  the `python_service` stack (stack-for-the-gui): the same toolchain for a FastAPI service part that
  bull can start and stop, providing `openapi` interfaces. Maturity `experimental`.
- Depends on: stacks
- Files: Contracts/__init__.py | python_cli/stack.toml, python_cli/readers.py, python_cli/gates.py | python_cli/schema_check.py, python_cli/rules.md, python_cli/setup.md, python_cli/lint/ruff.toml | python_cli/DESIGN.md, python_cli/cases.json, python_cli/fixture/ | python_service/stack.toml, python_service/readers.py, python_service/openapi_check.py, python_service/serve.py | python_service/rules.md, python_service/setup.md, python_service/DESIGN.md | python_service/cases.json, python_service/fixture/
- Changes (stack-for-the-gui): python_cli/gates.py
- Changes (push-after-merge): python_cli/gates.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  # Contracts/__init__.py declares nothing: the stack implements `stacks.Contracts.StackReaders`.
  ```
- Behavior spec:
  - Settings: `source_dir` (`src/<package>`), `test_dir` (`tests`), `package`; `coverage.exclude`
    default `["*/mocks/*", "*/Views/*"]`.
  - gates.py: preflight (`uv` present, `uv sync` succeeds; else exit 2 with the fix); setup
    (`pyproject.toml` exists, package importable, Python ≥ 3.11); build-test (`uv run mypy --strict`
    on the source folder — any error → `bull-fail: mypy <file>:<line>`; then `uv run pytest` over
    the test folder minus `tests/journey` with coverage (`--cov`, `coverage json` into
    `{results}/coverage.json`) and `--junitxml={results}/junit.xml`; `BULL_SCOPE_MODULE` limits
    pytest to that module's tests); build-test-fast `<module>` (`mypy --strict` on the source
    folder as in build-test, then `pytest tests/<module>`, no coverage, junit); lint `<module>` (`ruff check` and `ruff format --check` on the module's source
    and tests; config: the app's own ruff config, else `lint/ruff.toml`; rule set without `N`);
    rerun (`pytest <node ids>`); journeys (`pytest tests/journey`; feature push-after-merge: with
    `--junitxml={results}/journeys/junit.xml`, so the gates count the journey tests).
  - readers.contract_declarations: `ast`-based: top-level public classes (name, bases, decorators
    `dataclass`/`Protocol`), their public methods as `def name(args) -> ret` (prefixed with
    `@property`/`@classmethod`/`@staticmethod`/`@abstractmethod` when decorated so), dataclass fields
    `name: type`, enum members, public functions, type aliases; private names skipped; formatting
    differences don't change the output.
  - readers.test_results: parses `junit.xml` (count, failed/errored node ids); missing → None.
  - readers.uncovered: reads `coverage.json` (missing lines per file); a source absent from the
    data → no_data.
  - readers.check: `uv` on PATH, `pyproject.toml`, package import, Python version.
  - readers.interface_check (json-schema, via schema_check.py, stdlib only): the module's
    `Contracts` must declare a dataclass named after the schema's `title`; field names and types
    (`str`/`int`/`float`/`bool`/`list[...]`/`X | None` for non-required) must match `properties`;
    each mismatch is an item naming the field and role.
  - rules.md, setup.md, DESIGN.md: rewritten from the approved note `docs/process/stack_python_cli.md`
    (module folders `Modules/<module>/Contracts/`, `mocks/`; `pyproject.toml` template; journeys as
    subprocess tests; how mocks for a consumed json-schema interface are written).
  - The fixture (a one-module counter CLI) and `cases.json` (every required id plus `journey`,
    `journey-failing`, `interface-drift`) pass `bull stack test python_cli` (tests run it when `uv`
    is available, else skip).
  - gates.py lint config (stack-for-the-gui): the fallback `lint/ruff.toml` is the one beside
    gates.py itself, not under `BULL_STACK_DIR`, so a stack that reuses gates.py (python_service)
    lints with the same rules. Every other step is unchanged.
- Behavior spec, `python_service` (stack-for-the-gui):
  - stack.toml: name `python_service`, title "Python service", language `python`, kind `service`,
    maturity `experimental`, the python_cli globs, scaffold, gitignore and agents (with
    `journey-test-writer`), requires `uv`. `[gates]` run python_cli's gates.py
    (`{stack_dir}/../python_cli/gates.py`), every step as python_cli's. `[run]` start/ready/stop
    `{python} {stack_dir}/serve.py <step> {port}`, `ready_timeout = 30`. `[interfaces]` formats
    `["json-schema", "openapi"]`.
  - Settings: python_cli's (`source_dir`, `test_dir`, `package`, `coverage.exclude` default
    `["*/mocks/*", "*/Views/*"]`) plus `asgi_app` (str, default `myapp.main:app`): the import path
    of the app's FastAPI object, built in the app shell `src/<package>/main.py`, which is the
    composition root and includes each module's router.
  - serve.py: start runs `uv run uvicorn <asgi_app> --host 127.0.0.1 --port <port>` from the part
    root as a detached process group, its pid in `{results}/service.pid`, output in
    `{results}/service.log`; ready polls `GET /openapi.json` until 200 (exit 1 on refusal, so bull
    retries until `ready_timeout`); stop terminates the process group from the pid file and removes
    it (no pid file → exit 0); a server ended by stop is a normal stop, never logged as a failure.
    stop sends SIGTERM to the group, waits a short grace period (a group left with only zombies
    counts as gone), then SIGKILL; a group already gone → the pid file is removed, exit 0. Before
    signalling, stop checks that the group is still the server's: if no process in the group runs
    `uvicorn` (from `ps -A -o pgid= -o args=`), the pid file is stale (its pid ended and may have been
    reused), so stop signals nothing, says so, removes the pid file, exit 0. `ps` that can't be run
    or whose output can't be read → message, nothing signalled, the file kept, exit 1. A pid file
    that holds no number, a pid ≤ 1, or a pid whose group may not be signalled → message, the pid
    file removed, exit 1; an unreadable pid file → message, exit 1, the file kept. Bad arguments,
    an unknown step, a bad port, `BULL_PART_ROOT`/`BULL_RESULTS` unset or `BULL_SETTINGS` not JSON →
    usage message, exit 2; `uv` that can't be launched on start → message, exit 1.
  - readers: contract_declarations, test_results and uncovered are python_cli's, re-exported (as
    fixture_service re-exports fixture's). check: python_cli's items, plus `fastapi` and `uvicorn`
    importable in the app's environment and `asgi_app` importable (each a failing item with the
    fix; an `asgi_app` not in `module:attribute` form fails with the `bull config set asgi_app` fix;
    no `.venv`, or its python that can't launch → those items fail with the `uv sync` fix). interface_check: `json-schema` → python_cli's check, except that the type named after
    the schema's `title` may also be a pydantic `BaseModel` subclass (no `@dataclass`), its
    annotated fields checked the same way; `openapi` as provider →
    openapi_check; `openapi` as consumer → one failing item "python_service provides openapi
    interfaces; it does not consume them".
  - openapi_check.py (stdlib only): exports the app's OpenAPI by running `uv run python -c` with
    `asgi_app` in the part root (its JSON on stdout; a failed export → one failing item with the
    error's last line). The provider module's operations are those tagged with the module's name
    (rules: each module's `APIRouter(tags=["<module>"])`). Compared with the interface file (OpenAPI
    3.x JSON): the set of (method, path) both ways ("provider has `POST /x` not in the interface",
    "interface declares `GET /y`; the provider has no such route"); per operation, the request body
    schema and each declared response status code with its JSON body schema. Schemas compare after
    resolving `$ref`s within each document, on `type`, `properties`, `required`, `items`, `enum`,
    `format` and nullability (`anyOf` with `null`, or 3.0's `nullable`); titles, descriptions,
    examples, `operationId`, FastAPI's automatic `422` response and its validation schemas are
    ignored. Also: a recursive `$ref` (a model that contains itself) compares by the model's name, so
    the check ends; the variants of `anyOf`/`oneOf`/`allOf` (beyond nullability) are compared
    ("<path> <key> variants differ"); a one-item `allOf` is unwrapped to its member; OpenAPI 3.1's
    `type: [<t>, "null"]` is a nullable `<t>`. A body schema only one side has is a difference on the
    operation. Defensive: `uv` that can't run, an export that isn't JSON or isn't an OpenAPI object →
    one failing item; `paths`, a path item, `responses`, a request/response holder, its `content` or
    its `application/json` entry that isn't an object → skipped (no body/operations); a cyclic or
    non-local `$ref`, or a schema that isn't an object → treated as `{}`. Each difference is one item naming the operation and the field path. An interface file
    that isn't readable JSON or has no `paths` → one item "fix the interface file".
  - rules.md: `## common`, one section per agent and `## outline`, written from the python_cli rules
    plus service rules: one `APIRouter` per module in `Modules/<module>/routes.py`, tagged with the
    module; request and response bodies are pydantic models declared in `Contracts/` (they are the
    contract, and the source of the openapi check; a type that is also a json-schema interface
    type is a plain `BaseModel` named after the schema's `title`, never a `@dataclass` on a
    `BaseModel`); handlers stay thin and call the module's
    protocol; dependencies come in through FastAPI `Depends` set up in `main.py`; unit tests use
    FastAPI's `TestClient` with mocks; journeys start the app on a free port with uvicorn (a
    `tests/journey/conftest.py` fixture from setup) and call it over HTTP with `httpx`; never bind
    anything but 127.0.0.1.
  - setup.md: python_cli's steps with a `pyproject.toml` that adds `fastapi`, `uvicorn` and (dev)
    `httpx`; `main.py` and the journey `conftest.py` templates; then `## For a feature`.
  - DESIGN.md: why a second stack over python_cli's gates, why FastAPI, the openapi subset.
  - The fixture (a one-module counter service, `GET /count`, `POST /count/increment`) and
    `cases.json` (every required id plus `journey`, `journey-failing`, `run-lifecycle`, and
    `interface-drift` on a json-schema interface whose consumer part is on the `fixture` stack)
    pass `bull stack test python_service` (tests run it when `uv` is available, else skip). The
    fixture's `Count` is a plain pydantic `BaseModel`, and its `pyproject.toml` lists `pydantic`.
    The openapi provider check is covered by unit tests and journey 13; serve.py's stop (no server
    left running) by its unit tests, not by the `run-lifecycle` case.
- Reference tests: none (v1 had none for this stack beyond the fixture).
- Contract: see `docs/api/stack_python_cli.md` (generated; do not edit by hand)

### stack_ios
- Purpose: the iOS stack (SwiftUI, Swift 6, Swift Testing, XCUITest; Xcode on macOS), with
  adoption support and the run hygiene settled in `/discuss`.
- Depends on: stacks
- Files: Contracts/__init__.py | ios/stack.toml, ios/readers.py, ios/swift_scan.py, ios/pbxproj.py | ios/xcresults.py, ios/gates.py, ios/simulator.py | ios/detect.py, ios/inventory.py | ios/rules.md, ios/setup.md, ios/lint/swiftlint.yml, ios/lint/swift-format.json | ios/cases.json, ios/fixture/
- Changes (tweak-flow): ios/stack.toml
- Protocol (draft; lives in `Contracts/`):
  ```python
  # Contracts/__init__.py declares nothing: the stack implements `stacks.Contracts.StackReaders`.
  ```
- Behavior spec:
  - Settings: `project` (`App/<Name>.xcodeproj`), `scheme`, `source_dir`, `test_dir`,
    `ui_test_dir`, `unit_test_target`, `ui_test_target`, `simulator` (device name, default the
    newest available iPhone), `coverage.exclude` default `["*/Views/*", "*/Mocks/*"]`.
  - simulator.py: chooses one available simulator by name and newest runtime from `xcrun simctl
    list devices available -j`, by UDID; stores the UDID in `{results}/simulator.txt`; none →
    preflight exit 2 naming the setting.
  - gates.py: one destination `id=<UDID>`, `-parallel-testing-enabled NO`, `-derivedDataPath
    .bull/build/DerivedData`, `-resultBundlePath {results}/<step>.xcresult`; Swift 6 with warnings
    as errors, except in adopt mode (project language mode kept, `SWIFT_STRICT_CONCURRENCY=complete`,
    no warnings-as-errors; any warning in `Modules/` or a module test folder fails the build);
    build-test runs the unit test target only (`BULL_SCOPE_MODULE` → `-only-testing` that module's
    suites); build-test-fast `-only-testing` the module's suites (found by `struct|class <X>Tests` or
    `@Suite`, with attributes before the type on the same line or the lines above); a "simulator busy" failure retries the run, at most 3 attempts; xcodebuild output goes
    to a log, with known launch noise filtered from the shown tail (kept in the log); test
    diagnostics collected only when a run fails; journeys run the UI test target with screenshots
    kept only for failures; `prune` command deletes `.bull/build/` and old result bundles.
  - xcresults.py: test count and failed test ids from the result bundle (`xcresulttool`), a runner
    that failed to launch is not a test, coverage via `xccov` asked for the path the bundle recorded.
  - swift_scan.py: line scanner for `Contracts/` declarations (protocols, structs, enums, classes,
    their public members, multi-line signatures joined); `legacy_declarations` = `Legacy…` types.
  - pbxproj.py, detect.py, inventory.py: parse `.pbxproj` (quotes, comments, target settings falling
    back to project settings, malformed input raises); detect the project, schemes, Swift version,
    synchronized folders vs groups, test targets, Default Actor Isolation = MainActor (fix),
    unsupported dependencies (`Podfile`, `Cartfile`, extra projects in a workspace, Objective-C
    sources `.m`/`.mm` → block); notes for UIKit files and a missing `-uiTesting` launch option; the
    summary counts the Swift files; inventory of types and references.
  - readers.check: Xcode present, project and scheme exist, Swift 6 (Swift 5 allowed only while
    adopting), test targets include their folders, synchronized folders (groups fail), no nested git
    repos.
  - rules.md, setup.md, fixture SETUP.md: rewritten from the approved note `docs/process/stack_ios.md`.
  - (Feature tweak-flow) stack.toml: `tweak_glob = ["Modules/*/Views/*.swift", "**/*.xcassets/**"]`
    (view models sit outside `Views/`, so they stay out).
  - The fixture's Xcode project is made once by hand (SETUP.md, at the start of this module); `bull
    stack test ios` passes every case on a Mac with Xcode (the test skips elsewhere).
- Reference tests: v1-tests/test_adopt_detect.py::test_parses_quotes_comments_and_settings, test_target_settings_fall_back_to_the_project, test_malformed_input_raises, test_no_project, test_synchronized_swift5_app, test_setup_fixes, test_unsupported_dependencies_block, test_types_and_references, test_finds_declarations_not_mentions; v1-tests/test_adopt_gates.py::test_only_module_and_module_test_warnings_count, test_swift5_is_allowed_only_while_adopting, test_test_targets_must_include_their_folders, test_groups_and_nested_repos_fail; v1-tests/test_gates_and_coverage.py::test_nested_repo_is_refused; v1-tests/test_gate_speed.py::test_failed_ids, test_count, test_a_runner_that_failed_to_launch_is_not_a_test, test_asks_xccov_for_the_path_the_bundle_recorded, test_other_modules_suites; v1-tests/test_cli_misc.py::test_selection, test_diagnostics_flag_only_when_set, test_busy_simulator_is_waited_for_and_retried, test_busy_retries_stop_after_three_attempts, test_xcode_launch_noise_is_hidden_but_logged; v1-tests/test_stack_test.py::test_the_real_ios_stack_passes
- Contract: see `docs/api/stack_ios.md` (generated; do not edit by hand)

### stack_react_web
- Purpose: the `react_web` stack (stack-for-the-gui): a browser frontend in React with strict
  TypeScript, built with Vite, tested with Vitest and React Testing Library (v8 coverage), linted
  with ESLint, with Playwright journeys. It supports the prototype stage (screens on mocks) and
  consumes `openapi` interfaces. Maturity `experimental`.
- Depends on: stacks
- Files: Contracts/__init__.py | react_web/stack.toml, react_web/readers.py, react_web/ts_scan.py | react_web/gates.py, react_web/results.py | react_web/openapi_check.py | react_web/rules.md, react_web/setup.md, react_web/DESIGN.md, react_web/lint/eslint.config.js | react_web/cases.json, react_web/fixture/
- Changes (tweak-flow): react_web/stack.toml
- Changes (night-run): react_web/stack.toml, react_web/gates.py
- Protocol (draft; lives in `Contracts/`):
  ```python
  # Contracts/__init__.py declares nothing: the stack implements `stacks.Contracts.StackReaders`.
  ```
- Behavior spec:
  - stack.toml: name `react_web`, title "React web frontend", language `typescript`, kind `app`,
    maturity `experimental`, `source_glob = "*.ts*"` (`.ts` and `.tsx`), `test_glob =
    ["*.test.ts", "*.test.tsx", "*.spec.ts"]`, comment `//`, scaffold `["src", "tests"]`, gitignore
    `["node_modules/", "dist/", "test-results/", "playwright-report/"]`, agents skeleton-builder,
    screen-builder, test-writer, code-writer, reviewer, coverage-analyst, journey-test-writer;
    requires `node` and `npm` (hints to nodejs.org). `[gates]` every step through
    `{python} {stack_dir}/gates.py <step>`; `[commands] dev` (`bull stack run dev`);
    `[interfaces]` formats `["openapi"]`; no `[run]`.
  - Settings: `source_dir` (`src`), `test_dir` (`tests`), `coverage.exclude` default
    `["*/mocks/*"]` (views are tested with React Testing Library, so they count).
  - gates.py (Python, runs the app's npm tools from the part root through `npx --no-install`):
    preflight (`node` and `npm` present, Node ≥ 20; `node_modules` missing or older than
    `package-lock.json` → `npm ci`; failure → exit 2 with the fix); setup (`package.json`,
    `tsconfig.json` with `strict: true`, `vite.config.ts`, the dev dependencies the rules name);
    build-test (`tsc --noEmit -p .`: each error → `bull-fail: tsc <file>:<line>`; then `vitest run
    --coverage` over the test folder minus `tests/journey`, JUnit into `{results}/junit.xml`, v8
    coverage as `coverage-final.json` into `{results}/coverage/`; `BULL_SCOPE_MODULE` limits Vitest
    to that module's tests); build-test-fast `<module>` (`tsc` as in build-test, then Vitest on
    `tests/<module>`, no coverage, JUnit); lint `<module>` (`eslint --max-warnings 0` on the
    module's source and tests with the app's `eslint.config.js`, else `lint/eslint.config.js`; each
    finding → `bull-fail: lint <file>:<line>`); rerun (Vitest with the failed ids' files and
    `-t` names, joined as JUnit and Vitest join them, with ` > `); journeys (first `npm ci` when
    `node_modules` is missing or stale, as preflight does, since `--journeys` runs no preflight;
    failure → exit 2 with the fix; then `vite build`, then `playwright test` over `tests/journey`; the
    Playwright config's `webServer` runs `vite preview` on a free port, and Vite's proxy sends
    `/api` to the consumed service part's `BULL_URL_<PART>`; Chromium only; traces kept only for
    failures, in `{results}/playwright/`); dev (`vite` with `VITE_BULL_MOCKS=1`, so the composition
    root wires every module's mocks, for the prototype stage).
  - results.py: JUnit parsing (count, failed ids `<file>::<test name>`; missing file → None) and
    the v8 `coverage-final.json` (istanbul format) → uncovered lines per source (a statement with
    hit count 0 marks its start line through its end line; a source absent from the data →
    no_data).
  - ts_scan.py (stdlib): contract declarations of a `Contracts/` `.ts` file: every `export`ed
    `interface` (with its members, one per line), `type` alias (its right-hand side, whitespace
    collapsed), `enum` (members), `function` (signature), `const` (name and declared type) and
    `class` (public members); comments, strings and formatting don't change the output;
    non-exported names are skipped.
  - readers: contract_declarations (ts_scan), test_results and uncovered (results.py), check
    (`node`, `npm`, Node ≥ 20, `package.json`, `node_modules` installed, `tsconfig.json` strict,
    Playwright's Chromium installed — fix `npx playwright install chromium`), interface_check
    (`openapi` as consumer → openapi_check; as provider → one failing item "react_web consumes
    openapi interfaces; it does not provide them").
  - openapi_check.py: the consumer module's generated types live in
    `<source_dir>/Modules/<module>/Contracts/<interface file stem>.openapi.ts`. The check runs
    `openapi-typescript` on the interface file into a temporary file and compares it with the
    committed one (differences → item "generated types `<path>` differ from the interface file;
    regenerate them with `npm run gen:api`"; a missing file → item naming it); then scans the
    module's non-test sources for `openapi-fetch` client calls (`.GET("/path"`, `.POST(`, `.PUT(`,
    `.PATCH(`, `.DELETE(` with a string literal path) and lists each (method, path) the interface
    file doesn't declare ("calls `DELETE /counts`, which the interface doesn't declare"). An
    interface file that isn't readable JSON or has no `paths` → one item "fix the interface file".
  - rules.md: `## common`, one section per agent and `## outline` (TypeScript contracts in
    `Contracts/index.ts`: interfaces and types, no implementation; mocks in `mocks/index.ts`;
    screens are components in `Modules/<module>/Views/` driven by a view-model hook; the
    composition root `src/wiring.ts` is the only file importing implementations and picks mocks
    when `VITE_BULL_MOCKS=1`; API calls only through a typed `openapi-fetch` client over the
    generated types, never hand-written `fetch`; unit tests with Vitest and React Testing Library
    queried by role and label; journeys with Playwright against `vite preview`; strict TypeScript,
    no `any`, no `@ts-ignore`; format and lint before reporting).
  - setup.md: Node and npm, `npm create vite` (react-ts) or the template files, the dev
    dependencies (TypeScript, Vite, Vitest, `@vitest/coverage-v8`, React Testing Library, jsdom,
    ESLint with typescript-eslint and the React hooks plugin, Playwright, `openapi-typescript`,
    `openapi-fetch`), the `gen:api` script, `npx playwright install chromium`; then
    `## For a feature`.
  - DESIGN.md: why React, TypeScript and Vite (decided in stack-for-the-gui), the toolchain, the
    openapi consumer check, Node needed to develop and not to run (the built files ship).
  - The fixture (a one-module counter board with one screen and a journey) and `cases.json` (every
    required id plus `journey`, `journey-failing`, and `interface-drift`, whose app puts the
    interface's provider part on the `python_service` stack, never started) pass `bull stack test
    react_web` (tests run it when `node`, `npm` and Playwright's Chromium are available, else skip;
    it runs `npm install`, so it needs the network).
  - Found in coverage triage (stack-for-the-gui): readers.check bounds `node --version` to 10
    seconds (killed → version unknown → failing Node item); ts_scan also emits one line for each
    other `export` statement (`export { a }`, `export * from "./x"`, `export default …`);
    openapi_check reports a module source it can't read as a failing item "can't read `<file>` to
    check its client calls". Error handling: readers.interface_check with a format other than
    `openapi` → one failing item; `node --version` unparseable or `node` not runnable → failing Node
    item; Chromium folder unreadable → not found. results: JUnit malformed or unreadable → None;
    `coverage-final.json` not an object → every source no_data; a statement without a start line or
    with a non-object position is skipped. openapi_check: a path outside the part root is shown in
    full; committed types unreadable → failing item with the regenerate fix; `npx` not runnable,
    `openapi-typescript` non-zero (its last stderr line or exit code) or no output file → one
    failing item "generate types from <interface>: <error>". ts_scan: an unterminated string ends at
    the line break or end of input; a member of modifiers only is skipped; a container header cut by
    a line break or `;`, or without a `{` body, gives its header line only. gates.py (round 2):
    build-test, build-test-fast and rerun print `bull-fail: test <file>::<name>` for each failed or
    errored test in Vitest's JUnit file, so `bull gates --failed` can rerun them; before a run the
    step clears its stale results (the JUnit file, and `coverage/` when it collects coverage), so a
    crashed run is never read as the current one; setup reads `tsconfig.json` as JSONC (comments
    and trailing commas, as `npm create vite` writes them; `//` inside a string is kept; a
    commented-out `strict` doesn't count); preflight and journeys skip `npm ci` when there is no
    `package.json` (setup reports it with its fix); `bull stack run dev` stopped with Ctrl-C exits
    130 quietly. Error handling: `BULL_SETTINGS` not JSON → usage error (exit 2), not an object →
    empty settings; a JUnit file missing, malformed or unreadable → no test labels;
    `package.json` or `tsconfig.json` unreadable or not parseable → failing setup item with its
    fix; lint output that isn't ESLint JSON is echoed as is, and non-object results or messages
    are skipped; a file path outside the part root is shown in full; rerun with no ids, and a step
    that takes no arguments given some → usage error (exit 2); `npx` not runnable for dev → exit
    2 with the Node fix.
  - (Feature tweak-flow) stack.toml: `tweak_glob = ["Modules/*/Views/**/*.tsx",
    "Modules/*/Views/**/*.css", "**/*.css"]` (the view-model hooks `use<Screen>.ts` sit outside
    `Views/`, so they stay out).
  - (Feature night-run) `[gates] prepare` runs `gates.py prepare`: `npm ci` in the part folder
    (always, even when `node_modules` looks current: a fresh checkout has none); a failure prints
    the fix as the preflight does and exits 1. python_cli, python_service and ios set no
    `prepare` (`uv run` and the Xcode build ready themselves).
- Reference tests: none (new in stack-for-the-gui).
- Contract: see `docs/api/stack_react_web.md` (generated; do not edit by hand)

## Interfaces
None: bull is one part.

## Unmapped reference tests
- v1-tests/test_config.py::test_matches_bash, test_reports_what_bash_reads_differently, test_literal_dollar_is_fine, test_single_quotes_and_warnings: v1's shell-sourced `KEY="value"` config; v2 config is TOML.
- v1-tests/test_bash_shell_scanners.py (all): the bash_shell stack is rebuilt through the stack workflow; its own self-test covers its scanners.
- v1-tests/helpers.py: test helpers, no behavior.

## v1 Markdown review
Each file in `reference/v1-docs/` and what happens to it.

| v1 file | Decision | Goes to |
| --- | --- | --- |
| orchestrator.md | rewrite | plugin_text `orchestrator.md` |
| commands/discuss, outline, setup, skeleton, prototype, build, verify, adopt, feature | rewrite | plugin_text `commands/` (same names) |
| commands/pipeline-resume, pipeline-status | rewrite | plugin_text `commands/resume.md`, `status.md` |
| .claude/commands/new-stack.md | rewrite | plugin_text `commands/stack.md` (runs in a stack repo, staged) |
| agents/* (9) | rewrite | plugin_text `agents/` (ui-test-writer → journey-test-writer) |
| docs/adopt.md | merge | this memo (adoption, gates, status) and plugin_text adopt/orchestrator; iOS details → stack_ios rules |
| docs/stacks.md | merge | this memo (stacks, parts, interfaces, stacktest, stackflow); stack-author guide (Stage 6) |
| stacks/README.md | rewrite | stack-author guide `docs/stacks.md` (Stage 6) |
| stacks/_template/DESIGN.md | rewrite | stackflow `template/DESIGN.md` |
| workflow/templates/outline.md | rewrite | memo `templates/outline.md` |
| workflow/templates/backlog.md | keep (renamed terms) | memo `templates/backlog.md` |
| stacks/python_cli/rules.md, setup.md, DESIGN.md, fixture outline | rewrite | stack_python_cli |
| stacks/ios/rules.md, setup.md, fixture/SETUP.md, fixture outline | rewrite | stack_ios |
| stacks/bash_shell/* (DESIGN, rules, setup, fixture outline) | keep as input | the bash_shell stack-workflow run (copied out of `reference/` before it is deleted) |
| README.md | rewrite | `README.md` for new users (Stage 6) |
| workflow-guide.md | rewrite | `docs/guide.md` (Stage 6) |
| ROADMAP.md | drop | its items are in **Later features** and the discussion notes |

## Decisions log
- 2026-11-05: v2 is a new project built by v1 from this spec; v1 frozen to bug fixes from memo approval — see docs/bull-v2-brief.md — approved by Nicholas Johnson
- 2026-11-05: one part, all Python (stack python_cli); config TOML; stacks declare gate steps as argv commands bull runs — see discussion notes — approved by Nicholas Johnson
- 2026-11-05: python_cli and ios built as modules; bash_shell through the stack workflow after the core works — approved by Nicholas Johnson
- 2026-11-05: stacks built in their own repos (`bull init --stack`), installable by path — approved by Nicholas Johnson
- 2026-11-05: one Python package holds the command and the plugin; `bull open` launches Claude Code with the plugin from the installed package; state in `.bull/` (status and backlog separate, JSON; config TOML) — approved by Nicholas Johnson
- 2026-11-07: journeys, MVP features, constraints and interfaces between parts in v2.0 — approved by Nicholas Johnson
- 2026-11-07: the core enforces "no tests ran" and reads failures from the stack's readers, so a stack can't pass an empty run by mistake.
- 2026-11-07: `bull feature …` and `bull adopt …` are top-level commands (journey text uses them; `bull feature plan` replaces `status feature plan`).
- 2026-11-07: contract approvals are recorded (`bull status wait/approve`) and `bull api --write` refuses a changed snapshot without one; a feature's listed contract change pre-approves exactly one write per module.
- 2026-11-07: the merge guard also blocks merging a module branch whose reference-test scan isn't recorded (journey 12).
- 2026-11-07: `CLAUDE.md` imports `@.bull/plugin/orchestrator.md`, rendered by `bull open` (git-ignored), so no committed file holds a machine-specific path.
- 2026-11-07: fixture stacks (`fixture`, `fixture_service`) ship as built-in stacks of maturity `test`, hidden unless `bull stacks --all`.
- 2026-11-07: README, CONTRIBUTING, LICENSE, `docs/guide.md` and `docs/stacks.md` are written in Stage 6 (code-writer from this memo; the human reviews), not as a module.
- 2026-11-07: rewritten v1 Markdown reaches code-writer through source notes. At the start of plugin_text, stack_python_cli and stack_ios, before any unit, the orchestrator writes `docs/process/<module>.md` from the v1 files that **v1 Markdown review** sends there: stack-neutral where the target is, in `bull` terms and v2 formats. The human approves each note like a memo section; test-writer and code-writer briefs list the note, never `reference/`. (Options weighed: code-writer reads named v1 files; the orchestrator writes the Markdown itself.)
- 2026-11-07: at `/setup`, `.pipeline/config.sh` changes to `APP_PACKAGE="bull"`, `APP_SOURCE_DIR="src/bull"`, `APP_TEST_DIR="tests"` (the human edits it).
- 2026-11-07: PyPI distribution name is `bullofkrete` (`bull` taken; `bull-pipeline` also free) — approved by Nicholas Johnson
- 2026-11-07: Stage 4 (prototype) skipped: the skeleton's `bull` entry point is a stub and the python_cli stack has no screen-builder rules, so there is nothing to try. `ui-approved` is tagged without a review; the command surface is first checked in Stage 5 (cli) and Stage 6 (journeys). (Options weighed: review the Commands table on paper; a throwaway help-only shell.)
- 2026-11-08: foundation coverage triage — four behaviors added to the spec rather than removed: temp-name retry in write_atomic, missing `cwd` not reported as ToolMissing, idempotent `stop`, and spawn's ToolMissing (same as run) — approved by Nicholas Johnson
- 2026-11-08: post-merge check during stage 5 is `ios-pipeline gates --all --skip-coverage` instead of `gates --after-merge`: main has no recorded gate pass (the skeleton never recorded one) and coverage of unbuilt stub modules cannot pass until they are built. Each module still passes its full gates with coverage before merging, and `gates --all` runs once after the last module — approved by Nicholas Johnson
- 2026-11-08: events coverage triage — `read` skips a line whose data values aren't str/int/float/bool/null (added to the spec); `read` failing on non-UTF-8 bytes is deferred to the time report (Later features) rather than reopening foundation — approved by Nicholas Johnson
- 2026-11-08: module `cli.py` convention (first set by settings; every later module follows it): `register(commands: argparse._SubParsersAction[argparse.ArgumentParser], <collaborators as zero-argument providers typed by protocol, e.g. settings: Callable[[], Settings]>) -> None` adds the module's command parsers; each leaf parser does `set_defaults(run=<fn>)` with `run(args: argparse.Namespace, out: TextIO) -> int` (exit code; `--json` writes JSON only to `out`). Providers, not instances, because `cli.main` builds the parser before it checks formats and loads settings. `cli.wiring` calls each `register`; `cli.main` calls `args.run(args, sys.stdout)`. Errors are raised as `BullError`/`ConfigError`, never printed by the module.
- 2026-11-08: formats spec clarifications (follow from the foundation contract and the Commands table; flagged to the human at the module boundary): an app file that isn't valid JSON/TOML → foundation's `FileFormatError` naming the path from `inspect`/`check`/`migrate`; a non-integer `format` (incl. `true`) counts as missing (None, migrated from 0); `bull migrate` prints `migrated <path>` per changed file; a missing migration step's fix is the upgrade command.
- 2026-11-08: memo reference scan — `section_items` matches the `## <heading>` ignoring case (v1's test_sections_and_lists did; added to the spec) — approved by Nicholas Johnson
- 2026-11-08: memo coverage triage — duplicate `## <heading>`: first wins and it is reported through a new contract field `Memo.parse_problems` (contract change approved; no dependent module built yet); an interface side without `<part> / ` and an interface `File` without `(<format>)` are reported by `problems()`; slugged or unknown lines in `## Legacy code` are ignored (spec'd) — approved by Nicholas Johnson
- 2026-11-08: stacks reference scan (covered 4, missed 0, contradicts 0, not-in-spec 4) — added to the spec: `bull stack check` without `--part` checks every part (heading per part, exit 1 if any fails), and every `bull stack` command rejects an unknown `--part` naming the known parts; left out: v1's `stack show` and the `(this app: …)` marker in `bull stacks` (`part list` shows part stacks) — approved by Nicholas Johnson
- 2026-11-08: stacks spec clarifications from coverage triage (flagged to the human at the module boundary): `select` refuses with `StackError`, writing nothing, when `config.toml` can't be edited safely; `rules` without a `## common` section returns the agent's section alone, and `rules(stack, "common")` returns that section once.
- 2026-11-08: parts spec clarifications from review (flagged to the human at the module boundary): a stack's slash-free `.gitignore` line keeps its any-depth meaning under a part folder (`__pycache__/` → `web/**/__pycache__/`; middle-slash lines → `web/<line>`; `/x` → `/web/x`); `part add` refuses a folder that resolves outside the app (symlinks followed), rolls back every write on failure, and creates the part's source and test folders; `part check` also reports missing source/test folders and bad `dir` values; `is_test_path` resolves paths and is false outside the app.
- 2026-11-08: parts reference scan (covered 8, missed 2, contradicts 2, not-in-spec 3, obsolete 1) — `part check` prints `no problems` on success; a stack's unanchored gitignore lines stay scoped to the part (`web/**/x`, not v1's unchanged copy); the spec line about moving `/`-anchored `.gitignore` lines on the first `part add` is deleted (v1 never did it; a no-op at `.`); `part add` refuses `dir` at or inside `.bull`, `.git`, `docs`, `interfaces` — approved by Nicholas Johnson
- 2026-11-08: status construction (store/refs constructors, model.py functions, store delegating to pure functions in transitions.py/modules.py) set in the status § "Construction" line; internal wiring, no contract change.
- 2026-11-08: status `attempt` at the limit saves the `blocked` state, then refuses (store raises after writing); found by the unit 2 code-writer.
- 2026-11-08: status reference scan (covered 14, missed 0, contradicts 0, not-in-spec 4, obsolete 4) — human: `init-modules --replace` keeps unchanged units' progress (v1 behavior; spec line added under init_modules); `bull status` shows no per-part lines (`bull part list` covers it); finish's "not adopted"/legacy-left refusals belong to the adoption module, already specified there.
- 2026-11-08: status coverage triage — human approved specifying and testing 12 code-writer guards (listed under status Behavior spec "Guards"). Open for the features module: a `Changes` line naming a file new to an existing module (no unit holds it yet) is refused by `reopen`; features must decide how new files join a module.
- 2026-11-08: status exemption review — refs and LiveProgress derive mode from one load; naive clock times are treated as UTC (they made every save fail); build order matches module blocks case-insensitively like memo problems. No contract change.
- 2026-11-08: features — human: a file new to an existing module goes where the feature's memo puts it in the module's `Files` groups (existing group → that unit; new group at the end → new unit), decided per feature. `feature plan` uses `status.init_modules(replace=True)` (keeps unchanged units) then `reopen`; no status change. Closes the open item from status coverage triage. Also: `feature list` position is the queued position `move` takes (`-` otherwise); `start` refuses an existing `feature/<slug>/main` branch before any write.
- 2026-11-08: features reference scan (covered 5, missed 1, contradicts 0, not-in-spec 4, obsolete 1) — human kept all four v1 behaviors: wrapped list-item continuation lines joined into the description, checkbox items (`[x]` skipped, `[ ]` stripped), `--section` matched case-insensitively, and the start-during-adoption refusal saying it can start after the adoption finishes. Missed: add works during an adoption. Obsolete: v1's (ideas, notes) return pair.
- 2026-11-08: features coverage triage — human approved specifying and testing 8 code-writer guards and the `plan` output text (listed under features Behavior spec "Guards" and "plan output").
- 2026-11-08: coverage reference scan (covered 5, missed 0, contradicts 0, not-in-spec 3) — human: a file marker on a file that has coverage data is reported as an invalid marker ("unnecessary file marker") so it gets tidied; gates' render adds a hint line naming the file marker in the stack's comment syntax when files lack coverage data (in gates, since coverage's `render` doesn't know the comment; no contract change); v1's "N declaration-only file(s) exempt" count left out; gates combines `coverage.exclude` + `coverage.exclude_extra` before calling coverage (reference case test_exclude_extra_adds_to_default moved to gates) — approved by Nicholas Johnson
- 2026-11-10: coverage coverage triage — human: specify and test the nested-begin invalid marker ("coverage-exempt-begin inside an open block") and the full-path exclude match for a source outside `part_root`; missed test: directories matching `source_glob` are not sources — approved by Nicholas Johnson
- 2026-11-10: api construction (LiveApiSnapshots collaborators, paths, diff labels, `approval.authorize` order, cli output) set in the api § "Construction" line; the `approved` note goes through `status.approve` so its `decision` event is logged by status (api gains no events dependency); internal wiring, no contract change.
- 2026-11-10: api coverage triage — human: specify and test parse refusing damaged snapshot text (missing heading, `## <path>` with no fence, unclosed block), the missing-interface-file error, and `--check` with `--write` refused — approved by Nicholas Johnson
- 2026-11-10: test-writer formats and lints its own test files before reporting (plugin_text Behavior spec; stack rules name the tools). From the v1 run: test-writers twice left a test file that failed the formatter, each costing a retry; until plugin_text ships, the orchestrator adds this to every test-writer brief — requested by Nicholas Johnson
- 2026-11-10: interfaces construction (LiveInterfaces collaborators, problem texts, check without interface_check, parts_to_run ordering) set in the interfaces § "Construction" line; internal wiring, no contract change.
- 2026-11-10: adoption construction (LiveAdoption collaborators, issue texts and order, apply via `select` + `Settings.set`, legacy path rules, abandon's backlog carry-over from `adopt/main`, cli output; `stack detect` registered through `register_detect` because stacks.cli owns `stack`) set in the adoption § "Construction" line; adoption now depends on settings (for `apply`); branch-clash listing goes through `Runner` because `Git` has no branch listing; internal wiring, no contract change.
- 2026-11-10: interfaces depends on settings (its Construction takes the app's `Settings`); added to its Depends line and the build order. settings is already built, so the order is unchanged.
- 2026-11-10: interfaces coverage triage — human: keep, specify and test the `parts_to_run` guard for a non-string `stack` setting (`BullError` "part <part>: the stack setting is not a name") — approved by Nicholas Johnson
- 2026-11-11: adoption reference scan (covered 13, missed 0, contradicts 2, not-in-spec 6, obsolete/out of scope 3) — human: dotfiles stay ignored by `legacy` (spec over v1); `App shell`/`App shell tests` entries ending in `/` cover their folder (v1); detect reports nested git repositories as a fix issue (v1); `stack detect --apply` takes an optional stack name, none → the detected stack (v1); `adopt start` refusals name the problem and fix (v1); a blocked `--apply` writes "blocking issues; nothing applied" to stderr (v1); left out: abandon printing carried-over items (would change the `abandon` contract) — approved by Nicholas Johnson
- 2026-11-11: adoption coverage triage (missed 4, not-in-spec 2) — human kept and specified both: `stack detect --apply` outside a bull app is refused (`BullError`); a failed `git for-each-ref` in detect raises `GitError`. Missed: abandon's malformed `adopt/main` backlog (`FileFormatError`: bad JSON, no `items`, item without `slug`) and `adopt` subcommands outside an app — approved by Nicholas Johnson
- 2026-11-11: gates construction (LiveGates collaborators and per-app providers, LiveSteps/fill/step_env, pass-record and failed.txt helpers, step order and skip rules, notes, after-merge skip, JourneyRunner lifecycle, render/JSON, cli flag rules) set in the gates § "Construction" line; journeys are injected into LiveGates as a JourneyRunner (unit 3 may stub it; unit 4 builds it); render's file-marker hint uses the stack comment LiveGates remembers from coverage; internal wiring, no contract change.
- 2026-11-11: gates unit 3 review — three choices the spec left open set in the gates § Construction: FAILED reruns get the adopt env (no scope) while adopting; a part whose setup failed gets no journeys; the not-recorded note is the first of gates failed → coverage skipped → working tree has changes. Internal behavior, no contract change.
- 2026-11-11: gates reference scan (covered 20, missed 0, contradicts 2, not-in-spec 0, obsolete 1) — human: `gates --after-merge` keeps the spec (skip when only bookkeeping differs from the gated branch head, even if the base was never gated; v1 also required a gated base); `gates --failed` with nothing recorded fails (v1) with "no failed tests recorded; run `bull gates <M> --fast`", since a build failure leaves the list empty; unreadable test results with exit 0 still fail "no tests ran" (spec, per 2026-11-07); v1's after-merge reason lines and "pass now" text left out — approved by Nicholas Johnson
- 2026-11-12: gates coverage triage (missed 3, not-in-spec 5) — human kept and specified all five: a detached HEAD skips the module-branch check; recording with no commit at HEAD raises `BullError("no commit at HEAD")`; `--after-merge` without a branch raises `BullError`; list settings (`coverage.exclude`, `coverage.exclude_extra`, `bookkeeping_paths`) accept a string as a one-item list and refuse other non-lists; step logs put a line break between stdout and stderr when stdout lacks one. Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-12: stacktest unit 2 — `static`'s "manifest loads" check is self-contained (`tomllib`: the file parses, `format == 1`, required tables/keys present, no `TODO` value; each miss one problem naming `stack.toml`); enum/name rules are not rechecked because stacks' contract exposes no folder validator and the stack was already validated when loaded. A case's `"dirty": true` is carried in `Case.change["dirty"]` (the contract has no field); a `then` case's id is `<parent>/then`. No contract change — approved by Nicholas Johnson
- 2026-11-12: stacktest unit 3 construction — `LiveStackTester(bull: tuple[str, ...])` takes the bull command; `cli.register(stack_leaves, tester, registry)` adds `test` under the `stack` command (like adoption's `register_detect`), providers zero-argument; an argument with a path separator or naming an existing folder is a path, else a stack name; `--json` keys `stack`, `static`, `problems`, `cases[{id, verdict, expected, got}]`; `layout` keys are folders under `<stack>/fixture/`, the fixture memo is the app's `docs/outline.md`; the runner reads bull's JSON whatever its exit code (gates `run_json` shape: `gate` = failing step, `output` = substring of failing labels or check items, `ran` = `tests_run`); output that is not JSON → FAIL with the output in `got`; `--case <id>` runs that case and its `then`, an unknown id → `StackError`; a `then` runs unless its parent's change did not apply. Internal behavior, no contract change.
- 2026-11-12: stacktest unit 3 review — the runner runs `git` itself in its throwaway folders (fixed identity, `--no-verify`, `--initial-branch=main`; `GIT_DIR`/`GIT_WORK_TREE` and other `GIT_*` repo-location variables removed from the child env), so stacktest uses nothing from gitrepo; bull's and git's output are decoded with `errors="replace"`; no timeout on bull; `--static` with `--case` → `StackError`. Internal behavior, no contract change.
- 2026-11-12: stacktest reference scan (covered 9, missed 1, contradicts 2, not-in-spec 3, obsolete 2) — human: a report with NOT_RUN cases exits 1 like any not-ok report (spec; v1 exited 3); an empty `fixture/` is a static problem (v1); render ends with "N passed, N failed, N not run" (v1) and a missing tool's NOT_RUN reason carries the requirement's hint (v1); the failing run's raw output is not echoed (v1 did). Missed: an unknown `--case` id → `StackError` — approved by Nicholas Johnson
- 2026-11-12: stacktest coverage triage (missed 10, exempt 3, not-in-spec 3) — human kept and specified all three: a malformed `layout`/`settings` in cases.json → `StackError`; an unknown `expect` key fails the case; a required reader bound by a top-level assignment counts as defined in the static check — approved by Nicholas Johnson
- 2026-11-16: `bull init --stack`: stackflow.init creates the stack repo without provider files; appinit's `--stack` path writes them (stackflow can't depend on claude_code) — approved by Nicholas Johnson
- 2026-11-16: stackflow unit 2 review — choices the spec left open: a stack repo's `.bull/status.json` holds only format/kind/name/stage/checkpoints; `static_pass`/`test_pass` live in git-ignored `.bull/passes/stack.json` (missing or malformed → no pass), so recording a pass never dirties the tree and the clean-tree checks are plain `git.is_clean`; stages advance one at a time (going back allowed; 0 and 7 refused); stage 5 needs a recorded full pass (any sha); stage 6 needs `accepted`; a repeated checkpoint is a no-op checked before its rules; `ref` refuses unknown kinds, checkpoints and stage names; `init` is allowed inside a stack repo (only a bull app refuses), refuses a missing parent folder, and on failure removes what it wrote (a pre-existing empty folder is left empty); `load` raises `FileFormatError` on bad values. Internal behavior, no contract change.
- 2026-11-16: stackflow unit 3 construction — install.py: `check_static(tester: StackTester, registry: StackRegistry, path: Path) -> None` loads the folder (`registry.load_path`), runs `tester.static`; not ok → `StackError` listing every problem; `LiveStackInstaller(tester, registry).install(path)` = `check_static` then `registry.install(path)` (nothing installed on refusal). cli.py: `register_status(commands, workflow: Callable[[], StackWorkflow], root: Callable[[], Path])` adds the stack repo's `status [--json]` (name, stage number and name, checkpoints, static/test pass), `status next`, `status stage <n>`, `status checkpoint <name>`, `status ref branch|tag <name>` (all printing one result; refusals raised as `BullError`); `before_install(tester, registry)` (zero-argument providers) returns the `Callable[[Path], None]` that stacks.cli's `register(before_install=…)` takes, wrapping `check_static`; `design_template() -> str` returns `template/DESIGN.md` for `bull template design` (cli.wiring adds it to memo's templates). Choosing app vs stack-repo `status`, and calling `record_test` after `bull stack test .`, are `cli.wiring`'s job. Internal wiring, no contract change.
- 2026-11-16: stackflow reference scan (covered 6, missed 0, contradicts 1, not-in-spec 2, obsolete 2) — human: `bull init --stack` also writes `cases.json` from the template (v1 did); the template's `stack.toml` has `maturity = "experimental"` (pinned); init titles `DESIGN.md` `# <name> stack: design` — approved by Nicholas Johnson
- 2026-11-16: stackflow coverage triage (missed 2, not-in-spec 7) — human kept and specified all seven: a missing or malformed built-in template (DESIGN.md or other template file missing, no `name` line in the stack.toml template, no title line in the DESIGN.md template) → `BullError` with fix "reinstall bull" (init and `design_template`); `init` on a path that is an existing file → refused, nothing created; `set_stage` to the current stage is a no-op (nothing written); `record_test` with no commit at HEAD records nothing and returns the status unchanged. Missed: `load` refuses a status file that is not a JSON object or whose `name` is not a string (`FileFormatError`). Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-16: hooks unit 2 construction — merge_guard.py: pure `merge_targets(command) -> list[str]` (quote-aware split; `-m`/`--message=`/`-s` values skipped; octopus merges return every ref); `MergeGuard(git, passes: PassRecords, refs: Refs, status: StatusStore, events: EventLog).check(app, command) -> HookDecision` (target resolved by `git.head`; the first blocking target blocks; one `hook_block` event per block; allow has an empty message). protection.py: `Protection(parts, settings).check(app, event) -> HookDecision` for BEFORE_EDIT/BEFORE_READ (others allowed); "inside the reference folder" is a path-component match; `reference_dir` relative to the app root or absolute. Internal wiring, no contract change.
- 2026-11-16: hooks unit 3 construction — `UsageGuard(usage, status: StatusStore, settings, events).check(app, event)` handles BEFORE_AGENT (order: usage PAUSE, waiting approval, reference mention; UNKNOWN allows with a warning; appends `agent_start` on allow); `SessionStart(status: StatusStore, progress: Progress).check(app, event)` always allows (stage of the active track, mode, pause line, waiting line, next step); `LiveHooks(layouts, session, usage_guard, merge_guard, protection, events)` finds the app with `layouts.find(event.cwd)`, routes each kind, appends `agent_end` itself, allows BEFORE_SHELL without a command. App-bound collaborators (Usage, StatusStore, Progress, EventLog) are built by `cli.wiring` for the app found from the hook's cwd. Internal wiring, no contract change.
- 2026-11-16: hooks unit 3 review — a failing safeguard fails closed (guarded kinds block with "bull safeguard could not run: <reason>"; session start and agent end allow with the message); in a stack repo every hook allows with an empty message, like outside an app (`LiveHooks` also takes foundation `Files` to read the status file's `kind`) — approved by Nicholas Johnson
- 2026-11-16: hooks reference scan (covered 13, missed 4, contradicts 0, not-in-spec 2, obsolete 1) — human: merge_targets is hardened against env assignments, wrapper words, shell keywords and `sh -c` strings; "unknown ref <ref>" wording and no shell fragments in block messages are pinned; missed cases (env assignment, quoted `git merge` in an echo, `git log --merges`, `git mergetool`) get tests from the spec — approved by Nicholas Johnson
- 2026-11-16: hooks coverage triage (missed 9, not-in-spec 1) — human kept and specified the one: in merge_targets, an unquoted `#` starting a word begins a comment (ignored, as the shell does). Missed cases are tested from the spec's quote-aware parsing (backslash escapes and line continuations, escapes inside double quotes), wrapper options and `--` (`sudo -u root`, `sudo -E`, `env --`), wrappers with no command after them, `sh`/`bash` without a `-c` string, a module branch absent from status, and Protection allowing other kinds — approved by Nicholas Johnson
- 2026-11-16: source note `docs/process/plugin_text.md` approved, with its six choices (§5): `/bull:stack` uses test-writer, code-writer and reviewer in `MODE: stack` with a "Stack files" spec section in `commands/stack.md`; legacy-test-scanner has `MODE: adopt` and `MODE: reference` and ends with a `COUNTS:` line; `/bull:prototype` has a no-screens path; verify's device test becomes "hands-on"; feature stage 6 records checkpoint `accepted` before `bull feature accept`; agents carry explicit `tools:` lists. Adoption survey starts from `bull adopt legacy` (no inventory command in v2.0; the stacks' `inventory` reader stays unused) — approved by Nicholas Johnson
- 2026-11-16: plugin_text construction (LivePluginText root and file set, frontmatter parsing, errors; text-rule tests over every real file, command check limited to code spans and fenced blocks) set in the plugin_text § Construction line; internal, no contract change.
- 2026-11-16: plugin_text depends on foundation (its errors are `BullError`, per the Construction line); build order line and module block updated. Foundation is done, so nothing moves.
- 2026-11-16: plugin_text unit 1 review — `files()` also refuses a missing `orchestrator.md` (a rendered plugin is never incomplete); unreadable/non-UTF-8 files, unclosed frontmatter and exact-text reads are specified; text-rule fence parsing follows CommonMark fence lengths and indentation; v1 file names match whole names only. Internal, no contract change.
- 2026-11-16: plugin_text unit 2 review — clarifications to the source note's orchestrator text: every `bull status …` change in the Stage 5 loop runs before the step's commit (status.json is committed; full gates record only on a clean tree); review blockers run `bull status attempt <M> <n>`; `bull status unblock <M> <n>` with its arguments; an interface's contract change is approved with `bull api --interface <Name> --write --approved "<note>"` (status wait/approve are per module).
- 2026-11-16: plugin_text unit 3 review — the source note's outline readiness list now names v1's eight items (it said "v1's eight items" without listing them); clarification, no change of intent.
- 2026-11-16: plugin_text unit 5 review — corrections to the source note (§ 3), found against the stackflow, adoption and status specs: in `/bull:stack` every test run (`bull stack test .`, `--static`) happens on a clean, committed tree (it records a pass only then), and a stage is set only after the pass it needs; stage 6 is set after checkpoint `accepted`; a stack repo has no usage-check, pause, resume, plan or tick (`bull status` there has only `next|stage|checkpoint|ref`), so `/bull:stack`, `/bull:resume` and `/bull:status` skip them there (resume handles the stack repo first); `/bull:adopt` verify keeps `App shell:` and `App shell tests:` until `bull adopt finish` has succeeded (finish reads them), removing the rest of `## Legacy code` before and the section after.
- 2026-11-16: the source note gains "v1 detail for the 'as v1' parts of § 4" (reviewer, coverage-analyst, journey-test-writer report, surveyor, legacy-test-scanner), since agents may not read v1; content unchanged from v1 apart from v2 terms.
- 2026-11-16: plugin_text reference scan (covered 3, missed 0, contradicts 0, not-in-spec 1) — the not-in-spec case (each stack's rules.md has a section for every agent whose text runs `stack rules <agent>`) is already specified in stacktest's static check (`rules.md` has one section per manifest agent); plugin_text's half (each agent names `bull stack rules <name>`, legacy-test-scanner none) is tested. No spec change.
- 2026-11-17: claude_code construction (`LiveProvider(plugin_text)`, `name = "claude"`, agent model lines, hooks.json shape, tool_check lookup) set in the claude_code § "Construction" line; claude_code's depends-on line now lists stacks (contract only, for `CheckItem`); internal wiring, no contract change.
- 2026-11-17: building and printing the `bull statusline` line moves from claude_code to cli (cli/statusline.py; cli already depends on status, usage and claude_code). claude_code keeps `parse_statusline` only; its unit 3 is hook_io.py and app_files.py. parse_statusline reads `rate_limits.five_hour` / `rate_limits.seven_day` (`used_percentage`, `resets_at` as epoch seconds or ISO 8601), the sample's time from a foundation `Clock` (`LiveProvider(plugin_text, clock=None)`, system time when None). No contract change — approved by Nicholas Johnson
- 2026-11-17: claude_code coverage triage (missed 4, not-in-spec 10) — human kept and specified the extras: a damaged existing `.claude/settings.json` raises `FileFormatError` instead of being overwritten; tool_check reports a failing `claude --version` (error, timeout, non-zero exit) as not ok with the install fix; render_plugin builds in a temporary folder and swaps it in with cleanup and rollback, unlinks a file/symlink `dest`, and refuses empty/absolute/`..` plugin paths. Missed cases (unreadable `resets_at` as a bool or out-of-range epoch; agent files without or with unclosed frontmatter) get tests from the spec — approved by Nicholas Johnson
- 2026-11-17: appinit unit 2 construction (set by test-writer; spec left open) — `LiveAppInit(*, layouts, git, files, formats, status: Callable[[AppLayout], StatusStore], adoption, stackflow, provider, settings: Callable[[AppLayout], Settings], version, out)`; `--stack` is the extra method `LiveAppInit.init_stack(path) -> InitResult` (stackflow.init, provider app files, commit `chore: bull init --stack provider files`); adopt prints the detection report to `out` and a blocked report raises `BullError` (CLI exit 1); adopt commits `chore: bull init` then once more after apply; relink commits only when content changed; a stack repo is recognised by `.bull/status.json` `kind == "stack"` (formats checked for apps); `backlog.json` = `{"format": 1, "items": []}`. `LiveDoctor(*, runner, registry, provider, python_version)` uses `runner.which`; core items python/uv/git/provider tool; stacks from `registry.all(False)`, failing fix carries the requirement's hint. cli.py: `register(commands, *, app_init, doctor, stack_init: Callable[[], Callable[[Path], InitResult]])`; `open --print-command` prints one shlex-quoted line, `--` stripped from extra; `doctor --json` = `{ok, items[{item, ok, fix}], stacks[{name, items}]}`. Nested non-bull repo refusal stays with gates (its reference test is a gates case). Internal wiring, no contract change.
- 2026-11-17: appinit unit 2 review — code-writer choices kept: adopt's second commit is `chore: bull init --adopt stack settings`; `open_argv` accepts a folder below an app or stack-repo root (found with `Layouts.find`, rendered and launched at the root); `bull open` takes an optional path, and a first argument starting with `-` (or `--`) after `--` goes to Claude, not the path (so `bull open -- hi` needs an explicit path). Relink commits with `commit_all`, as the spec says. Internal behavior, no contract change.
- 2026-11-17: appinit reference scan (covered 2, missed 1, contradicts 0, not-in-spec 1, moved 1) — human: the subfolder refusal's fix names `bull init .` in the app root (v1 did); init accepts a folder that is only an empty git repo (no commits, nothing but `.git`) as an empty folder, using the existing repo (v1 did). `test_nested_repo_is_refused` moved from appinit's reference tests to stack_ios's (a gates preflight check, already in stack_ios's spec). Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-17: appinit coverage triage (missed 6, not-in-spec 1) — human kept and specified: a folder init can't create → `BullError` "cannot create <folder>: <reason>" (fix: pick a writable folder). Missed cases (`bull open` argument splitting per the unit 2 review entry, the relink message, `.gitignore` without a trailing newline, a path that is an existing file) get tests from the spec. Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-17: appinit coverage triage, round 2 — `bull open` reads a doubled `--` as one separator (`bull open -- -- x` and `bull open app -- -- x` pass `x` to Claude; a literal `--` for Claude is not supported), which also keeps the behavior the same across argparse versions. Orchestrator's construction choice; internal behavior, no contract change.
- 2026-11-17: cli unit 2 construction (set by test-writer; spec left open) — `main(argv=None, *, wiring=None) -> int`; `wiring.Wiring` is structural (Protocol) with `layouts`, `formats`, `settings_loader`, `stack_layer: Callable[[str], StackLayer]`, `register_commands(commands)`; `wiring.get_wiring()` is the cached real one (also `provider`, `hooks`). main answers no arguments / `help` / `--version` before parsing; the preamble exemption is by command name. `wiring.builtin_stack_roots() -> list[Path]` = folders `Modules/stack_*/*/`. `wiring.run_hook(kind, raw, out, err, *, provider, hooks) -> int` never raises (failure → allow, exit 0, empty stdout, details on stderr; block → exit 2). `statusline.run_statusline(raw, out, err, *, provider, layouts, usage: Callable[[AppLayout], Usage], progress: Callable[[AppLayout], Progress]) -> int` always 0, one line; parts from `Progress.as_json()` (`stage`, `units_done`/`units_total`, `feature.slug`, `plan`), 5h/wk from the input sample else `Usage.latest()`. `help.render_help() -> str` lists commands in § Commands order. main also shields a raising `hook` (exit 0) or `statusline` (`bull`, exit 0). Neutrality test lives in `tests/cli/test_neutrality.py`. Internal wiring, no contract change.
- 2026-11-17: stack_fixture unit 1 construction (set by test-writer; spec left open) — tool.py runs with cwd = part root and the `BULL_*` step env (`BULL_PART_ROOT`, `BULL_RESULTS` (pre-created), `BULL_APP_ROOT`, `BULL_STACK_DIR`, `BULL_ADOPT_MODE`, `BULL_SCOPE_MODULE`, `BULL_SETTINGS`); sources at `<source_dir>/Modules/<module>/*.fx`, tests at `tests/<module>/*.test`; test id = `<module>/<file stem>::<name>`, journeys `journey/<stem>::<name>`; `results/coverage.json` maps part-root-relative posix path → sorted executed lines; failing tests/warnings/lint exit 1, failing ids printed to stdout; `rerun` writes `tests.json` counting only the ids run; LINT never fails the build. Internal behavior, no contract change.
- 2026-11-17: stack_fixture unit 2 construction (set by test-writer; spec left open) — fixture readers: `contract_declarations(file)` returns the text after `pub ` per `pub` line; `legacy_declarations(part_root)` scans every `*.fx` and returns `Legacy<Name>`; `test_results(results)` reads `<results>/tests.json`, None if missing; `uncovered` keys are the given absolute source paths, a file absent from coverage.json is fully uncovered, fully covered files omitted, comment/blank-only files → no data; `detect` 0.9 only with both `fixture.toml` and `*.fx`, lower otherwise; `interface_check` reads `<part_root>/<source_dir|src>/Modules/<module>/Contracts/*.fx` against a JSON schema's `properties`. Manifest: name `fixture`, maturity test, kind tool, no `[run]`, source glob `*.fx`, test glob `*.test`, agents incl. journey-test-writer and surveyor, json-schema interfaces, journeys; steps `-m bull.Modules.stack_fixture.tool <step>` with `{module}` last for build_test_fast/lint. rules.md has `## common`, `## outline` and one section per agent; setup.md has `## For a feature`, `## For an adoption`, `## Final switch`. Internal behavior, no contract change.
- 2026-11-17: found while building cli/stack_fixture, open for /verify (other modules, not changed): (1) `bull stack test .` reports "stack.name '<n>' does not match the folder name ''" — `Path('.').name` is empty (stacks/stacktest path handling); (2) stacktest's runner marks a module as having reference tests when its memo line reads `- Reference tests: none`.
- 2026-11-17: stack_fixture unit 4 construction (set by test-writer; spec left open) — `serve.main([step, port, ...]) -> int`, results folder from `BULL_RESULTS`; `start` launches the server in the background and returns 0 without waiting, writing one `*.pid` file (pid as text) in `{results}`; `ready <port> [--timeout <s>]` polls `/health`; `stop` terminates via the pid file and removes it, a missing pid file returns 0; unknown paths 404; empty argv or unknown step non-zero. The service stack reuses the fixture-language readers; its manifest is kind service with `[run]` start/ready/stop = `-m bull.Modules.stack_fixture.tool <step> {port}`. Internal behavior, no contract change.
- 2026-11-17: open for /verify (cont.): (3) a `gates --journeys` run reports `tests_run` 0 (no journey count), so a stack case can't check `ran` for journeys.
- 2026-11-17: stack_fixture coverage triage — human kept, specified and tested readers' error branches (invalid fixture.toml TOML, unreadable/non-JSON schema, schema without `properties`, unsupported interface format, unsupported field type, source outside `part_root`); listed under stack_fixture Behavior spec "readers error handling". tool.py and serve.py get in-process tests (they were only run as subprocesses, which coverage doesn't measure). No contract change — approved by Nicholas Johnson
- 2026-11-17: source note `docs/process/stack_python_cli.md` approved, with its six choices (§7): `pytest-cov` added to the `pyproject.toml` template; `lint/ruff.toml` selects `E, F, W, I, B, UP`, line length 100 (no `N`); interface types add `number` → `float`, `array` → `list[...]`; `shellcheck` dropped; the fixture keeps one module (`Count` interface with a provider only); journeys needing `BULL_URL_<PART>` fail, not skip, when it is missing. No adoption support (no `detect`), so no surveyor, `## For an adoption` or `## Final switch` — approved by Nicholas Johnson
- 2026-11-17: stack_python_cli unit 2 review — human: build-test-fast also runs `mypy --strict` on the source folder (a type error is a build failure in this stack); contract_declarations shows `@property`/`@classmethod`/`@staticmethod`/`@abstractmethod` on methods so changing one is a contract change. Kept as the code-writer chose (internal): pytest exit 5 alone doesn't fail a step (bull's no-tests check does); labels `bull-fail: test <node id>`, `lint <file>:<line>`, `format <file>`; journeys write no junit; check imports the package with the app's `.venv` interpreter when present — approved by Nicholas Johnson
- 2026-11-17: stack_python_cli source note §2.1 gains the memo's "how mocks for a consumed json-schema interface are written" (the note had left it out): a mock for a consumed interface returns instances of the interface dataclass with sample values. Clarification found by the unit 3 code-writer; no change of intent.
- 2026-11-17: stack_python_cli unit 4 review — the source note contradicted itself (§1.3 banned `shellcheck` in every file; §4 had DESIGN.md's decisions log record "`shellcheck` dropped"). §1.3 now allows that one history entry; DESIGN.md unchanged. Clarification, no change of intent.
- 2026-11-18: stack_python_cli coverage triage — the pipeline's coverage gate counted the python_cli fixture app's `.py` files as module code; `.pipeline/config.sh` gains `COVERAGE_EXCLUDE_EXTRA` for `Modules/stack_*/*/(fixture|app)/` (matching pyproject's omit; applies to stack_ios too). No not-in-spec code; `missed` blocks get tests — approved by Nicholas Johnson
- 2026-11-18: source note `docs/process/stack_ios.md` approved, with its eight choices (§7): no `DESIGN.md`; lint is SwiftLint `--strict` plus `swift-format lint --strict`, configs written into the app at setup, `swiftlint` a required tool; no module-name setting (`@testable import` uses the scheme unless `PRODUCT_MODULE_NAME` differs); a shared-scheme step in normal setup; settings defaults follow Xcode's layout (`App/MyApp/MyApp.xcodeproj`, plus `ui_test_dir`); journeys get `BULL_URL_<PART>` via `TEST_RUNNER_` and fail when it is missing; the fixture in four folders (`project/`, `app/`, `tests/`, `ui-tests/`); the fixture's Xcode project made by hand before unit 6 — approved by Nicholas Johnson
- 2026-11-18: stack_ios unit 2 construction (set by orchestrator and test-writer; spec left open) — readers.py: contract_declarations/legacy_declarations return swift_scan's results; test_results/uncovered/detect/inventory are pass-throughs to xcresults.py (unit 3) and detect.py/inventory.py (unit 4), tested there; no interface_check. pbxproj: `parse(text) -> dict` (scalars `str`, comments dropped), `PbxprojError(ValueError)`, `build_setting(project, target, key, configuration="Debug")` target then project. swift_scan: `contract_declarations(path)`, `legacy_declarations(root)` (sorted `Legacy…` names from every `.swift` under root). check: Xcode present = `xcodebuild` on PATH; scheme = `<project>/xcshareddata/xcschemes/<scheme>.xcscheme`; a target includes its folder when its `fileSystemSynchronizedGroups` lists a root group whose `path` is the folder's last component (app target named by `scheme`); Swift 6 = `SWIFT_VERSION` starting "6"; nested repo = `.git` strictly below the part root; never raises, unparsable project → failing item. Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 2 review — swift_scan joins a declaration wrapped after a trailing `,` `:` `->` `&` `=` `.` or `where` (not after `throws`/`async`/`rethrows`, which end complete members); an `operator`/`precedencegroup` declaration always ends its statement; stored-property default values stay in the contract output (a changed default changes the memberwise init); pbxproj nesting is capped at 200 levels (`PbxprojError`). Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 3 construction (set by test-writer; spec left open) — tools run through `subprocess.run` argv lists. simulator: `pick(listing, name) -> str | None` (exact name, iOS runtimes only, newest numeric runtime; empty name → newest `iPhone…`), `choose(name, results) -> str` writes `simulator.txt`, `SimulatorError(RuntimeError)` naming `simulator`. gates: `main(argv) -> int`, cwd = part root, settings from `BULL_SETTINGS`, UDID read from `{results}/simulator.txt` (preflight writes it); `xcodebuild test -project -scheme -destination id=<UDID> -parallel-testing-enabled NO -derivedDataPath .bull/build/DerivedData -resultBundlePath {results}/<step>.xcresult -collect-test-diagnostics on-failure`, `-only-testing:<target>[/<suite or id>]`; normal mode `SWIFT_VERSION=6 SWIFT_TREAT_WARNINGS_AS_ERRORS=YES`, adopt mode `SWIFT_STRICT_CONCURRENCY=complete` only; log `{results}/<step>.log`; noise filtered: `IDETestOperationsObserverDebug`, `Writing diagnostic log for test session`, `Using the first of multiple matching destinations`; busy = non-zero exit with "simulator busy" (any case), at most 3 runs; labels `warning <file>:<line>` (adopt mode, `Modules/` or `<test_dir>/<Module>/` only), `<file>:<line>` for compile errors, `lint <file>:<line>`; rerun ids `-only-testing:<unit target>/<Suite/test()>`; journeys export failure attachments (`xcresulttool export attachments --only-failures`) and pass `TEST_RUNNER_BULL_URL_<PART>`; lint `swiftlint lint --strict --config <cfg>` and `xcrun swift-format lint --strict --configuration <cfg>` on the module's source and test folders; prune removes `.bull/build/` and `*.xcresult` in results. xcresults: `xcresulttool get test-results tests` (`Test Case` nodes counted; failed `nodeIdentifier`s in tree order; a failed `Unit test bundle` with no test case is a launch failure, not a test); coverage `xccov view --report --json` then `--archive --file <recorded path> --json`, a source matched by the recorded path ending in its part-relative path. Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 3 review — unit-test xcodebuild runs pass `-enableCodeCoverage YES` (a new scheme gathers no coverage); `journeys.xcresult` is cleared before unit-test runs; compile-error labels only on a non-zero exit; build-test-fast with no suites says so and builds only (`build-for-testing`, so bull sees no tests ran). Kept as the code-writer chose: a missing `simulator.txt` makes the step choose one; busy retry waits 10 s × attempt; failed journeys' attachments in `{results}/journeys-attachments`; test results from the newest bundle, coverage from `build-test.xcresult` else the newest. Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 4 construction (set by test-writer; spec left open) — detect: no `.xcodeproj` → confidence ≤ 0.2, no settings; a project → ≥ 0.8 with settings `project`, `scheme` (a shared scheme's name), `source_dir`, `test_dir`, `ui_test_dir`, `unit_test_target`, `ui_test_target` (POSIX, relative to root; target folders relative to the `.xcodeproj`'s parent); app/unit/UI targets told apart by product type; Swift 5 → NOTE or FIX (never BLOCK); groups → FIX "Convert to Folder"; missing unit/UI target → FIX naming "Unit Testing Bundle"/"UI Testing Bundle"; no shared scheme → FIX; `Podfile`, `Cartfile`, a workspace listing extra projects → BLOCK; SPM dependencies fine; malformed pbxproj → an issue, never an exception. inventory: one section per `.swift` file under `source_dir` (sorted), its top-level types and the other files' types it references (whole-name matches outside comments and strings). Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 4 review — detect never raises (any unexpected project structure → the "can't be read" BLOCK, settings `project` only); every found project reports confidence 0.9, including no app target and an unreadable project (adoption only considers > 0.5); scheme: the one named after the app target, else a single shared scheme, else the first with a NOTE; a synchronized group's path is joined under its parent groups' paths; swift_scan gains a public `clean` used by inventory. Internal behavior, no contract change.
- 2026-11-18: stack_ios unit 5 review — clarifications to the source note's text: the code-writer rules also format and lint their source files before reporting (the lint gate checks source and tests); the adoption bullet says "complete strict concurrency checking" (what the adopt-mode build sets), not "Swift 6 rules"; fast-gate discovery names `enum` too; setup names the build-setting keys `SWIFT_VERSION` and `SWIFT_DEFAULT_ACTOR_ISOLATION` beside Xcode's labels. No change of intent.
- 2026-11-18: stack_ios source note §5.4 correction — the `uncovered` case expects the coverage gate's own label "coverage not clean for Counter" (bull's coverage step names the module, not files; the other stacks' cases expect the same). Clarification, no change of intent.
- 2026-11-18: stack_ios unit 6 real self-test (first run on Xcode 26.6) — four gate fixes in gates.py: before each xcodebuild run `.bull/build/.gitignore` (`*`) is written so build output never dirties the tree (a dirty tree blocks the pass record); preflight boots the chosen simulator (`xcrun simctl bootstatus <udid> -b`; a failed boot exits 2 naming `simulator`), since a shut-down simulator fails the test host's launch; setup also requires `xcshareddata/xcschemes/<scheme>.xcscheme` (`bull-fail: Shared scheme <scheme> exists`), since xcodebuild silently autocreates a missing scheme; XCTest assertion lines (`file:line: error: -[Suite test] …`) are not compile errors, so a failed journey is labelled `test <Suite>/<test>()`. Internal behavior, no contract change.
- 2026-11-18: stack_ios reference scan (covered 20, missed 1, contradicts 0, not-in-spec 4, obsolete 0) — human: detect adds NOTE items for UIKit files and a missing `-uiTesting` launch option and counts the Swift files in its summary; detect gives a FIX for Default Actor Isolation = MainActor; Objective-C sources (`.m`/`.mm`) BLOCK an adoption; the inventory's v1 extras (extensions, skipping `Modules/`, "used by N", line counts, UIKit flag, test folder) are dropped (the inventory reader stays unused in v2.0). Missed: fast-gate suite discovery finds a suite whose attributes sit on the same line as the type (`@Suite(...) struct …`, `@MainActor final class …Tests`). Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-18: stack_ios coverage triage (missed 58, exempt 0, not-in-spec 5) — human kept and specified all five: several `.xcodeproj` found → detect uses the first and adds a NOTE naming the others; an unreadable workspace file → FIX "workspace can't be read" (restore from git); fast-gate suite discovery skips an unreadable test file with a "could not read … for its test suites" message; coverage matches a source outside the part root by its absolute path; when xccov returns exactly one entry under a different path spelling than the one asked for, that entry is used. Missed blocks get tests. Internal behavior, no contract change — approved by Nicholas Johnson
- 2026-11-18: /verify journey findings — human decided: (A) `bull stack test` sets `BULL_EXTRA_STACKS` to the stack's own folder for its child `bull` runs and the stack registry also loads stacks listed there (winning over an installed one of the same name), so a stack is self-tested before `stack install` (stacks, stacktest; journey 6 unchanged); (B) each side of an interface stays checked against the file on its own; `fixture_service` gets the same json-schema interface check as `fixture`; journey 7 gains a second interface `TallyApi` (provider `web / Import`, consumer `cli / Export`) so a cross-part journey starts and stops the `web` service; bull's `parts_to_run` rule unchanged (stack_fixture, journey 7); (C) `bull status refscan` keeps all four counts required so an omitted count can't read as zero; journey 12 passes all four (no code change); (D) a hook "allow" that carries a message prints it on stderr, exit 0, so the unknown-usage warning reaches the user (claude_code). Bugs against the memo fixed without a spec change: feature start during an adoption gives the adoption reason (features); relative stack paths resolved (stacks/stacktest, open item 1); serve.py logs a stop as a start failure (stack_fixture). Clarified while fixing: `status init-modules` without a memo or with no modules refuses like `feature plan`; `none.` / `none (note)` in a memo list means empty (memo; open item 2's root cause); status depends on usage (it already used it). No contract change in any of these — approved by Nicholas Johnson
- 2026-11-18: /verify journey 12 — human decided: the merge guard reads the reference-test scan from the merged branch's own `.bull/status.json` (at the head sha it checks the gate pass for), not from the base's working tree, so a scan recorded on the module branch (Stage 5 loop) allows the merge; fallback to the working tree when the branch has no readable status file (hooks). No contract change — approved by Nicholas Johnson
- 2026-11-19: /verify device test item 1 — `bull status next` kept pointing at a stage's own command after the checkpoint that ends it was recorded (setup done → still "/bull:setup" until stage 3 started). The next-step rule now points at the next stage's command once that checkpoint is recorded: `setup` → `/bull:skeleton`, `skeleton` → `/bull:prototype`, `ui-approved` → `/bull:build` (`app-accepted` → `/bull:feature` already did). Status unit 3 reopened — approved by Nicholas Johnson
- 2026-11-19: /verify device test finished (1 item, fixed); `reference/` deleted as the brief requires at the end of Stage 6; bull accepted — approved by Nicholas Johnson
- 2026-11-19: moved from ios-pipeline (v1) to bull: state in `.bull/` (status, backlog, `config.toml`, which replaces `.pipeline/config.sh`), commands are `bull …` and the `/bull:*` skills. `reference/` is gone, so the memo's `Reference tests:` lines are historical; a feature that reopens one of those modules has no reference tests to scan. Leftover v1 notes removed from `CLAUDE.md`; `.bull/events.jsonl` untracked — approved by Nicholas Johnson
- 2026-11-19: first `bull gates --all` after the move to bull — (1) all 26 contract snapshots in `docs/api/` rewritten in bull's layout (grouped by file, source order, defaults shown); compared declaration by declaration with the v1 snapshots, none added, removed or changed (`stacktest` `Case.then` loses its string quotes, same type); (2) `pytest-cov` added to the dev dependencies, since the python_cli stack runs `pytest --cov`; (3) ruff 0.17.4's import-sort and quoted-annotation fixes applied by `ruff check --fix` to foundation, interfaces and stacktest, no behavior change — approved by Nicholas Johnson
- 2026-11-19: feature context-use-in-the-status-line — the status line shows the session's context-window use (`ctx N%`, from Claude Code's `context_window.used_percentage`; `ctx –` when the input has none; never taken from the saved sample) and records it in usage.json as an optional `context` field (format stays 1). usage contract: `UsageSample.context: float | None = None`; claude_code hook_io.py and cli statusline.py change behavior only. A context-only input never erases the saved 5h/wk figures — approved by Nicholas Johnson
- 2026-11-19: memo consistency, found by `bull feature plan` — the build order's status line now lists `usage` (status/cli.py already uses it), and claude_code's note on stacks (contract only, for `CheckItem`) moves off its `Depends on:` line. Memo text only; no code or contract change.
- 2026-11-20: feature context-use-in-the-status-line, verify review — a non-finite `used_percentage` (JSON `NaN`/`Infinity`) counts as unreadable (None) for 5-hour, 7-day and context, so the line shows `ctx –` instead of falling back to just `bull`. claude_code hook_io.py behavior only; no contract change — approved by Nicholas Johnson
- 2026-11-23: feature accept-tests-for-defensive-error — coverage triage auto-approves defensive error handling (new coverage-analyst class `defensive`, five no-downside rules: runs only on bad input or a failed environment, fails cleanly through an existing error type or skips, never writes or deletes, no contract change, cheap); each case is specified, tested and logged "auto-approved (defensive)", the reviewer confirms the rules, and acceptance lists them for review. Replaces the rule that every coverage `not-in-spec` asks (idea decided 2026-11-19). New setting `coverage.auto_approve_defensive` (bool, default true, user/app) turns it off. Reference and adoption scans unchanged. plugin_text and settings schema.py; no contract change — approved by Nicholas Johnson
- 2026-11-23: feature module-tag-and-branch-share-a-name — a finished module's tag shared its branch's name (`module/<M>`), so on a re-merge after a verify fix git picked the tag and silently merged nothing (the merge guard checked the tag's already-gated sha). Human decided: finished-module tags become `<prefix>done/<M>` (status tag listing, adoption clash check, orchestrator text, journey 2); the merge guard and `gates --after-merge` refuse a name that is both a branch and a tag and accept `refs/heads/<name>` (journey 9 failure path); existing `module/*` tags left alone; no fresh branch for verify fixes. No contract change — approved by Nicholas Johnson
- 2026-11-24: feature stack-for-the-gui — two new built-in stacks so the GUI can be built through bull: `react_web` (new module stack_react_web: React, strict TypeScript, Vite, Vitest with React Testing Library and v8 coverage, ESLint, Playwright journeys; prototype stage on mocks via `bull stack run dev`; consumes `openapi` interfaces through `openapi-typescript` types and an `openapi-fetch` client) and `python_service` (a second stack folder in stack_python_cli: FastAPI, python_cli's gates.py, `[run]` start/ready/stop, HTTP journeys, provides `openapi` interfaces by comparing the app's generated OpenAPI with the file). New interface format `openapi` (JSON, the subset of paths, methods, bodies and status codes). New journey 13 across both. python_cli's gates.py reads its fallback lint config beside itself. Absorbs the "Service stack" later feature. Both experimental; no change to bull's core modules; no contract change — approved by Nicholas Johnson
- 2026-11-25: stack-for-the-gui, stack_python_cli unit 7 — the python_service rules (bodies are pydantic models) contradicted the json-schema check (dataclass only), so the fixture needed a `@dataclass` on a `BaseModel` hybrid that skips pydantic validation. Decided: for a python_service part, the json-schema check also accepts a plain pydantic `BaseModel` named after the schema's `title`; rules.md says so and forbids the hybrid; the fixture's `Count` is a plain `BaseModel` (and lists `pydantic`). python_cli's own check is unchanged. Done as a re-run of unit 7 whose briefs also name python_service/readers.py and rules.md (bull does not reopen a finished unit within a module). (Options weighed: a separate dataclass per interface; keeping the hybrid documented.) No contract change — approved by Nicholas Johnson
- 2026-11-25: stack-for-the-gui, stack_python_cli coverage triage — python_service openapi_check keeps four normalizations found in the code: recursive `$ref` compared by name, `anyOf`/`oneOf`/`allOf` variants compared, a one-item `allOf` unwrapped, 3.1 `type: [<t>, "null"]` as nullable (without them union changes go unnoticed or FastAPI's output shows false drift); serve.py stop removes a broken pid file (no number, pid ≤ 1, a group it may not signal) and exits 1, so the next start/stop works. Both specified and tested — approved by Nicholas Johnson
- 2026-11-25: stack-for-the-gui, stack_python_cli coverage triage — auto-approved (defensive): openapi_check `uv` not runnable / export not JSON / not an OpenAPI object → one failing item; non-object `paths`, path item, `responses`, body holder, `content`, `application/json` → skipped; cyclic or non-local `$ref`, non-object schema → `{}`. readers.check no `.venv` or its python not launchable → failing items with the `uv sync` fix. serve.py bad argv/step/port, `BULL_PART_ROOT`/`BULL_RESULTS` unset, `BULL_SETTINGS` not JSON → exit 2; `uv` not launchable on start → exit 1; unreadable pid file → exit 1, file kept; group gone before SIGKILL → ignored. serve.py's `__main__` guard is coverage-exempt.
- 2026-11-25: stack-for-the-gui, stack_react_web unit 3 — spec gaps filled by the tests: react_web's gates.py hands the consumed service part's `BULL_URL_<PART>` to `vite build` and `playwright test` as `BULL_API_URL`, which the app's `vite.config.ts` reads for its `/api` proxy (the fixture and rules.md follow); tsc's default `file(line,col): error` format is parsed; ESLint runs with `--format json`; setup checks the twelve dev dependencies setup.md names. No contract change.
- 2026-11-25: stack-for-the-gui, stack_react_web unit 6 — `bull gates --journeys` runs no preflight, so in a fresh checkout react_web's journeys step failed on missing npm packages. Decided: react_web's journeys step runs `npm ci` itself when `node_modules` is missing or stale (as preflight does; failure → exit 2 with the fix). Fixed in the same pass: `--failed` keeps Vitest's ` > ` separator in `-t` names (tests inside `describe` were skipped); rules.md no longer tells the skeleton-builder to mark declarations-only contracts `coverage-exempt-file` (the coverage gate rejects the marker as unnecessary). Done as a re-run of unit 6 whose briefs also name gates.py and rules.md. (Options weighed: bull's core running each part's preflight before journeys — outside the feature's scope.) No contract change — approved by Nicholas Johnson
- 2026-11-26: stack-for-the-gui, stack_react_web coverage triage — the Node version probe keeps its 10-second timeout; ts_scan keeps a line per other `export` statement (re-exports and default exports, so changing one is a contract change); openapi_check reports an unreadable module source as a failing item instead of skipping it (a skip let the check pass unchecked). All specified and tested — approved by Nicholas Johnson
- 2026-11-26: stack-for-the-gui, stack_react_web coverage triage — auto-approved (defensive): readers interface format other than openapi → one failing item; `node --version` unparseable / `node` not runnable → failing Node item; Chromium folder unreadable → not found. results JUnit malformed/unreadable → None; coverage JSON not an object → all no_data; statement without start line or with non-object position → skipped. openapi_check path outside the part root shown in full; committed types unreadable → failing item; npx not runnable / openapi-typescript non-zero / no output file → failing item. ts_scan unterminated string ends at line break or end of input; modifiers-only member skipped; container header cut short or without a body → header line only.
- 2026-11-26: stack-for-the-gui, stack_react_web coverage triage round 2 — gates.py keeps skipping `npm ci` without a `package.json` (setup reports it) and keeps the quiet exit 130 on Ctrl-C in dev; the spec now states the `bull-fail: test <file>::<name>` labels, stale-results clearing and JSONC `tsconfig.json`. All specified and tested — approved by Nicholas Johnson
- 2026-11-26: stack-for-the-gui, stack_react_web coverage triage round 2 — auto-approved (defensive): gates.py `BULL_SETTINGS` not JSON → usage error, not an object → empty settings; JUnit missing/malformed/unreadable → no test labels; package.json / tsconfig.json unreadable → failing setup item; lint output not ESLint JSON echoed, non-object results/messages skipped; path outside the part root shown in full; rerun without ids / extra arguments → usage error; `npx` not runnable for dev → exit 2 with the Node fix.
- 2026-11-26: stack-for-the-gui, verify (feature review) — python_service's serve.py stop no longer trusts a stale pid file: it signals the group only while a process in it still runs `uvicorn` (checked with `ps`); otherwise it removes the stale file and signals nothing, so a reused pid can't kill an unrelated process. Fixed by reopening stack_python_cli unit 5. Other review findings: journey 13's port probe and teardown `pkill` dropped; react_web's literal-path call scan dropped (the typed client, rules.md and the reviewer already cover non-literal paths); python_service's `/openapi.json` note already in rules.md. Auto-approved (defensive) cases of the feature all kept — decided by Nicholas Johnson
- 2026-11-27: feature gui (prerequisites only; the GUI app, pending-edits queue and docs mode are follow-on features) — per-user app registry (`apps.json` in the user config folder; `bull init` and `bull open` record, `bull apps [--json]`, `apps forget`); machine-local session state in `.bull/run/session.json` (the open question from `bull status asking`, cleared by a `human-reply` hook on UserPromptSubmit and on an answered question prompt; activity idle/working from the `stop` and `human-reply` hooks; session start clears a stale question); `bull status --json` and `bull apps --json` become public formats with `schema_version` 1, the former adding the latest usage sample and the session state; `bull open --tmux` runs the session in tmux `bull-<folder>-<hash>` (attach if running; tmux optional, listed by `doctor`). New journey 14. Session file moved from the discussed `.bull/session.json` into the already-ignored `.bull/run/` so existing apps need no `.gitignore` change. Contract changes: status (session types, `SessionStore`), hooks (`HookKind` +2), appinit (registry, tmux, `DoctorReport.optional`, `open_argv(tmux=)`) — approved by Nicholas Johnson
- 2026-11-27: gui, status unit 4 — `LiveProgress` and `status_cli.register` gain `usage`/`session` before the cli module is rebuilt, so the status branch also updates the three call sites in cli/wiring.py (passing `LiveUsage` and a `LiveSessionStore`) to keep the suite green; hooks unit 3 does the same for `SessionStart` and `LiveHooks` (one `LiveSessionStore` in the hooks builder). wiring.py stays in cli's `Changes (gui)` for the rest. Internal wiring, no contract change.
- 2026-11-27: gui, appinit unit 2 — `LiveAppInit`, `LiveDoctor` and `appinit_cli.register` gain the registry/tmux arguments before the cli module is rebuilt, so the appinit branch also updates their call sites in cli/wiring.py (a `LiveAppRegistry` and a `LiveTmux`, `env=os.environ`, `err=sys.stderr`), as for status unit 4. Until unit 3, `_record` catches every exception from the registry (it only warns); unit 3 narrows it. Internal wiring, no contract change.
- 2026-11-28: gui, appinit review finding — `bull apps forget` also tries the path with symlinks resolved when the normalized path isn't listed (`record` stores resolved paths, so on macOS `forget /tmp/x` missed `/private/tmp/x`). appinit reopened for the fix on its own branch, as for stack-for-the-gui's verify fix. No contract change — approved by Nicholas Johnson
- 2026-11-28: gui, appinit coverage triage (forget fix) — auto-approved (defensive): `apps forget` whose path can't be resolved (`OSError`, or `RuntimeError` for a symlink loop) counts as not listed → the usual "not registered" BullError, nothing written.
- 2026-11-28: gui verify review findings — (1) hooks: session start's activity write is best effort, so a failed write no longer replaces the start-up context with "could not run"; (2) appinit: `bull open --tmux` refuses a launch argument or app path ending in `;` (tmux would split the command there); (3) status: `bull status asking` with neither a question nor `--clear` says "give a question or --clear (not both)". Each module reopened for its fix on its own branch, as for the forget fix. No contract change. The journey gate's "0 tests run" count stays queued as journey-gate-test-count — approved by Nicholas Johnson
- 2026-11-28: feature faster-gates-for-low-risk-changes — split in four (human): this feature keeps only the module-only merge pass; merge-queue-and-night-run, tweak-flow and push-after-merge are queued after it. Human decided: while a feature is active, `bull gates <M>` (and `--coverage-report`) runs only the module's tests with coverage (`BULL_SCOPE_MODULE`, already honored by every stack) and records a pass with scope `module`; the merge guard accepts it for merges into the feature base and requires a `full` pass to merge into the trunk, so acceptance's `bull gates --all` is the full run; `--after-merge` copies the branch record's scope and its fallback stays `--all`. The first build and adoptions are unchanged. Contract change: gates `PassScope`, `PassRecord.scope`, `PassRecords.record(..., scope)`; gate-pass record gains `scope` (missing → `full`, format stays 1). Journey 4 gains the module-only variant. gates, hooks (merge_guard.py), plugin_text — approved by Nicholas Johnson
- 2026-11-28: feature faster-gates-for-low-risk-changes verify review — the merge guard decided "module pass not enough" by the branch checked out at hook time, so the one-line `git switch main && git merge feature/<slug>/main` (and `git -C`, a detached HEAD) let a module-only pass reach the trunk. Human decided: the rule depends on the merge target alone — a `module`-scope record counts only when the target is a module branch of the active feature or adoption (`refs.module_for_branch`); every other target needs a full pass. Journey 4 adds the one-line case. Also (review): `MockPassRecords` logs the recorded scope. hooks unit 2 and gates unit 1 reopened; no contract change. Adoption runs keep recording `module` scope, as specified. — approved by Nicholas Johnson
- 2026-11-30: feature merge-queue-and-night-run (the merge queue; the night run split off to its own feature, `night-run`) — accepting a feature no longer runs the full suite or merges: `bull feature accept` commits on the feature branch and on the trunk (ending the feature on both, since the trunk recorded it at start) and leaves the branch in the merge queue (the `accepted` backlog items without a `feature/<slug>/accepted` tag, in acceptance order; new item state `merged`). New module mergequeue: `bull queue` lists it, `queue move`/`remove` reorder and drop entries, `queue run [<slug>]` merges each branch onto `queue/<date>/<slug>` from the trunk, resolves the bookkeeping files itself (status.json, backlog.json, the memo's decisions log and Features section append both sides; other memo sections merge line by line), runs `bull gates --all`, and on a pass fast-forwards the trunk (never a reset) and tags; a failure or conflict leaves the branch queued and is reported. `bull feature start --from <queued slug>` starts a dependent feature from a queued branch (recorded as `from`); the queue runs a base before its dependents and holds dependents of a branch that fails or leaves the queue. Human decided at the outline: a failed branch is fixed by reopening it (`bull queue fix <slug>`: active feature again at stage 6, the trunk merged into its branch, fixed as a verify fix, accepted again); command names `bull queue …`, backlog state `merged`. No `--merge-now` flag (run `bull queue run <slug>`). Contract changes: gitrepo (`merge`, `abort_merge`, `merge_text`, `fast_forward`, `is_ancestor`, `merge_base`), features (`ItemState.MERGED`, `BacklogItem.base`, `Backlog.set_state`/`place`, `FeatureCycle.start(base=)`, `merge_queue`), status (`resume_feature`). Journey 4 changed, journey 15 new. features, gitrepo, status, mergequeue (new), cli, plugin_text
- 2026-11-30: merge-queue-and-night-run, gitrepo coverage triage — auto-approved (defensive): `fast_forward` with a missing branch or a `to` that doesn't resolve → `GitError` ("no branch …" / "unknown ref …"), checked before anything moves.
- 2026-11-30: merge-queue-and-night-run, mergequeue coverage triage — auto-approved (defensive): bookkeeping path not in `paths()` → BullError; malformed JSON sides / non-list `items`/`modules` / records without `slug`/`name` → FileFormatError; module changed on both sides with no memo or missing from the merged memo → ours kept + conflict; run: base cycle stops the walk, gates non-PASS without labelled steps → "gates aborted"/"gates failed", malformed merged backlog → FileFormatError, any error after `git.merge` on a queue branch → `abort_merge` and re-raise; fix: missing feature branch → BullError before any change, bookkeeping-merge error → `abort_merge` and re-raise.
- 2026-11-30: merge-queue-and-night-run, mergequeue coverage triage — not in spec, human decided keep: the memo merge doesn't treat a `## ` line inside a ``` fence as a heading, and rejoins sections so each heading starts its own line. Specified and tested. — approved by Nicholas Johnson
- 2026-12-01: feature merge-queue-and-night-run verify review findings — human decided (as recommended): fix now (1) mergequeue: an error inside one `queue run` entry marks that entry failed with the error and the run continues, instead of aborting the run and losing its report; (2) gitrepo: `commit_all` with a merge in progress always concludes it as a merge commit, so `bull queue fix` never leaves a merge half-finished; (5) mergequeue: a merged `status.json` always has `format` 1; (6) plugin_text: orchestrator.md says the `bull queue` subcommands run on the trunk with a clean tree; (7) journey 15's gate-failure path is worded as "fails a gate (a test or coverage)", matching what the fixture stack can express. Later, queued as bookkeeping-merge-hardening: (3) a backlog item changed differently on both sides reports a conflict; (4) appended Decisions log/Features lines kept as written. No contract change. gitrepo, mergequeue, plugin_text reopened for the fixes — approved by Nicholas Johnson
- 2026-12-01: feature merge-queue-and-night-run hands-on findings — human decided (as recommended): fix now (1) `queue fix` stages the bookkeeping files it wrote without a conflict of their own, so only real conflicts are left (new `Git.stage(root, paths)`, `git add -- <paths>`; contract change approved by Nicholas Johnson); (2) `queue fix` also reopens a feature `queue remove` took out (trunk item `abandoned`, its branch's backlog `accepted`), and remove's output says so; (3) `queue move` prints a line when a feature is now listed before its base; (4) `feature accept` places the item before the first queued item built on it, so a fixed feature stays ahead of its dependents. Later (queued): module-name-case, status-points-to-the-merge-queue, merge-queue-polish (the stale from column, UTC dates in queue branch names, the backlog's `queued` naming). Dropped: the merge guard checking a whole multi-step command (expected). gitrepo, mergequeue, features
- 2026-12-02: feature help-lists-tmux — `bull help` showed `bull open` without `--tmux`, which `bull open --help` and the Commands table list; the help line is fixed to match. cli help.py only; no contract change.
- 2026-12-03: feature reopen-finished-units — problems found after a module is done (verify journeys, review findings, hands-on fixes, review minors) get a supported path back through the owning unit, the same way a failed attempt goes back inside a unit: `bull status reopen <M> <n> "<reason>"` (done unit → pending, attempts 1; module → in progress; stage and checkpoints never move; a spec change is decided and logged before the reopen); the fix runs on a fresh branch `<prefix>fix/<M>/<k>` from the base (`bull status ref fix <M>`), merges through the usual guard, and is tagged `<prefix>fixed/<M>/<k>` (`done/<M>` can't also be a tag folder, so `done/<M>/fix-k` is impossible); acceptance waits while a module is not done. A set-aside feature resumes with `bull feature resume <slug>` at the stage and checkpoints of its branch's own status, with the trunk merged in (implemented in mergequeue, which merges bookkeeping, behind a features `FeatureResumer` protocol). Human chose a fresh fix branch over reusing `module/<M>` (would weaken the merge guard) or working on the base (loses the per-fix merge record). The reason is a `decision` event, so events gets no new kind. Out of scope: reopening after acceptance with no feature, several units in one command. Contract changes: status (`reopen_unit`, `resume_feature(track=)`, `Refs.fix_branch`/`work_branch`), features (`ResumeResult`, `FeatureResumer`). Journeys 16 and 17 new. status, features, mergequeue, cli, plugin_text
- 2026-12-03: feature reopen-finished-units, status unit 3 — journey 16 said `next` on `main` after a reopen says "switch to fix/Counter/1", but the next_step rule exempts the base (the post-merge steps run there). Human chose: on the base, while the work branch does not exist yet, `next` starts "create <work branch> from <base>, then"; once it exists, no prefix. `next_step` gains `work_branch_exists: bool = True` (internal; summary.py passes `Git.branch_exists`). No contract change.
- 2026-12-03: feature reopen-finished-units, status coverage — auto-approved (defensive): `Refs.fix_branch`/`work_branch` skip a tag from `git.tags(root, "<prefix>fixed/*")` that doesn't start with `<prefix>fixed/` (refs.py `_highest_fix`).
- 2026-12-03: feature reopen-finished-units, mergequeue coverage — auto-approved (defensive): `bull feature resume` refuses, before any change, a branch whose `.bull/status.json` or `.bull/backlog.json` is invalid JSON, whose backlog `items` is not a list or item `state` not a string, or whose feature track is malformed (fix.py `_load_json_at`, `_branch_item_state`, `_branch_track`).
- 2026-12-04: feature reopen-finished-units verify review findings — human decided: fix now (1) mergequeue unit 3: `bull feature resume` validates the branch's track (stage 1–6, feature checkpoints, not `accepted`) before any write, so a rejected track leaves the trunk untouched, as "refused before any change" says; (2) plugin_text: orchestrator.md's **Fixing a finished module** says the fixed tag must exist before that module is reopened again (k comes from the `fixed/<M>/<k>` tags). The installed pipeline has no `bull status reopen`, so both fixes run on the feature's existing module branches, as for earlier verify fixes; no contract change — approved by Nicholas Johnson
- 2026-12-04: feature reopen-finished-units verify — journey 13's throwaway python service broke on today's `opentelemetry-api` 1.46.0 release (FastAPI 0.165.1's telemetry calls `get_logger` with arguments 1.46.0 no longer takes). Human decided: pin `opentelemetry-api<1.46` in journey 13's generated service dependencies only; queued unpin-opentelemetry to remove the pin once upstream is fixed — approved by Nicholas Johnson
- 2026-12-04: feature reopen-finished-units hands-on — human decided: fix now (2) mergequeue: `bull feature resume` off the trunk names resume, not the merge queue, in its refusal; (3) status: reopen refused while another module is in progress hints "reopen it once <other> is done" (was "reopen this unit once it is done"). Dropped: (1) "did you mean" for typos (the spec gives it for a case-only difference; journey 16's wording is loose); (4) `bull feature list` column alignment. Both journeys otherwise passed by hand. Auto-approved (defensive) cases kept. No contract change — approved by Nicholas Johnson
- 2026-12-02: feature tweak-flow (split off from faster-gates-for-low-risk-changes) — `/bull:tweak` and `bull tweak …`: quick rounds of look-only changes with no gates between them, one commit per round (`undo` and `restart` put the look files back in new commits; no history rewritten). Look files come from the stack: optional `tweak_glob` in stack.toml (ios views and asset catalogs, react_web views and CSS, the fixture stack's views; python stacks none), and a stack without it can't be tweaked. While rounds are open a `before-edit` hook blocks any edit outside the look files, except the memo and the feature briefs. Usable inside the active feature (stage 4, or stage 6 before acceptance) or stand-alone as a short feature (`bull tweak start "<Title>"`: a tweak backlog item started at stage 4 with `outline-approved`, `setup`, `skeleton` recorded; after accept, the Stage 5 loop for the reopened units, a short verify without hands-on, then the merge queue). Accept reopens the units holding the touched files and writes their `Changes (<slug>)` lines; a touched file in a module folder that no unit lists is refused until the memo lists it; touched files outside every module (shared assets) need no unit. Discard puts everything back (stand-alone: abandons the feature). Settled at the outline: rounds record the head *before* each round (`before`), so the round and its status change are one commit; round refuses any changed file that isn't a look file. New module tweak; new journey 16. Contract changes: gitrepo (`Git.dirty_paths`), stacks (`StackManifest.tweak_glob`), status (`TweakRound`, `Tweak`, `Status.tweak`, `ActiveFeature.standalone_tweak`, `start_feature(tweak=)`, `open_tweak`/`set_rounds`/`close_tweak`), features (`BacklogItem.tweak`, `Backlog.add(tweak=)`, `FeatureCycle.start(tweak=)`). gitrepo, stacks, status, features, tweak (new), hooks, plugin_text, cli, stack_fixture, stack_ios, stack_react_web — approved by Nicholas Johnson
- 2026-12-02: feature tweak-flow, tweak unit 2 — auto-approved (defensive): `add_changes` skips a module mapped to an empty file list (no line added), and refuses a module block with neither a `- Files:` nor a `- Changes (` line (`BullError` naming the module; replaces an unspecified end-of-block fallback). Reviewer confirmed both against the five rules. tweak (memo_changes.py) only; no contract change.
- 2026-12-02: feature tweak-flow, tweak unit 3 — the memo had `bull tweak accept` print the next step from `status next`, but the tweak cli's `register(commands, tweaks)` has no status access; the line is dropped (orchestrator, a spec inconsistency): `/bull:tweak` already says what follows accept. tweak (cli.py) only; no contract change.
- 2026-12-02: feature tweak-flow, tweak coverage triage — auto-approved (defensive): `bull tweak start --part <unknown>` is refused naming the known parts; `accept` refuses a part whose source folder resolves outside the app root. Reviewer confirmed both against the five rules. tweak (tweaks.py) only; no contract change.
- 2026-12-02: feature tweak-flow, tweak coverage triage — auto-approved (defensive): `accept` refuses when the memo file can't be read; tweak commands refuse in a repository with no commit. Reviewer confirmed both against the five rules. tweak (tweaks.py) only; no contract change.
- 2026-12-02: feature tweak-flow, hooks unit 2 — the tweak edit block appends no `hook_block` event, like the other protection blocks (`Protection` has no event log; only the merge guard logs blocks); the memo line that said otherwise was an outline slip, corrected by the orchestrator. Wiring passes `Protection` the status store and `LiveLookFiles` (minimal composition-root edit in cli wiring.py). hooks (protection.py), cli (wiring.py); no contract change.
- 2026-12-03: feature tweak-flow widened by the human after stage 5: tweaks also run in the first build, at the prototype stage (4) and at verify (6) before `app-accepted`, with no title, on the trunk (status open_tweak; tweak start/accept/discard and cli; plugin_text tweak, prototype, verify, orchestrator; journey 16 variant). Accept there reopens the touched units without `Changes` lines; at verify the stage goes back to 5. The `/bull:tweak` recommendation in prototype and verify, limited to features during plugin_text unit 4 (a first build couldn't tweak), now applies to both. Contract change (tweak): the slug fields and `discard`'s return become `str | None`. Approved by Nicholas Johnson (the contract change and the re-plan reopening every tweak-flow unit included).
- 2026-12-03: feature tweak-flow verify — journey 16 found that a stand-alone `bull tweak start "<Title>"` always failed: the memo had `Backlog.add` (which writes backlog.json and the brief) before `FeatureCycle.start`, whose clean-tree check then refused. Decided: check every refusal (clean trunk, no `feature/<slug>/main` branch) before any write, then add the item, commit it as `docs: queue feature <slug>`, then start the feature. tweak (tweaks.py, unit 3) only; no contract change. Approved by Nicholas Johnson.
- 2026-12-04: feature tweak-flow resumed (`bull feature resume`, human) after reopen-finished-units merged. Merging `main` in: both features had added a journey 16; reopen-finished-units keeps 16 and 17, and the tweak journey becomes journey 18 (tests/journey/test_j18_tweak.py; earlier log entries saying "journey 16" for tweak-flow mean this one). The memo's status and plugin_text sections keep both features' text. The code and test conflicts go through their owning modules. No contract change.
- 2026-12-04: feature tweak-flow verify fix (tweak unit 3) — review found the stand-alone start's early branch check guessed the slug with a private copy of the slug rule, missing the `-2` suffix for a taken name (a re-started title after a discard was wrongly refused; a real clash wrote the queue commit before refusing). Human chose (1): `LiveTweaks` gains a last parameter `ideas: IdeaReader` (features contract) and computes the slug with `IdeaReader.slug(title, taken)` over every backlog item; the private copy goes; an empty slug is refused before any write; the rounds' start is the head when they open, on the feature branch. cli `wiring.py` passes its `IdeaReader` in the same fix (orchestrator: the build gate type-checks the whole app, so tweak can't pass with the old wiring, and a second module can't be reopened while tweak is in progress). Rejected: dropping the early branch check (went back on the 2026-12-03 decision). No contract change — approved by Nicholas Johnson
- 2026-12-04: feature tweak-flow verify review — human decided (recommended options): (1) a tweak accepted at stage 6 (a feature's verify or the first build's) no longer moves the stage back to 5 and no longer sets done modules to pending: `StatusStore.reopen` at stage 6 sets the module `in_progress` (units holding the files → pending, attempts 1), and each module is rebuilt like a reopened finished unit (`refs.work_branch`: a fix branch once `<prefix>done/<M>` exists, `fixed/<M>/<k>` tag), several modules one after another in build order; a tweak accepted at stage 4 and the stand-alone flow are unchanged. Rejected: keeping "stage back to 5" with a special case in `next` (two ways to reopen a finished module); tweaks at stage 4 only (undoes the 2026-12-03 widening). (2) `open_tweak` is refused while any module is `in_progress` ("finish <M> first"), so tweak accept can't reset a module mid-fix. Also: tweak start uses the slug `Backlog.add` returns (review minor); `/bull:tweak` and the orchestrator's Tweaks paragraph point to **Fixing a finished module** for the rebuild at verify; journey 18 gains a stage-6 accept variant. No contract change (signatures unchanged). status, tweak, plugin_text, journeys — approved by Nicholas Johnson
- 2026-12-07: feature tweak-flow hands-on (scratch fixture app; all three tweak scenarios worked as designed) — human decided (recommended options): (4) fix now: a round refused for non-look files gives the hint "commit memo or brief edits first; undo other changes, or make them in a feature (`bull feature add`)", matching `/bull:tweak`'s advice (tweak unit 3, tweaks.py; no contract change). Later (queued): the skeleton's api gate fails before the first snapshot, together with the fixture stack's "add no tests yet" contradicting skeleton-builder's placeholder tests (both on main before this feature); the outline template lacks the `## Features` section that `/bull:feature` and `/bull:tweak` refer to; `bull gates --journeys` reports "0 tests run" although it runs every journey (already queued as journey-gate-test-count). Dropped: `bull status next` naming `bull gates --all` after a recorded full pass (next follows the stage, and verify's `bull status stage 6` moves it on). The three auto-approved (defensive) tweak cases (2026-12-02) are kept. Approved by Nicholas Johnson
- 2026-12-07: feature park-and-unpark (split off from night-run's discuss) — `bull feature park` sets the active feature aside exactly as it is: uncommitted work (untracked included) stashed as `bull park <slug>`, switch to the trunk, the feature's track (as its branch's status holds it) moved from `feature` to a new committed `parked` field with the branch and stash label, commit `chore: park feature <slug>`; the feature branches untouched. `bull feature unpark` (on a clean trunk, no feature active) moves it back, commits `chore: unpark feature <slug>`, switches to the recorded branch and pops the stash; never merges the trunk in; a missing stash is refused before any change (`--no-stash` brings the feature back without it), one that doesn't apply is kept and reported. One parked feature at a time; while parked, `queue run`/`queue fix`/`feature start`/`feature resume` work as with no feature active. `bull status`, `status next` and the session-start message show it. Settled at the outline: the trunk-with-uncommitted-changes refusal applies when parking from the trunk itself; `--no-stash` added so a lost stash can't trap a parked feature. New journey 19. Contract changes: gitrepo (`Git.operation_in_progress`, `stash_push`, `find_stash`, `stash_pop`), status (`Parked`, `Status.parked`, `park_feature`/`unpark_feature`), features (`ParkResult`, `FeatureParker`). gitrepo, status, features, plugin_text, cli — approved by Nicholas Johnson
- 2026-12-07: feature park-and-unpark, gitrepo coverage triage — `operation_in_progress` raises `GitError` ("unexpected output") when `git rev-parse --git-path` returns a line count other than the markers asked for — auto-approved (defensive)
- 2026-12-07: feature park-and-unpark verify review — human decided (as recommended): fix now: a feature branch's `.bull/status.json` keeps the trunk's `parked` record from when it was cut, and the trunk merge of `bull queue fix` / `bull feature resume` kept the branch's copy, so after an unpark a resumed or fixed feature still showed "feature X is parked"; that merge now takes `parked` from the trunk. mergequeue fix.py only; no contract change — approved by Nicholas Johnson
- 2026-12-07: feature park-and-unpark, mergequeue coverage triage — the trunk-merge `parked` fix-up skips a merged `.bull/status.json` that isn't JSON or isn't a JSON object (written as merged) — auto-approved (defensive)
- 2026-12-07: feature park-and-unpark hands-on (scratch fixture app; every park/unpark scenario worked as specified) — human decided: fix now: (1) `bull feature list` marks the parked feature `active (parked)` (`--json`: `parked`); (3a) unpark checks for an active feature on the trunk before the on-trunk check, so from another feature's branch it names that feature; (3b) `bull status next` with a feature parked and none active also offers `bull feature start`; (3c) park with no active feature but one parked says so. Dropped: (2) the parked branch's backlog is stale after unpark (the merge queue's bookkeeping merge settles it); (4) `bull feature abandon` leaves `.bull/` uncommitted (the plugin commits it). Kept both auto-approved (defensive) cases (gitrepo `operation_in_progress` line count; mergequeue parked fix-up skip). status next_step.py, features park.py and cli.py, cli wiring.py reopened; no contract change — approved by Nicholas Johnson
- 2026-12-08: feature night-run (split off from merge-queue-and-night-run; scope in docs/features/night-run.md, decisions 1–13) — `bull queue schedule on|off` opts an app into one machine-wide launchd job (`night.hour`, user layer); `bull night` (what the job runs, or by hand) takes the opted-in apps one after another (those with `night.after_merge` last) and, per app, works in a fresh git worktree outside the app folder on a branch `night/<date>` from the trunk, which is the trunk inside the worktree through a new `BULL_BASE_BRANCH` settings layer (`environment`): `bull queue run --no-tag`; only when a branch failed, a headless `claude -p /bull:night` session fixes it as a verify fix (`bull night fix|merge|ask|budget`; the active feature's record set aside on the night branch for the fix and restored after), capped by `night.max_fixes` and `night.stop_at`; then the trunk is fast-forwarded to the night branch and the `feature/<slug>/accepted` tags made, unless the trunk moved, or is checked out with changes, or a session is working in the app folder (then nothing is tagged, so the features stay queued and `bull queue run` on the trunk finishes them). Missed nights (started after the stop hour), a usage PAUSE, a held queue lock, a leftover worktree with changes and a failed checkout preparation skip the app and are reported. Morning report per app in `.bull/run/night/` (shown at session start, in `bull status` and `bull apps --json`), machine summary `bull night report`, cleared by `bull night seen`. Settled at the outline: the night branch (git won't check the trunk out in a second worktree, and the night must not commit on the human's checkout); tags wait until the trunk moves; hours are whole hours (`night.hour` 1, `night.stop_at` 6); stacks prepare a fresh checkout with an optional `[gates] prepare` (react_web: `npm ci`; fixture: for the journey; others none); the session's permissions come from copying the app's `.claude/settings.local.json` into the worktree; a queue lock in git's common folder (`bull-queue.lock`, re-entered through `BULL_QUEUE_LOCK`); records under the already-ignored `.bull/run/night/`. New module night; new journey 20. Contract changes: settings (`Layer.ENV`), gitrepo (`Worktree`, `common_dir`, `worktrees`, `worktree_add`, `worktree_remove`), stacks (`GateCommands.prepare`, `StackOps.prepare_checkout`), status (`set_aside_feature`, `restore_feature`), mergequeue (`run(tag=)`, `QueueLock`, `QueueSchedule` and their types), appinit (`AppEntry.night`). gitrepo, settings, stacks, status, mergequeue, night, hooks, claude_code, appinit, plugin_text, cli, stack_fixture, stack_react_web
- 2026-12-08: feature night-run, gitrepo coverage triage — `common_dir` raises `GitError` ("unexpected output") when `git rev-parse --git-common-dir` succeeds but prints nothing — auto-approved (defensive)
- 2026-12-08: feature night-run, stacks unit 3 review — `prepare_checkout` "never raises for a failing step" read to include a step whose program isn't installed (the runner's `ToolMissing`): a not-ok item naming the program, so the night reports a failed preparation instead of stopping; a clarification within the agreed scope (a failed preparation skips the app and is reported), no contract change
- 2026-12-08: feature night-run, mergequeue coverage triage — the queue lock's acquire refuses with "taken and released by another run" (`QueueLockedError`, "try again") when it loses the create race to a run that already released — auto-approved (defensive)
- 2026-12-08: feature night-run, mergequeue coverage triage — an unparseable queue lock file that vanishes before its modification time is read counts as no lock — auto-approved (defensive)
- 2026-12-09: feature night-run, night unit 4 review — the night checks usage on each app's own sample only (`Usage.check()`, no write into the app folder); it no longer looks for a newer sample in other apps. Known gap: an app's own weekly figure can be days old and miss other apps' use (bounded by `night.max_fixes` and a usage-limit error ending the night; merging uses no AI). A temporary fix: the queued feature usage-log (one cross-app record of usage samples) replaces it, and the night will read its usage from that — human decided
- 2026-12-09: feature night-run, night coverage triage — bad input fails cleanly and writes nothing (HOME unset, unreadable plist reinstalled, wrong-typed settings, malformed night.json / seen.json / record / trunk backlog.json / `queue run --json` output, after_merge that can't split or start → exit -1, non-ISO `BULL_NIGHT_STOP`, naive stop time read as local, record without `app` outside `.bull/run/night`, bare summary detail) — auto-approved (defensive)
- 2026-12-09: feature night-run, claude_code unit 4 — claude_code depends on gitrepo (contract only, for the `Git` that `LiveHeadless` takes, as its Construction line already said); clerical fix to the Depends on line, no behavior or contract change
- 2026-12-09: feature night-run, claude_code coverage triage — a headless session that exits 0 with `is_error` false but no result text (missing or not a string) is FINISHED with an empty detail (human)
- 2026-12-09: feature night-run, cli unit 2 review — (1) `bull status --json`'s `night.line` is the latest record's summary whether seen or not: night's `NightReports` gains `summary_line(app) -> str | None` (unseen_line's text without the " — <report>; `bull night seen`" tail; the mock follows), so cli never rebuilds report wording; night reopened (units 1 and 3) for it. Contract change — approved by Nicholas Johnson. (2) A night record that can't be read makes `night` null in `bull status --json`, with a warning on stderr, so a broken morning report never hides the status — approved by Nicholas Johnson. Also (no spec change): main reads the night subcommand from the parsed arguments, not the typed words.
- 2026-12-09: feature night-run, cli unit 2 — the merge guard refused merging feature/night-run/main into the cli branch (no full pass on the base: cli's own coverage of its partial wiring, lines 564, 701-707, 802, fails until cli is built). Instead, night's merged fix files (contract, mock, report.py, their tests, docs/api/night.md and this memo) were copied onto the cli branch with `git checkout feature/night-run/main -- <files>`; they had passed night's full module gates and the after-merge check, and are identical on both branches. One-off guard bypass; bull fix queued as merge-guard-module-branch-deadlock — approved by Nicholas Johnson
- 2026-12-09: feature night-run, stack_react_web unit 3 construction (set by test-writer; spec left open) — `gates.py prepare` with `npm` missing from PATH exits 1 with a fix naming npm (a prepare failure exits 1, unlike preflight's 2); `prepare` given arguments is a usage error (exit 2) like the other no-argument steps; no `package.json` gets no special case (`npm ci` fails and takes the normal exit-1 path). Internal behavior, no contract change.
- 2026-12-09: feature night-run, verify journey 20 — an app that never set `night.after_merge` was skipped ("night.after_merge has no value"): unset means none, as the settings schema's "no default" and "those whose night.after_merge is set" already said; clarifying line added to night's run() spec, night unit 4 (runner.py) reopened. No contract change
- 2026-12-10: feature night-run, verify feature review — (1) blocker: a fix the night session left open (cut off, usage limit, crash) left the human's active feature set aside on the night branch, and the trunk moved without it; the runner now closes an open fix the way `night ask` does, without a question (the feature put back, the slug waiting with "the night session ended mid-fix"), then moves the trunk as usual — human chose this over not moving the trunk (night unit 4). (2) `bull night seen` finds the app root from a subfolder (night unit 5). (3) status's notice source skips only `BullError`/`OSError` (status unit 4). (4) session start and `bull apps` warn on stderr for an unreadable night record, as `bull status` does (hooks unit 3, appinit unit 3). (5) `/bull:status` and `/bull:night` text corrected (other apps' reports come from the session start; usage-check reports UNKNOWN in the worktree) (plugin_text units 4, 10). (6) the night writes git's shared folder, noted as the exception. Queued for later: night-list reader written three times, `night report --json`'s `path` field, and the unset-after_merge message match. Dropped: the queue lock's stale-takeover timing gap (safe as written). No contract change — human decided
- 2026-12-10: feature night-run, night unit 4 review — an open fix whose session record can't be read: the trunk is not moved ("the night session ended mid-fix and its record can't be read"), since the set-aside feature isn't known; follows the human's 2026-12-10 rule that a cut-off fix never costs the active feature. Also: `_requeue` writing the item state into the worktree's backlog.json accepted (minor; `backlog_for` left to the night-run tidy-ups). No contract change
- 2026-12-10: feature night-run, verify review (2) construction — `bull night seen` from a subfolder: night's cli `register` gains `app_root: Callable[[], Path] = Path.cwd` (as mergequeue's `register` has; the default keeps cli type-checking until its own fix), cli.wiring passes `lambda: self._app().root`; night unit 5 fixed first, then cli unit 2. Internal wiring, no contract change
- 2026-12-10: feature night-run, night coverage triage (verify fix) — set-aside feature held with no fix named: restored with `merge`'s `chore: night: restore <slug>` commit, nothing to `waiting` (orchestrator, follows the existing `merge` wording)
- 2026-12-10: feature night-run, night coverage triage (verify fix) — a cut-off slug already merged is left alone; no worktree backlog.json → no requeue, no write; a backlog.json that isn't a backlog → FileFormatError before any write, app SKIPPED — auto-approved (defensive)
- 2026-12-10: feature push-after-merge — human decided: push only after a `bull queue run` or night run that moved the trunk (not at acceptance, not `queue fix`); push the trunk and the `feature/<slug>/accepted` tags the remote lacks (by name: bull's tags are lightweight, so `--follow-tags` would skip them; already-pushed ones come back up to date, which also catches up tags a failed push left behind), never forced, nothing else; setting `push.enabled`, default false (user, app); version bumps and README updates left out, queued as feature automatic-version-and-readme-update. Settled in discussion: remote = the trunk's upstream, else `origin`, else "not pushed: no remote"; non-interactive push (`GIT_TERMINAL_PROMPT=0`, ssh BatchMode) with a 120 s timeout so the night can't hang; a failed push is reported (queue run output and `--json`, night report and unseen line), undoes nothing, and makes `queue run` / `bull night` exit 1. Proposed at the outline: `bull queue push` pushes by hand (retry after a failure; ignores the setting). New journey 21. Contract changes: gitrepo (`PushedRef`, `Git.remotes`, `push_remote`, `push`), mergequeue (`PushOutcome`, `PushResult`, `TrunkPusher`, `QueueRun.push`), night (`NightRecord.push`). gitrepo, settings, mergequeue, night, plugin_text, cli — approved by Nicholas Johnson
- 2026-12-10: feature push-after-merge, outline — build order line for claude_code gains gitrepo, matching its `Depends on:` line since night-run (bookkeeping only, no code change).
- 2026-12-10: feature push-after-merge, gitrepo coverage — auto-approved (defensive): `push` keeps a rejected porcelain ref line that has no parenthesised reason as `rejected`, `detail` = the summary text or "rejected". Reviewer confirmed the five rules.
- 2026-12-10: feature push-after-merge, night build — human decided: the night report writes its "Pushed" line from the record (`render_report` has no pusher or trunk name), in the pusher's wording; the trunk is the pushed name that isn't a `feature/*/accepted` tag, and UP_TO_DATE reads "<remote> already has the trunk and its tags". No contract change (rejected: storing the rendered line or the trunk name in `NightRecord`).
- 2026-12-11: feature push-after-merge hands-on — human decided: (1, 2) fix now: the push is `git push --atomic`, so a rejected ref sends nothing and "the merge and tags stay local" holds; refs rejected only because the atomic push failed are left out of the failure detail; a remote without atomic support fails the push with git's message. (3) fix now: `push_remote` uses `branch.<trunk>.remote` as it is (a URL or an unlisted name too), `origin` only when it is unset. (4) fix now: ssh BatchMode is added only when neither `GIT_SSH_COMMAND`, `GIT_SSH` nor `core.sshCommand` is set. (5) fix now: "1 tag" / "<n> tags"; "the remote" when the result names none; the night report's Pushed line no longer repeats the `bull queue push` hint. (8) fix now: the gates count journey tests from `<results>/journeys/` (python stacks write their junit there; a JOURNEYS run with no count says "journey tests not counted"); this replaces the queued journey-gate-test-count. Dropped: (6) the rare failure paths (`bull queue push` in a night worktree, a settings error during the night, a crash after a merge); (7) a note about older `bull` installs. The auto-approved (defensive) gitrepo case is kept. Fixes run as Fixing a finished module: gitrepo, mergequeue, night, gates, stack_python_cli, then journey 21. No contract change — approved by Nicholas Johnson
- 2026-12-11: feature phone-notifications — human decided: Telegram (not email), one bot and one relay for every registered app, a private group with one forum topic per app, created automatically on an app's first notice; anything that stops and waits for the human notifies (an open question, a pause, an approval wait, a blocked unit, a stage or checkpoint reached, a finished queue or night run), plus permission and choice prompts marked "needs you at the Mac" (replies never answer those prompts; fewer prompts could come later by widening bull's own allowed commands); replies are plain text, `/clear`, `/bull:resume`, `/bull:status`, from the owner only, typed into the app's tmux session only while it is idle, else queued; `/status` in the main thread summarises every app; the relay is started by hand (`bull notify relay`), no login service; the token sits in a per-user 0600 file, not the macOS Keychain, so nothing ties it to the Mac. Design: hooks and the night only add notices to a per-user outbox, and only while a relay runs (so no flood when the human returns, and hooks never touch the network); the relay sends them and polls Telegram outbound-only (`urllib`, no dependency). Claude Code's Remote Control was checked: it drives one session from the Claude app, without per-app topics, bull's reasons or night runs, so it is no replacement; nothing is built for it. New module notify (before night in the build order; the registry and tmux reach it through `AppDirectory`, implemented in cli's wiring); changes in hooks (new unit notices.py), claude_code, night, cli. Contract changes: hooks (`HookKind.NOTIFICATION`, `HookEvent.message`). Journey 22 (new). Removed from Later features.
- 2026-12-12: feature phone-notifications, notify unit 4 review — human decided: only "the bot token was refused" stops the relay; any other `NotifyError` (e.g. "chat not found", a second "message thread not found", a failed answer to a reply) prints one stderr line naming the app and Telegram's reason, the notice is removed from the outbox (not retried) or the answer dropped, and the relay carries on (rejected: any chat error stops the relay, which let one bad notice block it at every start). No contract change.
- 2026-12-12: feature phone-notifications, notify coverage — auto-approved (defensive): the 17 cases listed in notify's Behavior spec "Defensive (auto-approved, coverage triage)" (pid bounds, vanished outbox files, plain-name ids for `remove`, "pid ?", notify.json gone mid-run, setup replacing an unreadable notify.json, malformed setup updates, a non-numeric bot id, an invalid notify.json → FileFormatError, a vanished token file, a failed token write, wrong-shaped or non-JSON Telegram answers, an unreadable error body, an unformable URL). Reviewer confirmed the five rules.
- 2026-12-12: feature phone-notifications, notify coverage — human decided: `Relay`'s `pid_file` becomes a required argument and its `ValueError` guard is removed (cli always passes `<user data dir>/notify/relay.pid`). No contract change (the constructor is internal).
- 2026-12-12: feature phone-notifications, hooks unit 3 — orchestrator: the build gate type-checks the whole package, so unit 3 adds placeholder `StopNotices.stopped`/`at_the_mac` (raising NotImplementedError; unit 4 implements them) and the one `notices=StopNotices(LiveOutbox(...), store, sessions, clock, os.environ)` argument in cli's wiring.py ahead of cli's unit 2, which tests it. No spec or contract change.
- 2026-12-12: feature phone-notifications, hooks unit 4 — orchestrator: `StopNotices` takes the app root as its first argument (`Notice.app`; the stores expose no path and `event.cwd` may be a subfolder); cli's wiring passes `app.root`. Internal construction only; no contract change.
- 2026-12-12: feature phone-notifications, claude_code coverage — auto-approved (defensive): a transcript entry with a non-object `message` or a `content` that is neither string nor list is skipped; a non-object AskUserQuestion question is skipped; too-deeply-nested JSON counts as malformed. Reviewer confirmed the five rules.
- 2026-12-12: feature phone-notifications, claude_code coverage — human decided: the STOP notice's message from the transcript is the last assistant entry that has text; text-less entries (tool use only) are skipped (rejected: strict last entry, which gives an empty detail when a turn ends on a tool call).
- 2026-12-12: feature phone-notifications, cli unit 2 review — auto-approved (defensive): the AppDirectory summary of an app folder that isn't a git repo works out its next step with no branch known, instead of "can't read status". Reviewer confirmed the five rules.
- 2026-12-13: feature phone-notifications, verify — journey 22 found that a held reply typed later got no "sent to <app>" answer; notify's Replies spec now says so explicitly (it was already in journey 22). Review finding: text starting with `-` was read by tmux as options → `send-keys -l --`. No human decision needed (both follow the approved spec).
- 2026-12-13: feature phone-notifications, verify review — human decided: a reply ending in `;` is typed unchanged by passing the final `;` as `\;` (checked against tmux 2026-12-13), not refused. Journey 22 gains a reply case for `-` and `;`.
- 2026-12-13: feature phone-notifications, verify review — human decided: notify.json, the outbox and relay.pid keep the default file permissions (only the token file is 0600); a single-user Mac is assumed.
- 2026-12-13: feature phone-notifications, verify review — human decided: `bull notify setup` shows the proposed owner and group and asks "use these? [y/N]" before writing anything, so whoever writes first in a group can't silently become the owner. Journey 22 answers `y`, and gains a cancel failure path.
- 2026-12-16: feature auto-resume-after-usage-pause (Automatic session restarts) — human decided: bull restarts the orchestrator session from outside, through the app's tmux session: it types `/clear`, then `/bull:resume` once the session is idle, or starts the tmux session detached with `/bull:resume` when none runs. A usage pause schedules this (on by default, `usage.auto_resume`) with a one-shot launchd job 1 minute (`usage.resume_delay_minutes`) after the reset; launchd runs it on wake if the Mac slept; a pause already cleared → nothing; still over a limit → it reschedules itself; no reset time, no tmux or no launchd → nothing scheduled and the pause says so. The orchestrator also hands off at each boundary (after a module's merge, after a fix to a finished module, at each stage's end) and bull restarts the session at once (`session.auto_restart`, on by default; always, no context threshold); without tmux or with the setting off it stops there with today's fresh-session message. The rule that the human starts each stage is removed: the pipeline goes on by itself and stops only for a human decision. Each restart adds a phone notice. Folds in the queued idea automatic-orchestrator-restarts (dropped). Out of scope: context-threshold restarts, sessions not run by bull, timers other than launchd. New module restart (after notify; tmux reaches it through `SessionDriver`, implemented in cli's wiring); changes in settings, status, notify, hooks, appinit, cli, plugin_text. Contract changes: notify (`NoticeKind.RESTARTED`), appinit (`Tmux.current_session`, `Tmux.send_line`, `AppInit.start_detached`). Journeys 3 (changed) and 23 (new).
- 2026-12-17: feature auto-resume-after-usage-pause, build restart unit 3 — spec gaps filled without a human decision (they follow the approved spec): a session busy for 10 minutes clears nothing; a failed re-install in `run` clears the pending restart; a failing job removal after a restart or resume is one stderr line, never a failure; a date outside today shows as `YYYY-MM-DD HH:MM`.
- 2026-12-17: feature auto-resume-after-usage-pause, restart coverage triage — auto-approved (defensive): `HOME` unset or empty → `RestartError` "HOME is not set" before any launchd work; a non-int `usage.resume_delay_minutes` counts as 0.
- 2026-12-17: feature auto-resume-after-usage-pause, build plugin_text unit 4 — no human decision needed (follows the human's explicit argument): `/bull:build <M>` naming one module stops after its tag and reports instead of handing off.
- 2026-12-17: feature auto-resume-after-usage-pause, build appinit unit 2 — human decided: the live `AppInit` takes a `runner: Runner` (keyword-only, passed by wiring) and runs `start_detached`'s `tmux new-session -d …` through it with the app root as working folder; a non-zero exit → `BullError` with tmux's stderr trimmed (stdout when stderr is empty). No contract change (construction is internal); rejected: a `Tmux.start` contract method, a command-function argument.
- 2026-12-17: feature auto-resume-after-usage-pause, cli coverage triage — auto-approved (defensive): `bull restart run --app <path>` at a folder that is no bull app, or at a stack repo, is refused with a `BullError` before anything is built.
- 2026-12-17: feature auto-resume-after-usage-pause, verify review — human decided (5 minor findings, all fixed now): (1) a USAGE restart that finds the session busy for 10 minutes removes the job and the pending restart and sends "restart failed: the session stayed busy for 10 minutes; resume by hand with `/bull:resume`" (exit 1), replacing "clears nothing" for USAGE (the job's Month/Day calendar entry would otherwise fire a year later); a BOUNDARY one still clears nothing; (2) `on_stop` starts a pending BOUNDARY restart only when the stopping session runs inside the app's tmux session (`SessionDriver.inside`; the session name is per app, so this is the session-name check); (3) only `bull status pause "usage"` calls `after_pause`; (4) wiring's `bull_argv` falls back to `[sys.executable, "-m", "bull"]` when `sys.argv[0]` isn't an executable script; (5) store.py's clear turns an `OSError` into one stderr line. Units reopened: restart 2 and 3, status 4, cli 2. No contract change. — approved by Nicholas Johnson
- 2026-12-17: feature auto-resume-after-usage-pause, verify review follow-up — no human decision needed (follows decision (3) above): the orchestrator's golden rule 8 and commands/build.md's usage pause run `bull status pause "usage"` (they said `"<reason>"`, so an orchestrator's own wording would schedule no restart). plugin_text units 2 and 4 reopened; no contract change.
- 2026-12-19: feature relay-waits-out-telegram-rate-limits — human decided: a 429 from Telegram becomes `NotifyRateLimited` (a `NotifyUnreachable` with `retry_after`); the relay waits the seconds Telegram gives, prints one line and carries on, keeping the notice and the reply. Rejected (out of scope): retrying any other refused poll (it still stops the relay); rate limits in `bull notify setup`. — approved by Nicholas Johnson
- 2026-12-24: feature relay-waits-out-telegram-rate-limits, verify hands-on — human decided (review minors): (1) the relay's rate-limit wait is capped at 300 s, and its line shows the capped wait (a longer `retry_after` would leave the relay silent too long); (2) no `fix` hint on `NotifyRateLimited`: dropped (the message already says what to do); (3) relay.py's `step` docstring rewrapped; (4) setup's final send failing after the config is written: queued as a feature. notify unit 4 reopened; no contract change. — approved by Nicholas Johnson
- 2026-12-24: feature bull-open-starts-the-telegram-relay — human decided: when phone notifications are set up and no relay runs, `bull open` (plain, `--tmux` and `--print-command`, the GUI's path) starts `bull notify relay` detached (new session, through an intermediate process so it is never Claude Code's child), output appended to `<user data dir>/notify/relay.log`, and says so on stderr; a failed start is a warning and the open carries on. New `bull notify stop` (SIGTERM; the relay outlives the session). No opt-out setting. A relay that died shows in `bull notify status` (`last_log`); the next `bull open` starts it again; no session-start warning. Contract change in notify (`RelayControl`); changes in notify cli.py and new unit background.py, appinit cli.py, cli wiring.py and help.py. New journey 24. Auto-start from the night run or `bull init` is out of scope — approved by Nicholas Johnson
- 2026-12-24: feature bull-open-starts-the-telegram-relay, notify build — orchestrator construction choices (no contract change): unit 6 (background.py) built before unit 5 (cli.py builds on it); `notify_cli.register`'s `bull_argv` defaults to `[sys.executable, "-m", "bull"]` so the cli wiring type-checks until its own unit passes the real one.
- 2026-12-24: feature bull-open-starts-the-telegram-relay, notify coverage triage — auto-approved (defensive): in background.py, the relay gone at SIGTERM → stop returns its pid; SIGTERM refused → `NotifyError` "the relay (pid <n>) can't be stopped: <reason>", fix "kill <n>"; relay.pid unreadable or not plain digits after the liveness check → no live pid; a liveness probe refused for permission counts as alive. Missed (tested from the spec): a spawn OSError.
- 2026-12-24: feature bull-open-starts-the-telegram-relay, verify — human decided: `last_log_line` (and so `bull notify status`'s `last_log`) skips fix lines (`fix:` after stripping), so a relay stopped by a refused token shows "bull: the bot token was refused", as journey 24 expects. notify unit 6 (background.py) reopened; no contract change — approved by Nicholas Johnson
- 2026-12-24: feature bull-open-starts-the-telegram-relay, verify hands-on — human decided (review minors): (1) fix now: the "didn't start" error names relay.log's last line that isn't a fix line (the cause), as `last_log_line` does; notify unit 6 reopened. (2) dropped: relay.log rolls over only at a relay start. (3) dropped: two opens at once can both say "started" (a second relay is always refused). The four auto-approved (defensive) cases in background.py are kept — approved by Nicholas Johnson
