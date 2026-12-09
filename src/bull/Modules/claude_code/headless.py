"""Headless Claude Code sessions for night runs (feature night-run).

`LiveHeadless` implements night's `HeadlessLauncher`: it prepares a worktree so a
`claude -p` session there behaves like an interactive one in the app, then runs that
session and sorts its result into a `SessionOutcome`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path

from bull import __version__
from bull.Modules.claude_code.plugin import LiveProvider
from bull.Modules.foundation.Contracts import Files, Runner, RunResult, ToolMissing
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.night.Contracts import HeadlessLauncher, SessionOutcome, SessionRun
from bull.Modules.plugin_text.Contracts import PluginText
from bull.Modules.settings.Contracts import Settings

_TOOL = "claude"
_LOCAL_SETTINGS = Path(".claude") / "settings.local.json"
_PLUGIN_DIR = Path(".bull") / "plugin"
_LIMIT_WORDS = ("usage limit", "rate limit", "limit reached")
_TIMEOUT_CODE = 124
_TIMEOUT_TEXT = "timed out after"
_TAIL_LINES = 20


class LiveHeadless(HeadlessLauncher):
    """Runs `/bull:<command>` sessions with `claude -p` inside a night worktree.

    `settings_for(path)` gives the settings of the app (or worktree) at `path`; `claude`
    is looked up on `PATH` each time a session runs.
    """

    def __init__(
        self,
        plugin_text: PluginText,
        runner: Runner,
        files: Files,
        git: Git,
        settings_for: Callable[[Path], Settings],
    ) -> None:
        self._provider = LiveProvider(plugin_text)
        self._runner = runner
        self._files = files
        self._git = git
        self._settings_for = settings_for

    def prepare(self, app: Path, worktree: Path) -> None:
        """Render the plugin into the worktree and copy the app's local Claude settings.

        The copy of `.claude/settings.local.json` is kept out of git's view through the
        repository's shared `info/exclude` when git doesn't already ignore it. Errors from
        rendering, settings, files or git propagate unchanged.
        """
        self._provider.render_plugin(
            worktree / _PLUGIN_DIR, self._settings_for(worktree), __version__
        )
        local = self._files.read_text(app / _LOCAL_SETTINGS)
        if local is None:
            return
        if not self._git_ignores(worktree, _LOCAL_SETTINGS):
            self._exclude(worktree, _LOCAL_SETTINGS)
        self._files.write_atomic(worktree / _LOCAL_SETTINGS, local)

    def run(
        self, worktree: Path, command: str, env: Mapping[str, str], timeout: float
    ) -> SessionRun:
        """Run `claude -p <command>` in `worktree`; never raises for the session's failure.

        No permission flags are passed, so a call that would prompt is refused.
        """
        if self._runner.which(_TOOL) is None:
            return SessionRun(SessionOutcome.FAILED, f"{_TOOL} not found on PATH")
        argv = [
            _TOOL,
            "-p",
            command,
            "--plugin-dir",
            str(worktree / _PLUGIN_DIR),
            "--output-format",
            "json",
        ]
        try:
            result = self._runner.run(argv, worktree, env=dict(env), timeout=timeout)
        except ToolMissing as error:
            return SessionRun(SessionOutcome.FAILED, error.message)
        return _outcome(result)

    def _git_ignores(self, worktree: Path, rel: Path) -> bool:
        """True when git in `worktree` already ignores `rel` (`check-ignore` exits 0)."""
        result = self._runner.run(
            ["git", "check-ignore", "-q", rel.as_posix()], worktree
        )
        return result.returncode == 0

    def _exclude(self, worktree: Path, rel: Path) -> None:
        """Add `/<rel>` to the repository's shared `info/exclude`, once."""
        path = self._git.common_dir(worktree) / "info" / "exclude"
        line = f"/{rel.as_posix()}"
        text = self._files.read_text(path) or ""
        if line in (existing.strip() for existing in text.splitlines()):
            return
        if text and not text.endswith("\n"):
            text += "\n"
        self._files.write_atomic(path, f"{text}{line}\n")


def _outcome(result: RunResult) -> SessionRun:
    """Sort a finished `claude -p` run into FINISHED, USAGE_LIMIT, CUT_OFF or FAILED."""
    finished = _finished_detail(result)
    if finished is not None:
        return SessionRun(SessionOutcome.FINISHED, finished)
    output = f"{result.stdout}\n{result.stderr}"
    lowered = output.lower()
    if any(word in lowered for word in _LIMIT_WORDS):
        return SessionRun(SessionOutcome.USAGE_LIMIT, _tail(output))
    if result.returncode == _TIMEOUT_CODE and _TIMEOUT_TEXT in result.stderr:
        return SessionRun(SessionOutcome.CUT_OFF, result.stderr.strip())
    return SessionRun(
        SessionOutcome.FAILED, f"exit {result.returncode}\n{_tail(output)}".rstrip()
    )


def _finished_detail(result: RunResult) -> str | None:
    """The result text's last line when the run succeeded, else None."""
    if result.returncode != 0:
        return None
    try:
        data: object = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("is_error") is not False:
        return None
    text = data.get("result")
    if not isinstance(text, str):
        return ""
    lines = text.rstrip().splitlines()
    return lines[-1] if lines else ""


def _tail(output: str) -> str:
    """The last `_TAIL_LINES` non-empty lines of `output`."""
    lines = [line for line in output.splitlines() if line.strip()]
    return "\n".join(lines[-_TAIL_LINES:])
