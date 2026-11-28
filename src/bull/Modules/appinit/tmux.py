"""tmux sessions for `bull open --tmux` (feature gui)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bull.Modules.appinit.Contracts import Tmux
from bull.Modules.foundation.Contracts import Runner


class LiveTmux(Tmux):
    def __init__(self, runner: Runner, env: Mapping[str, str]) -> None:
        self._runner = runner
        self._env = env

    def available(self) -> bool:
        raise NotImplementedError(f"{type(self).__name__}.available (feature gui)")

    def session_name(self, root: Path) -> str:
        raise NotImplementedError(f"{type(self).__name__}.session_name (feature gui)")

    def running(self, name: str) -> bool:
        raise NotImplementedError(f"{type(self).__name__}.running (feature gui)")
