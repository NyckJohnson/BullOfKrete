"""The night list (`night.json`) and `bull queue schedule on|off` (feature night-run)."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.foundation.Contracts import Files, Layouts
from bull.Modules.mergequeue.Contracts import QueueSchedule, ScheduleInfo
from bull.Modules.night.launchd import Launchd
from bull.Modules.settings.Contracts import Settings


class LiveQueueSchedule(QueueSchedule):
    """Opts apps in and out of the night run and keeps the launchd job in step."""

    def __init__(
        self, layouts: Layouts, files: Files, settings: Settings, launchd: Launchd
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._settings = settings
        self._launchd = launchd

    def on(self, app: Path) -> ScheduleInfo:
        raise NotImplementedError(f"{type(self).__name__}.on (feature night-run)")

    def off(self, app: Path) -> ScheduleInfo:
        raise NotImplementedError(f"{type(self).__name__}.off (feature night-run)")

    def show(self) -> ScheduleInfo:
        raise NotImplementedError(f"{type(self).__name__}.show (feature night-run)")
