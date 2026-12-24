"""Tests for the notify contract types."""

from __future__ import annotations

import ast
import dataclasses
import inspect
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.notify import Contracts as contracts_module
from bull.Modules.notify.Contracts import (
    Notice,
    NoticeKind,
    NotifyApp,
    NotifyError,
    NotifyRateLimited,
    NotifyUnreachable,
    RelayControl,
)


def test_notice_kind_keeps_the_existing_wire_values() -> None:
    assert NoticeKind.STOPPED.value == "stopped"
    assert NoticeKind.AT_THE_MAC.value == "at-the-mac"
    assert NoticeKind.NIGHT.value == "night"


def test_notice_kind_has_the_restarted_value_as_its_last_member() -> None:
    assert NoticeKind.RESTARTED.value == "restarted"
    assert NoticeKind("restarted") is NoticeKind.RESTARTED
    assert list(NoticeKind)[-1] is NoticeKind.RESTARTED


def test_notice_kind_has_exactly_four_members() -> None:
    assert len(list(NoticeKind)) == 4


@pytest.mark.parametrize("value", ["stopped", "at-the-mac", "night", "restarted"])
def test_notice_kind_looks_up_by_value(value: str) -> None:
    assert NoticeKind(value).value == value


def test_notice_kind_rejects_an_unknown_value() -> None:
    with pytest.raises(ValueError):
        NoticeKind("bogus")


def _notice() -> Notice:
    return Notice(
        app=Path("/a"),
        kind=NoticeKind.STOPPED,
        reason="asks: approve the memo",
        detail="",
        time=datetime(2026, 12, 11, tzinfo=UTC),
    )


def test_notice_keeps_its_fields() -> None:
    n = _notice()
    assert n.app == Path("/a")
    assert n.kind is NoticeKind.STOPPED
    assert n.reason == "asks: approve the memo"
    assert n.detail == ""
    assert n.time == datetime(2026, 12, 11, tzinfo=UTC)


def test_notice_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        _notice().reason = "x"  # type: ignore[misc]


def test_notice_equal_notices_compare_equal() -> None:
    assert _notice() == _notice()


def test_notify_app_keeps_its_fields() -> None:
    a = NotifyApp("pomodoro", Path("/p"), "bull-pomodoro", True)
    assert (a.name, a.path, a.tmux_session, a.running) == (
        "pomodoro",
        Path("/p"),
        "bull-pomodoro",
        True,
    )


def test_notify_app_is_frozen() -> None:
    a = NotifyApp("pomodoro", Path("/p"), "bull-pomodoro", True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.running = False  # type: ignore[misc]


@pytest.mark.parametrize("error", [NotifyError, NotifyUnreachable])
def test_notify_errors_are_bull_errors(error: type[BullError]) -> None:
    assert issubclass(error, BullError)
    with pytest.raises(BullError, match="boom"):
        raise error("boom")


def test_notify_unreachable_is_not_a_notify_error() -> None:
    assert not issubclass(NotifyUnreachable, NotifyError)
    assert not issubclass(NotifyError, NotifyUnreachable)


def test_notify_rate_limited_is_a_notify_unreachable_and_a_bull_error() -> None:
    assert issubclass(NotifyRateLimited, NotifyUnreachable)
    assert issubclass(NotifyRateLimited, BullError)
    assert not issubclass(NotifyRateLimited, NotifyError)


def test_notify_rate_limited_carries_retry_after_as_given() -> None:
    assert NotifyRateLimited("slow down", 17).retry_after == 17


def test_notify_rate_limited_keeps_the_message_and_fix() -> None:
    e = NotifyRateLimited("slow down", 5, "wait a bit")
    assert e.message == "slow down"
    assert e.fix == "wait a bit"


def test_notify_rate_limited_fix_defaults_to_empty() -> None:
    assert NotifyRateLimited("slow down", 5).fix == ""


def test_notify_unreachable_handler_catches_a_rate_limit() -> None:
    caught: NotifyRateLimited | None = None
    try:
        raise NotifyRateLimited("slow down", 9)
    except NotifyUnreachable as e:
        assert isinstance(e, NotifyRateLimited)
        caught = e
    assert caught is not None
    assert caught.retry_after == 9


def test_relay_control_is_a_protocol_with_the_three_methods() -> None:
    assert getattr(RelayControl, "_is_protocol", False) is True
    for name in ("start_background", "stop", "last_log_line"):
        assert callable(getattr(RelayControl, name))
    sig = inspect.signature(RelayControl.start_background)
    assert list(sig.parameters) == ["self"]
    assert list(inspect.signature(RelayControl.stop).parameters) == ["self"]
    assert list(inspect.signature(RelayControl.last_log_line).parameters) == ["self"]


def test_relay_control_is_declared_last_in_the_contract() -> None:
    tree = ast.parse(inspect.getsource(contracts_module))
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    assert classes[-1] == "RelayControl"
