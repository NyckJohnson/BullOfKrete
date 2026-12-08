"""Journey 18: a tweak (feature tweak-flow)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tests.journey.conftest import (
    BullRunner,
    bull_ok,
    commit_all,
    git,
    git_out,
    tag_checkpoint,
    write_files,
)

BOARD_MEMO = """# Board outline

## Purpose
A tiny board for the journeys.

## User journeys
1. **Show** - show the count on the board.

## Build order
1. counter (depends on: none)
2. display (depends on: counter)

## Modules

### counter
- Purpose: counts up.
- Depends on: none
- Files: Contracts/counter.fx, counter.fx
- Behavior spec:
  - increments by one
- Reference tests: none
- Contract: pending

### display
- Purpose: shows the count on a board.
- Depends on: counter
- Files: Contracts/display.fx, display.fx | Views/board.fx
- Behavior spec:
  - renders the count
  - the board view lays out the title and margin
- Reference tests: none
- Contract: pending

## Decisions log
"""

COUNTER_SRC = "src/Modules/counter/counter.fx"
BOARD = "src/Modules/display/Views/board.fx"
LEGEND = "src/Modules/display/Views/legend.fx"
BOARD_V0 = "# board view\ntitle: plain\nmargin: 1\n"
BOARD_V1 = "# board view\ntitle: bold\nmargin: 1\n"
BOARD_V2 = "# board view\ntitle: bold\nmargin: 3\n"

SKELETON: dict[str, str] = {
    "src/Modules/counter/Contracts/counter.fx": (
        "# counter contract\npub Counter\npub increment\nfield value: integer\n"
    ),
    COUNTER_SRC: "# counter\non increment: value = value + 1\n",
    "tests/counter/counter.test": (
        "# counter behaviors\npass increments\ncovers src/Modules/counter/counter.fx:2\n"
        "covers src/Modules/counter/Contracts/counter.fx:2-4\n"
    ),
    "src/Modules/display/Contracts/display.fx": (
        "# display contract\npub Display\npub render\n"
    ),
    "src/Modules/display/display.fx": "# display\non render: show value\n",
    BOARD: BOARD_V0,
    "tests/display/display.test": (
        "# display behaviors\npass renders\ncovers src/Modules/display/display.fx:2\n"
        "covers src/Modules/display/Contracts/display.fx:2-3\n"
    ),
    "tests/display/board.test": (
        "# board behaviors\npass lays_out_board\n"
        "covers src/Modules/display/Views/board.fx:2-3\n"
    ),
    "tests/journey/board.test": "pass journey_smoke\n",
}


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _tweak_status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "tweak", "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _backlog(app: Path) -> dict[str, dict[str, Any]]:
    loaded = json.loads((app / ".bull/backlog.json").read_text())
    return {item["slug"]: item for item in loaded["items"]}


def _branch(app: Path, env: Mapping[str, str]) -> str:
    return git_out(app, env, "branch", "--show-current")


def _commit_messages(app: Path, env: Mapping[str, str]) -> list[str]:
    return git_out(app, env, "log", "--format=%s").splitlines()


def _units(bull: BullRunner, app: Path) -> dict[str, dict[int, str]]:
    """Each module's unit states, ``{module: {unit number: state}}``."""
    return {
        m["name"]: {u["number"]: u["state"] for u in m["units"]}
        for m in _status(bull, app)["modules"]
    }


def _build_module(
    bull: BullRunner,
    app: Path,
    env: Mapping[str, str],
    module: str,
    units: list[int],
    work: Mapping[int, Mapping[str, str]],
    *,
    base: str,
    branch: str,
) -> None:
    """Play Stage 5 for ``module``: tests, code, fast gates, review, full gates, merge, tag."""
    git(app, env, "switch", "-c", branch, base)
    bull_ok(bull, "status", "module", module, "in_progress", cwd=app)
    for unit in units:
        files = work[unit]
        bull_ok(bull, "status", "unit", module, str(unit), "tests", cwd=app)
        write_files(app, {k: v for k, v in files.items() if k.startswith("tests/")})
        commit_all(app, env, f"test({module}): unit {unit} tests")
        write_files(app, {k: v for k, v in files.items() if k.startswith("src/")})
        bull_ok(bull, "gates", module, "--fast", cwd=app)
        bull_ok(bull, "status", "unit", module, str(unit), "code", cwd=app)
        bull_ok(bull, "status", "unit", module, str(unit), "done", cwd=app)
        commit_all(app, env, f"feat({module}): unit {unit}")
    bull_ok(bull, "gates", module, cwd=app)
    git(app, env, "switch", base)
    git(app, env, "merge", "--no-ff", "-m", f"Merge {branch}", branch)
    bull_ok(bull, "gates", "--after-merge", branch, cwd=app)
    bull_ok(bull, "api", module, "--write", cwd=app)
    bull_ok(bull, "status", "module", module, "done", cwd=app)
    commit_all(app, env, f"chore: {module} done")


def _new_board_app(
    bull: BullRunner,
    tmp_path: Path,
    env: Mapping[str, str],
    *,
    stack: str = "fixture",
    accepted: bool = True,
    verify_only: bool = False,
) -> Path:
    """A board app (modules counter and display) up to ``app-accepted``, or up to stage 4.

    ``accepted=False`` stops at the prototype stage (4) with the skeleton committed and every
    unit pending: the first build, before anything is built. ``verify_only=True`` builds
    everything and stops at stage 6 without the ``app-accepted`` checkpoint: the first build's verify.
    """
    app = tmp_path / "board"
    bull_ok(bull, "init", str(app), cwd=tmp_path)
    bull_ok(bull, "stack", "select", stack, cwd=app)
    bull_ok(bull, "status", "stage", "1", cwd=app)
    bull_ok(bull, "status", "stage", "2", cwd=app)
    write_files(app, {"docs/outline.md": BOARD_MEMO})
    commit_all(app, env, "docs: outline memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    bull_ok(bull, "status", "init-modules", cwd=app)
    write_files(app, {"fixture.toml": ""})
    bull_ok(bull, "stack", "check", cwd=app)
    bull_ok(bull, "status", "checkpoint", "setup", cwd=app)
    bull_ok(bull, "status", "stage", "3", cwd=app)
    write_files(app, SKELETON)
    for module in ("counter", "display"):
        bull_ok(bull, "api", module, "--write", cwd=app)
    commit_all(app, env, "chore: skeleton")
    bull_ok(bull, "gates", "--all", cwd=app)
    bull_ok(bull, "status", "checkpoint", "skeleton", cwd=app)
    bull_ok(bull, "status", "stage", "4", cwd=app)
    commit_all(app, env, "chore: prototype")
    if not accepted:
        return app

    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, "chore: ui approved")
    _build_module(
        bull,
        app,
        env,
        "counter",
        [1],
        {1: SKELETON},
        base="main",
        branch="module/counter",
    )
    tag_checkpoint(bull, app, env, "done/counter")
    display_work = {
        1: {
            "tests/display/display.test": SKELETON["tests/display/display.test"],
            "src/Modules/display/display.fx": SKELETON[
                "src/Modules/display/display.fx"
            ],
        },
        2: {
            "tests/display/board.test": SKELETON["tests/display/board.test"],
            BOARD: BOARD_V0,
        },
    }
    _build_module(
        bull,
        app,
        env,
        "display",
        [1, 2],
        display_work,
        base="main",
        branch="module/display",
    )
    tag_checkpoint(bull, app, env, "done/display")
    bull_ok(bull, "gates", "--all", cwd=app)
    bull_ok(bull, "status", "stage", "6", cwd=app)
    if verify_only:
        commit_all(app, env, "chore: verify")
        return app
    bull_ok(bull, "status", "checkpoint", "app-accepted", cwd=app)
    commit_all(app, env, "chore: app accepted")
    tag_checkpoint(bull, app, env, "app-accepted")
    return app


def test_a_tweak_runs_rounds_then_goes_through_stage_five_and_the_merge_queue(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    assert _units(bull, app)["display"] == {1: "done", 2: "done"}

    # Start: a tweak item becomes the active feature at stage 4.
    bull_ok(bull, "tweak", "start", "Bolder board", cwd=app)
    assert _branch(app, env) == "feature/bolder-board/main"
    assert _backlog(app)["bolder-board"]["tweak"] is True
    started = _status(bull, app)
    assert started["feature"]["slug"] == "bolder-board"
    assert started["feature"]["stage"] == 4
    assert {"outline-approved", "setup", "skeleton"} <= set(
        started["feature"]["checkpoints"]
    )
    opened = _tweak_status(bull, app)
    assert opened["open"] is True
    assert opened["slug"] == "bolder-board"
    assert opened["standalone"] is True
    assert opened["rounds"] == []
    assert opened["touched"] == []
    assert git_out(app, env, "status", "--porcelain") == ""

    # Round 1 and round 2, one commit each.
    before_rounds = len(_commit_messages(app, env))
    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    round_one_sha = git_out(app, env, "rev-parse", "HEAD")
    write_files(app, {BOARD: BOARD_V2})
    bull_ok(bull, "tweak", "round", "wider margins", cwd=app)
    round_two_sha = git_out(app, env, "rev-parse", "HEAD")
    assert len(_commit_messages(app, env)) == before_rounds + 2
    two = _tweak_status(bull, app)
    assert [r["what"] for r in two["rounds"]] == ["bold title", "wider margins"]
    assert two["touched"] == [BOARD]
    assert (app / BOARD).read_text() == BOARD_V2

    # Undo puts round 1's board back in a new commit; both round commits stay in the history.
    bull_ok(bull, "tweak", "undo", cwd=app)
    assert (app / BOARD).read_text() == BOARD_V1
    assert len(_commit_messages(app, env)) == before_rounds + 3
    assert git_out(app, env, "rev-parse", "HEAD") not in (round_one_sha, round_two_sha)
    git(app, env, "merge-base", "--is-ancestor", round_one_sha, "HEAD")
    git(app, env, "merge-base", "--is-ancestor", round_two_sha, "HEAD")
    after_undo = _tweak_status(bull, app)
    assert [r["what"] for r in after_undo["rounds"]] == ["bold title"]

    # The hook: a logic file is refused, a look file is allowed.
    def edit_event(path: str) -> str:
        return json.dumps(
            {
                "cwd": str(app),
                "hook_event_name": "PreToolUse",
                "tool_name": "Edit",
                "tool_input": {"file_path": str(app / path)},
                "agent_type": "bull:screen-builder",
            }
        )

    blocked = bull("hook", "before-edit", cwd=app, stdin=edit_event(COUNTER_SRC))
    assert blocked.returncode == 2
    assert "a tweak edits only view and style files" in blocked.stdout + blocked.stderr
    allowed = bull("hook", "before-edit", cwd=app, stdin=edit_event(BOARD))
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr

    # Accept: the display unit holding the board reopens; the memo gains a Changes line.
    accepted = bull_ok(bull, "tweak", "accept", cwd=app)
    assert "Views/board.fx" in accepted.stdout
    assert _units(bull, app)["display"][2] != "done"
    assert _units(bull, app)["display"][1] == "done"
    assert _units(bull, app)["counter"] == {1: "done"}
    memo = (app / "docs/outline.md").read_text()
    assert "- Changes (bolder-board): Views/board.fx" in memo
    after = _status(bull, app)
    assert after["feature"]["stage"] == 5
    assert "ui-approved" in after["feature"]["checkpoints"]
    assert _tweak_status(bull, app)["open"] is False
    assert git_out(app, env, "status", "--porcelain") == ""
    nxt = bull_ok(bull, "status", "next", cwd=app).stdout
    assert "display" in nxt

    # Stage 5 for display: tests, code, gates, merge, tag.
    module_branch = bull_ok(
        bull, "status", "ref", "module", "display", cwd=app
    ).stdout.strip()
    _build_module(
        bull,
        app,
        env,
        "display",
        [2],
        {
            2: {
                "tests/display/board.test": (
                    SKELETON["tests/display/board.test"] + "pass bolder_title\n"
                ),
            }
        },
        base="feature/bolder-board/main",
        branch=module_branch,
    )
    tag_checkpoint(bull, app, env, "done/display")
    assert _units(bull, app)["display"] == {1: "done", 2: "done"}

    # Stage 6: the journeys, the accepted checkpoint, and the merge queue.
    bull_ok(bull, "gates", "--journeys", cwd=app)
    bull_ok(bull, "status", "stage", "6", cwd=app)
    bull_ok(bull, "status", "checkpoint", "accepted", cwd=app)
    commit_all(app, env, "chore: bolder-board verified")
    bull_ok(bull, "feature", "accept", cwd=app)
    assert _branch(app, env) == "main"
    assert (app / BOARD).read_text() == BOARD_V0
    assert _backlog(app)["bolder-board"]["state"] == "accepted"

    ran = bull_ok(bull, "queue", "run", cwd=app)
    assert "bolder-board" in ran.stdout
    assert _branch(app, env) == "main"
    assert (app / BOARD).read_text() == BOARD_V1
    assert _backlog(app)["bolder-board"]["state"] == "merged"
    listed = bull_ok(bull, "feature", "list", cwd=app).stdout
    assert "bolder-board" in listed
    assert "merged" in listed


def _refused(
    bull: BullRunner, app: Path, *args: str
) -> subprocess.CompletedProcess[str]:
    done = bull(*args, cwd=app)
    assert done.returncode == 1, f"bull {' '.join(args)}: {done.stdout}{done.stderr}"
    assert done.stdout == ""
    return done


def _feature_at_stage_four(bull: BullRunner, app: Path, env: Mapping[str, str]) -> str:
    """Start an ordinary feature on the board app and bring it to its prototype stage (4)."""
    before = set(_backlog(app))
    bull_ok(bull, "feature", "add", "Sound effects: beep when counting", cwd=app)
    (slug,) = set(_backlog(app)) - before
    commit_all(app, env, f"chore: queue {slug}")
    bull_ok(bull, "feature", "start", slug, cwd=app)
    bull_ok(bull, "status", "stage", "2", cwd=app)
    memo_path = app / "docs/outline.md"
    memo = memo_path.read_text()
    spot = memo.index("- Reference tests:", memo.index("### counter"))
    memo = memo[:spot] + f"- Changes ({slug}): counter.fx\n" + memo[spot:]
    memo = memo.replace(
        "## Decisions log",
        f"## Features\n- {slug}: a beep\n\n## Decisions log",
    )
    memo_path.write_text(memo, encoding="utf-8")
    commit_all(app, env, f"docs: {slug} memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    bull_ok(bull, "feature", "plan", cwd=app)
    commit_all(app, env, f"chore: plan {slug}")
    bull_ok(bull, "status", "checkpoint", "setup", cwd=app)
    bull_ok(bull, "status", "stage", "3", cwd=app)
    bull_ok(bull, "status", "checkpoint", "skeleton", cwd=app)
    bull_ok(bull, "status", "stage", "4", cwd=app)
    commit_all(app, env, f"chore: {slug} prototype")
    assert _branch(app, env) == f"feature/{slug}/main"
    return slug


def test_a_stack_without_look_files_cannot_be_tweaked(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env, stack="fixture_service")
    head = git_out(app, env, "rev-parse", "HEAD")
    backlog_before = (app / ".bull/backlog.json").read_text()

    refused = _refused(bull, app, "tweak", "start", "x")
    assert "fixture_service" in refused.stderr

    assert git_out(app, env, "status", "--porcelain") == ""
    assert git_out(app, env, "rev-parse", "HEAD") == head
    assert _branch(app, env) == "main"
    assert (app / ".bull/backlog.json").read_text() == backlog_before
    assert not (app / "docs/features").exists() or not list(
        (app / "docs/features").glob("x*")
    )
    assert _status(bull, app)["feature"] is None
    assert _status(bull, app)["tweak"] is None


def test_a_stand_alone_tweak_is_refused_while_a_feature_is_active(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    slug = _feature_at_stage_four(bull, app, env)
    head = git_out(app, env, "rev-parse", "HEAD")

    titled = _refused(bull, app, "tweak", "start", "x")
    assert "a feature is active" in titled.stderr
    assert slug in titled.stderr
    assert git_out(app, env, "rev-parse", "HEAD") == head
    assert git_out(app, env, "status", "--porcelain") == ""
    assert "x" not in _backlog(app)

    # Without a title it is refused at that feature's stage 5.
    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, f"chore: {slug} stage 5")
    untitled = _refused(bull, app, "tweak", "start")
    assert "prototype stage (4)" in untitled.stderr
    assert _status(bull, app)["tweak"] is None
    assert git_out(app, env, "status", "--porcelain") == ""


def test_a_tweak_round_with_a_new_view_file_cannot_be_accepted_until_the_memo_lists_it(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    bull_ok(bull, "tweak", "start", "Bolder board", cwd=app)
    write_files(app, {BOARD: BOARD_V1, LEGEND: "# legend view\nkey: count\n"})
    bull_ok(bull, "tweak", "round", "bold title and a legend", cwd=app)
    head = git_out(app, env, "rev-parse", "HEAD")
    memo_before = (app / "docs/outline.md").read_text()
    units_before = _units(bull, app)

    refused = _refused(bull, app, "tweak", "accept")
    assert "Views/legend.fx" in refused.stderr
    assert "list it in a new unit of display in docs/outline.md" in refused.stderr
    assert git_out(app, env, "rev-parse", "HEAD") == head
    assert (app / "docs/outline.md").read_text() == memo_before
    assert _units(bull, app) == units_before
    assert _tweak_status(bull, app)["open"] is True

    # The memo gains the new view as a unit of display; the feature plan adds it.
    memo = memo_before.replace(
        "display.fx | Views/board.fx\n",
        "display.fx | Views/board.fx | Views/legend.fx\n",
    )
    assert memo != memo_before
    (app / "docs/outline.md").write_text(memo, encoding="utf-8")
    commit_all(app, env, "docs: list the legend view")
    bull_ok(bull, "feature", "plan", cwd=app)
    commit_all(app, env, "chore: plan the legend view")

    accepted = bull_ok(bull, "tweak", "accept", cwd=app)
    assert "Views/legend.fx" in accepted.stdout
    assert "Views/board.fx" in accepted.stdout
    units = _units(bull, app)["display"]
    assert units[1] == "done"
    assert units[2] != "done"
    assert units[3] != "done"
    assert (
        "- Changes (bolder-board): Views/board.fx, Views/legend.fx"
        in (app / "docs/outline.md").read_text()
    )
    assert _status(bull, app)["feature"]["stage"] == 5
    assert _tweak_status(bull, app)["open"] is False


def test_discarding_a_stand_alone_tweak_puts_the_look_files_back_and_abandons_it(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    main_before = git_out(app, env, "rev-parse", "main")
    bull_ok(bull, "tweak", "start", "Bolder board", cwd=app)
    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    write_files(app, {BOARD: BOARD_V2, LEGEND: "# legend view\nkey: count\n"})
    bull_ok(bull, "tweak", "round", "wider margins and a legend", cwd=app)

    bull_ok(bull, "tweak", "discard", cwd=app)

    # Every look file is back as at the start on the feature branch ...
    branch = "feature/bolder-board/main"
    assert git_out(app, env, "show", f"{branch}:{BOARD}") + "\n" == BOARD_V0
    assert (
        git(app, env, "cat-file", "-e", f"{branch}:{LEGEND}", check=False).returncode
        != 0
    )
    # ... the feature is abandoned, and main holds no tweak work.
    assert _branch(app, env) == "main"
    assert _backlog(app)["bolder-board"]["state"] == "abandoned"
    status = _status(bull, app)
    assert status["feature"] is None
    assert status["tweak"] is None
    assert (app / BOARD).read_text() == BOARD_V0
    assert not (app / LEGEND).exists()
    changed = git_out(app, env, "diff", "--name-only", main_before, "main").splitlines()
    assert not [path for path in changed if path.startswith(("src/", "tests/"))]
    assert git_out(app, env, "status", "--porcelain") == ""


def test_a_tweak_inside_a_feature_at_its_prototype_stage_reopens_units_and_stays_at_stage_four(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    slug = _feature_at_stage_four(bull, app, env)
    branch = f"feature/{slug}/main"

    bull_ok(bull, "tweak", "start", cwd=app)
    assert _branch(app, env) == branch
    opened = _tweak_status(bull, app)
    assert opened["open"] is True
    assert opened["slug"] == slug
    assert opened["standalone"] is False
    assert opened["rounds"] == []
    assert not (app / "docs/features/x.md").exists()

    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    assert [r["what"] for r in _tweak_status(bull, app)["rounds"]] == ["bold title"]

    accepted = bull_ok(bull, "tweak", "accept", cwd=app)
    assert "Views/board.fx" in accepted.stdout
    units = _units(bull, app)
    assert units["display"][1] == "done"
    assert units["display"][2] != "done"
    assert (
        f"- Changes ({slug}): Views/board.fx" in (app / "docs/outline.md").read_text()
    )
    after = _status(bull, app)
    assert after["feature"]["slug"] == slug
    assert after["feature"]["stage"] == 4
    assert "ui-approved" not in after["feature"]["checkpoints"]
    assert after["tweak"] is None
    assert _branch(app, env) == branch
    assert git_out(app, env, "status", "--porcelain") == ""


def test_a_tweak_in_the_first_build_runs_on_the_trunk_and_writes_no_changes_line(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env, accepted=False)
    assert _status(bull, app)["stage"] == 4
    memo_before = (app / "docs/outline.md").read_text()

    # A title is refused: a stand-alone tweak needs an accepted app.
    head = git_out(app, env, "rev-parse", "HEAD")
    refused = _refused(bull, app, "tweak", "start", "x")
    assert "a stand-alone tweak needs an accepted app" in refused.stderr
    assert git_out(app, env, "rev-parse", "HEAD") == head
    assert git_out(app, env, "status", "--porcelain") == ""
    assert _status(bull, app)["tweak"] is None

    # Without a title, rounds open on main.
    bull_ok(bull, "tweak", "start", cwd=app)
    assert _branch(app, env) == "main"
    opened = _tweak_status(bull, app)
    assert opened["open"] is True
    assert opened["slug"] is None
    assert opened["standalone"] is False
    assert opened["rounds"] == []

    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    assert _commit_messages(app, env)[0] == "tweak: bold title"
    assert (app / BOARD).read_text() == BOARD_V1

    bull_ok(bull, "tweak", "accept", cwd=app)
    assert (app / "docs/outline.md").read_text() == memo_before
    assert "Changes (" not in (app / "docs/outline.md").read_text()
    status = _status(bull, app)
    assert status["stage"] == 4
    assert status["tweak"] is None
    assert status["feature"] is None
    assert _units(bull, app)["display"] == {1: "pending", 2: "pending"}
    assert _branch(app, env) == "main"
    assert (app / BOARD).read_text() == BOARD_V1
    assert git_out(app, env, "status", "--porcelain") == ""

    # Moved to stage 5, a tweak is refused.
    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, "chore: ui approved")
    late = _refused(bull, app, "tweak", "start")
    assert "tweaks run at the prototype stage (4) or verify (6)" in late.stderr
    assert _status(bull, app)["tweak"] is None


def _app_at_verify_with_a_tweak_accepted(
    bull: BullRunner, tmp_path: Path, env: Mapping[str, str]
) -> Path:
    """A first-build app at stage 6 (``display`` done), after a tweak of ``board.fx`` was accepted."""
    app = _new_board_app(bull, tmp_path, env, verify_only=True)
    status = _status(bull, app)
    assert status["stage"] == 6
    bull_ok(bull, "tweak", "start", cwd=app)
    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    bull_ok(bull, "tweak", "accept", cwd=app)
    return app


def test_a_tweak_at_verify_reopens_the_unit_as_a_fix_and_keeps_stage_six(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env, verify_only=True)
    assert _status(bull, app)["stage"] == 6
    assert _units(bull, app)["display"] == {1: "done", 2: "done"}

    bull_ok(bull, "tweak", "start", cwd=app)
    assert _branch(app, env) == "main"
    write_files(app, {BOARD: BOARD_V1})
    bull_ok(bull, "tweak", "round", "bold title", cwd=app)
    accepted = bull_ok(bull, "tweak", "accept", cwd=app)
    assert "Views/board.fx" in accepted.stdout

    status = _status(bull, app)
    assert status["stage"] == 6
    assert status["tweak"] is None
    modules = {m["name"]: m["state"] for m in status["modules"]}
    assert modules["display"] == "in_progress"
    assert modules["counter"] == "done"
    assert _units(bull, app)["display"] == {1: "done", 2: "pending"}
    assert (app / BOARD).read_text() == BOARD_V1
    assert "Changes (" not in (app / "docs/outline.md").read_text()
    assert git_out(app, env, "status", "--porcelain") == ""

    nxt = bull_ok(bull, "status", "next", cwd=app).stdout
    assert "create fix/display/1 from main, then" in nxt
    assert "test-writer" in nxt

    # Play the fix on its branch, as for any reopened finished unit.
    fix_branch = bull_ok(
        bull, "status", "ref", "fix", "display", cwd=app
    ).stdout.strip()
    assert fix_branch == "fix/display/1"
    git(app, env, "switch", "-c", fix_branch, "main")
    bull_ok(bull, "status", "unit", "display", "2", "tests", cwd=app)
    write_files(
        app,
        {
            "tests/display/board.test": SKELETON["tests/display/board.test"]
            + "pass bolder_title\n"
        },
    )
    commit_all(app, env, "test(display): unit 2 tests")
    assert "code-writer" in bull_ok(bull, "status", "next", cwd=app).stdout
    bull_ok(bull, "gates", "display", "--fast", cwd=app)
    bull_ok(bull, "status", "unit", "display", "2", "code", cwd=app)
    bull_ok(bull, "status", "unit", "display", "2", "done", cwd=app)
    commit_all(app, env, "feat(display): unit 2")
    bull_ok(bull, "gates", "display", cwd=app)
    git(app, env, "switch", "main")
    git(app, env, "merge", "--no-ff", "-m", f"Merge {fix_branch}", fix_branch)
    bull_ok(bull, "gates", "--after-merge", fix_branch, cwd=app)
    bull_ok(bull, "status", "module", "display", "done", cwd=app)
    commit_all(app, env, "chore: display fixed")
    fixed_tag = bull_ok(
        bull, "status", "ref", "tag", "fixed/display/1", cwd=app
    ).stdout.strip()
    assert fixed_tag == "fixed/display/1"
    git(app, env, "tag", fixed_tag)

    assert bull_ok(bull, "status", "next", cwd=app).stdout.strip() == "run /bull:verify"
    final = _status(bull, app)
    assert final["stage"] == 6
    assert {m["name"]: m["state"] for m in final["modules"]}["display"] == "done"
    assert _units(bull, app)["display"] == {1: "done", 2: "done"}
    assert fixed_tag in bull_ok(bull, "status", "tags", cwd=app).stdout.split()
    assert (app / BOARD).read_text() == BOARD_V1


def test_a_tweak_cannot_start_while_a_module_is_in_progress(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app_at_verify_with_a_tweak_accepted(bull, tmp_path, env)
    commit_all(app, env, "chore: tweak accepted")
    assert _units(bull, app)["display"][2] == "pending"
    head = git_out(app, env, "rev-parse", "HEAD")
    status_before = (app / ".bull/status.json").read_text()

    refused = _refused(bull, app, "tweak", "start")
    assert "finish display first" in refused.stderr

    assert (app / ".bull/status.json").read_text() == status_before
    assert git_out(app, env, "rev-parse", "HEAD") == head
    assert git_out(app, env, "status", "--porcelain") == ""
    assert _branch(app, env) == "main"
    assert _status(bull, app)["tweak"] is None
