"""tmux sessions for `bull open --tmux` (feature gui)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path

from bull.Modules.appinit.Contracts import Tmux
from bull.Modules.foundation.Contracts import BullError, Runner

_TOOL = "tmux"
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_HASH_DIGITS = 6


class LiveTmux(Tmux):
    """The `Tmux` protocol over the real `tmux` tool, found through `runner`.

    `env` is the process environment: `current_session` reads its `TMUX` to know whether
    bull runs inside tmux. The tmux commands run with the runner's default environment.
    """

    def __init__(self, runner: Runner, env: Mapping[str, str]) -> None:
        self._runner = runner
        self._env = env

    def available(self) -> bool:
        """True when `tmux` is on PATH."""
        return self._runner.which(_TOOL) is not None

    def session_name(self, root: Path) -> str:
        """`bull-<folder>-<hash>`: the sanitized folder name and 6 hex digits of the path's SHA-256."""
        folder = _UNSAFE.sub("-", root.name)
        digest = hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:_HASH_DIGITS]
        return f"bull-{folder}-{digest}"

    def running(self, name: str) -> bool:
        """True when `tmux has-session -t =<name>` exits 0; false when tmux is missing or fails."""
        if not self.available():
            return False
        try:
            result = self._runner.run(
                [_TOOL, "has-session", "-t", f"={name}"], Path("/")
            )
        except (BullError, OSError):
            return False
        return result.returncode == 0

    def current_session(self) -> str | None:
        """The tmux session bull runs in, or None outside tmux or when tmux can't say.

        Outside tmux (`TMUX` unset in the env given at construction) nothing runs.
        """
        if not self._env.get("TMUX"):
            return None
        try:
            result = self._runner.run(
                [_TOOL, "display-message", "-p", "#{session_name}"], Path("/")
            )
        except (BullError, OSError):
            return None
        if result.returncode != 0:
            return None
        return result.stdout.rstrip("\n")

    def send_line(self, name: str, text: str) -> None:
        """Type `text` literally into session `name`, then press Enter.

        tmux reads a trailing `;` as its command separator, so it is passed as `\\;`.
        Raises `BullError` when either keystroke fails; a failed typing sends no Enter.
        """
        target = f"={name}:"
        literal = text[:-1] + "\\;" if text.endswith(";") else text
        self._send(name, [_TOOL, "send-keys", "-t", target, "-l", "--", literal])
        self._send(name, [_TOOL, "send-keys", "-t", target, "Enter"])

    def _send(self, name: str, argv: list[str]) -> None:
        result = self._runner.run(argv, Path("/"))
        if result.returncode != 0:
            raise BullError(
                f"couldn't type into {name}: {result.stderr.strip()}",
                "check that the tmux session is still running (`tmux ls`)",
            )
