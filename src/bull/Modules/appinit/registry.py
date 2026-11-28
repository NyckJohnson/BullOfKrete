"""The per-user app registry, `apps.json` in the user config folder (feature gui)."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.appinit.Contracts import AppEntry, AppKind, AppRegistry, Tmux
from bull.Modules.foundation.Contracts import Clock, Files, Layouts


class LiveAppRegistry(AppRegistry):
    def __init__(
        self, layouts: Layouts, files: Files, clock: Clock, tmux: Tmux
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock
        self._tmux = tmux

    def record(self, root: Path, kind: AppKind) -> bool:
        raise NotImplementedError(f"{type(self).__name__}.record (feature gui)")

    def entries(self) -> list[AppEntry]:
        raise NotImplementedError(f"{type(self).__name__}.entries (feature gui)")

    def forget(self, path: Path) -> None:
        raise NotImplementedError(f"{type(self).__name__}.forget (feature gui)")
