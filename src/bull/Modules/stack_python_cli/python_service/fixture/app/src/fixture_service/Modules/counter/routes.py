"""The counter's HTTP routes: `GET /count` and `POST /count/increment`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from fixture_service.Modules.counter.Contracts import Count, CounterStore

router = APIRouter(tags=["counter"])
"""The counter module's routes; `main.py` includes it."""


def get_counter() -> CounterStore:
    """The counter the routes use; `main.py` overrides this provider."""
    raise NotImplementedError("wired in main.py")


@router.get("/count")
def read_count(counter: Annotated[CounterStore, Depends(get_counter)]) -> Count:
    """The current count."""
    return Count(value=counter.value())


@router.post("/count/increment")
def increment_count(counter: Annotated[CounterStore, Depends(get_counter)]) -> Count:
    """Add one to the count and return the new count."""
    return Count(value=counter.increment())
