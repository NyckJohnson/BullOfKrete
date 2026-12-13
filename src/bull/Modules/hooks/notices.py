"""The notices the STOP and NOTIFICATION hooks add to the outbox (feature phone-notifications)."""

from __future__ import annotations

from collections.abc import Mapping

from bull.Modules.foundation.Contracts import Clock
from bull.Modules.hooks.Contracts import HookEvent
from bull.Modules.notify.Contracts import Outbox
from bull.Modules.status.Contracts import SessionStore, StatusStore


class StopNotices:
    """Builds the `stopped` and `at-the-mac` notices and adds them to the outbox.

    The memo names the construction only; the code-writer adds its methods.
    """

    def __init__(
        self,
        outbox: Outbox,
        store: StatusStore,
        session: SessionStore,
        clock: Clock,
        env: Mapping[str, str],
    ) -> None:
        self._outbox = outbox
        self._store = store
        self._session = session
        self._clock = clock
        self._env = env

    def stopped(self, event: HookEvent) -> None:
        """Adds STOP's `stopped` notice (unit 4)."""
        raise NotImplementedError(
            "Not implemented: StopNotices.stopped (feature phone-notifications)"
        )

    def at_the_mac(self, event: HookEvent) -> None:
        """Adds NOTIFICATION's `at-the-mac` notice (unit 4)."""
        raise NotImplementedError(
            "Not implemented: StopNotices.at_the_mac (feature phone-notifications)"
        )
