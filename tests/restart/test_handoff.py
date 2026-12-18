"""Tests for the handoff and stop-hook behaviors of `LiveRestarts` (`handoff.py`).

Feature auto-resume-after-usage-pause. `handoff(reason)` and `on_stop()` are reached through
`LiveRestarts`, built as the memo's Construction line says. The detached `bull restart run`
start goes through `Runner.spawn`, which the `MockRunner` records; no process is started.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import Files
from bull.Modules.foundation.mocks import MockClock, MockRunner
from bull.Modules.notify.mocks import MockOutbox
from bull.Modules.restart.Contracts import HandoffVerdict, RestartKind
from bull.Modules.restart.mocks import MockSessionDriver
from bull.Modules.restart.restarter import LiveRestarts
from bull.Modules.settings.Contracts import SettingValue
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.status.mocks import MockSessionStore, MockStatusStore
from bull.Modules.usage.mocks import MockUsage

NOW = datetime(2026, 12, 17, 9, 0, 0).astimezone()
NIGHT = {"BULL_NIGHT_RECORD": "/tmp/night-record"}


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        return json.loads(path.read_text()) if path.exists() else None

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")


class FakeSettings(MockSettings):
    def __init__(self) -> None:
        super().__init__()
        self.extra: dict[str, SettingValue] = {
            "usage.auto_resume": True,
            "usage.resume_delay_minutes": 1,
            "session.auto_restart": True,
        }

    def get(self, key: str, part: str | None = None) -> SettingValue:
        if key in self.extra:
            return self.extra[key]
        return super().get(key, part)


class Rig:
    def __init__(self, base: Path, env: dict[str, str] | None = None) -> None:
        self.root = base / "tally"
        self.root.mkdir()
        self.clock = MockClock(NOW)
        self.settings = FakeSettings()
        self.driver = MockSessionDriver()
        self.runner = MockRunner()
        self.outbox = MockOutbox()
        self.env = {"HOME": str(base / "home"), "PATH": "/usr/bin:/bin"}
        if env:
            self.env.update(env)
        self.restarts = LiveRestarts(
            self.root,
            DiskFiles(),
            self.clock,
            self.settings,
            MockUsage(),
            MockStatusStore(),
            MockSessionStore(),
            self.driver,
            self.outbox,
            self.runner,
            self.env,
            ["/opt/tools/bin/bull"],
            lambda root: "bull-tally",
            lambda seconds: None,
        )

    @property
    def restart_json(self) -> Path:
        return self.root / ".bull" / "run" / "restart.json"

    def write_pending(self, kind: RestartKind, reason: str = "earlier") -> None:
        data = {
            "format": 1,
            "kind": kind.value,
            "reason": reason,
            "since": NOW.isoformat(),
            "at": (NOW + timedelta(hours=2)).isoformat()
            if kind is RestartKind.USAGE
            else None,
        }
        self.restart_json.parent.mkdir(parents=True, exist_ok=True)
        self.restart_json.write_text(json.dumps(data))

    def spawns(self) -> list[tuple[Any, ...]]:
        return [args for name, args in self.runner.calls if name == "spawn"]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path.resolve())


# -------------------------------------------------------------------- handoff


def test_handoff_records_a_boundary_restart_and_says_restart(rig: Rig) -> None:
    result = rig.restarts.handoff("stage 3 done")
    assert result.verdict is HandoffVerdict.RESTART
    assert result.reason == "stage 3 done"
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.BOUNDARY
    assert pending.reason == "stage 3 done"
    assert pending.at is None
    assert pending.since == NOW


def test_handoff_replaces_a_pending_restart(rig: Rig) -> None:
    rig.write_pending(RestartKind.USAGE, "5-hour usage 97%")
    rig.restarts.handoff("stage 3 done")
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.BOUNDARY
    assert pending.reason == "stage 3 done"


def test_handoff_stops_when_auto_restart_is_off(rig: Rig) -> None:
    rig.settings.extra["session.auto_restart"] = False
    result = rig.restarts.handoff("stage 3 done")
    assert result.verdict is HandoffVerdict.STOP
    assert result.reason == "automatic restarts are off (`session.auto_restart`)"
    assert rig.restarts.pending() is None


def test_handoff_stops_when_tmux_is_not_installed(rig: Rig) -> None:
    rig.driver.is_available = False
    result = rig.restarts.handoff("stage 3 done")
    assert result.verdict is HandoffVerdict.STOP
    assert result.reason == "tmux is not installed"
    assert rig.restarts.pending() is None


def test_handoff_stops_when_not_inside_the_apps_tmux_session(rig: Rig) -> None:
    rig.driver.is_inside = False
    result = rig.restarts.handoff("stage 3 done")
    assert result.verdict is HandoffVerdict.STOP
    assert result.reason == (
        "this session doesn't run in the app's tmux session "
        "(open it with `bull open --tmux`)"
    )
    assert rig.restarts.pending() is None


def test_handoff_stops_inside_a_night_run(tmp_path: Path) -> None:
    rig = Rig(tmp_path.resolve(), NIGHT)
    result = rig.restarts.handoff("stage 3 done")
    assert result.verdict is HandoffVerdict.STOP
    assert result.reason == "inside a night run"
    assert rig.restarts.pending() is None


def test_handoff_a_stop_leaves_an_existing_pending_restart_alone(rig: Rig) -> None:
    rig.write_pending(RestartKind.USAGE, "5-hour usage 97%")
    rig.settings.extra["session.auto_restart"] = False
    rig.restarts.handoff("stage 3 done")
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.USAGE
    assert pending.reason == "5-hour usage 97%"


def test_handoff_refusals_come_in_order(tmp_path: Path) -> None:
    rig = Rig(tmp_path.resolve(), NIGHT)
    rig.settings.extra["session.auto_restart"] = False
    rig.driver.is_available = False
    rig.driver.is_inside = False
    assert rig.restarts.handoff("x").reason.startswith("automatic restarts are off")
    rig.settings.extra["session.auto_restart"] = True
    assert rig.restarts.handoff("x").reason == "tmux is not installed"
    rig.driver.is_available = True
    assert rig.restarts.handoff("x").reason.startswith(
        "this session doesn't run in the app's tmux session"
    )
    rig.driver.is_inside = True
    assert rig.restarts.handoff("x").reason == "inside a night run"


# -------------------------------------------------------------------- on_stop


def test_on_stop_starts_a_detached_restart_run_for_a_boundary_restart(rig: Rig) -> None:
    rig.driver.is_inside = True
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    assert rig.restarts.on_stop() is True
    spawns = rig.spawns()
    assert len(spawns) == 1
    argv = tuple(spawns[0][0])
    assert argv[0] == "/opt/tools/bin/bull"
    assert argv[-4:] == ("restart", "run", "--app", str(rig.root))


def test_on_stop_appends_the_output_to_the_restart_log(rig: Rig) -> None:
    rig.driver.is_inside = True
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.on_stop()
    assert rig.spawns()[0][3] == rig.root / ".bull" / "run" / "restart.log"


def test_on_stop_leaves_the_pending_restart_for_the_run_to_clear(rig: Rig) -> None:
    rig.driver.is_inside = True
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.on_stop()
    assert rig.restarts.pending() is not None


def test_on_stop_outside_the_apps_tmux_session_starts_nothing_and_keeps_the_restart(
    rig: Rig,
) -> None:
    rig.driver.is_inside = False
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    assert rig.restarts.on_stop() is False
    assert rig.spawns() == []
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.BOUNDARY
    assert pending.reason == "stage 3 done"


def test_on_stop_does_nothing_with_nothing_pending(rig: Rig) -> None:
    assert rig.restarts.on_stop() is False
    assert rig.spawns() == []


def test_on_stop_leaves_a_usage_restart_to_its_timer(rig: Rig) -> None:
    rig.write_pending(RestartKind.USAGE, "5-hour usage 97%")
    assert rig.restarts.on_stop() is False
    assert rig.spawns() == []


def test_on_stop_does_nothing_inside_a_night_run(tmp_path: Path) -> None:
    rig = Rig(tmp_path.resolve(), NIGHT)
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    assert rig.restarts.on_stop() is False
    assert rig.spawns() == []
