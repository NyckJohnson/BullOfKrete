"""Tests for the notify contract types."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.notify.Contracts import (
    Notice,
    NoticeKind,
    NotifyApp,
    NotifyError,
    NotifyUnreachable,
)


def test_notice_kind_has_the_three_wire_values() -> None:
    assert NoticeKind.STOPPED.value == "stopped"
    assert NoticeKind.AT_THE_MAC.value == "at-the-mac"
    assert NoticeKind.NIGHT.value == "night"


def test_notice_kind_has_the_restarted_value_as_its_last_member() -> None:
    assert NoticeKind.RESTARTED.value == "restarted"
    assert NoticeKind("restarted") is NoticeKind.RESTARTED
    assert list(NoticeKind)[-1] is NoticeKind.RESTARTED


def test_notice_kind_has_exactly_three_members() -> None:
    # signature updated (feature auto-resume-after-usage-pause)
    assert len(list(NoticeKind)) == 4


@pytest.mark.parametrize("value", ["stopped", "at-the-mac", "night"])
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
