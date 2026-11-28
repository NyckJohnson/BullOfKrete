"""The per-user app registry, `apps.json` in the user config folder (feature gui).

The file is `{format: 1, apps: [{path, kind, added}]}`, one entry per absolute path.
Read failures surface as `FileFormatError` (invalid JSON or a wrong shape) or
`BullError` (a newer format); write failures as whatever `Files` raises (`OSError`).
"""

from __future__ import annotations

import os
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

_FILE_NAME = "apps.json"
_FORMAT = 1


@dataclass(frozen=True)
class _Stored:
    """One registry entry as stored in the file."""

    path: str
    kind: AppKind
    added: str


class LiveAppRegistry(AppRegistry):
    """`AppRegistry` over `layouts.user_config_dir() / "apps.json"`, written atomically."""

    def __init__(
        self, layouts: Layouts, files: Files, clock: Clock, tmux: Tmux
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock
        self._tmux = tmux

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
            result.append(
                AppEntry(
                    name=path.name,
                    path=path,
                    kind=stored.kind,
                    exists=path.is_dir(),
                    tmux_session=session,
                    running=running,
                )
            )
        result.sort(key=lambda e: (e.name, str(e.path)))
        return result

    def forget(self, path: Path) -> None:
        """Remove `path`'s entry (never the folder); `BullError` when it isn't registered."""
        normalized = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
        stored = self._load()
        kept = [entry for entry in stored if entry.path != normalized]
        if len(kept) == len(stored):
            raise BullError(f"{normalized} is not registered", "see `bull apps`")
        self._save(kept)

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
