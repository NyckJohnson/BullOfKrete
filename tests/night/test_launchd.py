"""Tests for `bull.Modules.night.launchd` (`Launchd`), feature night-run.

The memo names no methods for `Launchd` ("its operations are written by the code-writer"), so the
job is driven through `LiveQueueSchedule.on` and `off`, the only callers, and checked through the
plist on disk (parsed with plistlib) and the `launchctl` calls a `MockRunner` records.
"""

from __future__ import annotations

import json
import os
import plistlib
from pathlib import Path
from typing import Any, cast

import pytest

from bull.Modules.foundation.Contracts import AppLayout, Files, RunResult
from bull.Modules.foundation.mocks import MockLayouts, MockRunner, sample_layout
from bull.Modules.night.Contracts import NightError
from bull.Modules.night.launchd import Launchd
from bull.Modules.night.schedule import LiveQueueSchedule

BULL = Path("/opt/tools/bin/bull")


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


class DiskLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__(base)
        self.base = base

    def at(self, root: Path) -> AppLayout:
        return sample_layout(root)

    def find(self, start: Path) -> AppLayout | None:
        layout = sample_layout(start)
        return layout if layout.status_file.exists() else None

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


class FakeSettings:
    def __init__(self) -> None:
        self.values: dict[str, object] = {"night.hour": 1, "night.stop_at": 6}

    def get(self, key: str, part: str | None = None) -> object:
        return self.values[key]


class Rig:
    def __init__(self, base: Path, env: dict[str, str] | None = None) -> None:
        self.base = base
        self.home = base / "home"
        self.home.mkdir()
        self.runner = MockRunner()
        self.runner.tools["launchctl"] = Path("/bin/launchctl")
        self.settings = FakeSettings()
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/opt/x/bin"}
        if env:
            self.env.update(env)
        files = DiskFiles()
        self.schedule = LiveQueueSchedule(
            DiskLayouts(base),
            files,
            self.settings,  # type: ignore[arg-type]
            Launchd(self.runner, files, self.env, BULL),
        )

    @property
    def plist_path(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / "bull.night.plist"

    def plist(self) -> dict[str, Any]:
        data = plistlib.loads(self.plist_path.read_bytes())
        assert isinstance(data, dict)
        return data

    def make_app(self, name: str) -> Path:
        root = (self.base / "apps" / name).resolve()
        status = sample_layout(root).status_file
        status.parent.mkdir(parents=True)
        status.write_text(
            json.dumps(
                {
                    "format": 1,
                    "kind": "app",
                    "stage": 6,
                    "checkpoints": ["app-accepted"],
                    "modules": [],
                    "adoption": None,
                }
            )
        )
        return root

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


def test_plist_is_at_the_launch_agents_folder_under_home(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist_path.is_file()


def test_plist_has_the_label(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist()["Label"] == "bull.night"


def test_plist_runs_the_bull_script_with_night_scheduled(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist()["ProgramArguments"] == [str(BULL), "night", "--scheduled"]


@pytest.mark.parametrize("hour", [0, 1, 13, 23])
def test_plist_starts_at_the_night_hour_on_the_hour(rig: Rig, hour: int) -> None:
    rig.settings.values["night.hour"] = hour
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist()["StartCalendarInterval"] == {"Hour": hour, "Minute": 0}


def test_plist_carries_path_and_no_xdg_config_home_when_unset(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist()["EnvironmentVariables"] == {"PATH": "/usr/bin:/bin:/opt/x/bin"}


def test_plist_carries_xdg_config_home_when_set(tmp_path: Path) -> None:
    rig = Rig(tmp_path.resolve(), env={"XDG_CONFIG_HOME": "/somewhere/config"})
    rig.schedule.on(rig.make_app("tally"))
    assert rig.plist()["EnvironmentVariables"] == {
        "PATH": "/usr/bin:/bin:/opt/x/bin",
        "XDG_CONFIG_HOME": "/somewhere/config",
    }


def test_plist_sends_output_and_errors_to_the_night_log(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    log = str(rig.base / "data" / "night" / "launchd.log")
    data = rig.plist()
    assert data["StandardOutPath"] == log
    assert data["StandardErrorPath"] == log


def test_install_bootstraps_the_plist_into_the_gui_domain(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert (
        "launchctl",
        "bootstrap",
        f"gui/{os.getuid()}",
        str(rig.plist_path),
    ) in rig.verbs("bootstrap")


def test_install_leaves_no_temporary_files_next_to_the_plist(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    assert [p.name for p in rig.plist_path.parent.iterdir()] == ["bull.night.plist"]


def test_reinstall_boots_out_the_loaded_job_before_bootstrapping(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("one"))
    rig.settings.values["night.hour"] = 4
    rig.schedule.on(rig.make_app("two"))
    verbs = [argv[1] for argv in rig.launchctl() if argv[1] in ("bootout", "bootstrap")]
    assert verbs[-2:] == ["bootout", "bootstrap"]
    assert ("launchctl", "bootout", f"gui/{os.getuid()}/bull.night") in rig.verbs(
        "bootout"
    )
    assert rig.plist()["StartCalendarInterval"] == {"Hour": 4, "Minute": 0}


def test_remove_boots_out_the_job_and_deletes_the_plist(rig: Rig) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    rig.schedule.off(app)
    assert ("launchctl", "bootout", f"gui/{os.getuid()}/bull.night") in rig.verbs(
        "bootout"
    )
    assert not rig.plist_path.exists()


def test_missing_launchctl_is_an_error_before_anything_is_written(rig: Rig) -> None:
    del rig.runner.tools["launchctl"]
    with pytest.raises(NightError) as caught:
        rig.schedule.on(rig.make_app("tally"))
    assert caught.value.message == "the night run needs launchd (macOS)"
    assert not rig.plist_path.exists()
    assert not (rig.base / "config" / "night.json").exists()
    assert rig.launchctl() == []


def test_failing_launchctl_is_an_error_carrying_its_output(rig: Rig) -> None:
    rig.runner.results["launchctl"] = RunResult(
        argv=("launchctl",),
        returncode=37,
        stdout="",
        stderr="Bootstrap failed: 5: Input/output error",
        seconds=0.0,
    )
    with pytest.raises(NightError) as caught:
        rig.schedule.on(rig.make_app("tally"))
    assert "Input/output error" in caught.value.message


# --- coverage triage: defensive cases ------------------------------------------------------


def _without_home(rig: Rig, home: str | None) -> LiveQueueSchedule:
    env = {"PATH": "/usr/bin:/bin"}
    if home is not None:
        env["HOME"] = home
    return LiveQueueSchedule(
        DiskLayouts(rig.base),
        DiskFiles(),
        rig.settings,  # type: ignore[arg-type]
        Launchd(rig.runner, DiskFiles(), env, BULL),
    )


@pytest.mark.parametrize("home", [None, ""])
def test_on_without_home_is_an_error_and_writes_nothing(
    rig: Rig, home: str | None
) -> None:
    schedule = _without_home(rig, home)
    with pytest.raises(NightError) as caught:
        schedule.on(rig.make_app("tally"))
    assert caught.value.message == "HOME is not set"
    assert not (rig.base / "config" / "night.json").exists()
    assert rig.launchctl() == []


def test_an_unreadable_plist_counts_as_not_installed_and_on_installs_it_again(
    rig: Rig,
) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    rig.plist_path.write_bytes(b"\x00 this is not a plist")
    rig.schedule.on(app)
    assert len(rig.verbs("bootstrap")) == 2
    assert rig.plist()["Label"] == "bull.night"


class _NoPlistText(DiskFiles):
    """Reads of the plist give no text, as for an unreadable file."""

    def read_text(self, path: Path) -> str | None:
        return None if path.suffix == ".plist" else super().read_text(path)


def test_installed_hour_is_none_when_the_plist_gives_no_text(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("tally"))
    launchd = Launchd(rig.runner, _NoPlistText(), rig.env, BULL)
    assert launchd.installed_hour() is None


def test_on_installs_again_when_the_plist_gives_no_text(rig: Rig) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    schedule = LiveQueueSchedule(
        DiskLayouts(rig.base),
        DiskFiles(),
        rig.settings,  # type: ignore[arg-type]
        Launchd(rig.runner, _NoPlistText(), rig.env, BULL),
    )
    schedule.on(app)
    assert len(rig.verbs("bootstrap")) == 2
