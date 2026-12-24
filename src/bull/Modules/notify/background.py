"""The relay started in the background, and stopped (feature bull-open-starts-the-telegram-relay)."""

from __future__ import annotations

from collections.abc import Sequence

from bull.Modules.foundation.Contracts import Clock, Files, Layouts
from bull.Modules.notify.Contracts import RelayControl


class LiveRelayControl(RelayControl):
    """Starts `<bull argv> notify relay` detached, logging to relay.log; stops it with SIGTERM."""

    def __init__(
        self, layouts: Layouts, files: Files, clock: Clock, bull_argv: Sequence[str]
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock
        self._bull_argv = list(bull_argv)

    def start_background(self) -> int | None:
        raise NotImplementedError(
            f"{type(self).__name__}.start_background "
            "(feature bull-open-starts-the-telegram-relay)"
        )

    def stop(self) -> int | None:
        raise NotImplementedError(
            f"{type(self).__name__}.stop (feature bull-open-starts-the-telegram-relay)"
        )

    def last_log_line(self) -> str | None:
        raise NotImplementedError(
            f"{type(self).__name__}.last_log_line "
            "(feature bull-open-starts-the-telegram-relay)"
        )
