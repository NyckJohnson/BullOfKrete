"""Tests for `bull.Modules.restart.timer` (`RestartTimer`), feature auto-resume-after-usage-pause.

The memo names no construction for timer.py, so the tests fix one:
`RestartTimer(runner: Runner, files: Files, env: Mapping[str, str], bull_script: Path)`; the
LaunchAgents folder is `<env["HOME"]>/Library/LaunchAgents`. Methods:
`label(name: str) -> str`, `plist_path(name: str) -> Path`,
`install(root: Path, name: str, at: datetime) -> None` and `remove(name: str) -> None`.
A failing `launchctl` raises `RestartError` carrying its output. The tests never run a real
`launchctl`; they read the plist back with plistlib and check the calls a `MockRunner` records.
"""

from __future__ import annotations

import json
import os
import plistlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from bull.Modules.foundation.Contracts import Files, RunResult
from bull.Modules.foundation.mocks import MockRunner
from bull.Modules.restart.Contracts import RestartError
from bull.Modules.restart.timer import RestartTimer

BULL = Path("/opt/tools/bin/bull")
AT = datetime(2026, 12, 3, 14, 5, 0, tzinfo=UTC)
NAME = "bull-tally"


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
            return RunResult(
                tuple(argv), 5, "", "Boot-out failed: 5: Input/output error", 0.0
            )
        return result


class Rig:
    def __init__(self, base: Path, env: dict[str, str] | None = None) -> None:
        self.base = base
        self.home = base / "home"
        self.home.mkdir()
        self.root = base / "app"
        self.root.mkdir()
        self.runner = MockRunner()
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/opt/x/bin"}
        if env:
            self.env.update(env)
        self.timer = RestartTimer(self.runner, DiskFiles(), self.env, BULL)

    @property
    def plist_path(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"bull.restart.{NAME}.plist"

    def plist(self) -> dict[str, Any]:
        data = plistlib.loads(self.plist_path.read_bytes())
        assert isinstance(data, dict)
        return data

    def launchctl(self) -> list[tuple[str, ...]]:
        return [
            argv
            for argv in [
                cast(tuple[str, ...], args[0])
                for name, args in self.runner.calls
                if name == "run"
            ]
            if argv and argv[0] == "launchctl"
        ]

    def verbs(self, verb: str) -> list[tuple[str, ...]]:
        return [argv for argv in self.launchctl() if len(argv) > 1 and argv[1] == verb]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path.resolve())


def test_label_is_bull_restart_and_the_session_name(rig: Rig) -> None:
    assert rig.timer.label(NAME) == f"bull.restart.{NAME}"


def test_plist_is_in_the_launch_agents_folder_under_home(rig: Rig) -> None:
    assert rig.timer.plist_path(NAME) == rig.plist_path


def test_install_writes_the_plist_with_the_label(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert rig.plist_path.is_file()
    assert rig.plist()["Label"] == f"bull.restart.{NAME}"


def test_plist_runs_restart_run_for_the_app(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert rig.plist()["ProgramArguments"] == [
        str(BULL),
        "restart",
        "run",
        "--app",
        str(rig.root),
    ]


def test_plist_starts_at_the_local_time_of_at(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    local = AT.astimezone()
    assert rig.plist()["StartCalendarInterval"] == {
        "Month": local.month,
        "Day": local.day,
        "Hour": local.hour,
        "Minute": local.minute,
    }


def test_plist_uses_the_local_clock_not_utc_for_an_aware_time(rig: Rig) -> None:
    other = datetime(2026, 1, 31, 23, 59, 0, tzinfo=UTC)
    rig.timer.install(rig.root, NAME, other)
    local = other.astimezone()
    interval = rig.plist()["StartCalendarInterval"]
    assert (interval["Month"], interval["Day"]) == (local.month, local.day)
    assert (interval["Hour"], interval["Minute"]) == (local.hour, local.minute)


def test_plist_carries_path_and_no_xdg_variables_when_unset(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert rig.plist()["EnvironmentVariables"] == {"PATH": "/usr/bin:/bin:/opt/x/bin"}


def test_plist_carries_xdg_variables_when_set(tmp_path: Path) -> None:
    rig = Rig(
        tmp_path.resolve(),
        env={
            "XDG_CONFIG_HOME": "/somewhere/config",
            "XDG_DATA_HOME": "/somewhere/data",
        },
    )
    rig.timer.install(rig.root, NAME, AT)
    assert rig.plist()["EnvironmentVariables"] == {
        "PATH": "/usr/bin:/bin:/opt/x/bin",
        "XDG_CONFIG_HOME": "/somewhere/config",
        "XDG_DATA_HOME": "/somewhere/data",
    }


def test_plist_carries_only_the_xdg_variable_that_is_set(tmp_path: Path) -> None:
    rig = Rig(tmp_path.resolve(), env={"XDG_DATA_HOME": "/somewhere/data"})
    rig.timer.install(rig.root, NAME, AT)
    assert rig.plist()["EnvironmentVariables"] == {
        "PATH": "/usr/bin:/bin:/opt/x/bin",
        "XDG_DATA_HOME": "/somewhere/data",
    }


def test_plist_appends_output_to_the_restart_log(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    log = str(rig.root / ".bull" / "run" / "restart.log")
    data = rig.plist()
    assert data["StandardOutPath"] == log
    assert data["StandardErrorPath"] == log


def test_install_bootstraps_the_plist_into_the_gui_domain(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert rig.verbs("bootstrap") == [
        ("launchctl", "bootstrap", f"gui/{os.getuid()}", str(rig.plist_path))
    ]


def test_first_install_does_not_boot_anything_out(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert rig.verbs("bootout") == []


def test_install_leaves_no_temporary_files_next_to_the_plist(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    assert [p.name for p in rig.plist_path.parent.iterdir()] == [
        f"bull.restart.{NAME}.plist"
    ]


def test_reinstall_boots_out_the_loaded_job_before_bootstrapping(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    later = datetime(2026, 12, 3, 16, 40, 0, tzinfo=UTC)
    rig.timer.install(rig.root, NAME, later)
    verbs = [argv[1] for argv in rig.launchctl() if argv[1] in ("bootout", "bootstrap")]
    assert verbs == ["bootstrap", "bootout", "bootstrap"]
    assert (
        "launchctl",
        "bootout",
        f"gui/{os.getuid()}/bull.restart.{NAME}",
    ) in rig.verbs("bootout")
    local = later.astimezone()
    interval = rig.plist()["StartCalendarInterval"]
    assert (interval["Hour"], interval["Minute"]) == (local.hour, local.minute)


def test_a_failing_launchctl_is_an_error_carrying_its_output(rig: Rig) -> None:
    rig.runner.results["launchctl"] = RunResult(
        argv=("launchctl",),
        returncode=37,
        stdout="",
        stderr="Bootstrap failed: 5: Input/output error",
        seconds=0.0,
    )
    with pytest.raises(RestartError) as caught:
        rig.timer.install(rig.root, NAME, AT)
    assert "Input/output error" in caught.value.message


def test_remove_boots_out_the_job_and_deletes_the_plist(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    rig.timer.remove(NAME)
    assert rig.verbs("bootout") == [
        ("launchctl", "bootout", f"gui/{os.getuid()}/bull.restart.{NAME}")
    ]
    assert not rig.plist_path.exists()


def test_remove_with_no_plist_does_nothing(rig: Rig) -> None:
    rig.timer.remove(NAME)
    assert rig.launchctl() == []
    assert not rig.plist_path.exists()


def test_remove_leaves_another_apps_job_alone(rig: Rig) -> None:
    rig.timer.install(rig.root, NAME, AT)
    other = rig.plist_path.with_name("bull.restart.other.plist")
    other.write_bytes(plistlib.dumps({"Label": "bull.restart.other"}))
    rig.timer.remove(NAME)
    assert other.is_file()


def test_remove_with_a_failing_bootout_is_an_error_and_the_plist_is_gone(
    rig: Rig,
) -> None:
    rig.timer.install(rig.root, NAME, AT)
    rig.runner.__class__ = BootoutFailsRunner
    with pytest.raises(RestartError) as caught:
        rig.timer.remove(NAME)
    assert "Boot-out failed" in caught.value.message
    assert not rig.plist_path.exists()


@pytest.mark.parametrize("home", [None, ""])
def test_a_missing_home_is_an_error_before_any_plist_or_launchctl(
    tmp_path: Path, home: str | None
) -> None:
    rig = Rig(tmp_path.resolve())
    env = {"PATH": "/usr/bin"}
    if home is not None:
        env["HOME"] = home
    timer = RestartTimer(rig.runner, DiskFiles(), env, BULL)
    for call in (
        lambda: timer.plist_path(NAME),
        lambda: timer.install(rig.root, NAME, AT),
        lambda: timer.remove(NAME),
    ):
        with pytest.raises(RestartError) as caught:
            call()
        assert "HOME is not set" in caught.value.message
    assert rig.launchctl() == []
    assert not rig.plist_path.exists()
    assert not (rig.root / "Library").exists()
