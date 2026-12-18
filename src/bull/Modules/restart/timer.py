"""The usage timer: the launchd job `bull.restart.<tmux session name>`.

Feature auto-resume-after-usage-pause. A one-shot job that runs `bull restart run --app <root>`
at the end of a usage pause. launchd runs a job missed while the Mac slept when it wakes, so a
late run is normal.
"""

from __future__ import annotations

import os
import plistlib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import Files, Runner, RunResult
from bull.Modules.restart.Contracts import RestartError

_XDG = ("XDG_CONFIG_HOME", "XDG_DATA_HOME")


class RestartTimer:
    """Installs and removes `~/Library/LaunchAgents/bull.restart.<name>.plist` via `launchctl`.

    `env` is the environment at the time of the pause (`HOME`, `PATH`, the XDG folders);
    `bull_script` is the absolute path of the running `bull` script. Every failure is a
    `RestartError`.
    """

    def __init__(
        self, runner: Runner, files: Files, env: Mapping[str, str], bull_script: Path
    ) -> None:
        self._runner = runner
        self._files = files
        self._env = env
        self._bull_script = bull_script

    def label(self, name: str) -> str:
        """The job label for the app whose tmux session is `name`."""
        return f"bull.restart.{name}"

    def plist_path(self, name: str) -> Path:
        """`$HOME/Library/LaunchAgents/<label>.plist`; `RestartError` when `HOME` is unset."""
        home = self._env.get("HOME", "")
        if not home:
            raise RestartError("HOME is not set", "run bull from a login shell")
        return Path(home) / "Library" / "LaunchAgents" / f"{self.label(name)}.plist"

    def install(self, root: Path, name: str, at: datetime) -> None:
        """Write the plist for `at` (local clock) atomically and bootstrap it.

        A job already loaded for `name` is booted out first. A failing bootstrap removes the new
        plist, so a failed install leaves no job behind.
        """
        plist = self.plist_path(name)
        if self._loaded(name):
            self._launchctl(plist, "bootout", self._service(name))
        self._files.write_atomic(plist, self._render(root, name, at))
        try:
            self._launchctl(plist, "bootstrap", self._domain(), str(plist))
        except RestartError:
            plist.unlink(missing_ok=True)
            raise

    def remove(self, name: str) -> None:
        """Boot out the job when it is loaded and delete the plist; no plist → nothing."""
        plist = self.plist_path(name)
        if not plist.is_file():
            return
        try:
            if self._loaded(name):
                self._launchctl(plist, "bootout", self._service(name))
        finally:
            plist.unlink(missing_ok=True)

    def _render(self, root: Path, name: str, at: datetime) -> str:
        environment = {"PATH": self._env.get("PATH", "")}
        for key in _XDG:
            value = self._env.get(key)
            if value:
                environment[key] = value
        local = at.astimezone()
        log = str(root / ".bull" / "run" / "restart.log")
        data = {
            "Label": self.label(name),
            "ProgramArguments": [
                str(self._bull_script),
                "restart",
                "run",
                "--app",
                str(root),
            ],
            "StartCalendarInterval": {
                "Month": local.month,
                "Day": local.day,
                "Hour": local.hour,
                "Minute": local.minute,
            },
            "EnvironmentVariables": environment,
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        return plistlib.dumps(data).decode("utf-8")

    def _loaded(self, name: str) -> bool:
        # Only a job bull installed (its plist is there) can be loaded; `launchctl print`
        # then succeeds only when launchd has it loaded.
        plist = self.plist_path(name)
        if not plist.is_file():
            return False
        return self._run(plist, "print", self._service(name)).returncode == 0

    def _launchctl(self, plist: Path, *args: str) -> None:
        result = self._run(plist, *args)
        if result.returncode != 0:
            output = (result.stderr.strip() or result.stdout.strip()) or (
                f"exit code {result.returncode}"
            )
            raise RestartError(f"launchctl {args[0]} failed: {output}")

    def _run(self, plist: Path, *args: str) -> RunResult:
        return self._runner.run(("launchctl", *args), cwd=plist.parent.parent.parent)

    def _domain(self) -> str:
        return f"gui/{os.getuid()}"

    def _service(self, name: str) -> str:
        return f"{self._domain()}/{self.label(name)}"
