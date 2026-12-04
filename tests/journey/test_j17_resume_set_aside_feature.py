"""Journey 17: resume a set-aside feature (feature reopen-finished-units)."""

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
    new_legacy_app,
    write_files,
)

IDEAS = """# Ideas

## Dark mode
Show the counter on a dark background.

## Export history
Export every count as a file.
"""

SLUG = "dark-mode"
BRANCH = "feature/dark-mode/main"
STAGE_STEPS = (("setup", "3"), ("skeleton", "4"), ("ui-approved", "5"))
COUNTER = "src/Modules/Counter/counter.fx"


def _backlog(app: Path, ref: str | None = None) -> dict[str, dict[str, Any]]:
    if ref is None:
        text = (app / ".bull/backlog.json").read_text()
    else:
        text = git_out(app, {}, "show", f"{ref}:.bull/backlog.json")
    return {item["slug"]: item for item in json.loads(text)["items"]}


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _committed_status(app: Path, env: Mapping[str, str], ref: str) -> dict[str, Any]:
    loaded = json.loads(git_out(app, env, "show", f"{ref}:.bull/status.json"))
    assert isinstance(loaded, dict)
    return loaded


def _set_aside(
    bull: BullRunner,
    app: Path,
    env: Mapping[str, str],
    stage: int,
    extra: Mapping[str, str] | None = None,
) -> None:
    """Start ``dark-mode``, take it to ``stage``, commit, then abandon it from ``main``."""
    bull_ok(bull, "feature", "start", SLUG, cwd=app)
    assert git_out(app, env, "branch", "--show-current") == BRANCH
    bull_ok(bull, "status", "stage", "2", cwd=app)
    if stage >= 3:
        bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    for checkpoint, number in STAGE_STEPS:
        if stage >= int(number):
            bull_ok(bull, "status", "checkpoint", checkpoint, cwd=app)
            bull_ok(bull, "status", "stage", number, cwd=app)
    if stage >= 6:
        bull_ok(bull, "status", "stage", "6", cwd=app)
    write_files(app, {"src/Modules/Store/dark.fx": "# dark mode\non dark: theme = 1\n"})
    if extra:
        write_files(app, extra)
    commit_all(app, env, "feat: dark mode work")
    git(app, env, "switch", "main")
    bull_ok(bull, "feature", "abandon", cwd=app)
    commit_all(app, env, "chore: set dark-mode aside")
    assert _backlog(app)[SLUG]["state"] == "abandoned"
    assert git(app, env, "rev-parse", "--verify", BRANCH).returncode == 0


def _new_app(bull: BullRunner, tmp_path: Path, env: Mapping[str, str]) -> Path:
    app = new_accepted_tally_app(bull, tmp_path, env)
    ideas = tmp_path / "ideas.md"
    ideas.write_text(IDEAS, encoding="utf-8")
    bull_ok(bull, "feature", "import", str(ideas), cwd=app)
    commit_all(app, env, "chore: queue ideas")
    return app


def _main_moves_on(app: Path, env: Mapping[str, str]) -> str:
    write_files(app, {"NOTES.md": "main moved on\n"})
    commit_all(app, env, "docs: main moved on")
    return git_out(app, env, "rev-parse", "main")


def _state_snapshot(app: Path, env: Mapping[str, str]) -> dict[str, str]:
    return {
        "branch": git_out(app, env, "branch", "--show-current"),
        "main": git_out(app, env, "rev-parse", "main"),
        "feature": git(
            app, env, "rev-parse", "--verify", "-q", BRANCH, check=False
        ).stdout.strip(),
        "status": (app / ".bull/status.json").read_text(),
        "backlog": (app / ".bull/backlog.json").read_text(),
    }


def _assert_refused(
    bull: BullRunner, app: Path, env: Mapping[str, str], fragment: str
) -> None:
    """`bull feature resume dark-mode` exits 1 naming ``fragment`` and changes nothing."""
    before = _state_snapshot(app, env)
    done = bull("feature", "resume", SLUG, cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    assert fragment in done.stdout + done.stderr
    assert _state_snapshot(app, env) == before
    assert not (app / ".git" / "MERGE_HEAD").exists()


def test_resuming_a_set_aside_feature_continues_at_stage_6(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 6)
    branch_status = _committed_status(app, env, BRANCH)
    assert branch_status["feature"]["stage"] == 6
    main_head = _main_moves_on(app, env)
    assert _status(bull, app)["feature"] is None
    assert git_out(app, env, "status", "--porcelain") == ""

    resumed = bull_ok(bull, "feature", "resume", SLUG, cwd=app)
    assert BRANCH in resumed.stdout
    assert "stage 6" in resumed.stdout

    # The trunk's item is active, with the branch's own stage and checkpoints, committed.
    assert _backlog(app, "main")[SLUG]["state"] == "active"
    on_main = _committed_status(app, env, "main")["feature"]
    assert on_main["slug"] == SLUG
    assert on_main["stage"] == 6
    assert on_main["checkpoints"] == [
        "outline-approved",
        "setup",
        "skeleton",
        "ui-approved",
    ]
    assert (
        git_out(app, env, "log", "-1", "--format=%s", "main")
        == "chore: resume feature dark-mode"
    )

    # bull switched to the branch and merged the trunk in.
    assert git_out(app, env, "branch", "--show-current") == BRANCH
    assert git_out(app, env, "status", "--porcelain") == ""
    git(app, env, "merge-base", "--is-ancestor", main_head, BRANCH)
    assert (app / "NOTES.md").is_file()
    assert (app / "src/Modules/Store/dark.fx").is_file()

    # Ends at stage 6 on that branch.
    status = _status(bull, app)
    assert status["mode"] == "feature"
    assert status["feature"]["slug"] == SLUG
    assert status["feature"]["stage"] == 6
    assert (
        bull_ok(bull, "status", "next", cwd=app)
        .stdout.strip()
        .endswith("run /bull:feature")
    )
    listing = json.loads(bull_ok(bull, "feature", "list", "--json", cwd=app).stdout)
    states = {item["slug"]: item["state"] for item in listing}
    assert states[SLUG] == "active"
    assert states["export-history"] == "queued"


def test_a_feature_set_aside_at_stage_2_resumes_at_stage_2_with_no_checkpoints(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 2)
    _main_moves_on(app, env)

    resumed = bull_ok(bull, "feature", "resume", SLUG, cwd=app)
    assert "stage 2" in resumed.stdout and BRANCH in resumed.stdout
    on_main = _committed_status(app, env, "main")["feature"]
    assert on_main["stage"] == 2
    assert on_main["checkpoints"] == []
    status = _status(bull, app)
    assert status["feature"]["stage"] == 2
    assert status["feature"]["checkpoints"] == []
    assert git_out(app, env, "branch", "--show-current") == BRANCH
    assert _backlog(app, "main")[SLUG]["state"] == "active"


def test_resume_is_refused_when_the_feature_branch_is_missing(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 6)
    git(app, env, "branch", "-D", BRANCH)
    _assert_refused(bull, app, env, "missing")


def test_resume_is_refused_for_a_queued_item(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _assert_refused(bull, app, env, "bull feature start dark-mode")
    assert _backlog(app)[SLUG]["state"] == "queued"


def test_resume_is_refused_when_the_branch_has_the_feature_accepted(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    bull_ok(bull, "feature", "start", SLUG, cwd=app)
    bull_ok(bull, "status", "stage", "2", cwd=app)
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    for checkpoint, number in STAGE_STEPS:
        bull_ok(bull, "status", "checkpoint", checkpoint, cwd=app)
        bull_ok(bull, "status", "stage", number, cwd=app)
    bull_ok(bull, "status", "stage", "6", cwd=app)
    bull_ok(bull, "status", "checkpoint", "accepted", cwd=app)
    commit_all(app, env, "chore: dark-mode verified")
    bull_ok(bull, "feature", "accept", cwd=app)
    bull_ok(bull, "queue", "remove", SLUG, cwd=app)
    assert _backlog(app)[SLUG]["state"] == "abandoned"
    _assert_refused(bull, app, env, "bull queue fix dark-mode")


def test_resume_is_refused_while_another_feature_is_active(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 6)
    bull_ok(bull, "feature", "start", "export-history", cwd=app)
    git(app, env, "switch", "main")
    _assert_refused(bull, app, env, "export-history")
    assert _backlog(app)[SLUG]["state"] == "abandoned"


def test_resume_is_refused_during_an_adoption(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = new_legacy_app(tmp_path, env)
    bull_ok(bull, "init", "--adopt", ".", cwd=app)
    bull_ok(bull, "feature", "add", "Dark mode: dark background", cwd=app)
    # A feature branch left behind from before the adoption, with its item set aside.
    git(app, env, "branch", BRANCH)
    backlog_path = app / ".bull/backlog.json"
    backlog = json.loads(backlog_path.read_text())
    backlog["items"][0]["state"] = "abandoned"
    backlog_path.write_text(json.dumps(backlog, indent=2) + "\n", encoding="utf-8")
    commit_all(app, env, "chore: dark-mode set aside")
    assert _status(bull, app)["adoption"] is not None

    _assert_refused(bull, app, env, "adopt")


def test_resume_is_refused_on_a_dirty_tree(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 6)
    memo = app / "docs/outline.md"
    memo.write_text(memo.read_text() + "\nan unsaved thought\n", encoding="utf-8")
    _assert_refused(bull, app, env, "uncommitted changes")
    assert "an unsaved thought" in memo.read_text()


def test_resume_is_refused_from_another_branch(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _set_aside(bull, app, env, 6)
    git(app, env, "switch", "-c", "side-work", "main")
    _assert_refused(bull, app, env, "main")
    assert git_out(app, env, "branch", "--show-current") == "side-work"


def test_a_code_file_changed_on_both_sides_leaves_the_merge_in_progress(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    branch_counter = (
        "# counter\non increment: value = value + 10\non decrement: value = value - 1\n"
    )
    _set_aside(bull, app, env, 6, extra={COUNTER: branch_counter})
    write_files(
        app,
        {
            COUNTER: (
                "# counter\non increment: value = value + 2\n"
                "on decrement: value = value - 1\n"
            )
        },
    )
    commit_all(app, env, "feat(Counter): step of two")

    done = bull("feature", "resume", SLUG, cwd=app)
    assert done.returncode == 1, done.stdout + done.stderr
    output = done.stdout + done.stderr
    assert "counter.fx" in output
    assert "resolve these through their modules, then commit the merge" in output
    assert git_out(app, env, "branch", "--show-current") == BRANCH
    assert (app / ".git" / "MERGE_HEAD").is_file()
    assert "<<<<<<<" in (app / COUNTER).read_text()
