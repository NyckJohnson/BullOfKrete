"""Tests for `bull.Modules.restart.cli` (`bull restart ...`), feature auto-resume-after-usage-pause.

Shapes chosen here (the code-writer follows them):

- `register(commands, restarts, out, err)`: `restarts(path_or_None)` returns a `Restarts`; it is
  called only when a command runs, with the `--app` path (or None).
- Every leaf, and the bare `restart`, sets `run(args, out) -> int`. Refusals (`RestartError`) are
  raised for `cli.main` to print, never printed. An empty handoff reason exits with
  `SystemExit(2)` (at parse time or when run).
- `bull restart` (no subcommand) takes `--json`.
"""

from __future__ import annotations

import argparse
import io
import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.restart import cli
from bull.Modules.restart.Contracts import (
    Handoff,
    HandoffVerdict,
    PendingRestart,
    RestartError,
    RestartKind,
)
from bull.Modules.restart.mocks import MockRestarts

RESTART_NEXT = (
    "End your turn now: the session restarts with `/clear` and `/bull:resume`."
)
STOP_NEXT = "Good point to start a fresh session; run `/bull:resume` there."


class Rig:
    def __init__(self) -> None:
        self.mock = MockRestarts()
        self.asked: list[Path | None] = []
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        cli.register(commands, self._provide, self.out, self.err)

    def _provide(self, path: Path | None) -> MockRestarts:
        self.asked.append(path)
        return self.mock

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["restart", *argv])
        out = io.StringIO()
        code: Any = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig()


# --- register ---


def test_register_calls_the_provider_only_when_a_command_runs(rig: Rig) -> None:
    rig.parser.parse_args(["restart", "run"])
    assert rig.asked == []
    assert rig.mock.calls == []


@pytest.mark.parametrize("argv", [[], ["handoff", "x"], ["run"]])
def test_every_restart_command_sets_a_run_function(rig: Rig, argv: list[str]) -> None:
    assert callable(rig.parser.parse_args(["restart", *argv]).run)


# --- restart handoff ---


def test_handoff_restart_prints_the_reason_and_the_end_turn_line(rig: Rig) -> None:
    code, out = rig.run("handoff", "Counter merged")
    assert code == 0
    assert out.splitlines() == ["RESTART: Counter merged", RESTART_NEXT]
    assert ("handoff", ("Counter merged",)) in rig.mock.calls


def test_handoff_stop_prints_why_and_the_fresh_session_line(rig: Rig) -> None:
    rig.mock.handoff_result = Handoff(HandoffVerdict.STOP, "tmux is not installed")
    code, out = rig.run("handoff", "Counter merged")
    assert code == 0
    assert out.splitlines() == ["STOP: tmux is not installed", STOP_NEXT]


def test_handoff_with_an_empty_reason_is_a_usage_error(rig: Rig) -> None:
    with pytest.raises(SystemExit) as raised:
        rig.run("handoff", "")
    assert raised.value.code == 2
    assert ("handoff", ("",)) not in rig.mock.calls


def test_handoff_without_a_reason_is_a_usage_error(rig: Rig) -> None:
    with pytest.raises(SystemExit) as raised:
        rig.run("handoff")
    assert raised.value.code == 2


def test_handoff_asks_the_provider_for_the_current_folders_app(rig: Rig) -> None:
    rig.run("handoff", "why")
    assert rig.asked == [None]


# --- restart run ---


def test_run_prints_the_returned_line_and_exits_zero(rig: Rig) -> None:
    rig.mock.run_line = "restarted tally: 5-hour limit at 97%"
    code, out = rig.run("run")
    assert code == 0
    assert out == "restarted tally: 5-hour limit at 97%\n"
    assert ("run", ()) in rig.mock.calls


def test_run_without_app_asks_for_the_current_folders_app(rig: Rig) -> None:
    rig.run("run")
    assert rig.asked == [None]


def test_run_passes_the_app_path_to_the_provider(rig: Rig, tmp_path: Path) -> None:
    rig.run("run", "--app", str(tmp_path))
    assert rig.asked == [tmp_path]


def test_run_raises_a_restart_error_for_main_to_print(rig: Rig) -> None:
    rig.mock.error = RestartError("the session stayed busy for 10 minutes")
    with pytest.raises(RestartError, match="the session stayed busy for 10 minutes"):
        rig.run("run")


# --- restart (status) ---


def test_restart_says_nothing_pending_when_none(rig: Rig) -> None:
    rig.mock.pending_restart = None
    code, out = rig.run()
    assert code == 0
    assert out.strip() == "nothing pending"


def _pin_today(monkeypatch: pytest.MonkeyPatch, today: date) -> None:
    monkeypatch.setattr(cli, "_today", lambda: today)


def _usage(at: datetime) -> PendingRestart:
    return PendingRestart(
        RestartKind.USAGE,
        "5-hour limit at 97%",
        datetime(2026, 12, 16, 9, 42, tzinfo=UTC),
        at,
    )


def test_restart_shows_a_usage_restart_with_its_time(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert rig.mock.pending_restart is not None and rig.mock.pending_restart.at
    local = rig.mock.pending_restart.at.astimezone()
    _pin_today(monkeypatch, local.date())
    code, out = rig.run()
    lines = out.splitlines()
    assert code == 0
    assert lines[0] == "usage restart pending: 5-hour limit at 97%"
    assert lines[1] == f"  at {local:%H:%M}"


def test_restart_shows_only_the_time_when_the_restart_is_today(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = datetime(2026, 12, 16, 14, 5, tzinfo=UTC)
    rig.mock.pending_restart = _usage(at)
    local = at.astimezone()
    _pin_today(monkeypatch, local.date())
    _, out = rig.run()
    assert out.splitlines() == [
        "usage restart pending: 5-hour limit at 97%",
        f"  at {local:%H:%M}",
    ]


def test_restart_shows_the_date_when_the_restart_is_not_today(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = datetime(2026, 12, 16, 14, 5, tzinfo=UTC)
    rig.mock.pending_restart = _usage(at)
    local = at.astimezone()
    _pin_today(monkeypatch, local.date() - timedelta(days=1))
    _, out = rig.run()
    assert out.splitlines() == [
        "usage restart pending: 5-hour limit at 97%",
        f"  at {local:%Y-%m-%d %H:%M}",
    ]


def test_restart_shows_a_non_local_offset_in_local_time(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = datetime(2026, 12, 16, 14, 5, tzinfo=timezone(timedelta(hours=-11)))
    rig.mock.pending_restart = _usage(at)
    local = at.astimezone()
    _pin_today(monkeypatch, local.date())
    _, out = rig.run()
    assert out.splitlines()[1] == f"  at {local:%H:%M}"
    _pin_today(monkeypatch, local.date() + timedelta(days=3))
    _, out = rig.run()
    assert out.splitlines()[1] == f"  at {local:%Y-%m-%d %H:%M}"


def test_restart_shows_a_boundary_restart_without_a_time(rig: Rig) -> None:
    rig.mock.pending_restart = PendingRestart(
        RestartKind.BOUNDARY,
        "Counter merged",
        datetime(2026, 12, 16, 9, 42, tzinfo=UTC),
        None,
    )
    _, out = rig.run()
    assert out.splitlines() == ["boundary restart pending: Counter merged"]


def test_restart_json_with_nothing_pending(rig: Rig) -> None:
    rig.mock.pending_restart = None
    code, out = rig.run("--json")
    assert code == 0
    assert json.loads(out) == {"pending": None}


def test_restart_json_shows_a_usage_restart(rig: Rig) -> None:
    code, out = rig.run("--json")
    pending = json.loads(out)["pending"]
    assert code == 0
    assert set(pending) == {"kind", "reason", "since", "at"}
    assert pending["kind"] == "usage"
    assert pending["reason"] == "5-hour limit at 97%"
    assert "2026-12-16" in pending["since"]
    assert "2026-12-16" in pending["at"]


def test_restart_json_shows_a_boundary_restart_with_null_at(rig: Rig) -> None:
    rig.mock.pending_restart = PendingRestart(
        RestartKind.BOUNDARY,
        "Counter merged",
        datetime(2026, 12, 16, 9, 42, tzinfo=UTC),
        None,
    )
    _, out = rig.run("--json")
    pending = json.loads(out)["pending"]
    assert pending["kind"] == "boundary"
    assert pending["reason"] == "Counter merged"
    assert pending["at"] is None


def test_the_default_today_is_the_local_date_not_a_datetime() -> None:
    today = cli._today()
    assert type(today) is date
    assert today == datetime.now().date()
