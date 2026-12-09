"""The machine-wide launchd job `bull.night` (feature night-run)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bull.Modules.foundation.Contracts import Files, Runner


class Launchd:
    """Installs and removes `~/Library/LaunchAgents/bull.night.plist` through `launchctl`.

    Its operations are written by the code-writer (the memo gives only the construction).
    """

    def __init__(
        self, runner: Runner, files: Files, env: Mapping[str, str], bull_path: Path
    ) -> None:
        self._runner = runner
        self._files = files
        self._env = env
        self._bull_path = bull_path
