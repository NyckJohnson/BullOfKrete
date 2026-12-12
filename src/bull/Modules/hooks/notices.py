"""The notices the STOP and NOTIFICATION hooks add to the outbox (feature phone-notifications)."""

from __future__ import annotations

from collections.abc import Mapping

from bull.Modules.foundation.Contracts import Clock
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
