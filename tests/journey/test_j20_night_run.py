"""Journey 20: the night run (feature night-run)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from collections.abc import Mapping
from datetime import UTC, date
from pathlib import Path
from typing import Any

import pytest

from tests.journey.conftest import (
    BullRunner,
    bull_executable,
    bull_ok,
    commit_all,
    git,
    git_out,
    write_files,
)
from tests.journey.test_j03_pause_and_resume import _statusline_json
from tests.journey.test_j15_merge_queue import (
    IDEAS,
    RESET_BUTTON,
    _build_feature,
    _mark_memo,
    _states,
    _tag_exists,
)

COUNTER = "src/Modules/Counter/counter.fx"
SCRATCH = "wip-notes.txt"
EDITED = "\n# half-done edit\n"
UNDO_BRANCH = "feature/undo/module/Counter"
PLIST = Path("Library/LaunchAgents/bull.night.plist")

#: reset-button inserts a code line before the others in Store; dark-mode appends one and covers
#: it by its line number. Each passes alone; merged, the lines no longer line up.
SHIFT_STORE: dict[str, str] = {
    "src/Modules/Store/store.fx": "# store\non shift: value = 1\nstart value 0\non reset: value = 0\n",
    "tests/Store/store.test": (
        "# store behaviors\npass starts_at_zero\ncovers src/Modules/Store/store.fx:2-3\n"
        "pass can_reset\ncovers src/Modules/Store/store.fx:4\n"
        "covers src/Modules/Store/Contracts/store.fx:2-3\n"
    ),
}
DARK_IN_OWN_FILE: dict[str, str] = {
    "src/Modules/Store/store.fx": (
        "# store\nstart value 0\non reset: value = 0\non dark: theme = 1\n"
    ),
    "tests/Store/dark.test": "pass goes_dark\ncovers src/Modules/Store/store.fx:4\n",
}
#: Both features are fine on their own and in the merge: nothing fails.
RESET_ON_COUNTER = RESET_BUTTON
DARK_ON_STORE: dict[str, str] = {
    "src/Modules/Store/store.fx": (
        "# store\nstart value 0\non reset: value = 0\non dark: theme = 1\n"
    ),
    "tests/Store/store.test": (
        "# store behaviors\npass starts_at_zero\ncovers src/Modules/Store/store.fx:2\n"
        "pass can_reset\ncovers src/Modules/Store/store.fx:3\n"
        "covers src/Modules/Store/Contracts/store.fx:2-3\n"
        "pass goes_dark\ncovers src/Modules/Store/store.fx:4\n"
    ),
}

#: The session's fix: the line dark-mode covers moved down by one.
FIX_COMMANDS = """\
$BULL night budget
$BULL night fix dark-mode
printf 'pass goes_dark\\ncovers src/Modules/Store/store.fx:5\\n' > tests/Store/dark.test
git add -A
git commit -q -m 'fix(Store): dark-mode lines after reset-button'
$BULL status checkpoint accepted
git add -A
git commit -q -m 'chore: dark-mode verified again'
$BULL feature accept
$BULL night merge dark-mode
"""


# --------------------------------------------------------------------------------------------
# Stand-ins and the environment
# --------------------------------------------------------------------------------------------


def _executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture
def stand_ins(tmp_path: Path) -> dict[str, Path]:
    """Stand-in ``claude`` and ``launchctl`` folders, and the files they write."""
    root = tmp_path / "stand-ins"
    claude_log = root / "claude-calls.log"
    actions = root / "claude-actions.sh"
    launchctl_log = root / "launchctl-calls.log"
    _executable(
        root / "claude-bin" / "claude",
        f"""#!/bin/sh
if [ "$1" = "--version" ]; then echo "claude 9.9.9-journey"; exit 0; fi
BULL='{bull_executable()}'
echo "$PWD|$(git branch --show-current)|$*" >> '{claude_log}'
if [ -f '{actions}' ]; then
  ( . '{actions}' ) > '{actions}.out' 2>&1
  CODE=$?
else
  CODE=0
fi
if [ "$CODE" -ne 0 ]; then
  echo '{{"type":"result","subtype":"error","is_error":true,"result":"the stand-in failed"}}'
  exit "$CODE"
fi
echo '{{"type":"result","subtype":"success","is_error":false,"result":"done"}}'
exit 0
""",
    )
    _executable(
        root / "launchctl-bin" / "launchctl",
        f"""#!/bin/sh
echo "$*" >> '{launchctl_log}'
exit 0
""",
    )
    return {
        "claude_bin": root / "claude-bin",
        "launchctl_bin": root / "launchctl-bin",
        "claude_log": claude_log,
        "actions": actions,
        "launchctl_log": launchctl_log,
    }


@pytest.fixture
def journey_env(
    journey_env: dict[str, str], stand_ins: dict[str, Path]
) -> dict[str, str]:
    """The hermetic environment with the stand-in ``launchctl`` and ``claude`` first on PATH."""
    env = dict(journey_env)
    env["PATH"] = os.pathsep.join(
        [str(stand_ins["claude_bin"]), str(stand_ins["launchctl_bin"]), env["PATH"]]
    )
    return env


def _claude_calls(stand_ins: Mapping[str, Path]) -> list[str]:
    log = stand_ins["claude_log"]
    return log.read_text().splitlines() if log.exists() else []


def _launchctl_calls(stand_ins: Mapping[str, Path]) -> list[str]:
    log = stand_ins["launchctl_log"]
    return log.read_text().splitlines() if log.exists() else []


def _session_does(stand_ins: Mapping[str, Path], commands: str) -> None:
    """What the ``/bull:night`` session would do: shell commands run in the worktree."""
    stand_ins["actions"].write_text("set -e\n" + commands, encoding="utf-8")


# --------------------------------------------------------------------------------------------
# The app
# --------------------------------------------------------------------------------------------


def _today() -> str:
    return date.today().isoformat()


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _record(app: Path, name: str | None = None) -> dict[str, Any]:
    loaded = json.loads(
        (app / ".bull/run/night" / f"{name or _today()}.json").read_text()
    )
    assert isinstance(loaded, dict)
    return loaded


def _report(app: Path, name: str | None = None) -> str:
    return (app / ".bull/run/night" / f"{name or _today()}.md").read_text()


def _undo_at_stage_5(
    bull: BullRunner, app: Path, env: Mapping[str, str], *, dirty: bool = True
) -> None:
    """Start ``undo``, take it to stage 5 on its Counter module branch, leave an edit uncommitted."""
    slug = "undo"
    bull_ok(bull, "feature", "start", slug, cwd=app)
    bull_ok(bull, "status", "stage", "2", cwd=app)
    memo_path = app / "docs/outline.md"
    memo_path.write_text(
        _mark_memo(memo_path.read_text(), "Counter", slug, "counter.fx", True),
        encoding="utf-8",
    )
    commit_all(app, env, f"docs: {slug} memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    bull_ok(bull, "feature", "plan", cwd=app)
    commit_all(app, env, f"chore: plan {slug}")
    bull_ok(bull, "status", "checkpoint", "setup", cwd=app)
    bull_ok(bull, "status", "stage", "3", cwd=app)
    bull_ok(bull, "status", "checkpoint", "skeleton", cwd=app)
    bull_ok(bull, "status", "stage", "4", cwd=app)
    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, f"chore: {slug} skeleton")
    git(app, env, "switch", "-c", UNDO_BRANCH, "feature/undo/main")
    bull_ok(bull, "status", "module", "Counter", "in_progress", cwd=app)
    commit_all(app, env, "chore: Counter in progress")
    if dirty:
        counter = app / COUNTER
        counter.write_text(counter.read_text() + EDITED, encoding="utf-8")
        write_files(app, {SCRATCH: "scratch thoughts\n"})


def _queue_app(
    bull: BullRunner,
    tmp_path: Path,
    env: Mapping[str, str],
    *,
    failing: bool = True,
) -> Path:
    """tally after ``app-accepted``, with ``reset-button`` and ``dark-mode`` accepted (queued).

    With ``failing``, ``dark-mode`` fails a test once merged after ``reset-button``.
    """
    from tests.journey.conftest import new_accepted_tally_app

    app = new_accepted_tally_app(bull, tmp_path, env)
    ideas = tmp_path / "ideas.md"
    ideas.write_text(IDEAS, encoding="utf-8")
    bull_ok(bull, "feature", "import", str(ideas), cwd=app)
    commit_all(app, env, "chore: queue ideas")
    if failing:
        _build_feature(bull, app, env, "reset-button", "Store", SHIFT_STORE)
        _build_feature(
            bull, app, env, "dark-mode", "Store", DARK_IN_OWN_FILE, early_memo_mark=True
        )
    else:
        _build_feature(bull, app, env, "reset-button", "Counter", RESET_ON_COUNTER)
        _build_feature(bull, app, env, "dark-mode", "Store", DARK_ON_STORE)
    return app


def _usage(bull: BullRunner, app: Path, five_hour: float) -> None:
    done = bull("statusline", cwd=app, stdin=_statusline_json(app, five_hour))
    assert done.returncode == 0, done.stdout + done.stderr


def _opt_in(bull: BullRunner, app: Path) -> None:
    bull_ok(bull, "queue", "schedule", "on", cwd=app)


def _night_ready_app(
    bull: BullRunner,
    tmp_path: Path,
    env: Mapping[str, str],
    *,
    failing: bool = True,
    undo: bool = True,
) -> Path:
    app = _queue_app(bull, tmp_path, env, failing=failing)
    if undo:
        _undo_at_stage_5(bull, app, env)
    _usage(bull, app, 20.0)
    return app


def _app_state(app: Path, env: Mapping[str, str]) -> dict[str, str]:
    return {
        "branch": git_out(app, env, "branch", "--show-current"),
        "head": git_out(app, env, "rev-parse", "HEAD"),
        "porcelain": git_out(app, env, "status", "--porcelain"),
        "stashes": git_out(app, env, "stash", "list"),
        "status": (app / ".bull/status.json").read_text(),
    }


def _session_start(bull: BullRunner, app: Path) -> str:
    done = bull(
        "hook",
        "session-start",
        cwd=app,
        stdin=json.dumps(
            {"hook_event_name": "SessionStart", "cwd": str(app), "source": "startup"}
        ),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _night_json_line(bull: BullRunner, app: Path) -> str | None:
    apps = json.loads(bull_ok(bull, "apps", "--json", cwd=app).stdout)["apps"]
    mine = [a for a in apps if Path(a["path"]).resolve() == app.resolve()]
    assert len(mine) == 1, apps
    line = mine[0]["night"]
    assert line is None or isinstance(line, str)
    return line


def _worktrees(app: Path, env: Mapping[str, str]) -> list[str]:
    out = git_out(app, env, "worktree", "list", "--porcelain")
    return [
        line[len("worktree ") :]
        for line in out.splitlines()
        if line.startswith("worktree ")
    ]


def _night_folder(home: Path) -> Path:
    return home / ".local/share/bull/night"


def _is_ancestor(app: Path, env: Mapping[str, str], older: str, newer: str) -> bool:
    return (
        git(
            app, env, "merge-base", "--is-ancestor", older, newer, check=False
        ).returncode
        == 0
    )


def _show(app: Path, env: Mapping[str, str], ref_path: str) -> str:
    return git_out(app, env, "show", ref_path)


def _queue_slugs(bull: BullRunner, app: Path) -> list[str]:
    loaded = json.loads(bull_ok(bull, "queue", "--json", cwd=app).stdout)
    return [entry["slug"] for entry in loaded["entries"]]


def _tags(app: Path, env: Mapping[str, str]) -> set[str]:
    return set(git_out(app, env, "tag", "--list", "feature/*").split())


def _nothing_ran(
    bull: BullRunner,
    app: Path,
    env: Mapping[str, str],
    stand_ins: Mapping[str, Path],
    main_before: str,
) -> None:
    """The night changed nothing: main, the tags, the queue and the worktrees are as they were."""
    assert git_out(app, env, "rev-parse", "main") == main_before
    assert _tags(app, env) == set()
    assert _queue_slugs(bull, app) == ["reset-button", "dark-mode"]
    assert _claude_calls(stand_ins) == []
    assert len(_worktrees(app, env)) == 1


# --------------------------------------------------------------------------------------------
# The journey
# --------------------------------------------------------------------------------------------


def test_the_night_run_merges_the_queue_and_fixes_the_failed_branch(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    journey_home: Path,
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env)
    assert _queue_slugs(bull, app) == ["reset-button", "dark-mode"]
    assert _status(bull, app)["feature"]["slug"] == "undo"
    assert _status(bull, app)["usage"] is not None
    assert (
        bull_ok(bull, "status", "usage-check", cwd=app).stdout.strip().startswith("OK")
    )
    app_before = _app_state(app, env)
    assert app_before["branch"] == UNDO_BRANCH
    assert EDITED in (app / COUNTER).read_text()
    assert app_before["porcelain"] != ""

    # Dana opts the app in: the night list, the launchd job and one launchctl call.
    bull_ok(bull, "queue", "schedule", "on", cwd=app)
    plist_path = journey_home / PLIST
    assert plist_path.is_file()
    import plistlib

    plist = plistlib.loads(plist_path.read_bytes())
    assert plist["Label"] == "bull.night"
    assert Path(plist["ProgramArguments"][0]).is_absolute()
    assert Path(plist["ProgramArguments"][0]).name == "bull"
    assert plist["ProgramArguments"][1:] == ["night", "--scheduled"]
    assert plist["StartCalendarInterval"] == {"Hour": 1, "Minute": 0}
    calls = _launchctl_calls(stand_ins)
    assert len(calls) == 1 and calls[0].startswith("bootstrap ")
    assert str(plist_path) in calls[0]
    shown = bull_ok(bull, "queue", "schedule", cwd=app).stdout
    assert "01:00" in shown and "06:00" in shown and "tally" in shown
    assert _app_state(app, env) == app_before

    # The night, by hand. The stand-in session fixes dark-mode with bull commands.
    _session_does(stand_ins, FIX_COMMANDS)
    night = bull("night", cwd=app)
    assert night.returncode == 0, night.stdout + night.stderr
    assert "tally" in night.stdout or "Night" in night.stdout

    # One headless session, in a worktree outside the app folder, on the night branch.
    sessions = _claude_calls(stand_ins)
    assert len(sessions) == 1
    where, branch, args = sessions[0].split("|", 2)
    assert "/bull:night" in args
    assert branch == f"night/{_today()}"
    assert not Path(where).resolve().is_relative_to(app.resolve())
    assert not app.resolve().is_relative_to(Path(where).resolve())

    # main holds both features and the accepted tags; undo is still its active feature.
    for slug in ("reset-button", "dark-mode"):
        assert _is_ancestor(app, env, f"feature/{slug}/main", "main"), slug
        assert _tag_exists(app, env, f"feature/{slug}/accepted"), slug
        assert (
            git_out(app, env, "rev-parse", f"feature/{slug}/accepted^{{commit}}") != ""
        )
    assert _is_ancestor(app, env, f"night/{_today()}", "main")
    assert "on shift" in _show(app, env, "main:src/Modules/Store/store.fx")
    assert "on dark" in _show(app, env, "main:src/Modules/Store/store.fx")
    on_main = json.loads(_show(app, env, "main:.bull/status.json"))
    assert on_main["feature"]["slug"] == "undo"

    # The app folder is untouched.
    assert _app_state(app, env) == app_before
    assert git_out(app, env, "stash", "list") == ""
    assert EDITED in (app / COUNTER).read_text()
    assert (app / SCRATCH).read_text() == "scratch thoughts\n"

    # The worktree is removed.
    assert len(_worktrees(app, env)) == 1
    assert not Path(where).exists()

    # The report and the record.
    record = _record(app)
    assert record["outcome"] == "ran"
    assert [m["slug"] for m in record["merged"]] == ["reset-button", "dark-mode"]
    assert [m["tag"] for m in record["merged"]] == [
        "feature/reset-button/accepted",
        "feature/dark-mode/accepted",
    ]
    assert record["fixed"] == ["dark-mode"]
    assert record["waiting"] == []
    assert record["main_moved"] is True
    report = _report(app)
    assert "reset-button" in report and "dark-mode" in report
    assert "Merged" in report and "Fixed" in report
    section = report.split("Fixed", 1)[1]
    assert "dark-mode" in section

    # The summary line shows in bull status, the session start, the machine report and the registry.
    summary = "2 merged, 1 fixed"
    plain = bull_ok(bull, "status", cwd=app).stdout
    assert f"Night {_today()}" in plain and summary in plain
    assert summary in _session_start(bull, app)
    machine = bull_ok(bull, "night", "report", cwd=tmp_path).stdout
    assert "tally" in machine and summary in machine
    machine_json = json.loads(
        bull_ok(bull, "night", "report", "--json", cwd=tmp_path).stdout
    )
    assert [Path(a["path"]).name for a in machine_json["apps"]] == ["tally"]
    line = _night_json_line(bull, app)
    assert line is not None and summary in line
    night_status = _status(bull, app)["night"]
    assert night_status["name"] == _today()
    assert night_status["seen"] is False
    assert summary in night_status["line"]

    # After `bull night seen` none of them shows it.
    seen = bull_ok(bull, "night", "seen", cwd=app)
    assert _today() in seen.stdout
    assert summary not in bull_ok(bull, "status", cwd=app).stdout
    assert summary not in _session_start(bull, app)
    assert "tally" not in bull_ok(bull, "night", "report", cwd=tmp_path).stdout
    assert (
        json.loads(bull_ok(bull, "night", "report", "--json", cwd=tmp_path).stdout)[
            "apps"
        ]
        == []
    )
    assert _night_json_line(bull, app) is None
    assert _status(bull, app)["night"]["seen"] is True
    assert _app_state(app, env)["porcelain"] == app_before["porcelain"]


def test_a_night_where_every_branch_passes_starts_no_claude(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    _session_does(stand_ins, FIX_COMMANDS)

    night = bull("night", cwd=app)

    assert night.returncode == 0, night.stdout + night.stderr
    assert _claude_calls(stand_ins) == []
    record = _record(app)
    assert [m["slug"] for m in record["merged"]] == ["reset-button", "dark-mode"]
    assert record["fixed"] == [] and record["waiting"] == []
    assert record["session"] is None
    for slug in ("reset-button", "dark-mode"):
        assert _tag_exists(app, env, f"feature/{slug}/accepted")
        assert _is_ancestor(app, env, f"feature/{slug}/main", "main")
    assert _queue_slugs(bull, app) == []
    assert len(_worktrees(app, env)) == 1


def _make_session_working(app: Path) -> None:
    run = app / ".bull/run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "session.json").write_text(
        json.dumps(
            {
                "format": 1,
                "asking": None,
                "activity": "working",
                "activity_since": "2099-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("how", ["dirty", "working"])
def test_main_busy_in_the_app_folder_is_left_alone_until_queue_run(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
    how: str,
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    main_before = git_out(app, env, "rev-parse", "main")
    if how == "dirty":
        (app / "docs/outline.md").write_text(
            (app / "docs/outline.md").read_text() + "\nhalf-written notes\n",
            encoding="utf-8",
        )
    else:
        _make_session_working(app)
    app_before = _app_state(app, env)
    assert app_before["branch"] == "main"

    night = bull("night", cwd=app)

    # The tested merges wait on the night branch; main, the tags and the app folder are untouched.
    assert night.returncode == 0, night.stdout + night.stderr
    assert "trunk not moved" in night.stdout
    assert git_out(app, env, "rev-parse", "main") == main_before
    assert _tags(app, env) == set()
    assert _app_state(app, env) == app_before
    night_branch = f"night/{_today()}"
    for slug in ("reset-button", "dark-mode"):
        assert _is_ancestor(app, env, f"feature/{slug}/main", night_branch)
    record = _record(app)
    assert record["main_moved"] is False
    assert record["main_reason"]
    assert "uncommitted" in record["main_reason"] or "working" in record["main_reason"]
    assert [m["slug"] for m in record["merged"]] == ["reset-button", "dark-mode"]
    report = _report(app)
    assert record["main_reason"] in report
    assert "bull queue run" in report
    assert _queue_slugs(bull, app) == ["reset-button", "dark-mode"]
    assert len(_worktrees(app, env)) == 1

    # Dana finishes with `bull queue run` on main, which merges both.
    if how == "dirty":
        commit_all(app, env, "docs: notes")
    else:
        (app / ".bull/run/session.json").unlink()
    done = bull("queue", "run", "--json", cwd=app)
    assert done.returncode == 0, done.stdout + done.stderr
    results = {r["slug"]: r["outcome"] for r in json.loads(done.stdout)["results"]}
    assert results == {"reset-button": "merged", "dark-mode": "merged"}
    for slug in ("reset-button", "dark-mode"):
        assert _tag_exists(app, env, f"feature/{slug}/accepted")
        assert _is_ancestor(app, env, f"feature/{slug}/main", "main")
    assert _queue_slugs(bull, app) == []


def test_a_scheduled_night_started_outside_the_hours_is_missed(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    from datetime import datetime

    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    hour = datetime.now().hour
    bull_ok(
        bull, "config", "set", "night.hour", str((hour + 2) % 24), "--user", cwd=app
    )
    bull_ok(
        bull, "config", "set", "night.stop_at", str((hour + 4) % 24), "--user", cwd=app
    )
    main_before = git_out(app, env, "rev-parse", "main")

    night = bull("night", "--scheduled", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    _nothing_ran(bull, app, env, stand_ins, main_before)
    record = _record(app)
    assert record["outcome"] == "missed"
    assert "started at" in record["reason"]
    assert "missed" in _report(app).lower()
    assert "missed" in bull_ok(bull, "night", "report", cwd=tmp_path).stdout
    assert not _night_folder(Path(env["HOME"])).exists() or not [
        p for p in _night_folder(Path(env["HOME"])).iterdir() if p.is_dir()
    ]


def test_a_night_is_skipped_when_the_usage_sample_checks_pause(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    _usage(bull, app, 97.0)
    assert "PAUSE" in bull("status", "usage-check", cwd=app).stdout
    main_before = git_out(app, env, "rev-parse", "main")
    app_before = _app_state(app, env)

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    _nothing_ran(bull, app, env, stand_ins, main_before)
    assert _app_state(app, env) == app_before
    record = _record(app)
    assert record["outcome"] == "skipped"
    assert "usage" in record["reason"]
    report = _report(app)
    assert "skipped" in report.lower() and "usage" in report


def test_a_night_is_skipped_when_the_checkout_cannot_be_prepared(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    write_files(app, {".fixture-prepare-fails": "x\n"})
    commit_all(app, env, "chore: break the checkout preparation")
    _opt_in(bull, app)
    main_before = git_out(app, env, "rev-parse", "main")

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    _nothing_ran(bull, app, env, stand_ins, main_before)
    record = _record(app)
    assert record["outcome"] == "skipped"
    assert "preparing the checkout failed" in record["reason"]
    report = _report(app)
    assert "fixture" in report  # the part (and its stack)
    assert "prepare failed: marker file" in report  # the step's output
    assert not _night_folder(Path(env["HOME"])).exists() or not [
        p for p in _night_folder(Path(env["HOME"])).iterdir() if p.is_dir()
    ]
    assert _app_state(app, env)["porcelain"] == ""


def _leftover_worktree(
    bull: BullRunner, app: Path, env: Mapping[str, str], home: Path, *, dirty: bool
) -> Path:
    """A worktree from a night that was cut off, where the night would put its own."""
    apps = json.loads(bull_ok(bull, "apps", "--json", cwd=app).stdout)["apps"]
    session = next(a["tmux_session"] for a in apps if Path(a["path"]).name == "tally")
    digest = session.rsplit("-", 1)[-1]
    path = _night_folder(home) / f"tally-{digest}"
    path.parent.mkdir(parents=True, exist_ok=True)
    git(app, env, "worktree", "add", "--detach", str(path), "main")
    if dirty:
        write_files(path, {"half-fixed.txt": "work that was not committed\n"})
    return path


def test_a_leftover_night_worktree_with_uncommitted_work_is_kept_and_asked_about(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    journey_home: Path,
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    leftover = _leftover_worktree(bull, app, env, journey_home, dirty=True)
    main_before = git_out(app, env, "rev-parse", "main")

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    assert git_out(app, env, "rev-parse", "main") == main_before
    assert _tags(app, env) == set()
    assert _queue_slugs(bull, app) == ["reset-button", "dark-mode"]
    assert (leftover / "half-fixed.txt").read_text() == "work that was not committed\n"
    record = _record(app)
    assert record["outcome"] == "skipped"
    assert Path(record["worktree_kept"]).resolve() == leftover.resolve()
    assert "uncommitted" in record["reason"]
    report = _report(app)
    assert str(leftover) in report or str(leftover.resolve()) in report
    assert "git worktree remove" in report
    assert _claude_calls(stand_ins) == []


def test_a_clean_leftover_night_worktree_is_removed_and_the_night_runs(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    journey_home: Path,
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    leftover = _leftover_worktree(bull, app, env, journey_home, dirty=False)
    assert leftover.is_dir()

    night = bull("night", cwd=app)

    assert night.returncode == 0, night.stdout + night.stderr
    assert not leftover.exists()
    assert len(_worktrees(app, env)) == 1
    record = _record(app)
    assert record["outcome"] == "ran"
    assert [m["slug"] for m in record["merged"]] == ["reset-button", "dark-mode"]
    for slug in ("reset-button", "dark-mode"):
        assert _tag_exists(app, env, f"feature/{slug}/accepted")


ASK_COMMANDS = """\
$BULL night budget
$BULL night fix dark-mode
printf 'Where we are: night run, dark-mode.\\nWhat happened: fixing it needs a contract change.\\nOptions: change the contract, or drop the feature.\\n' | $BULL night ask dark-mode
"""


def test_a_fix_that_needs_a_decision_leaves_the_branch_queued_with_its_question(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, undo=False)
    _opt_in(bull, app)
    _session_does(stand_ins, ASK_COMMANDS)
    dark_branch = git_out(app, env, "rev-parse", "--verify", "feature/dark-mode/main")

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    assert len(_claude_calls(stand_ins)) == 1
    # reset-button merged and tagged; dark-mode is still queued (accepted on main), untagged.
    assert _tag_exists(app, env, "feature/reset-button/accepted")
    assert _is_ancestor(app, env, "feature/reset-button/main", "main")
    assert not _tag_exists(app, env, "feature/dark-mode/accepted")
    assert _queue_slugs(bull, app) == ["dark-mode"]
    assert _states(app)["dark-mode"] == "accepted"
    assert _states(app)["reset-button"] == "merged"
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert _status(bull, app)["feature"] is None
    assert git_out(app, env, "rev-parse", "--verify", "feature/dark-mode/main") != ""
    assert not _is_ancestor(app, env, "feature/dark-mode/main", "main")
    assert dark_branch  # the branch exists

    record = _record(app)
    assert [m["slug"] for m in record["merged"]] == ["reset-button"]
    assert [q["slug"] for q in record["questions"]] == ["dark-mode"]
    assert "contract change" in record["questions"][0]["text"]
    assert any(
        w["slug"] == "dark-mode" and w["outcome"] == "asks" for w in record["waiting"]
    )
    report = _report(app)
    assert "contract change" in report
    assert "Questions" in report
    assert "1 waiting" in bull_ok(bull, "status", cwd=app).stdout


def test_with_no_fixes_allowed_no_session_starts_and_the_report_says_so(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, undo=False)
    _opt_in(bull, app)
    bull_ok(bull, "config", "set", "night.max_fixes", "0", "--user", cwd=app)
    _session_does(stand_ins, FIX_COMMANDS)

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    assert _claude_calls(stand_ins) == []
    record = _record(app)
    assert [m["slug"] for m in record["merged"]] == ["reset-button"]
    assert [w["slug"] for w in record["waiting"]] == ["dark-mode"]
    assert record["waiting"][0]["outcome"] == "failed"
    assert record["fixed"] == [] and record["session"] is None
    assert "fix cap" in _report(app)
    assert _queue_slugs(bull, app) == ["dark-mode"]
    assert not _tag_exists(app, env, "feature/dark-mode/accepted")


def test_night_budget_prints_stop_past_the_stop_time_and_exits_1(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    _opt_in(bull, app)
    assert bull("night", cwd=app).returncode == 0
    record_path = app / ".bull/run/night" / f"{_today()}.json"
    assert record_path.is_file()

    outside = bull("night", "budget", cwd=app)
    assert outside.returncode != 0
    assert "night" in (outside.stdout + outside.stderr).lower()

    inside = dict(env, BULL_NIGHT_RECORD=str(record_path))
    go = bull("night", "budget", cwd=app, env=inside)
    assert go.returncode == 0, go.stdout + go.stderr
    assert go.stdout.strip() == "GO"

    past = dict(inside, BULL_NIGHT_STOP="2000-01-01T06:00:00+00:00")
    stop = bull("night", "budget", cwd=app, env=past)
    assert stop.returncode == 1
    assert stop.stdout.startswith("STOP: ")
    assert "stop" in stop.stdout.lower()

    future = dict(inside, BULL_NIGHT_STOP="2999-01-01T06:00:00+00:00")
    assert bull("night", "budget", cwd=app, env=future).stdout.strip() == "GO"


def test_a_queue_run_is_refused_while_a_night_holds_the_lock(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, undo=False)
    _opt_in(bull, app)
    out = stand_ins["actions"].with_name("hand-run.out")
    code = stand_ins["actions"].with_name("hand-run.code")
    _session_does(
        stand_ins,
        f"cd '{app}'\n"
        f"set +e\nenv -u BULL_QUEUE_LOCK -u BULL_BASE_BRANCH -u BULL_NIGHT_RECORD -u BULL_NIGHT_STOP $BULL queue run > '{out}' 2>&1\necho $? > '{code}'\nset -e\n",
    )

    night = bull("night", cwd=app)

    assert night.returncode != 0, night.stdout + night.stderr
    assert len(_claude_calls(stand_ins)) == 1
    assert int(code.read_text()) != 0
    assert "a night run is merging" in out.read_text()
    # The night's own merge of reset-button stands; nothing the hand run did changed the queue.
    assert _queue_slugs(bull, app) == ["dark-mode"]
    assert not _tag_exists(app, env, "feature/dark-mode/accepted")


def test_a_lock_left_by_a_process_that_no_longer_runs_is_taken_over(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
) -> None:
    import socket
    from datetime import datetime

    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    gone = subprocess.Popen(["true"])
    gone.wait()
    lock = app / ".git" / "bull-queue.lock"
    lock.write_text(
        json.dumps(
            {
                "format": 1,
                "token": "left-behind",
                "holder": "night",
                "pid": gone.pid,
                "host": socket.gethostname(),
                "since": datetime.now(UTC).isoformat(),
            }
        ),
        encoding="utf-8",
    )

    done = bull("queue", "run", "--json", cwd=app)

    assert done.returncode == 0, done.stdout + done.stderr
    results = {r["slug"]: r["outcome"] for r in json.loads(done.stdout)["results"]}
    assert results == {"reset-button": "merged", "dark-mode": "merged"}
    assert not lock.exists()
    assert _tag_exists(app, env, "feature/dark-mode/accepted")


def test_schedule_on_without_launchctl_is_refused(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    journey_home: Path,
    tools_bin: Path,
    stand_ins: dict[str, Path],
) -> None:
    from tests.journey.conftest import new_accepted_tally_app

    env = journey_env
    app = new_accepted_tally_app(bull, tmp_path, env)
    bare = dict(
        env, PATH=os.pathsep.join([str(tools_bin), str(stand_ins["claude_bin"])])
    )

    refused = bull("queue", "schedule", "on", cwd=app, env=bare)

    assert refused.returncode != 0
    assert "launchd" in (refused.stdout + refused.stderr)
    assert not (journey_home / PLIST).exists()
    assert not (journey_home / ".config/bull/night.json").exists()
    assert "tally" not in bull_ok(bull, "queue", "schedule", cwd=app).stdout


def test_schedule_off_for_the_last_app_boots_out_the_job_and_removes_the_plist(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    journey_home: Path,
    stand_ins: dict[str, Path],
) -> None:
    from tests.journey.conftest import new_accepted_tally_app

    env = journey_env
    app = new_accepted_tally_app(bull, tmp_path, env)
    bull_ok(bull, "queue", "schedule", "on", cwd=app)
    assert (journey_home / PLIST).is_file()
    assert "tally" in bull_ok(bull, "queue", "schedule", cwd=app).stdout

    bull_ok(bull, "queue", "schedule", "off", cwd=app)

    assert not (journey_home / PLIST).exists()
    calls = _launchctl_calls(stand_ins)
    assert calls[0].startswith("bootstrap ")
    assert calls[-1].startswith("bootout ") and "bull.night" in calls[-1]
    assert "tally" not in bull_ok(bull, "queue", "schedule", cwd=app).stdout
    again = bull("queue", "schedule", "off", cwd=app)
    assert again.returncode != 0
    assert "does not take part" in again.stdout + again.stderr
