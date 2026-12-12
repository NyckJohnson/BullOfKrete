"""The outbox of notices and the relay's pid file (feature phone-notifications)."""

from __future__ import annotations

from bull.Modules.foundation.Contracts import Clock, Files, Layouts
from bull.Modules.notify.Contracts import Notice, Outbox


class LiveOutbox(Outbox):
    """`<user data dir>/notify/outbox/`: one notice per file, written only while a relay runs."""

    def __init__(self, layouts: Layouts, files: Files, clock: Clock) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock

    def relay_running(self) -> bool:
        raise NotImplementedError(
            f"{type(self).__name__}.relay_running (feature phone-notifications)"
        )

    def add(self, notice: Notice) -> bool:
        raise NotImplementedError(
            f"{type(self).__name__}.add (feature phone-notifications)"
        )

    def pending(self) -> list[tuple[str, Notice]]:
        raise NotImplementedError(
            f"{type(self).__name__}.pending (feature phone-notifications)"
        )

    def remove(self, notice_id: str) -> None:
        raise NotImplementedError(
            f"{type(self).__name__}.remove (feature phone-notifications)"
        )
