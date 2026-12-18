"""Tests for the restart contract."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.restart.Contracts import (
    Handoff,
    HandoffVerdict,
    PendingRestart,
    RestartError,
    RestartKind,
    Restarts,
    SessionDriver,
)

NOW = datetime(2026, 12, 16, 9, 42, tzinfo=UTC)


def test_restart_kind_has_boundary_and_usage_with_wire_values() -> None:
    assert {k.name for k in RestartKind} == {"BOUNDARY", "USAGE"}
    assert RestartKind.BOUNDARY.value == "boundary"
    assert RestartKind.USAGE.value == "usage"
    assert RestartKind("usage") is RestartKind.USAGE


def test_handoff_verdict_has_restart_and_stop_with_wire_values() -> None:
    assert {v.name for v in HandoffVerdict} == {"RESTART", "STOP"}
    assert HandoffVerdict.RESTART.value == "RESTART"
    assert HandoffVerdict.STOP.value == "STOP"


def test_pending_restart_holds_its_fields() -> None:
    at = datetime(2026, 12, 16, 14, 5, tzinfo=UTC)
    p = PendingRestart(kind=RestartKind.USAGE, reason="r", since=NOW, at=at)
    assert (p.kind, p.reason, p.since, p.at) == (RestartKind.USAGE, "r", NOW, at)
    assert [f.name for f in dataclasses.fields(PendingRestart)] == [
        "kind",
        "reason",
        "since",
        "at",
    ]


def test_pending_restart_boundary_has_no_time() -> None:
    p = PendingRestart(kind=RestartKind.BOUNDARY, reason="r", since=NOW, at=None)
    assert p.at is None


def test_pending_restart_is_frozen() -> None:
    p = PendingRestart(kind=RestartKind.BOUNDARY, reason="r", since=NOW, at=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.reason = "x"  # type: ignore[misc]


def test_handoff_holds_its_fields_and_is_frozen() -> None:
    h = Handoff(verdict=HandoffVerdict.STOP, reason="why")
    assert (h.verdict, h.reason) == (HandoffVerdict.STOP, "why")
    assert [f.name for f in dataclasses.fields(Handoff)] == ["verdict", "reason"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        h.reason = "x"  # type: ignore[misc]


def test_restart_error_is_a_bull_error() -> None:
    assert issubclass(RestartError, BullError)
    with pytest.raises(BullError):
        raise RestartError("boom")
    assert "boom" in str(RestartError("boom"))


@pytest.mark.parametrize(
    "name", ["available", "running", "inside", "type_line", "start"]
)
def test_session_driver_declares_its_methods(name: str) -> None:
    assert callable(getattr(SessionDriver, name))


@pytest.mark.parametrize(
    "name",
    ["pending", "handoff", "after_pause", "after_resume", "on_stop", "run"],
)
def test_restarts_declares_its_methods(name: str) -> None:
    assert callable(getattr(Restarts, name))
