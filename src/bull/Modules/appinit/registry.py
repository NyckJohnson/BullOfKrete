"""The per-user app registry, `apps.json` in the user config folder (feature gui).

The file is `{format: 1, apps: [{path, kind, added}]}`, one entry per absolute path.
Read failures surface as `FileFormatError` (invalid JSON or a wrong shape) or
`BullError` (a newer format); write failures as whatever `Files` raises (`OSError`).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.appinit.Contracts import AppEntry, AppKind, AppRegistry, Tmux
from bull.Modules.foundation.Contracts import (
    BullError,
    Clock,
    FileFormatError,
    Files,
    Layouts,
)
from bull.Modules.night.Contracts import NightReports

_FILE_NAME = "apps.json"
_FORMAT = 1


def _error_text(error: Exception) -> str:
    """The error as cli.wiring's `describe_error` words it (appinit may not import cli).

    A `BullError` reads `message (fix)` when it has a fix, else `message`; any other
    error reads `<TypeName>: <text>`.
    """
    if isinstance(error, BullError):
        return f"{error.message} ({error.fix})" if error.fix else error.message
    return f"{type(error).__name__}: {error}"


@dataclass(frozen=True)
class _Stored:
    """One registry entry as stored in the file."""

    path: str
    kind: AppKind
    added: str


class LiveAppRegistry(AppRegistry):
    """`AppRegistry` over `layouts.user_config_dir() / "apps.json"`, written atomically.

    With `night` given, each existing app's entry carries its unseen night line
    (feature night-run).
    """

    def __init__(
        self,
        layouts: Layouts,
        files: Files,
        clock: Clock,
        tmux: Tmux,
        night: NightReports | None = None,
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock
        self._tmux = tmux
        self._night = night

    def record(self, root: Path, kind: AppKind) -> bool:
        """Record the resolved `root` with `kind`; True when the file was written."""
        path = str(root.expanduser().resolve())
        stored = self._load()
        for index, entry in enumerate(stored):
            if entry.path == path:
                if entry.kind is kind:
                    return False
                stored[index] = replace(entry, kind=kind)
                self._save(stored)
                return True
        stored.append(
            _Stored(path=path, kind=kind, added=_time_text(self._clock.now()))
        )
        self._save(stored)
        return True

    def entries(self) -> list[AppEntry]:
        """One entry per registered path, sorted by folder name, then path."""
        result: list[AppEntry] = []
        for stored in self._load():
            path = Path(stored.path)
            session = self._tmux.session_name(path)
            running = self._tmux.available() and self._tmux.running(session)
            exists = path.is_dir()
            result.append(
                AppEntry(
                    name=path.name,
                    path=path,
                    kind=stored.kind,
                    exists=exists,
                    tmux_session=session,
                    running=running,
                    night=self._night_line(path, stored.kind, exists),
                )
            )
        result.sort(key=lambda e: (e.name, str(e.path)))
        return result

    def forget(self, path: Path) -> None:
        """Remove `path`'s entry (never the folder); `BullError` when it isn't registered.

        The normalized absolute path is tried first; when it isn't listed, its symlink-resolved
        form (as `record` stores paths) is tried too, so `/tmp/x` finds `/private/tmp/x`.
        """
        normalized = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
        stored = self._load()
        listed = {entry.path for entry in stored}
        target = normalized
        if target not in listed:
            resolved = _resolved(normalized)
            if resolved is None or resolved not in listed:
                raise BullError(f"{normalized} is not registered", "see `bull apps`")
            target = resolved
        self._save([entry for entry in stored if entry.path != target])

    def _night_line(self, path: Path, kind: AppKind, exists: bool) -> str | None:
        """The app's unseen night line (feature night-run).

        None for a stack repo, a missing folder, no `night`, or a read failure
        (`BullError`/`OSError`), so one unreadable night record never hides the list.
        A read failure also writes one warning line to `sys.stderr` (looked up at call
        time), naming the error.
        """
        if self._night is None or kind is not AppKind.APP or not exists:
            return None
        try:
            return self._night.unseen_line(path)
        except (BullError, OSError) as error:
            print(
                f"bull: night record unreadable, skipped: {_error_text(error)}",
                file=sys.stderr,
            )
            return None

    @property
    def _file(self) -> Path:
        return self._layouts.user_config_dir() / _FILE_NAME

    def _load(self) -> list[_Stored]:
        """The stored entries; empty when there is no file. Raises on a bad file."""
        file = self._file
        data = self._files.read_json(file)
        if data is None:
            return []
        if not isinstance(data, dict):
            raise FileFormatError(f"{file}: expected a JSON object")
        version = data.get("format")
        if not isinstance(version, int) or isinstance(version, bool):
            raise FileFormatError(f"{file}: missing or invalid `format`")
        if version > _FORMAT:
            raise BullError(
                f"{file} has format {version}, newer than this bull supports",
                "upgrade bull",
            )
        apps = data.get("apps")
        if not isinstance(apps, list):
            raise FileFormatError(f"{file}: `apps` must be a list")
        return [_parse_entry(file, item) for item in apps]

    def _save(self, stored: list[_Stored]) -> None:
        data = {
            "format": _FORMAT,
            "apps": [
                {"path": e.path, "kind": e.kind.value, "added": e.added} for e in stored
            ],
        }
        self._files.write_json(self._file, data)


def _parse_entry(file: Path, item: object) -> _Stored:
    if not isinstance(item, dict):
        raise FileFormatError(f"{file}: each app must be a JSON object")
    path, kind, added = item.get("path"), item.get("kind"), item.get("added")
    if not isinstance(path, str) or not isinstance(added, str):
        raise FileFormatError(f"{file}: each app needs a `path` and an `added` text")
    try:
        app_kind = AppKind(kind)
    except ValueError as error:
        raise FileFormatError(f"{file}: unknown app kind {kind!r}") from error
    return _Stored(path=path, kind=app_kind, added=added)


def _time_text(time: datetime) -> str:
    """ISO 8601 in UTC with a `Z` suffix, as bull's other state files store times."""
    return time.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _resolved(path: str) -> str | None:
    """`path` with symlinks followed as far as they exist; `None` when resolving fails.

    A failure (`OSError`, or `RuntimeError` for a symlink loop on older Pythons) means the
    resolved form can't be listed, so the caller treats it as "not registered".
    """
    try:
        return str(Path(path).resolve())
    except (OSError, RuntimeError):
        return None
