"""Tests for the restart mocks."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.restart.Contracts import (
    Handoff,
    HandoffVerdict,
    PendingRestart,
    RestartKind,
    Restarts,
    SessionDriver,
)
from bull.Modules.restart.mocks import MockRestarts, MockSessionDriver

ROOT = Path("/app")


def _driver() -> SessionDriver:
    return MockSessionDriver()


def _restarts() -> Restarts:
    return MockRestarts()


def test_session_driver_mock_conforms_to_the_protocol() -> None:
    d = _driver()
    assert d.available() is True
    assert d.running(ROOT) is True
    assert d.inside(ROOT) is True


def test_session_driver_answers_follow_the_settings() -> None:
    d = MockSessionDriver()
    d.is_available = False
    d.is_running = False
    d.is_inside = False
    assert d.available() is False
    assert d.running(ROOT) is False
    assert d.inside(ROOT) is False


def test_session_driver_records_typed_lines_in_order() -> None:
    d = MockSessionDriver()
    d.type_line(ROOT, "/exit")
    d.type_line(ROOT, "bull resume")
    assert d.typed == [(ROOT, "/exit"), (ROOT, "bull resume")]


def test_session_driver_records_starts() -> None:
    d = MockSessionDriver()
    d.start(ROOT, "/bull:resume")
    assert d.started == [(ROOT, "/bull:resume")]
    assert d.typed == []


def test_session_driver_raises_the_set_error_and_records_nothing() -> None:
    d = MockSessionDriver()
    d.error = BullError("no tmux")
    with pytest.raises(BullError, match="no tmux"):
        d.type_line(ROOT, "x")
    with pytest.raises(BullError, match="no tmux"):
        d.start(ROOT, "x")
    assert d.typed == [] and d.started == []


def test_restarts_mock_conforms_and_defaults_to_a_usage_restart() -> None:
    r = _restarts()
    p = r.pending()
    assert isinstance(p, PendingRestart)
    assert p.kind is RestartKind.USAGE
    assert p.at is not None
    assert isinstance(r.after_pause(), str)
    assert r.on_stop() is False
    assert isinstance(r.run(), str)
    assert r.after_resume() is None


def test_restarts_mock_pending_can_be_cleared() -> None:
    r = MockRestarts()
    r.pending_restart = None
    assert r.pending() is None


def test_restarts_mock_handoff_defaults_to_restart_with_the_reason() -> None:
    h = MockRestarts().handoff("context full")
    assert h == Handoff(verdict=HandoffVerdict.RESTART, reason="context full")


def test_restarts_mock_handoff_returns_the_set_result() -> None:
    r = MockRestarts()
    r.handoff_result = Handoff(verdict=HandoffVerdict.STOP, reason="no tmux")
    assert r.handoff("x").verdict is HandoffVerdict.STOP


def test_restarts_mock_settable_lines_and_stop_result() -> None:
    r = MockRestarts()
    r.pause_line = "p"
    r.run_line = "ran"
    r.stop_result = True
    assert (r.after_pause(), r.run(), r.on_stop()) == ("p", "ran", True)


def test_restarts_mock_raises_the_set_error_from_handoff_and_run() -> None:
    r = MockRestarts()
    r.error = BullError("bad")
    with pytest.raises(BullError, match="bad"):
        r.handoff("x")
    with pytest.raises(BullError, match="bad"):
        r.run()


def test_restarts_mock_records_calls() -> None:
    r = MockRestarts()
    r.pending()
    r.handoff("why")
    r.after_resume()
    assert [c[0] for c in r.calls] == ["pending", "handoff", "after_resume"]
    assert r.calls[1][1] == ("why",)
