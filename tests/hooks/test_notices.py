"""Tests for `bull.Modules.hooks.notices`: `StopNotices` adds the phone notices."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import SAMPLE_TIME as CLOCK_TIME
from bull.Modules.foundation.mocks import MockClock
from bull.Modules.hooks.Contracts import HookEvent, HookKind
from bull.Modules.hooks.notices import StopNotices
from bull.Modules.notify.Contracts import Notice, NoticeKind
from bull.Modules.notify.mocks import MockOutbox
from bull.Modules.restart.Contracts import PendingRestart, RestartKind
from bull.Modules.restart.mocks import MockRestarts
from bull.Modules.status.Contracts import (
    Asking,
    Pause,
    SessionState,
    Status,
    UnitState,
    Waiting,
)
from bull.Modules.status.mocks import (
    SAMPLE_TIME,
    MockSessionStore,
    MockStatusStore,
    sample_status,
)

APP = Path("/Users/sam/apps/pomodoro")
NIGHT = {"BULL_NIGHT_RECORD": "/tmp/record.json"}


def _event(kind: HookKind, message: str | None) -> HookEvent:
    return HookEvent(
        kind=kind,
        cwd=APP / "sub",
        agent=None,
        target_agent=None,
        prompt=None,
        command=None,
        paths=(),
        message=message,
    )


def _stop(message: str | None = "all done") -> HookEvent:
    return _event(HookKind.STOP, message)


def _clean(status: Status) -> Status:
    return replace(status, pause=None, waiting=None)


def _block(status: Status, module: str, number: int) -> Status:
    modules = []
    for m in status.modules:
        if m.name == module:
            units = tuple(
                replace(u, state=UnitState.BLOCKED) if u.number == number else u
                for u in m.units
            )
            m = replace(m, units=units)
        modules.append(m)
    return replace(status, modules=tuple(modules))


def _build(
    status: Status | None = None,
    asking: str | None = None,
    env: dict[str, str] | None = None,
    running: bool = True,
    restarts: MockRestarts | None = None,
) -> tuple[StopNotices, MockOutbox, MockStatusStore, MockSessionStore]:
    outbox = MockOutbox(running=running)
    store = MockStatusStore(_clean(sample_status()) if status is None else status)
    state = SessionState(
        Asking(asking, SAMPLE_TIME) if asking is not None else None, None, None
    )
    session = MockSessionStore(state)
    notices = StopNotices(
        APP,
        outbox,
        store,
        session,
        MockClock(),
        {} if env is None else env,
        restarts,
    )
    return notices, outbox, store, session


def _only(outbox: MockOutbox) -> Notice:
    assert len(outbox.notices) == 1
    return outbox.notices[0][1]


def test_stopped_adds_one_stopped_notice_with_app_detail_and_time() -> None:
    notices, outbox, _, _ = _build()
    notices.stopped(_stop("Finished the build"))
    notice = _only(outbox)
    assert notice.kind is NoticeKind.STOPPED
    assert notice.app == APP
    assert notice.detail == "Finished the build"
    assert notice.time == CLOCK_TIME


def test_stopped_detail_is_empty_without_a_message() -> None:
    notices, outbox, _, _ = _build()
    notices.stopped(_stop(None))
    assert _only(outbox).detail == ""


def test_stopped_says_waiting_for_you_when_nothing_else_holds() -> None:
    notices, outbox, _, _ = _build()
    notices.stopped(_stop())
    assert _only(outbox).reason == "waiting for you"


def test_stopped_reports_the_open_question() -> None:
    notices, outbox, _, _ = _build(asking="approve the memo?")
    notices.stopped(_stop())
    assert _only(outbox).reason == "asks: approve the memo?"


def test_stopped_reports_a_pause() -> None:
    status = replace(
        _clean(sample_status()),
        pause=Pause("usage limit, resets 14:00", SAMPLE_TIME, None),
    )
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert _only(outbox).reason == "paused: usage limit, resets 14:00"


def test_stopped_reports_a_wait_for_approval() -> None:
    status = replace(
        _clean(sample_status()),
        waiting=Waiting("Counter", "rename add to increment", SAMPLE_TIME),
    )
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert (
        _only(outbox).reason
        == "waits for approval: the Counter contract change (rename add to increment)"
    )


def test_stopped_reports_a_blocked_unit() -> None:
    status = _block(_clean(sample_status()), "Counter", 2)
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert _only(outbox).reason == "blocked: Counter unit 2"


def test_stopped_reports_the_first_blocked_unit_in_build_order() -> None:
    status = _block(_block(_clean(sample_status()), "Counter", 1), "Store", 1)
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert _only(outbox).reason == "blocked: Store unit 1"


def test_open_question_wins_over_pause() -> None:
    status = replace(_clean(sample_status()), pause=Pause("limit", SAMPLE_TIME, None))
    notices, outbox, _, _ = _build(status, asking="which one?")
    notices.stopped(_stop())
    assert _only(outbox).reason == "asks: which one?"


def test_pause_wins_over_waiting() -> None:
    status = replace(
        _clean(sample_status()),
        pause=Pause("limit", SAMPLE_TIME, None),
        waiting=Waiting("Counter", "x", SAMPLE_TIME),
    )
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert _only(outbox).reason == "paused: limit"


def test_waiting_wins_over_blocked_unit() -> None:
    status = replace(
        _block(_clean(sample_status()), "Counter", 1),
        waiting=Waiting("Counter", "x", SAMPLE_TIME),
    )
    notices, outbox, _, _ = _build(status)
    notices.stopped(_stop())
    assert _only(outbox).reason == "waits for approval: the Counter contract change (x)"


def test_at_the_mac_adds_one_notice() -> None:
    notices, outbox, _, _ = _build(asking="ignored question")
    notices.at_the_mac(_event(HookKind.NOTIFICATION, "Claude wants to run: ls"))
    notice = _only(outbox)
    assert notice.kind is NoticeKind.AT_THE_MAC
    assert notice.reason == "needs you at the Mac"
    assert notice.detail == "Claude wants to run: ls"
    assert notice.app == APP
    assert notice.time == CLOCK_TIME


def test_at_the_mac_detail_is_empty_without_a_message() -> None:
    notices, outbox, _, _ = _build()
    notices.at_the_mac(_event(HookKind.NOTIFICATION, None))
    assert _only(outbox).detail == ""


def test_stopped_adds_nothing_inside_a_night_run() -> None:
    notices, outbox, _, _ = _build(env=NIGHT)
    notices.stopped(_stop())
    assert outbox.notices == []


def test_at_the_mac_adds_nothing_inside_a_night_run() -> None:
    notices, outbox, _, _ = _build(env=NIGHT)
    notices.at_the_mac(_event(HookKind.NOTIFICATION, "x"))
    assert outbox.notices == []


def test_stopped_without_a_relay_raises_nothing() -> None:
    notices, outbox, _, _ = _build(running=False)
    notices.stopped(_stop())
    assert outbox.notices == []


def test_at_the_mac_without_a_relay_raises_nothing() -> None:
    notices, outbox, _, _ = _build(running=False)
    notices.at_the_mac(_event(HookKind.NOTIFICATION, "x"))
    assert outbox.notices == []


@pytest.mark.parametrize("error", [BullError("boom"), OSError("disk")])
def test_outbox_errors_propagate_from_stopped(error: Exception) -> None:
    notices, outbox, _, _ = _build()
    outbox.error = error
    with pytest.raises(type(error)):
        notices.stopped(_stop())


@pytest.mark.parametrize("error", [BullError("boom"), OSError("disk")])
def test_outbox_errors_propagate_from_at_the_mac(error: Exception) -> None:
    notices, outbox, _, _ = _build()
    outbox.error = error
    with pytest.raises(type(error)):
        notices.at_the_mac(_event(HookKind.NOTIFICATION, "x"))


def test_session_store_error_propagates_from_stopped() -> None:
    notices, _, _, session = _build()
    session.error = BullError("unreadable")
    with pytest.raises(BullError):
        notices.stopped(_stop())


def test_status_store_error_propagates_from_stopped() -> None:
    notices, _, store, _ = _build()
    store.load = _raise  # type: ignore[method-assign]
    with pytest.raises(OSError):
        notices.stopped(_stop())


def _raise() -> Status:
    raise OSError("unreadable")


AT = datetime(2026, 12, 16, 14, 5, tzinfo=UTC)


def _restart(kind: RestartKind, at: datetime | None = AT) -> MockRestarts:
    restarts = MockRestarts()
    restarts.pending_restart = PendingRestart(kind, "limit", AT, at)
    return restarts


def _paused() -> Status:
    return replace(_clean(sample_status()), pause=Pause("limit", SAMPLE_TIME, None))


def test_paused_reason_gains_the_local_restart_time_for_a_usage_restart() -> None:
    notices, outbox, _, _ = _build(_paused(), restarts=_restart(RestartKind.USAGE))
    notices.stopped(_stop())
    expected = AT.astimezone().strftime("%H:%M")
    assert _only(outbox).reason == f"paused: limit; restarts at {expected}"


def test_paused_reason_has_no_suffix_for_a_boundary_restart() -> None:
    notices, outbox, _, _ = _build(
        _paused(), restarts=_restart(RestartKind.BOUNDARY, None)
    )
    notices.stopped(_stop())
    assert _only(outbox).reason == "paused: limit"


def test_paused_reason_has_no_suffix_without_a_pending_restart() -> None:
    restarts = MockRestarts()
    restarts.pending_restart = None
    notices, outbox, _, _ = _build(_paused(), restarts=restarts)
    notices.stopped(_stop())
    assert _only(outbox).reason == "paused: limit"


def test_paused_reason_has_no_suffix_without_restarts() -> None:
    notices, outbox, _, _ = _build(_paused(), restarts=None)
    notices.stopped(_stop())
    assert _only(outbox).reason == "paused: limit"


@pytest.mark.parametrize("case", ["asks", "waits", "blocked", "waiting"])
def test_other_reasons_never_gain_the_restart_time(case: str) -> None:
    base = _clean(sample_status())
    asking = None
    status = base
    if case == "asks":
        asking = "which one?"
    elif case == "waits":
        status = replace(base, waiting=Waiting("Counter", "x", SAMPLE_TIME))
    elif case == "blocked":
        status = _block(base, "Counter", 1)
    notices, outbox, _, _ = _build(
        status, asking=asking, restarts=_restart(RestartKind.USAGE)
    )
    notices.stopped(_stop())
    assert "restarts at" not in _only(outbox).reason


def test_at_the_mac_never_gains_the_restart_time() -> None:
    notices, outbox, _, _ = _build(restarts=_restart(RestartKind.USAGE))
    notices.at_the_mac(_event(HookKind.NOTIFICATION, "x"))
    assert _only(outbox).reason == "needs you at the Mac"


@pytest.mark.parametrize("error", [BullError("boom"), OSError("disk")])
def test_restarts_errors_propagate_from_stopped(error: Exception) -> None:
    restarts = _restart(RestartKind.USAGE)

    def _fail() -> PendingRestart | None:
        raise error

    restarts.pending = _fail  # type: ignore[method-assign]
    notices, _, _, _ = _build(_paused(), restarts=restarts)
    with pytest.raises(type(error)):
        notices.stopped(_stop())
