"""The counter module's contract: a count that goes up by one."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel


class Count(BaseModel):
    """A count: the body of `GET /count` and `POST /count/increment`, and the `Count`
    interface (`interfaces/count.json`)."""

    value: int


class CounterStore(Protocol):
    """Holds a count and bumps it by one."""

    def value(self) -> int:
        """The current count: the start value until the first increment."""

    def increment(self) -> int:
        """Add one to the count and return the new count."""
