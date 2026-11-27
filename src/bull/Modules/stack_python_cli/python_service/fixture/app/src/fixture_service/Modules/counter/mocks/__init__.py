"""Mocks of the counter module's protocols, for tests."""

from __future__ import annotations

from fixture_service.Modules.counter.Contracts import CounterStore


class MockCounterStore(CounterStore):
    """A `CounterStore` returning a fixed sample count and recording each call in `calls`."""

    def __init__(self, count: int = 7) -> None:
        self.count = count
        self.calls: list[str] = []

    def value(self) -> int:
        self.calls.append("value")
        return self.count

    def increment(self) -> int:
        self.calls.append("increment")
        self.count += 1
        return self.count
