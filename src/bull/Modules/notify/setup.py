"""`bull notify setup` and `bull notify test` (feature phone-notifications)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TextIO

from bull.Modules.notify.Contracts import AppDirectory, Outbox
from bull.Modules.notify.store import NotifyStore
from bull.Modules.notify.telegram import LiveChatApi


class NotifySetup:
    """The guided setup and the test message.

    The memo names the construction only; the code-writer adds its methods.
    """

    def __init__(
        self,
        store: NotifyStore,
        api_for: Callable[[str], LiveChatApi],
        outbox: Outbox,
        directory: AppDirectory,
        out: TextIO,
        err: TextIO,
        stdin: TextIO,
    ) -> None:
        self._store = store
        self._api_for = api_for
        self._outbox = outbox
        self._directory = directory
        self._out = out
        self._err = err
        self._stdin = stdin
