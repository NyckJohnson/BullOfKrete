"""Tests for `bull.Modules.restart.restarter` (`LiveRestarts`): after_pause, after_resume, run.

Feature auto-resume-after-usage-pause. The tests build `LiveRestarts` the way the memo's
Construction line says, with the dependencies' mocks. restart.json and the plist live in a
temporary folder (HOME points there); `launchctl` is the `MockRunner`; `sleep` is a fake that
advances the `MockClock`, so the 2 s polling and the 10-minute and 30 s limits run in no time.
Whatever the detached `bull restart run` start does goes through `Runner.spawn`.
"""

from __future__ import annotations

import json
import plistlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError, Files, RunResult
from bull.Modules.foundation.mocks import MockClock, MockRunner
from bull.Modules.notify.Contracts import NoticeKind
from bull.Modules.notify.mocks import MockOutbox
from bull.Modules.restart.Contracts import RestartError, RestartKind
from bull.Modules.restart.mocks import MockSessionDriver
from bull.Modules.restart.restarter import LiveRestarts
from bull.Modules.settings.Contracts import SettingValue
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.status.Contracts import Activity, Pause, SessionState
from bull.Modules.status.mocks import MockSessionStore, MockStatusStore
from bull.Modules.usage.Contracts import UsageCheck, UsageVerdict
from bull.Modules.usage.mocks import MockUsage

NAME = "bull-tally"
NOW = datetime(2026, 12, 17, 9, 0, 0).astimezone()
RESETS = NOW + timedelta(hours=2)
LAUNCHCTL = Path("/bin/launchctl")
BY_HAND = "resume by hand with `/bull:resume`"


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
    """The mock settings plus the keys the restart module reads."""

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


class BootoutFailsRunner(MockRunner):
    """launchctl works, except `bootout`, which fails."""

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        result = super().run(argv, cwd, env, timeout)
        if len(argv) > 1 and argv[0] == "launchctl" and argv[1] == "bootout":
            return RunResult(tuple(argv), 5, "", "Boot-out failed: 5", 0.0)
        return result


class Rig:
    def __init__(self, base: Path, runner: MockRunner | None = None) -> None:
        self.home = base / "home"
        self.home.mkdir()
        self.root = base / "tally"
        self.root.mkdir()
        self.clock = MockClock(NOW)
        self.settings = FakeSettings()
        self.usage = MockUsage()
        self.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 97%", RESETS)
        self.store = MockStatusStore()
        self.session = MockSessionStore(SessionState(None, Activity.IDLE, NOW))
        self.driver = MockSessionDriver()
        self.outbox = MockOutbox()
        self.runner = runner if runner is not None else MockRunner()
        self.runner.tools["launchctl"] = LAUNCHCTL
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        self.sleeps: list[float] = []
        self.on_sleep: Callable[[int], None] | None = None
        self.restarts = LiveRestarts(
            self.root,
            DiskFiles(),
            self.clock,
            self.settings,
            self.usage,
            self.store,
            self.session,
            self.driver,
            self.outbox,
            self.runner,
            self.env,
            ["/opt/tools/bin/bull"],
            lambda root: NAME,
            self._sleep,
        )

    def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.time = self.clock.time + timedelta(seconds=seconds)
        if self.on_sleep is not None:
            self.on_sleep(len(self.sleeps))

    @property
    def restart_json(self) -> Path:
        return self.root / ".bull" / "run" / "restart.json"

    @property
    def plist_path(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"bull.restart.{NAME}.plist"

    def plist(self) -> dict[str, Any]:
        data = plistlib.loads(self.plist_path.read_bytes())
        assert isinstance(data, dict)
        return data

    def launchctl(self, verb: str) -> list[tuple[str, ...]]:
        calls = [args[0] for name, args in self.runner.calls if name == "run"]
        return [
            tuple(argv)  # type: ignore[call-overload]
            for argv in calls
            if argv and argv[0] == "launchctl" and len(argv) > 1 and argv[1] == verb  # type: ignore[index]
        ]

    def stored(self) -> dict[str, Any] | None:
        if not self.restart_json.exists():
            return None
        data = json.loads(self.restart_json.read_text())
        assert isinstance(data, dict)
        return data

    def write_pending(
        self,
        kind: RestartKind,
        reason: str = "5-hour usage 97%",
        at: datetime | None = None,
    ) -> None:
        data = {
            "format": 1,
            "kind": kind.value,
            "reason": reason,
            "since": NOW.isoformat(),
            "at": at.isoformat() if at else None,
        }
        self.restart_json.parent.mkdir(parents=True, exist_ok=True)
        self.restart_json.write_text(json.dumps(data))

    def pause_status(self) -> None:
        self.store.status = replace(self.store.status, pause=Pause("usage", NOW, None))

    def typed(self) -> list[str]:
        return [text for _, text in self.driver.typed]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path.resolve())


def hhmm(moment: datetime) -> str:
    return moment.astimezone().strftime("%H:%M")


# ---------------------------------------------------------------- after_pause


def test_after_pause_says_it_is_off_when_auto_resume_is_false(rig: Rig) -> None:
    rig.settings.extra["usage.auto_resume"] = False
    assert rig.restarts.after_pause() == "automatic resume is off"
    assert not rig.plist_path.exists()
    assert rig.restarts.pending() is None


@pytest.mark.parametrize(
    "check",
    [
        UsageCheck(UsageVerdict.OK, "fine", None),
        UsageCheck(UsageVerdict.UNKNOWN, "no data", None),
        UsageCheck(UsageVerdict.PAUSE, "5-hour usage 97%", None),
    ],
)
def test_after_pause_without_a_pause_or_reset_time_says_resume_by_hand(
    rig: Rig, check: UsageCheck
) -> None:
    rig.usage.result = check
    assert rig.restarts.after_pause() == f"no reset time known: {BY_HAND}"
    assert not rig.plist_path.exists()
    assert rig.restarts.pending() is None


def test_after_pause_without_tmux_says_it_is_not_installed(rig: Rig) -> None:
    rig.driver.is_available = False
    assert rig.restarts.after_pause() == f"tmux is not installed: {BY_HAND}"
    assert not rig.plist_path.exists()
    assert rig.restarts.pending() is None


def test_after_pause_without_launchctl_says_it_needs_launchd(rig: Rig) -> None:
    del rig.runner.tools["launchctl"]
    assert (
        rig.restarts.after_pause()
        == f"automatic resume needs launchd (macOS): {BY_HAND}"
    )
    assert not rig.plist_path.exists()
    assert rig.restarts.pending() is None


def test_after_pause_refusals_come_in_order(rig: Rig) -> None:
    rig.settings.extra["usage.auto_resume"] = False
    rig.usage.result = UsageCheck(UsageVerdict.OK, "fine", None)
    rig.driver.is_available = False
    del rig.runner.tools["launchctl"]
    assert rig.restarts.after_pause() == "automatic resume is off"
    rig.settings.extra["usage.auto_resume"] = True
    assert rig.restarts.after_pause() == f"no reset time known: {BY_HAND}"
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 97%", RESETS)
    assert rig.restarts.after_pause() == f"tmux is not installed: {BY_HAND}"
    rig.driver.is_available = True
    assert (
        rig.restarts.after_pause()
        == f"automatic resume needs launchd (macOS): {BY_HAND}"
    )


def test_after_pause_schedules_the_reset_plus_the_delay_and_says_when(
    rig: Rig,
) -> None:
    rig.settings.extra["usage.resume_delay_minutes"] = 5
    at = RESETS + timedelta(minutes=5)
    assert rig.restarts.after_pause() == f"restarts by itself at {hhmm(at)}"
    local = at.astimezone()
    assert rig.plist()["StartCalendarInterval"] == {
        "Month": local.month,
        "Day": local.day,
        "Hour": local.hour,
        "Minute": local.minute,
    }


def test_after_pause_installs_the_job_for_the_apps_session(rig: Rig) -> None:
    rig.restarts.after_pause()
    assert rig.plist()["Label"] == f"bull.restart.{NAME}"
    assert rig.plist()["ProgramArguments"][-4:] == [
        "restart",
        "run",
        "--app",
        str(rig.root),
    ]
    assert len(rig.launchctl("bootstrap")) == 1


def test_after_pause_writes_a_usage_restart_with_the_checks_reason(rig: Rig) -> None:
    rig.settings.extra["usage.resume_delay_minutes"] = 3
    rig.restarts.after_pause()
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.USAGE
    assert pending.reason == "5-hour usage 97%"
    assert pending.at == RESETS + timedelta(minutes=3)


def test_after_pause_adds_the_date_when_the_time_is_not_today(rig: Rig) -> None:
    rig.usage.result = UsageCheck(
        UsageVerdict.PAUSE, "weekly usage 96%", RESETS + timedelta(days=2)
    )
    line = rig.restarts.after_pause()
    at = RESETS + timedelta(days=2, minutes=1)
    assert line.startswith("restarts by itself at ")
    assert hhmm(at) in line
    assert len(line) > len(f"restarts by itself at {hhmm(at)}")


def test_after_pause_a_failing_launchctl_leaves_nothing_pending(rig: Rig) -> None:
    rig.runner.results["launchctl"] = RunResult(
        ("launchctl",), 37, "", "Bootstrap failed: 5: Input/output error", 0.0
    )
    line = rig.restarts.after_pause()
    assert line.startswith("couldn't schedule the restart: ")
    assert "Input/output error" in line
    assert line.endswith(f": {BY_HAND}")
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()


@pytest.mark.parametrize("delay", [True, "5", 2.5, None])
def test_after_pause_counts_a_delay_that_is_not_an_int_as_zero(
    rig: Rig, delay: Any
) -> None:
    rig.settings.extra["usage.resume_delay_minutes"] = delay
    rig.restarts.after_pause()
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.at == RESETS


# --------------------------------------------------------------- after_resume


def test_after_resume_removes_the_job_and_a_pending_usage_restart(rig: Rig) -> None:
    rig.restarts.after_pause()
    rig.restarts.after_resume()
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()
    assert len(rig.launchctl("bootout")) == 1


def test_after_resume_leaves_a_boundary_restart(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.after_resume()
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.BOUNDARY


def test_after_resume_with_nothing_pending_does_nothing(rig: Rig) -> None:
    rig.restarts.after_resume()
    assert rig.restarts.pending() is None
    assert rig.launchctl("bootout") == []


def test_after_resume_survives_a_failing_job_removal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig(tmp_path.resolve(), BootoutFailsRunner())
    rig.restarts.after_pause()
    rig.restarts.after_resume()
    assert rig.restarts.pending() is None
    err = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err) == 1


# ------------------------------------------------------------------------ run


def test_run_with_nothing_pending_says_so(rig: Rig) -> None:
    assert rig.restarts.run() == "nothing to restart"
    assert rig.typed() == []
    assert rig.driver.started == []


def test_run_with_nothing_pending_removes_a_leftover_job(rig: Rig) -> None:
    rig.restarts.after_pause()
    rig.restart_json.unlink()
    assert rig.restarts.run() == "nothing to restart"
    assert not rig.plist_path.exists()


def test_run_a_cleared_pause_removes_the_job_and_the_restart(rig: Rig) -> None:
    rig.restarts.after_pause()
    assert rig.store.status.pause is None
    assert rig.restarts.run() == "the pause was already cleared"
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()
    assert rig.typed() == [] and rig.driver.started == []
    assert rig.outbox.notices == []


def test_run_still_over_a_limit_reinstalls_the_job_for_the_new_reset(rig: Rig) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    later = RESETS + timedelta(hours=3)
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 99%", later)
    at = later + timedelta(minutes=1)
    assert rig.restarts.run() == f"still over a limit: restarts at {hhmm(at)}"
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.at == at
    assert rig.plist()["StartCalendarInterval"]["Hour"] == at.astimezone().hour
    assert rig.typed() == [] and rig.driver.started == []


def test_run_still_paused_without_a_reset_time_leaves_nothing_pending(rig: Rig) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 99%", None)
    assert rig.restarts.run() == f"no reset time known: {BY_HAND}"
    assert rig.restarts.pending() is None
    assert rig.typed() == [] and rig.driver.started == []


@pytest.mark.parametrize("verdict", [UsageVerdict.OK, UsageVerdict.UNKNOWN])
def test_run_goes_on_when_the_usage_is_ok_or_unknown(
    rig: Rig, verdict: UsageVerdict
) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(verdict, "fine", None)
    assert rig.restarts.run() == "restarted tally: 5-hour usage 97%"
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_a_boundary_restart_does_not_look_at_the_pause(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 99%", RESETS)
    assert rig.restarts.run() == "restarted tally: stage 3 done"
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_types_clear_then_resume_into_an_idle_session(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.run()
    assert rig.driver.typed == [
        (rig.root, "/clear"),
        (rig.root, "/bull:resume"),
    ]
    assert rig.driver.started == []


def test_run_does_not_wait_when_the_session_is_idle_and_the_start_hook_answers(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")

    def hook(count: int) -> None:
        rig.session.state = SessionState(None, Activity.IDLE, rig.clock.time)

    rig.on_sleep = hook
    rig.restarts.run()
    assert sum(rig.sleeps) < 30
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_waits_for_a_busy_session_to_go_idle_polling_every_two_seconds(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.session.state = SessionState(None, Activity.WORKING, NOW)

    def finish(count: int) -> None:
        if count == 3:
            rig.session.state = SessionState(None, Activity.IDLE, rig.clock.time)

    rig.on_sleep = finish
    rig.restarts.run()
    assert rig.sleeps[:3] == [2.0, 2.0, 2.0]
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_types_nothing_until_the_session_is_idle(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.session.state = SessionState(None, Activity.WORKING, NOW)
    seen: list[list[str]] = []

    def finish(count: int) -> None:
        seen.append(rig.typed())
        if count == 2:
            rig.session.state = SessionState(None, Activity.IDLE, rig.clock.time)

    rig.on_sleep = finish
    rig.restarts.run()
    assert seen[0] == [] and seen[1] == []


def test_run_a_boundary_restart_gives_up_after_ten_minutes_and_clears_nothing(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.session.state = SessionState(None, Activity.WORKING, NOW)
    with pytest.raises(RestartError) as caught:
        rig.restarts.run()
    assert caught.value.message == "the session stayed busy for 10 minutes"
    assert 598 <= sum(rig.sleeps) <= 610
    assert set(rig.sleeps) == {2.0}
    assert rig.typed() == []
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.BOUNDARY
    assert rig.launchctl("bootout") == []
    assert rig.outbox.notices == []


def test_run_a_usage_restart_gives_up_after_ten_minutes_and_removes_job_and_restart(
    rig: Rig,
) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(UsageVerdict.OK, "fine", None)
    rig.session.state = SessionState(None, Activity.WORKING, NOW)
    text = f"restart failed: the session stayed busy for 10 minutes; {BY_HAND}"
    with pytest.raises(RestartError) as caught:
        rig.restarts.run()
    assert caught.value.message == text
    assert 598 <= sum(rig.sleeps) <= 610
    assert set(rig.sleeps) == {2.0}
    assert rig.typed() == [] and rig.driver.started == []
    assert rig.restarts.pending() is None
    assert not rig.restart_json.exists()
    assert not rig.plist_path.exists()
    assert len(rig.launchctl("bootout")) == 1
    assert len(rig.outbox.notices) == 1
    assert rig.outbox.notices[0][1].reason == text


def test_run_types_resume_after_thirty_seconds_when_clear_is_never_seen(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.run()
    assert 28 <= sum(rig.sleeps) <= 34
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_types_resume_as_soon_as_the_session_start_hook_records_activity(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")

    def hook(count: int) -> None:
        if count == 2:
            rig.session.state = SessionState(None, Activity.IDLE, rig.clock.time)

    rig.on_sleep = hook
    rig.restarts.run()
    assert sum(rig.sleeps) <= 10
    assert rig.typed() == ["/clear", "/bull:resume"]


def test_run_starts_the_session_when_it_is_not_running(rig: Rig) -> None:
    rig.driver.is_running = False
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    assert rig.restarts.run() == "restarted tally: stage 3 done"
    assert rig.driver.started == [(rig.root, "/bull:resume")]
    assert rig.typed() == []
    assert rig.sleeps == []


def test_run_a_usage_restart_removes_the_job_and_the_pending_restart(rig: Rig) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(UsageVerdict.OK, "fine", None)
    assert rig.restarts.run() == "restarted tally: 5-hour usage 97%"
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()


def test_run_a_boundary_restart_removes_the_pending_restart(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.run()
    assert rig.restarts.pending() is None
    assert not rig.restart_json.exists()


def test_run_adds_one_restarted_notice(rig: Rig) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.restarts.run()
    assert len(rig.outbox.notices) == 1
    notice = rig.outbox.notices[0][1]
    assert notice.kind is NoticeKind.RESTARTED
    assert notice.reason == "restarted: stage 3 done"
    assert notice.detail == ""
    assert notice.app == rig.root


def test_run_survives_a_failing_job_removal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig(tmp_path.resolve(), BootoutFailsRunner())
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(UsageVerdict.OK, "fine", None)
    assert rig.restarts.run() == "restarted tally: 5-hour usage 97%"
    assert rig.restarts.pending() is None
    assert not rig.restart_json.exists()
    assert len(rig.outbox.notices) == 1
    err = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err) == 1


@pytest.mark.parametrize("error", [BullError("outbox is down"), OSError("disk full")])
def test_run_still_succeeds_when_adding_the_notice_fails(
    rig: Rig, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.outbox.error = error
    assert rig.restarts.run() == "restarted tally: stage 3 done"
    assert rig.restarts.pending() is None
    err = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err) == 1


@pytest.mark.parametrize("fails", ["type_line", "start"])
def test_run_a_driver_failure_clears_the_restart_and_the_job_and_fails(
    rig: Rig, fails: str
) -> None:
    rig.restarts.after_pause()
    rig.pause_status()
    rig.usage.result = UsageCheck(UsageVerdict.OK, "fine", None)
    rig.driver.is_running = fails == "type_line"
    rig.driver.error = BullError("tmux died")
    with pytest.raises(RestartError) as caught:
        rig.restarts.run()
    assert "tmux died" in caught.value.message
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()
    assert len(rig.outbox.notices) == 1
    reason = rig.outbox.notices[0][1].reason
    assert reason.startswith("restart failed: ")
    assert "tmux died" in reason


def test_run_a_driver_failure_still_fails_when_the_notice_cannot_be_added(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.BOUNDARY, "stage 3 done")
    rig.driver.error = BullError("tmux died")
    rig.outbox.error = OSError("disk full")
    with pytest.raises(RestartError) as caught:
        rig.restarts.run()
    assert "tmux died" in caught.value.message
    assert rig.restarts.pending() is None


def test_pending_reads_what_after_pause_wrote(rig: Rig) -> None:
    assert rig.restarts.pending() is None
    rig.restarts.after_pause()
    pending = rig.restarts.pending()
    assert pending is not None
    assert pending.kind is RestartKind.USAGE
    assert pending.since == NOW


def test_run_still_over_a_limit_with_a_failing_reinstall_clears_the_restart(
    rig: Rig,
) -> None:
    rig.write_pending(RestartKind.USAGE, at=RESETS)
    rig.pause_status()
    rig.runner.results["launchctl"] = RunResult(
        ("launchctl",), 37, "", "Bootstrap failed: 5: Input/output error", 0.0
    )
    line = rig.restarts.run()
    assert line.startswith("couldn't schedule the restart: ")
    assert "Input/output error" in line
    assert line.endswith(f": {BY_HAND}")
    assert rig.restarts.pending() is None
    assert not rig.plist_path.exists()
    assert rig.typed() == [] and rig.driver.started == []
    assert rig.outbox.notices == []
