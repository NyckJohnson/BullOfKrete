"""The counter: a count kept in memory for as long as the service runs."""

from __future__ import annotations

import threading

from fixture_service.Modules.counter.Contracts import CounterStore


class MemoryCounter(CounterStore):
    """A `CounterStore` held in memory; safe to share between request threads."""

    def __init__(self, start: int = 0) -> None:
        self._count = start
        self._lock = threading.Lock()

    def value(self) -> int:
        with self._lock:
            return self._count

    def increment(self) -> int:
        with self._lock:
            self._count += 1
            return self._count
