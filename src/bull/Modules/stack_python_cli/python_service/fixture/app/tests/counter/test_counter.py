"""Tests for the counter: start value and increment."""

from __future__ import annotations

import pytest

from fixture_service.Modules.counter.counter import MemoryCounter


def test_a_new_counter_starts_at_zero() -> None:
    assert MemoryCounter().value() == 0


@pytest.mark.parametrize("start", [0, 5, -2])
def test_a_new_counter_starts_at_its_start_value(start: int) -> None:
    assert MemoryCounter(start).value() == start


def test_increment_adds_one() -> None:
    counter = MemoryCounter(3)
    assert counter.increment() == 4
    assert counter.value() == 4
