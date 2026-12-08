"""Journey 19: park and unpark a feature (feature park-and-unpark)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tests.journey.conftest import (
    BullRunner,
    bull_ok,
    commit_all,
    git,
    git_out,
    new_accepted_tally_app,
    write_files,
)
from tests.journey.test_j15_merge_queue import RESET_BUTTON, _build_feature, _mark_memo
from tests.journey.test_j18_tweak import _feature_at_stage_four, _new_board_app

IDEAS = """# Ideas

## Big font
Show the counter in a big font.

## Big font 2
A bigger big font.

## Dark mode
Show the counter on a dark background.
"""

SLUG = "dark-mode"
FEATURE_MAIN = "feature/dark-mode/main"
BRANCH = "feature/dark-mode/module/Counter"
LABEL = "bull park dark-mode"
COUNTER = "src/Modules/Counter/counter.fx"
SCRATCH = "wip-notes.txt"
EDITED = "\n# half-done edit\n"
SCRATCH_TEXT = "scratch thoughts\n"


def _status_file(app: Path) -> dict[str, Any]:
    loaded = json.loads((app / ".bull/status.json").read_text())
    assert isinstance(loaded, dict)
    return loaded


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _branch(app: Path, env: Mapping[str, str]) -> str:
    return git_out(app, env, "branch", "--show-current")


def _stashes(app: Path, env: Mapping[str, str]) -> str:
    return git_out(app, env, "stash", "list")


def _feature_refs(app: Path, env: Mapping[str, str]) -> str:
    return git_out(
        app,
        env,
        "for-each-ref",
        "--format=%(refname) %(objectname)",
        "refs/heads/feature/",
    )


def _new_app(bull: BullRunner, tmp_path: Path, env: Mapping[str, str]) -> Path:
    app = new_accepted_tally_app(bull, tmp_path, env)
    ideas = tmp_path / "ideas.md"
    ideas.write_text(IDEAS, encoding="utf-8")
    bull_ok(bull, "feature", "import", str(ideas), cwd=app)
    commit_all(app, env, "chore: queue ideas")
    return app


def _dark_mode_at_stage_5(
    bull: BullRunner, app: Path, env: Mapping[str, str], *, dirty: bool = True
) -> None:
    """Start ``dark-mode``, take it to stage 5 on its Counter module branch, leave work undone.

    With ``dirty`` an edited tracked file and a new untracked file are left uncommitted.
    """
    bull_ok(bull, "feature", "start", SLUG, cwd=app)
    bull_ok(bull, "status", "stage", "2", cwd=app)
    memo_path = app / "docs/outline.md"
    memo_path.write_text(
        _mark_memo(memo_path.read_text(), "Counter", SLUG, "counter.fx"),
        encoding="utf-8",
    )
    commit_all(app, env, f"docs: {SLUG} memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    bull_ok(bull, "feature", "plan", cwd=app)
    commit_all(app, env, f"chore: plan {SLUG}")
    bull_ok(bull, "status", "checkpoint", "setup", cwd=app)
    bull_ok(bull, "status", "stage", "3", cwd=app)
    bull_ok(bull, "status", "checkpoint", "skeleton", cwd=app)
    bull_ok(bull, "status", "stage", "4", cwd=app)
    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, f"chore: {SLUG} skeleton")
    named = bull_ok(bull, "status", "ref", "module", "Counter", cwd=app).stdout.strip()
    assert named == BRANCH
    git(app, env, "switch", "-c", BRANCH, FEATURE_MAIN)
    bull_ok(bull, "status", "module", "Counter", "in_progress", cwd=app)
    commit_all(app, env, "chore: Counter in progress")
    if dirty:
        counter = app / COUNTER
        counter.write_text(counter.read_text() + EDITED, encoding="utf-8")
        write_files(app, {SCRATCH: SCRATCH_TEXT})


def _queue_big_font(bull: BullRunner, app: Path, env: Mapping[str, str]) -> None:
    _build_feature(bull, app, env, "big-font", "Counter", RESET_BUTTON)


def _park_state(app: Path, env: Mapping[str, str]) -> dict[str, str]:
    return {
        "branch": _branch(app, env),
        "head": git_out(app, env, "rev-parse", "HEAD"),
        "stashes": _stashes(app, env),
        "porcelain": git_out(app, env, "status", "--porcelain"),
        "status": (app / ".bull/status.json").read_text(),
        "refs": _feature_refs(app, env),
    }


def _assert_refused(
    bull: BullRunner, app: Path, env: Mapping[str, str], fragment: str, *args: str
) -> None:
    before = _park_state(app, env)
    done = bull(*args, cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    assert fragment in done.stdout + done.stderr
    assert _park_state(app, env) == before


def test_parking_sets_the_feature_aside_and_unparking_brings_it_back(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _queue_big_font(bull, app, env)
    _dark_mode_at_stage_5(bull, app, env)
    refs_before = _feature_refs(app, env)
    before = _status(bull, app)
    assert before["feature"]["slug"] == SLUG
    assert before["feature"]["stage"] == 5
    checkpoints = before["feature"]["checkpoints"]
    next_before = bull_ok(bull, "status", "next", cwd=app).stdout
    assert "Counter" in next_before
    edited_text = (app / COUNTER).read_text()

    bull_ok(bull, "feature", "park", cwd=app)

    assert LABEL in _stashes(app, env)
    assert _branch(app, env) == "main"
    assert git_out(app, env, "status", "--porcelain") == ""
    assert not (app / SCRATCH).exists()
    assert EDITED not in (app / COUNTER).read_text()
    status = _status_file(app)
    assert status["feature"] is None
    parked = status["parked"]
    assert parked["slug"] == SLUG
    assert parked["stage"] == 5
    assert parked["checkpoints"] == checkpoints
    assert parked["branch"] == BRANCH
    assert parked["stash"] == LABEL
    assert git_out(app, env, "log", "-1", "--format=%s") == (
        "chore: park feature dark-mode"
    )
    assert _feature_refs(app, env) == refs_before

    shown = _status(bull, app)
    assert shown["feature"] is None
    assert "dark-mode" in json.dumps(shown["parked"])
    nxt = bull_ok(bull, "status", "next", cwd=app).stdout
    assert "parked" in nxt and "bull feature unpark" in nxt
    session = bull(
        "hook",
        "session-start",
        cwd=app,
        stdin=json.dumps(
            {"hook_event_name": "SessionStart", "cwd": str(app), "source": "startup"}
        ),
    )
    assert session.returncode == 0, session.stdout + session.stderr
    assert "parked" in session.stdout and "bull feature unpark" in session.stdout

    merged = bull_ok(bull, "queue", "run", "big-font", cwd=app)
    assert "big-font" in merged.stdout
    assert _branch(app, env) == "main"
    big_font_merge = git_out(app, env, "rev-parse", "main")
    assert (app / COUNTER).read_text().count("on press") == 1

    bull_ok(bull, "feature", "unpark", cwd=app)

    assert _branch(app, env) == BRANCH
    assert git_out(app, env, "log", "-1", "--format=%s", "main") == (
        "chore: unpark feature dark-mode"
    )
    on_main = json.loads(git_out(app, env, "show", "main:.bull/status.json"))
    assert on_main["parked"] is None
    assert on_main["feature"]["slug"] == SLUG
    assert on_main["feature"]["stage"] == 5
    assert (app / COUNTER).read_text() == edited_text
    assert (app / SCRATCH).read_text() == SCRATCH_TEXT
    assert _stashes(app, env) == ""
    contains = git(
        app, env, "merge-base", "--is-ancestor", big_font_merge, "HEAD", check=False
    )
    assert contains.returncode == 1
    assert "on press" not in (app / COUNTER).read_text()
    assert _status(bull, app)["feature"]["stage"] == 5
    assert bull_ok(bull, "status", "next", cwd=app).stdout == next_before


def test_parking_with_nothing_uncommitted_makes_no_stash_and_unpark_pops_nothing(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env, dirty=False)

    bull_ok(bull, "feature", "park", cwd=app)
    assert _stashes(app, env) == ""
    assert _branch(app, env) == "main"
    assert _status_file(app)["parked"]["stash"] is None
    assert _status_file(app)["parked"]["slug"] == SLUG

    bull_ok(bull, "feature", "unpark", cwd=app)
    assert _branch(app, env) == BRANCH
    assert _stashes(app, env) == ""
    assert git_out(app, env, "status", "--porcelain") == ""
    assert _status(bull, app)["feature"]["slug"] == SLUG


def test_park_is_refused_with_no_active_feature(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    app = _new_app(bull, tmp_path, journey_env)
    _assert_refused(bull, app, journey_env, "feature", "feature", "park")
    assert _stashes(app, journey_env) == ""


def test_park_is_refused_on_main_with_uncommitted_changes(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env, dirty=False)
    git(app, env, "switch", "main")
    write_files(app, {SCRATCH: SCRATCH_TEXT})
    before = _park_state(app, env)
    done = bull("feature", "park", cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    assert _park_state(app, env) == before
    assert _stashes(app, env) == ""
    assert _branch(app, env) == "main"
    assert (app / SCRATCH).read_text() == SCRATCH_TEXT


def test_park_is_refused_while_a_merge_is_in_progress(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env, dirty=False)
    git(app, env, "switch", "-c", "side", BRANCH)
    counter = app / COUNTER
    counter.write_text(counter.read_text() + "# from side\n", encoding="utf-8")
    commit_all(app, env, "feat: side change")
    git(app, env, "switch", BRANCH)
    counter.write_text(counter.read_text() + "# from here\n", encoding="utf-8")
    commit_all(app, env, "feat: branch change")
    assert git(app, env, "merge", "side", check=False).returncode != 0
    assert (app / ".git" / "MERGE_HEAD").is_file()

    _assert_refused(bull, app, env, "merge", "feature", "park")
    assert (app / ".git" / "MERGE_HEAD").is_file()
    assert _branch(app, env) == BRANCH


def test_park_is_refused_while_tweak_rounds_are_open(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_board_app(bull, tmp_path, env)
    slug = _feature_at_stage_four(bull, app, env)
    bull_ok(bull, "tweak", "start", cwd=app)
    assert _status(bull, app)["feature"]["slug"] == slug

    before = _park_state(app, env)
    done = bull("feature", "park", cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "tweak" in done.stdout + done.stderr
    assert _park_state(app, env) == before
    assert _stashes(app, env) == ""


def test_another_feature_can_start_while_parked_but_park_and_unpark_are_refused(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env)
    bull_ok(bull, "feature", "park", cwd=app)

    bull_ok(bull, "feature", "start", "big-font-2", cwd=app)
    assert _branch(app, env) == "feature/big-font-2/main"
    assert _status(bull, app)["feature"]["slug"] == "big-font-2"
    assert _status_file(app)["parked"]["slug"] == SLUG

    _assert_refused(bull, app, env, "dark-mode is already parked", "feature", "park")
    git(app, env, "switch", "main")
    _assert_refused(
        bull, app, env, "accept or abandon big-font-2 first", "feature", "unpark"
    )
    assert LABEL in _stashes(app, env)


def test_unpark_is_refused_when_the_stash_was_dropped_until_no_stash_is_given(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env)
    bull_ok(bull, "feature", "park", cwd=app)
    git(app, env, "stash", "drop")
    assert _stashes(app, env) == ""

    _assert_refused(bull, app, env, LABEL, "feature", "unpark")
    assert _branch(app, env) == "main"

    bull_ok(bull, "feature", "unpark", "--no-stash", cwd=app)
    assert _branch(app, env) == BRANCH
    assert _status(bull, app)["feature"]["slug"] == SLUG
    assert _status_file(app)["parked"] is None
    assert not (app / SCRATCH).exists()
    assert EDITED not in (app / COUNTER).read_text()


def test_a_stash_that_does_not_apply_is_kept_after_unpark_switched_branches(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _dark_mode_at_stage_5(bull, app, env)
    bull_ok(bull, "feature", "park", cwd=app)

    # The branch's own file changes in the same place the stash changes it.
    git(app, env, "switch", BRANCH)
    counter = app / COUNTER
    counter.write_text(counter.read_text() + "\n# edited elsewhere\n", encoding="utf-8")
    commit_all(app, env, "feat(Counter): a different edit")
    git(app, env, "switch", "main")

    done = bull("feature", "unpark", cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    assert LABEL in done.stdout + done.stderr

    assert _branch(app, env) == BRANCH
    assert git_out(app, env, "log", "-1", "--format=%s", "main") == (
        "chore: unpark feature dark-mode"
    )
    assert _status(bull, app)["feature"]["slug"] == SLUG
    assert LABEL in _stashes(app, env)
