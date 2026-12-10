"""The machine-wide launchd job `bull.night` (feature night-run)."""

from __future__ import annotations

import os
import plistlib
from collections.abc import Mapping
from pathlib import Path

from bull.Modules.foundation.Contracts import Files, Runner, RunResult
from bull.Modules.night.Contracts import NightError

_LABEL = "bull.night"
_NO_LAUNCHD = "the night run needs launchd (macOS)"


class Launchd:
    """Installs and removes `~/Library/LaunchAgents/bull.night.plist` through `launchctl`.

    `HOME`, `PATH` and `XDG_CONFIG_HOME` come from `env` (the environment at the time of
    `bull queue schedule on`); `bull_path` is the absolute path of the running `bull` script.
    Every failure is a `NightError`.
    """

    def __init__(
        self, runner: Runner, files: Files, env: Mapping[str, str], bull_path: Path
    ) -> None:
        self._runner = runner
        self._files = files
        self._env = env
        self._bull_path = bull_path

    @property
    def plist(self) -> Path:
        """`$HOME/Library/LaunchAgents/bull.night.plist`; `NightError` when `HOME` is unset."""
        home = self._env.get("HOME", "")
        if not home:
            raise NightError("HOME is not set", "run bull from a login shell")
        return Path(home) / "Library" / "LaunchAgents" / f"{_LABEL}.plist"

    def require(self) -> None:
        """Raise `NightError` when `launchctl` is not on `PATH` (anything but macOS)."""
        if self._runner.which("launchctl") is None:
            raise NightError(_NO_LAUNCHD)

    def installed(self) -> bool:
        """Whether the plist exists (what `show` reports as installed)."""
        return self.plist.is_file()

    def installed_hour(self) -> int | None:
        """The hour the installed plist starts at, or None when none is installed or unreadable."""
        text = self._files.read_text(self.plist)
        if text is None:
            return None
        try:
            data = plistlib.loads(text.encode("utf-8"))
        except (plistlib.InvalidFileException, ValueError):
            return None  # an unreadable plist counts as a job to reinstall
        interval = data.get("StartCalendarInterval") if isinstance(data, dict) else None
        hour = interval.get("Hour") if isinstance(interval, dict) else None
        return hour if isinstance(hour, int) else None

    def install(self, hour: int, log: Path) -> None:
        """Write the plist for `hour` atomically and bootstrap it, booting out a loaded job first.

        A failing bootstrap removes the new plist, so a failed install never reads as installed.
        """
        self.require()
        plist = self.plist
        if self._loaded():
            self._launchctl("bootout", self._service())
        log.parent.mkdir(parents=True, exist_ok=True)
        self._files.write_atomic(plist, self._render(hour, log))
        try:
            self._launchctl("bootstrap", self._domain(), str(plist))
        except NightError:
            plist.unlink(missing_ok=True)
            raise

    def remove(self) -> None:
        """Boot out the job when it is loaded and delete the plist."""
        self.require()
        plist = self.plist
        if self._loaded():
            self._launchctl("bootout", self._service())
        plist.unlink(missing_ok=True)

    def _render(self, hour: int, log: Path) -> str:
        environment = {"PATH": self._env.get("PATH", "")}
        xdg = self._env.get("XDG_CONFIG_HOME")
        if xdg:
            environment["XDG_CONFIG_HOME"] = xdg
        data = {
            "Label": _LABEL,
            "ProgramArguments": [str(self._bull_path), "night", "--scheduled"],
            "StartCalendarInterval": {"Hour": hour, "Minute": 0},
            "EnvironmentVariables": environment,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
        }
        return plistlib.dumps(data).decode("utf-8")

    def _loaded(self) -> bool:
        # Only a job bull installed (its plist is there) can be loaded; `launchctl print`
        # then succeeds only when launchd has it loaded.
        if not self.plist.is_file():
            return False
        return self._run("print", self._service()).returncode == 0

    def _launchctl(self, *args: str) -> None:
        result = self._run(*args)
        if result.returncode != 0:
            output = (result.stderr.strip() or result.stdout.strip()) or (
                f"exit code {result.returncode}"
            )
            raise NightError(f"launchctl {args[0]} failed: {output}")

    def _run(self, *args: str) -> RunResult:
        return self._runner.run(
            ("launchctl", *args), cwd=self.plist.parent.parent.parent
        )

    def _domain(self) -> str:
        return f"gui/{os.getuid()}"

    def _service(self) -> str:
        return f"{self._domain()}/{_LABEL}"
