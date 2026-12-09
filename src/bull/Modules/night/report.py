"""Night reports: the Markdown report, unseen lines and the machine summary (feature night-run)."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.foundation.Contracts import Files, Layouts
from bull.Modules.night.Contracts import NightRecord, NightReports


class LiveNightReports(NightReports):
    """Reads each app's night records and the night list; marks records seen."""

    def __init__(self, layouts: Layouts, files: Files) -> None:
        self._layouts = layouts
        self._files = files

    def latest(self, app: Path) -> NightRecord | None:
        raise NotImplementedError(f"{type(self).__name__}.latest (feature night-run)")

    def unseen_line(self, app: Path) -> str | None:
        raise NotImplementedError(
            f"{type(self).__name__}.unseen_line (feature night-run)"
        )

    def mark_seen(self, app: Path) -> str | None:
        raise NotImplementedError(
            f"{type(self).__name__}.mark_seen (feature night-run)"
        )

    def machine_summary(self) -> list[str]:
        raise NotImplementedError(
            f"{type(self).__name__}.machine_summary (feature night-run)"
        )
