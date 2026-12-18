"""restart.json (`.bull/run/restart.json`): reading and writing the pending restart.

Feature auto-resume-after-usage-pause. The format is
`{format: 1, kind: "boundary"|"usage", reason: str, since: time, at: time|null}`.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import TextIO

from bull.Modules.foundation.Contracts import Files
from bull.Modules.restart.Contracts import PendingRestart, RestartKind

_FORMAT = 1


class _Unreadable(Exception):
    """restart.json exists but doesn't hold a pending restart."""


class RestartStore:
    """The one pending restart, kept in `<root>/.bull/run/restart.json`.

    A missing file reads as nothing pending; an unreadable one reads as nothing pending too, with
    one line on `err` (default `sys.stderr`). Reading never deletes or rewrites the file.
    """

    def __init__(self, files: Files, root: Path, err: TextIO | None = None) -> None:
        self._files = files
        self._path = root / ".bull" / "run" / "restart.json"
        self._err = err

    def read(self) -> PendingRestart | None:
        """The pending restart, or None when there is none or the file can't be read."""
        text = self._files.read_text(self._path)
        if text is None:
            return None
        try:
            return _parse(text)
        except _Unreadable as error:
            err = self._err if self._err is not None else sys.stderr
            print(f"bull: restart.json unreadable, ignored: {error}", file=err)
            return None

    def write(self, pending: PendingRestart) -> None:
        """Replace the pending restart with `pending`, atomically."""
        data = {
            "format": _FORMAT,
            "kind": pending.kind.value,
            "reason": pending.reason,
            "since": pending.since.isoformat(),
            "at": pending.at.isoformat() if pending.at is not None else None,
        }
        self._files.write_atomic(self._path, json.dumps(data, indent=2) + "\n")

    def clear(self) -> None:
        """Remove the pending restart; nothing pending is not an error.

        A file that can't be removed (an `OSError`) gives one line on `err` and the call returns,
        so the caller goes on.
        """
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            err = self._err if self._err is not None else sys.stderr
            print(f"bull: couldn't remove restart.json: {error}", file=err)


def _parse(text: str) -> PendingRestart:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise _Unreadable(f"not JSON ({error})") from error
    if not isinstance(data, dict):
        raise _Unreadable("not a JSON object")
    if data.get("format") != _FORMAT:
        raise _Unreadable(f"unknown format {data.get('format')!r}")
    kind = data.get("kind")
    try:
        restart_kind = RestartKind(kind)
    except ValueError as error:
        raise _Unreadable(f"unknown kind {kind!r}") from error
    reason = data.get("reason")
    if not isinstance(reason, str):
        raise _Unreadable("missing reason")
    since = _time(data.get("since"), "since")
    raw_at = data.get("at")
    at = None if raw_at is None else _time(raw_at, "at")
    return PendingRestart(restart_kind, reason, since, at)


def _time(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Unreadable(f"missing {field}")
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise _Unreadable(f"bad {field} time {value!r}") from error
