"""Journey 14: several apps at a glance (registry, session state, tmux)."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from functools import partial
from pathlib import Path

import pytest

from tests.journey.conftest import BullRunner, bull_ok

SESSION_NAME = re.compile(r"^bull-[A-Za-z0-9_-]+-[0-9a-f]{6}$")


def _apps(bull: BullRunner, cwd: Path) -> list[dict[str, object]]:
    done = bull_ok(bull, "apps", "--json", cwd=cwd)
    payload = json.loads(done.stdout)
    assert payload["schema_version"] == 1
    apps: list[dict[str, object]] = payload["apps"]
    return apps


def _status(bull: BullRunner, app: Path) -> dict[str, object]:
    done = bull_ok(bull, "status", "--json", cwd=app)
    payload: dict[str, object] = json.loads(done.stdout)
    return payload


def _statusline_input(app: Path) -> str:
    now = int(time.time())
    return json.dumps(
        {
            "cwd": str(app),
            "workspace": {"current_dir": str(app)},
            "model": {"display_name": "Sonnet"},
            "rate_limits": {
                "five_hour": {"used_percentage": 37.0, "resets_at": now + 3600},
                "seven_day": {"used_percentage": 12.0, "resets_at": now + 86400},
            },
        }
    )


def _hook(bull: BullRunner, name: str, app: Path, payload: dict[str, object]) -> None:
    body = {"cwd": str(app), **payload}
    done = bull("hook", name, cwd=app, stdin=json.dumps(body))
    assert done.returncode == 0, f"bull hook {name}: {done.stdout}{done.stderr}"


def _init(bull: BullRunner, tmp_path: Path, name: str) -> Path:
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(exist_ok=True)
    app = apps_dir / name
    bull_ok(bull, "init", str(app), cwd=tmp_path)
    return app


def _entry(bull: BullRunner, cwd: Path, app: Path) -> dict[str, object]:
    matches = [a for a in _apps(bull, cwd) if a["path"] == str(app.resolve())]
    assert len(matches) == 1, f"{app} not listed once in bull apps --json"
    return matches[0]


def _no_tmux_env(journey_env: dict[str, str], tmp_path: Path) -> dict[str, str]:
    """The journey environment with a PATH that holds no tmux, whatever the machine has."""
    path_dirs = journey_env["PATH"].split(os.pathsep)
    kept = [d for d in path_dirs if d not in ("/usr/bin", "/bin")]
    # /usr/bin and /bin may hold tmux on some machines: replace them with links to what's needed.
    extra = tmp_path / "no-tmux-bin"
    extra.mkdir()
    for tool in ("sh", "env"):
        real = shutil.which(tool, path="/usr/bin:/bin")
        if real:
            (extra / tool).symlink_to(real)
    return {**journey_env, "PATH": os.pathsep.join([*kept, str(extra)])}


def test_several_apps_at_a_glance(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    tally = _init(bull, tmp_path, "tally")
    notes = _init(bull, tmp_path, "notes")

    # `notes` predates the registry: remove it, then `bull open --print-command` records it.
    bull_ok(bull, "apps", "forget", str(notes), cwd=tmp_path)
    assert [a["name"] for a in _apps(bull, tmp_path)] == ["tally"]
    bull_ok(bull, "open", "--print-command", cwd=notes)

    listed = _apps(bull, tmp_path)
    assert [a["name"] for a in listed] == ["notes", "tally"]
    for entry, app in zip(listed, (notes, tally), strict=True):
        assert entry["path"] == str(app.resolve())
        assert Path(str(entry["path"])).is_absolute()
        assert entry["kind"] == "app"
        assert entry["exists"] is True
        assert entry["running"] is False
        assert SESSION_NAME.match(str(entry["tmux_session"]))
        assert str(entry["tmux_session"]).startswith(f"bull-{app.name}-")
    assert listed[0]["tmux_session"] != listed[1]["tmux_session"]

    # Opening again changes nothing.
    bull_ok(bull, "open", "--print-command", cwd=notes)
    assert _apps(bull, tmp_path) == listed

    # The orchestrator asks a question in tally.
    bull_ok(bull, "status", "asking", "approve the memo", cwd=tally)
    done = bull("statusline", cwd=tally, stdin=_statusline_input(tally))
    assert done.returncode == 0, done.stderr
    status = _status(bull, tally)
    assert status["schema_version"] == 1
    session = status["session"]
    assert isinstance(session, dict)
    assert session["asking"]["what"] == "approve the memo"
    usage = status["usage"]
    assert isinstance(usage, dict)
    assert usage["five_hour"] == 37.0
    assert usage["weekly"] == 12.0

    # The human replies: the question clears and the session is working.
    _hook(
        bull,
        "human-reply",
        tally,
        {"hook_event_name": "UserPromptSubmit", "prompt": "yes"},
    )
    session = _status(bull, tally)["session"]
    assert isinstance(session, dict)
    assert session["asking"] is None
    assert session["activity"] == "working"

    # The turn ends: idle, with its time.
    _hook(bull, "stop", tally, {"hook_event_name": "Stop"})
    session = _status(bull, tally)["session"]
    assert isinstance(session, dict)
    assert session["asking"] is None
    assert session["activity"] == "idle"
    assert session["activity_since"]


def test_several_apps_at_a_glance_deleted_app_is_listed_missing_and_can_be_forgotten(
    bull: BullRunner, tmp_path: Path
) -> None:
    tally = _init(bull, tmp_path, "tally")
    notes = _init(bull, tmp_path, "notes")
    resolved_notes = notes.resolve()
    shutil.rmtree(notes)

    entries = {str(a["name"]): a for a in _apps(bull, tally)}
    assert set(entries) == {"tally", "notes"}
    assert entries["notes"]["exists"] is False
    assert entries["tally"]["exists"] is True
    plain = bull_ok(bull, "apps", cwd=tally).stdout
    assert "missing" in plain

    done = bull_ok(bull, "apps", "forget", str(resolved_notes), cwd=tally)
    assert "forgot" in done.stdout
    assert [a["name"] for a in _apps(bull, tally)] == ["tally"]

    again = bull("apps", "forget", str(resolved_notes), cwd=tally)
    assert again.returncode != 0
    assert "not registered" in again.stdout + again.stderr
    assert [a["name"] for a in _apps(bull, tally)] == ["tally"]


def test_several_apps_at_a_glance_without_tmux_open_tmux_is_refused_and_doctor_passes(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    app = _init(bull, tmp_path, "tally")
    env = _no_tmux_env(journey_env, tmp_path)
    assert shutil.which("tmux", path=env["PATH"]) is None

    refused = bull("open", "--tmux", "--print-command", cwd=app, env=env)
    assert refused.returncode != 0
    text = refused.stdout + refused.stderr
    assert "tmux is not installed" in text
    assert "install tmux" in text
    assert "tmux new-session" not in refused.stdout
    assert not (app / ".bull" / "plugin").exists(), "nothing may be rendered"

    doctor = bull("doctor", "--json", cwd=app, env=env)
    assert doctor.returncode == 0, doctor.stdout + doctor.stderr
    report = json.loads(doctor.stdout)
    assert report["ok"] is True
    optional = report["optional"]
    assert len(optional) == 1
    assert "tmux" in optional[0]["item"]
    assert optional[0]["ok"] is False
    assert "install tmux" in optional[0]["fix"]

    plain = bull("doctor", cwd=app, env=env)
    assert plain.returncode == 0
    assert "Optional" in plain.stdout


@pytest.fixture
def tmux_env(journey_env: dict[str, str], tmp_path: Path) -> Iterator[dict[str, str]]:
    """The journey environment with tmux on PATH and a private tmux server socket folder."""
    real = shutil.which("tmux")
    if real is None:
        pytest.skip("tmux is not installed")
    tools = tmp_path / "tmux-bin"
    tools.mkdir()
    (tools / "tmux").symlink_to(real)
    # Socket paths are length-limited, so keep the folder short.
    socket_dir = tempfile.mkdtemp(prefix="bj14")
    env = {
        **journey_env,
        "PATH": os.pathsep.join([str(tools), journey_env["PATH"]]),
        "TMUX_TMPDIR": socket_dir,
    }
    env.pop("TMUX", None)
    try:
        yield env
    finally:
        subprocess.run([real, "kill-server"], env=env, capture_output=True, check=False)
        shutil.rmtree(socket_dir, ignore_errors=True)


def test_several_apps_at_a_glance_with_tmux_a_running_session_is_attached(
    bull: BullRunner, tmp_path: Path, tmux_env: dict[str, str]
) -> None:
    run: BullRunner = partial(bull, env=tmux_env)
    app = _init(run, tmp_path, "tally")
    name = str(_entry(run, tmp_path, app)["tmux_session"])

    fresh = bull_ok(run, "open", "--tmux", "--print-command", cwd=app)
    argv = shlex.split(fresh.stdout.strip())
    assert argv[:2] == ["tmux", "new-session"]
    assert name in argv

    tmux = shutil.which("tmux", path=tmux_env["PATH"])
    assert tmux
    try:
        started = subprocess.run(
            [tmux, "new-session", "-d", "-s", name, "sleep 300"],
            env=tmux_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert started.returncode == 0, started.stderr
        assert _entry(run, tmp_path, app)["running"] is True

        attach = bull_ok(run, "open", "--tmux", "--print-command", cwd=app)
        argv = shlex.split(attach.stdout.strip())
        assert argv[:2] == ["tmux", "attach-session"]
        assert "new-session" not in argv
    finally:
        subprocess.run(
            [tmux, "kill-session", "-t", f"={name}"],
            env=tmux_env,
            capture_output=True,
            check=False,
        )
    assert _entry(run, tmp_path, app)["running"] is False
