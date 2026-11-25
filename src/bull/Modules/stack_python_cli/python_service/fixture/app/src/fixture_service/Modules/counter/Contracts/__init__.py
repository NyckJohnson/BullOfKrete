"""The counter module's contract: a count that goes up by one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


# `Count` is both the routes' response body (a pydantic model, for the OpenAPI) and the provider
# side of the json-schema `Count` interface, whose check asks for a `@dataclass`. The dataclass
# `__init__` replaces pydantic's, so `Count(...)` doesn't validate: build it only from an `int`.
@dataclass(frozen=True)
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
