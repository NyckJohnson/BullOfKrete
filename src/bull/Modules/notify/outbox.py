"""The outbox of notices and the relay's pid file (feature phone-notifications)."""

from __future__ import annotations

import json
import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files, Layouts
from bull.Modules.notify.Contracts import Notice, NoticeKind, Outbox

_FORMAT = 1
_SUFFIX = ".json"
_BAD_SUFFIX = ".bad"


class LiveOutbox(Outbox):
    """`<user data dir>/notify/outbox/`: one notice per file, written only while a relay runs.

    A notice's id is its file name. Files are named `<UTC time>-<random>.json`, so name order
    is the order they were added in.
    """

    def __init__(self, layouts: Layouts, files: Files, clock: Clock) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock

    @property
    def _notify_dir(self) -> Path:
        return self._layouts.user_data_dir() / "notify"

    @property
    def _outbox_dir(self) -> Path:
        return self._notify_dir / "outbox"

    def relay_running(self) -> bool:
        """True when relay.pid names a live process; missing, empty, non-numeric or dead → False."""
        text = self._files.read_text(self._notify_dir / "relay.pid")
        if text is None:
            return False
        raw = text.strip()
        if not (raw.isascii() and raw.isdigit()):
            return False
        pid = int(raw)
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # the process exists, owned by another user
        except OverflowError:
            return False
        return True

    def add(self, notice: Notice) -> bool:
        """Writes the notice as one file, atomically, and returns True; no relay → False."""
        if not self.relay_running():
            return False
        stamp = self._clock.now().astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        name = f"{stamp}-{secrets.token_hex(4)}{_SUFFIX}"
        data = {
            "format": _FORMAT,
            "app": str(notice.app),
            "kind": notice.kind.value,
            "reason": notice.reason,
            "detail": notice.detail,
            "time": notice.time.isoformat(),
        }
        self._files.write_atomic(
            self._outbox_dir / name, json.dumps(data, indent=2) + "\n"
        )
        return True

    def pending(self) -> list[tuple[str, Notice]]:
        """The notices in file name order; an unparseable file is moved to `<name>.bad`."""
        folder = self._outbox_dir
        try:
            names = sorted(
                entry.name
                for entry in folder.iterdir()
                if entry.name.endswith(_SUFFIX) and not entry.name.startswith(".")
            )
        except FileNotFoundError:
            return []
        result: list[tuple[str, Notice]] = []
        for name in names:
            path = folder / name
            text = self._files.read_text(path)
            if text is None:
                continue  # removed meanwhile
            try:
                result.append((name, _parse_notice(text)))
            except (ValueError, KeyError, TypeError):
                self._move_aside(path)
        return result

    def remove(self, notice_id: str) -> None:
        """Deletes the notice's file; an id already gone (or never valid) does nothing."""
        if notice_id in ("", ".", "..") or Path(notice_id).name != notice_id:
            return
        (self._outbox_dir / notice_id).unlink(missing_ok=True)

    def _move_aside(self, path: Path) -> None:
        """Renames a bad file to `<name>.bad` and says so on stderr, in one line."""
        target = path.with_name(path.name + _BAD_SUFFIX)
        try:
            os.replace(path, target)
        except FileNotFoundError:
            return
        print(
            f"bull notify: {path.name} in the outbox is not a valid notice; moved to {target.name}",
            file=sys.stderr,
        )


def _parse_notice(text: str) -> Notice:
    """Builds a `Notice` from one outbox file's text; raises on a wrong shape."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise TypeError("not an object")
    if data["format"] != _FORMAT:
        raise ValueError("unknown format")
    fields = {key: data[key] for key in ("app", "kind", "reason", "detail", "time")}
    for key, value in fields.items():
        if not isinstance(value, str):
            raise TypeError(f"{key} is not a string")
    time = datetime.fromisoformat(fields["time"])
    return Notice(
        app=Path(fields["app"]),
        kind=NoticeKind(fields["kind"]),
        reason=fields["reason"],
        detail=fields["detail"],
        time=time,
    )
