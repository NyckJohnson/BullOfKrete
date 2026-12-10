"""The night list (`night.json`) and `bull queue schedule on|off` (feature night-run)."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.foundation.Contracts import FileFormatError, Files, Layouts
from bull.Modules.mergequeue.Contracts import QueueSchedule, ScheduleInfo
from bull.Modules.night.Contracts import NightError
from bull.Modules.night.launchd import Launchd
from bull.Modules.settings.Contracts import Settings

_FORMAT = 1


class LiveQueueSchedule(QueueSchedule):
    """Opts apps in and out of the night run and keeps the launchd job in step.

    The night list is `night.json` in the user config folder: `{format: 1, apps: [paths]}`, in
    the order the apps opted in. It is written only once the job is in place.
    """

    def __init__(
        self, layouts: Layouts, files: Files, settings: Settings, launchd: Launchd
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._settings = settings
        self._launchd = launchd

    def on(self, app: Path) -> ScheduleInfo:
        """List `app` (an accepted bull app with no adoption) and install the job if needed."""
        root = app.resolve()
        self._check_app(root)
        self._launchd.require()
        hour = self._int("night.hour")
        if not self._launchd.installed() or self._launchd.installed_hour() != hour:
            self._launchd.install(hour, self._log())
        apps = self._read()
        if root not in apps:
            apps.append(root)
            self._write(apps)
        return self._info(apps)

    def off(self, app: Path) -> ScheduleInfo:
        """Take `app` off the list; remove the job when the list becomes empty."""
        root = app.resolve()
        apps = self._read()
        if root not in apps:
            raise NightError(f"{root} does not take part in the night run")
        apps.remove(root)
        if not apps:
            self._launchd.remove()
        self._write(apps)
        return self._info(apps)

    def show(self) -> ScheduleInfo:
        """The night hours, the list and whether the job is installed; changes nothing."""
        return self._info(self._read())

    def _check_app(self, root: Path) -> None:
        status = self._files.read_json(self._layouts.at(root).status_file)
        if not isinstance(status, dict):
            raise NightError(
                f"{root} is not a bull app", "run it in a bull app's root folder"
            )
        if status.get("kind", "app") != "app":
            raise NightError(f"{root} is a stack repo, not an app")
        checkpoints = status.get("checkpoints")
        if not isinstance(checkpoints, list) or "app-accepted" not in checkpoints:
            raise NightError(
                f"{root} is not accepted yet",
                "the night run takes apps after app-accepted",
            )
        if status.get("adoption") is not None:
            raise NightError(
                f"{root} has an adoption in progress",
                "finish the adoption first (bull adopt finish)",
            )

    def _int(self, key: str) -> int:
        value = self._settings.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise NightError(f"{key} must be a whole number, not {value!r}")
        return value

    def _info(self, apps: list[Path]) -> ScheduleInfo:
        return ScheduleInfo(
            hour=self._int("night.hour"),
            stop_at=self._int("night.stop_at"),
            apps=tuple(apps),
            installed=self._launchd.installed(),
        )

    def _path(self) -> Path:
        return self._layouts.user_config_dir() / "night.json"

    def _log(self) -> Path:
        return self._layouts.user_data_dir() / "night" / "launchd.log"

    def _read(self) -> list[Path]:
        path = self._path()
        data = self._files.read_json(path)
        if data is None:
            return []
        apps = data.get("apps") if isinstance(data, dict) else None
        if not isinstance(apps, list) or not all(isinstance(a, str) for a in apps):
            raise FileFormatError(
                f"{path} is not a night list", "fix or delete the file"
            )
        return [Path(a) for a in apps]

    def _write(self, apps: list[Path]) -> None:
        self._files.write_json(
            self._path(), {"format": _FORMAT, "apps": [str(a) for a in apps]}
        )
