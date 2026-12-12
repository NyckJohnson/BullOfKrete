"""`bull notify relay`: sends the outbox and types replies (feature phone-notifications)."""

from __future__ import annotations

from typing import TextIO

from bull.Modules.foundation.Contracts import Clock, Runner
from bull.Modules.notify.Contracts import AppDirectory, Outbox
from bull.Modules.notify.store import NotifyStore
from bull.Modules.notify.telegram import LiveChatApi


class Relay:
    """The foreground relay loop.

    The memo names the construction only; the code-writer adds its methods.
    """

    def __init__(
        self,
        store: NotifyStore,
        api: LiveChatApi,
        outbox: Outbox,
        directory: AppDirectory,
        runner: Runner,
        clock: Clock,
        out: TextIO,
        err: TextIO,
    ) -> None:
        self._store = store
        self._api = api
        self._outbox = outbox
        self._directory = directory
        self._runner = runner
        self._clock = clock
        self._out = out
        self._err = err
