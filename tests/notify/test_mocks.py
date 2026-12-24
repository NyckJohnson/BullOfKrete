"""Tests for the notify mocks."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.notify.Contracts import (
    Notice,
    NoticeKind,
    NotifyApp,
    NotifyError,
    RelayControl,
)
from bull.Modules.notify.mocks import (
    SAMPLE_APP,
    SAMPLE_OTHER_APP,
    MockAppDirectory,
    MockOutbox,
    MockRelayControl,
    sample_notices,
)
from bull.Modules.status.Contracts import SessionState


def _notice(minute: int = 0, reason: str = "r") -> Notice:
    return Notice(
        app=Path("/a"),
        kind=NoticeKind.STOPPED,
        reason=reason,
        detail="",
        time=datetime(2026, 12, 11, 21, minute, tzinfo=UTC),
    )


def test_sample_notices_are_three_oldest_first() -> None:
    notices = sample_notices()
    assert len(notices) == 3
    assert [n.time for n in notices] == sorted(n.time for n in notices)


def test_outbox_relay_running_follows_the_setting() -> None:
    box = MockOutbox()
    assert box.relay_running() is True
    box.running = False
    assert box.relay_running() is False


def test_outbox_can_start_with_no_relay() -> None:
    assert MockOutbox(running=False).relay_running() is False


def test_outbox_add_returns_true_and_stores_when_relay_runs() -> None:
    box = MockOutbox()
    n = _notice()
    assert box.add(n) is True
    assert [x for _, x in box.pending()] == [n]


def test_outbox_add_returns_false_and_stores_nothing_without_relay() -> None:
    box = MockOutbox(running=False)
    assert box.add(_notice()) is False
    assert box.pending() == []


def test_outbox_pending_is_empty_at_first() -> None:
    assert MockOutbox().pending() == []


def test_outbox_pending_lists_oldest_first_with_unique_ids() -> None:
    box = MockOutbox()
    first, second = _notice(1, "first"), _notice(2, "second")
    box.add(first)
    box.add(second)
    pending = box.pending()
    assert [n for _, n in pending] == [first, second]
    ids = [i for i, _ in pending]
    assert len(set(ids)) == 2
    assert all(isinstance(i, str) and i for i in ids)


def test_outbox_same_notice_added_twice_gets_two_ids() -> None:
    box = MockOutbox()
    n = _notice()
    box.add(n)
    box.add(n)
    ids = [i for i, _ in box.pending()]
    assert len(set(ids)) == 2


def test_outbox_remove_drops_only_that_notice() -> None:
    box = MockOutbox()
    box.add(_notice(1, "first"))
    box.add(_notice(2, "second"))
    first_id = box.pending()[0][0]
    box.remove(first_id)
    assert [n.reason for _, n in box.pending()] == ["second"]


def test_outbox_remove_of_a_gone_id_is_a_no_op() -> None:
    box = MockOutbox()
    box.add(_notice())
    box.remove("no-such-id")
    assert len(box.pending()) == 1
    box.remove(box.pending()[0][0])
    box.remove("no-such-id")
    assert box.pending() == []


def test_outbox_pending_returns_a_copy() -> None:
    box = MockOutbox()
    box.add(_notice())
    box.pending().clear()
    assert len(box.pending()) == 1


def test_outbox_relay_stopping_keeps_stored_notices() -> None:
    box = MockOutbox()
    box.add(_notice())
    box.running = False
    assert len(box.pending()) == 1


def test_directory_returns_its_configured_apps() -> None:
    d = MockAppDirectory()
    custom = [NotifyApp("x", Path("/x"), "bull-x", False)]
    d.app_list = custom
    assert d.apps() == custom


def test_directory_default_apps_are_the_sample_apps() -> None:
    apps = MockAppDirectory().apps()
    assert [a.path for a in apps] == [SAMPLE_APP, SAMPLE_OTHER_APP]
    assert all(isinstance(a, NotifyApp) for a in apps)


def test_directory_returns_the_configured_session() -> None:
    d = MockAppDirectory()
    state = SessionState(None, None, None)
    d.sessions[SAMPLE_APP] = state
    assert d.session(SAMPLE_APP) == state


def test_directory_session_of_an_unknown_app_is_a_blank_state() -> None:
    state = MockAppDirectory().session(Path("/nowhere"))
    assert isinstance(state, SessionState)
    assert state.asking is None


def test_directory_returns_the_configured_summary() -> None:
    d = MockAppDirectory()
    d.summaries[SAMPLE_APP] = "one line"
    assert d.summary(SAMPLE_APP) == "one line"


def test_directory_summary_of_an_unknown_app_is_one_line() -> None:
    s = MockAppDirectory().summary(Path("/nowhere"))
    assert isinstance(s, str) and s and "\n" not in s


@pytest.mark.parametrize("call", ["apps", "session", "summary"])
def test_directory_raises_the_configured_error(call: str) -> None:
    d = MockAppDirectory()
    d.error = RuntimeError("down")
    with pytest.raises(RuntimeError, match="down"):
        if call == "apps":
            d.apps()
        elif call == "session":
            d.session(SAMPLE_APP)
        else:
            d.summary(SAMPLE_APP)


def test_outbox_raises_the_configured_error() -> None:
    box = MockOutbox()
    box.error = RuntimeError("down")
    with pytest.raises(RuntimeError, match="down"):
        box.add(_notice())


def test_mock_relay_control_satisfies_the_protocol() -> None:
    control: RelayControl = MockRelayControl()
    assert isinstance(control, MockRelayControl)


def test_relay_control_start_returns_a_pid_that_then_counts_as_running() -> None:
    control = MockRelayControl(configured=True, running_pid=None)
    pid = control.start_background()
    assert isinstance(pid, int)
    assert control.running_pid == pid
    assert control.start_background() is None


def test_relay_control_start_returns_none_when_not_configured() -> None:
    control = MockRelayControl(configured=False)
    assert control.start_background() is None
    assert control.running_pid is None


def test_relay_control_start_returns_none_when_a_relay_runs() -> None:
    control = MockRelayControl(running_pid=777)
    assert control.start_background() is None
    assert control.running_pid == 777


def test_relay_control_fail_start_raises_notify_error() -> None:
    control = MockRelayControl(fail_start=True)
    with pytest.raises(NotifyError):
        control.start_background()
    assert control.running_pid is None


def test_relay_control_stop_returns_the_pid_and_clears_it() -> None:
    control = MockRelayControl(running_pid=4242)
    assert control.stop() == 4242
    assert control.running_pid is None
    assert control.stop() is None


def test_relay_control_stop_returns_none_with_no_relay() -> None:
    assert MockRelayControl(running_pid=None).stop() is None


def test_relay_control_last_log_line_returns_the_settable_line() -> None:
    control = MockRelayControl(log_line="boom")
    assert control.last_log_line() == "boom"
    control.log_line = "later"
    assert control.last_log_line() == "later"


def test_relay_control_last_log_line_is_none_when_unset() -> None:
    assert MockRelayControl(log_line=None).last_log_line() is None


def test_relay_control_records_its_calls_in_order() -> None:
    control = MockRelayControl()
    control.start_background()
    control.last_log_line()
    control.stop()
    assert control.calls == ["start_background", "last_log_line", "stop"]
