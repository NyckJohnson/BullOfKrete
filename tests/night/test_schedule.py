"""Tests for `bull.Modules.night.schedule` (`LiveQueueSchedule`), feature night-run.

The disk is real (a temporary folder holds the apps, the user config and data folders and HOME),
because removing the plist is not something `Files` can do. `launchctl` is a `MockRunner`.
`Launchd` is the real class: its operations are not named in the memo, so the job is observed
through the runner's calls and the plist on disk.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import cast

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
    def __init__(self, base: Path) -> None:
        self.base = base
        self.home = base / "home"
        self.home.mkdir()
        self.layouts = DiskLayouts(base)
        self.files = DiskFiles()
        self.settings = FakeSettings()
        self.runner = MockRunner()
        self.runner.tools["launchctl"] = Path("/bin/launchctl")
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        self.launchd = Launchd(self.runner, self.files, env, BULL)
        self.schedule = LiveQueueSchedule(
            self.layouts,
            self.files,
            self.settings,  # type: ignore[arg-type]
            self.launchd,
        )

    @property
    def plist(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / "bull.night.plist"

    @property
    def night_json(self) -> Path:
        return self.base / "config" / "night.json"

    def listed(self) -> list[str]:
        data = json.loads(self.night_json.read_text())
        assert isinstance(data, dict)
        return list(data["apps"])

    def bootstraps(self) -> int:
        return self._count("bootstrap")

    def bootouts(self) -> int:
        return self._count("bootout")

    def _count(self, verb: str) -> int:
        return sum(1 for argv in self._argvs() if len(argv) > 1 and argv[1] == verb)

    def _argvs(self) -> list[tuple[str, ...]]:
        return [
            cast(tuple[str, ...], args[0])
            for name, args in self.runner.calls
            if name == "run"
        ]

    def make_app(
        self,
        name: str,
        *,
        kind: str = "app",
        checkpoints: tuple[str, ...] = ("app-accepted",),
        adoption: object = None,
    ) -> Path:
        root = (self.base / "apps" / name).resolve()
        status = sample_layout(root).status_file
        status.parent.mkdir(parents=True)
        status.write_text(
            json.dumps(
                {
                    "format": 1,
                    "kind": kind,
                    "stage": 6,
                    "checkpoints": list(checkpoints),
                    "modules": [],
                    "adoption": adoption,
                }
            )
        )
        return root


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path.resolve())


def test_on_lists_the_app_and_installs_the_job(rig: Rig) -> None:
    app = rig.make_app("tally")
    info = rig.schedule.on(app)
    assert info.apps == (app,)
    assert info.installed is True
    assert info.hour == 1
    assert info.stop_at == 6
    assert rig.listed() == [str(app)]
    assert rig.plist.exists()
    assert rig.bootstraps() == 1


def test_on_writes_the_list_in_the_documented_shape(rig: Rig) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    data = json.loads(rig.night_json.read_text())
    assert data == {"format": 1, "apps": [str(app)]}


def test_on_lists_the_resolved_path(rig: Rig) -> None:
    app = rig.make_app("tally")
    roundabout = app.parent / "elsewhere" / ".." / "tally"
    rig.schedule.on(roundabout)
    assert rig.listed() == [str(app)]


def test_on_twice_lists_the_app_once_and_installs_once(rig: Rig) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    info = rig.schedule.on(app)
    assert info.apps == (app,)
    assert rig.listed() == [str(app)]
    assert rig.bootstraps() == 1


def test_on_keeps_the_order_the_apps_opted_in(rig: Rig) -> None:
    first = rig.make_app("zeta")
    second = rig.make_app("alpha")
    rig.schedule.on(first)
    info = rig.schedule.on(second)
    assert info.apps == (first, second)
    assert rig.listed() == [str(first), str(second)]


def test_on_leaves_an_installed_job_alone_when_the_hour_is_the_same(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("one"))
    rig.schedule.on(rig.make_app("two"))
    assert rig.bootstraps() == 1
    assert rig.bootouts() == 0


def test_on_installs_again_when_the_hour_differs(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("one"))
    rig.settings.values["night.hour"] = 3
    info = rig.schedule.on(rig.make_app("two"))
    assert info.hour == 3
    assert rig.bootstraps() == 2
    assert rig.bootouts() >= 1
    import plistlib

    data = plistlib.loads(rig.plist.read_bytes())
    assert data["StartCalendarInterval"] == {"Hour": 3, "Minute": 0}


def test_on_refuses_a_folder_that_is_not_an_app(rig: Rig) -> None:
    folder = rig.base / "apps" / "plain"
    folder.mkdir(parents=True)
    with pytest.raises(NightError):
        rig.schedule.on(folder)
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


def test_on_refuses_a_stack_repo(rig: Rig) -> None:
    repo = rig.make_app("a-stack", kind="stack", checkpoints=("app-accepted",))
    with pytest.raises(NightError):
        rig.schedule.on(repo)
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


def test_on_refuses_an_app_that_is_not_accepted(rig: Rig) -> None:
    app = rig.make_app("young", checkpoints=("outline-approved", "setup"))
    with pytest.raises(NightError):
        rig.schedule.on(app)
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


def test_on_refuses_an_app_with_an_adoption_in_progress(rig: Rig) -> None:
    app = rig.make_app(
        "legacy", adoption={"stage": 2, "checkpoints": ["outline-approved"]}
    )
    with pytest.raises(NightError):
        rig.schedule.on(app)
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


def test_on_leaves_the_list_unchanged_when_launchctl_fails(rig: Rig) -> None:
    first = rig.make_app("one")
    rig.schedule.on(first)
    before = rig.night_json.read_text()
    rig.settings.values["night.hour"] = 4
    rig.runner.results["launchctl"] = RunResult(
        argv=("launchctl",), returncode=5, stdout="", stderr="boom", seconds=0.0
    )
    with pytest.raises(NightError):
        rig.schedule.on(rig.make_app("two"))
    assert rig.night_json.read_text() == before


def test_on_writes_no_list_when_the_first_install_fails(rig: Rig) -> None:
    rig.runner.results["launchctl"] = RunResult(
        argv=("launchctl",), returncode=5, stdout="", stderr="boom", seconds=0.0
    )
    with pytest.raises(NightError, match="boom"):
        rig.schedule.on(rig.make_app("one"))
    assert not rig.night_json.exists()


def test_on_without_launchctl_fails_before_writing_anything(rig: Rig) -> None:
    del rig.runner.tools["launchctl"]
    with pytest.raises(NightError) as caught:
        rig.schedule.on(rig.make_app("one"))
    assert caught.value.message == "the night run needs launchd (macOS)"
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


def test_off_removes_the_app_and_keeps_the_job_while_others_remain(rig: Rig) -> None:
    one = rig.make_app("one")
    two = rig.make_app("two")
    rig.schedule.on(one)
    rig.schedule.on(two)
    info = rig.schedule.off(one)
    assert info.apps == (two,)
    assert info.installed is True
    assert rig.listed() == [str(two)]
    assert rig.plist.exists()
    assert rig.bootouts() == 0


def test_off_of_the_last_app_removes_the_job(rig: Rig) -> None:
    app = rig.make_app("one")
    rig.schedule.on(app)
    info = rig.schedule.off(app)
    assert info.apps == ()
    assert info.installed is False
    assert rig.listed() == []
    assert not rig.plist.exists()
    assert rig.bootouts() >= 1


def test_off_of_an_unlisted_path_is_an_error(rig: Rig) -> None:
    one = rig.make_app("one")
    rig.schedule.on(one)
    other = rig.make_app("other")
    with pytest.raises(NightError) as caught:
        rig.schedule.off(other)
    assert caught.value.message == f"{other} does not take part in the night run"
    assert rig.listed() == [str(one)]


def test_off_with_no_list_at_all_is_an_error(rig: Rig) -> None:
    other = rig.make_app("other")
    with pytest.raises(NightError, match="does not take part in the night run"):
        rig.schedule.off(other)


def test_show_with_nothing_opted_in(rig: Rig) -> None:
    info = rig.schedule.show()
    assert (info.hour, info.stop_at, info.apps, info.installed) == (1, 6, (), False)


def test_show_gives_the_hours_the_list_and_whether_the_job_is_installed(
    rig: Rig,
) -> None:
    rig.settings.values["night.hour"] = 2
    rig.settings.values["night.stop_at"] = 7
    one = rig.make_app("one")
    two = rig.make_app("two")
    rig.schedule.on(one)
    rig.schedule.on(two)
    info = rig.schedule.show()
    assert info.hour == 2
    assert info.stop_at == 7
    assert info.apps == (one, two)
    assert info.installed is True


def test_show_reads_installed_from_the_plist(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("one"))
    rig.plist.unlink()
    assert rig.schedule.show().installed is False


def test_show_changes_nothing(rig: Rig) -> None:
    rig.schedule.on(rig.make_app("one"))
    before = rig.night_json.read_text()
    calls = len(rig.runner.calls)
    rig.schedule.show()
    assert rig.night_json.read_text() == before
    assert rig.bootstraps() == 1
    assert os.path.exists(rig.plist)
    assert len([c for c in rig.runner.calls if c[0] == "run"]) <= calls


def test_on_installs_the_job_again_when_the_app_is_listed_but_no_plist_exists(
    rig: Rig,
) -> None:
    app = rig.make_app("tally")
    rig.schedule.on(app)
    rig.plist.unlink()
    info = rig.schedule.on(app)
    assert info.installed is True
    assert rig.plist.exists()
    assert rig.bootstraps() == 2
    assert rig.listed() == [str(app)]


# --- coverage triage: defensive cases ------------------------------------------------------


@pytest.mark.parametrize("key", ["night.hour", "night.stop_at"])
@pytest.mark.parametrize("bad", ["six", None, 2.5, ["1"]])
def test_show_with_a_wrong_typed_night_setting_is_an_error(
    rig: Rig, key: str, bad: object
) -> None:
    rig.settings.values[key] = bad
    with pytest.raises(NightError):
        rig.schedule.show()


@pytest.mark.parametrize("bad", ["six", None, ["1"]])
def test_on_with_a_wrong_typed_hour_is_an_error_and_writes_nothing(
    rig: Rig, bad: object
) -> None:
    rig.settings.values["night.hour"] = bad
    with pytest.raises(NightError):
        rig.schedule.on(rig.make_app("tally"))
    assert not rig.night_json.exists()
    assert not rig.plist.exists()


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        '"apps"',
        '{"format": 1}',
        '{"format": 1, "apps": "tally"}',
        '{"format": 1, "apps": [1, 2]}',
    ],
)
def test_a_night_list_that_is_not_a_night_list_is_a_format_error(
    rig: Rig, text: str
) -> None:
    from bull.Modules.foundation.Contracts import FileFormatError

    rig.night_json.parent.mkdir(parents=True, exist_ok=True)
    rig.night_json.write_text(text)
    with pytest.raises(FileFormatError, match="night.json"):
        rig.schedule.show()
    with pytest.raises(FileFormatError, match="night.json"):
        rig.schedule.on(rig.make_app("tally"))
    assert rig.night_json.read_text() == text
