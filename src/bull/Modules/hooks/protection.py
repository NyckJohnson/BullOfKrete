"""Test protection and reference-folder protection."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.hooks.Contracts import HookDecision, HookEvent, HookKind
from bull.Modules.parts.Contracts import Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import StatusStore
from bull.Modules.tweak.Contracts import LookFiles

_ALLOW = HookDecision(True, "")
# Agents kept away from the reference folder.
REFERENCE_BARRED = frozenset({"test-writer", "code-writer"})
# Shown with a block while tweak rounds are open.
_TWEAK_FIX = (
    "accept or discard the tweak first (`bull tweak accept` / `bull tweak discard`)"
)


def agent_name(agent: str | None) -> str | None:
    """The agent's name without its namespace (`bull:code-writer` -> `code-writer`)."""
    if agent is None:
        return None
    return agent.rsplit(":", 1)[-1]


def _inside(path: Path, folder: Path) -> bool:
    """Whether `path` is `folder` or below it, compared component by component."""
    return path.parts[: len(folder.parts)] == folder.parts


def reference_folder(app: AppLayout, settings: Settings) -> Path:
    """The `reference_dir` setting, relative to the app root unless absolute.

    Raises:
        TypeError: the setting is not a string (the settings schema says it is).
    """
    value = settings.get("reference_dir", None)
    if not isinstance(value, str):
        raise TypeError(f"reference_dir must be a string, got {value!r}")
    folder = Path(value)
    return folder if folder.is_absolute() else app.root / folder


def _relative(app: AppLayout, path: Path) -> Path | None:
    """`path` relative to the app root (lexically), or None when it lies outside it."""
    try:
        return path.relative_to(app.root)
    except ValueError:
        return None


def _notes_file(relative: Path | None) -> bool:
    """Whether an app-relative path is the memo or a feature brief (editable mid-tweak)."""
    if relative is None:
        return False
    if relative == Path("docs") / "outline.md":
        return True
    return relative.parent == Path("docs") / "features" and relative.suffix == ".md"


class Protection:
    """Keeps code-writer out of the tests, test/code-writers out of the reference folder,
    and every edit inside the look files while tweak rounds are open.

    Handles BEFORE_EDIT and BEFORE_READ events; every other kind is allowed.
    """

    def __init__(
        self,
        parts: Parts,
        settings: Settings,
        store: StatusStore,
        look_files: LookFiles,
    ) -> None:
        self._parts = parts
        self._settings = settings
        self._store = store
        self._look_files = look_files

    def check(self, app: AppLayout, event: HookEvent) -> HookDecision:
        agent = agent_name(event.agent)
        if event.kind is HookKind.BEFORE_EDIT:
            decision = self._check_edit(app, agent, event.paths)
            if not decision.allow:
                return decision
            return self._check_tweak(app, event.cwd, event.paths)
        if event.kind is HookKind.BEFORE_READ:
            return self._check_read(app, agent, event.cwd, event.paths)
        return _ALLOW

    def _check_edit(
        self, app: AppLayout, agent: str | None, paths: tuple[Path, ...]
    ) -> HookDecision:
        if agent != "code-writer":
            return _ALLOW
        for path in paths:
            if self._parts.is_test_path(app, path):
                return HookDecision(False, f"code-writer may not edit tests ({path})")
        return _ALLOW

    def _check_tweak(
        self, app: AppLayout, cwd: Path, paths: tuple[Path, ...]
    ) -> HookDecision:
        """While tweak rounds are open, only look files (and the memo and feature
        briefs) may be edited, by anyone."""
        tweak = self._store.load().tweak
        if tweak is None:
            return _ALLOW
        for path in paths:
            absolute = path if path.is_absolute() else cwd / path
            relative = _relative(app, absolute)
            if _notes_file(relative):
                continue
            if self._look_files.is_look_file(app, absolute, tweak.part):
                continue
            shown = relative.as_posix() if relative is not None else str(path)
            return HookDecision(
                False,
                f"a tweak edits only view and style files: {shown}; {_TWEAK_FIX}",
            )
        return _ALLOW

    def _check_read(
        self,
        app: AppLayout,
        agent: str | None,
        cwd: Path,
        paths: tuple[Path, ...],
    ) -> HookDecision:
        if agent not in REFERENCE_BARRED:
            return _ALLOW
        reference = reference_folder(app, self._settings)
        if not reference.is_dir():
            return _ALLOW
        reference = reference.resolve()
        for path in paths:
            absolute = path if path.is_absolute() else cwd / path
            if _inside(absolute.resolve(), reference):
                return HookDecision(
                    False,
                    f"{agent} may not read the reference folder ({reference}); "
                    "only legacy-test-scanner reads it",
                )
        return _ALLOW
