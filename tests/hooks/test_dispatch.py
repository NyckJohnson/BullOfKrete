"""Tests for `bull.Modules.hooks.dispatch`: `LiveHooks` routes events to the safeguards."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.events.Contracts import EventKind, EventValue
from bull.Modules.events.mocks import MockEventLog
from bull.Modules.foundation.Contracts import AppLayout, BullError, FileFormatError
from bull.Modules.foundation.mocks import MockFiles, MockLayouts, sample_layout
from bull.Modules.hooks.Contracts import HookDecision, HookEvent, HookKind
from bull.Modules.hooks.dispatch import LiveHooks
from bull.Modules.hooks.merge_guard import MergeGuard
from bull.Modules.hooks.notices import StopNotices
from bull.Modules.hooks.protection import Protection
from bull.Modules.hooks.session import SessionStart
from bull.Modules.hooks.usage_guard import UsageGuard
from bull.Modules.night.mocks import MockNightReports
from bull.Modules.restart.mocks import MockRestarts
from bull.Modules.status.Contracts import Activity
from bull.Modules.status.mocks import (
    MockProgress,
    MockSessionStore,
    MockStatusStore,
    sample_status,
)


class _SpyMergeGuard(MergeGuard):
    def __init__(self, decision: HookDecision) -> None:
        self.decision = decision
        self.seen: list[tuple[AppLayout, str]] = []

    def check(self, app: AppLayout, command: str) -> HookDecision:
        self.seen.append((app, command))
        return self.decision


class _SpyProtection(Protection):
    def __init__(self, decision: HookDecision) -> None:
        self.decision = decision
        self.seen: list[tuple[AppLayout, HookEvent]] = []

    def check(self, app: AppLayout, event: HookEvent) -> HookDecision:
        self.seen.append((app, event))
        return self.decision


class _SpyUsageGuard(UsageGuard):
    def __init__(self, decision: HookDecision) -> None:
        self.decision = decision
        self.seen: list[tuple[AppLayout, HookEvent]] = []

    def check(self, app: AppLayout, event: HookEvent) -> HookDecision:
        self.seen.append((app, event))
        return self.decision


class _SpySession(SessionStart):
    def __init__(self, decision: HookDecision) -> None:
        self.decision = decision
        self.seen: list[tuple[AppLayout, HookEvent]] = []

    def check(self, app: AppLayout, event: HookEvent) -> HookDecision:
        self.seen.append((app, event))
        return self.decision


class _FakeNotices(StopNotices):
    def __init__(self) -> None:
        self.calls: list[tuple[str, HookEvent]] = []
        self.error: Exception | None = None
        self.order: list[str] | None = None

    def stopped(self, event: HookEvent) -> None:
        self.calls.append(("stopped", event))
        if self.order is not None:
            self.order.append("notice")
        if self.error is not None:
            raise self.error

    def at_the_mac(self, event: HookEvent) -> None:
        self.calls.append(("at_the_mac", event))
        if self.error is not None:
            raise self.error


class _Rig:
    def __init__(self, root: Path) -> None:
        self.app = sample_layout(root)
        self.layouts = MockLayouts(root)
        self.layouts.found = self.app
        self.events = MockEventLog()
        self.events.events.clear()
        self.files = MockFiles()
        self.merge = _SpyMergeGuard(HookDecision(False, "merge-says-no"))
        self.protection = _SpyProtection(HookDecision(False, "protection-says-no"))
        self.usage = _SpyUsageGuard(HookDecision(False, "usage-says-no"))
        self.session = _SpySession(HookDecision(True, "session-context"))
        self.store = MockSessionStore()
        self.notices = _FakeNotices()
        self.hooks = LiveHooks(
            self.layouts,
            self.session,
            self.usage,
            self.merge,
            self.protection,
            self.events,
            self.files,
            self.store,
            self.notices,
        )

    def event(
        self,
        kind: HookKind,
        *,
        agent: str | None = None,
        target: str | None = None,
        command: str | None = None,
        paths: tuple[Path, ...] = (),
    ) -> HookEvent:
        return HookEvent(kind, self.app.root, agent, target, "p", command, paths)


@pytest.mark.parametrize("kind", list(HookKind))
def test_outside_a_bull_app_every_hook_allows_with_an_empty_message(
    tmp_path: Path, kind: HookKind
) -> None:
    rig = _Rig(tmp_path)
    rig.layouts.found = None
    decision = rig.hooks.handle(
        rig.event(kind, command="git merge x", paths=(tmp_path / "a",))
    )
    assert decision == HookDecision(True, "")
    assert rig.merge.seen == []
    assert rig.protection.seen == []
    assert rig.usage.seen == []
    assert rig.session.seen == []
    assert rig.events.events == []
    assert rig.store.calls == []
    assert rig.notices.calls == []


def test_the_app_is_looked_up_from_the_event_cwd(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.hooks.handle(rig.event(HookKind.SESSION_START))
    assert ("find", (tmp_path,)) in rig.layouts.calls


def test_session_start_returns_the_session_context(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(rig.event(HookKind.SESSION_START))
    assert decision == HookDecision(True, "session-context")
    assert rig.session.seen[0][0] == rig.app


def test_before_agent_returns_the_usage_guard_decision(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    event = rig.event(HookKind.BEFORE_AGENT, target="code-writer")
    decision = rig.hooks.handle(event)
    assert decision == HookDecision(False, "usage-says-no")
    assert rig.usage.seen == [(rig.app, event)]


def test_before_shell_goes_to_the_merge_guard_with_the_command(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(
        rig.event(HookKind.BEFORE_SHELL, command="git merge module/Counter")
    )
    assert decision == HookDecision(False, "merge-says-no")
    assert rig.merge.seen == [(rig.app, "git merge module/Counter")]


def test_before_shell_without_a_command_is_allowed(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(rig.event(HookKind.BEFORE_SHELL, command=None))
    assert decision.allow


@pytest.mark.parametrize("kind", [HookKind.BEFORE_EDIT, HookKind.BEFORE_READ])
def test_edit_and_read_go_to_protection(tmp_path: Path, kind: HookKind) -> None:
    rig = _Rig(tmp_path)
    event = rig.event(kind, agent="code-writer", paths=(tmp_path / "a.py",))
    decision = rig.hooks.handle(event)
    assert decision == HookDecision(False, "protection-says-no")
    assert rig.protection.seen == [(rig.app, event)]


def test_agent_end_appends_agent_end_and_allows(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(rig.event(HookKind.AGENT_END, agent="code-writer"))
    assert decision.allow
    ends = [e for e in rig.events.events if e.kind is EventKind.AGENT_END]
    assert len(ends) == 1
    assert ends[0].data["agent"] == "code-writer"


def test_agent_end_does_not_consult_the_other_safeguards(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.hooks.handle(rig.event(HookKind.AGENT_END, agent="reviewer"))
    assert rig.merge.seen == []
    assert rig.protection.seen == []
    assert rig.usage.seen == []


def test_merge_targets_delegates_to_merge_guard_parsing(tmp_path: Path) -> None:
    hooks = _Rig(tmp_path).hooks
    assert hooks.merge_targets("git switch main && git merge --no-ff -m x a b") == [
        "a",
        "b",
    ]
    assert hooks.merge_targets("git status") == []


class _Raiser:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def check(self, app: AppLayout, event: HookEvent) -> HookDecision:
        raise self.error


class _FailingEvents(MockEventLog):
    def append(self, kind: EventKind, **data: EventValue) -> None:
        raise OSError("disk full")


_GUARDED = [
    HookKind.BEFORE_AGENT,
    HookKind.BEFORE_SHELL,
    HookKind.BEFORE_EDIT,
    HookKind.BEFORE_READ,
]


def _break(rig: _Rig, error: Exception) -> None:
    raiser = _Raiser(error)
    rig.session.check = raiser.check  # type: ignore[method-assign]
    rig.usage.check = raiser.check  # type: ignore[method-assign]
    rig.merge.check = lambda app, command: raiser.check(app, None)  # type: ignore[method-assign,arg-type]
    rig.protection.check = raiser.check  # type: ignore[method-assign]


def _stack_repo(rig: _Rig) -> None:
    rig.files.texts[rig.app.status_file] = '{"kind": "stack", "format": 1}'


@pytest.mark.parametrize("kind", list(HookKind))
def test_in_a_stack_repo_every_hook_allows_with_an_empty_message(
    tmp_path: Path, kind: HookKind
) -> None:
    rig = _Rig(tmp_path)
    _stack_repo(rig)
    decision = rig.hooks.handle(
        rig.event(kind, agent="code-writer", command="git merge x", paths=(tmp_path,))
    )
    assert decision == HookDecision(True, "")
    assert rig.merge.seen == []
    assert rig.protection.seen == []
    assert rig.usage.seen == []
    assert rig.session.seen == []
    assert rig.events.events == []
    assert rig.store.calls == []
    assert rig.notices.calls == []


def test_a_status_file_of_another_kind_is_not_a_stack_repo(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.files.texts[rig.app.status_file] = '{"kind": "app"}'
    decision = rig.hooks.handle(rig.event(HookKind.SESSION_START))
    assert decision == HookDecision(True, "session-context")


@pytest.mark.parametrize("kind", _GUARDED)
def test_a_failing_safeguard_blocks_guarded_kinds_with_the_cause(
    tmp_path: Path, kind: HookKind
) -> None:
    rig = _Rig(tmp_path)
    _break(rig, TypeError("bad setting value"))
    decision = rig.hooks.handle(
        rig.event(kind, agent="code-writer", command="git merge x", paths=(tmp_path,))
    )
    assert not decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert "bad setting value" in decision.message


@pytest.mark.parametrize("kind", _GUARDED)
def test_a_failing_safeguard_message_includes_the_fix_when_there_is_one(
    tmp_path: Path, kind: HookKind
) -> None:
    rig = _Rig(tmp_path)
    _break(rig, FileFormatError("status.json: invalid JSON", "fix status.json by hand"))
    decision = rig.hooks.handle(
        rig.event(kind, agent="code-writer", command="git merge x", paths=(tmp_path,))
    )
    assert not decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert "status.json: invalid JSON" in decision.message
    assert "fix status.json by hand" in decision.message


def test_a_failing_session_start_allows_with_the_message(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    _break(rig, FileFormatError("status.json: invalid JSON", "repair it"))
    decision = rig.hooks.handle(rig.event(HookKind.SESSION_START))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert "status.json: invalid JSON" in decision.message
    assert "repair it" in decision.message


def test_a_failing_event_log_on_agent_end_allows_with_the_message(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    rig.hooks = LiveHooks(
        rig.layouts,
        rig.session,
        rig.usage,
        rig.merge,
        rig.protection,
        _FailingEvents(),
        rig.files,
        rig.store,
        rig.notices,
    )
    decision = rig.hooks.handle(rig.event(HookKind.AGENT_END, agent="code-writer"))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert "disk full" in decision.message


@pytest.mark.parametrize(
    ("agent", "recorded"),
    [
        ("bull:reviewer", "reviewer"),
        ("code-writer", "code-writer"),
        (None, None),
    ],
)
def test_agent_end_records_the_stripped_agent_name(
    tmp_path: Path, agent: str | None, recorded: str | None
) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(rig.event(HookKind.AGENT_END, agent=agent))
    assert decision.allow
    ends = [e for e in rig.events.events if e.kind is EventKind.AGENT_END]
    assert [e.data["agent"] for e in ends] == [recorded]


@pytest.mark.parametrize(
    ("kind", "activity", "clear"),
    [
        (HookKind.HUMAN_REPLY, Activity.WORKING, True),
        (HookKind.STOP, Activity.IDLE, False),
    ],
)
def test_reply_and_stop_record_the_activity_and_allow_silently(
    tmp_path: Path, kind: HookKind, activity: Activity, clear: bool
) -> None:
    rig = _Rig(tmp_path)
    decision = rig.hooks.handle(rig.event(kind))
    assert decision == HookDecision(True, "")
    assert rig.store.calls == [("set_activity", (activity, clear))]
    assert rig.store.state.activity is activity


def test_a_human_reply_clears_the_open_question(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.store.ask("which one?")
    rig.hooks.handle(rig.event(HookKind.HUMAN_REPLY))
    assert rig.store.state.asking is None


def test_stop_leaves_an_open_question_in_place(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.store.ask("which one?")
    rig.hooks.handle(rig.event(HookKind.STOP))
    assert rig.store.state.asking is not None
    assert rig.store.state.asking.what == "which one?"


@pytest.mark.parametrize("kind", [HookKind.HUMAN_REPLY, HookKind.STOP])
def test_a_failing_session_store_allows_reply_and_stop_with_the_message(
    tmp_path: Path, kind: HookKind
) -> None:
    rig = _Rig(tmp_path)
    rig.store.error = FileFormatError("session.json: invalid JSON", "delete it")
    decision = rig.hooks.handle(rig.event(kind))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert "session.json: invalid JSON" in decision.message
    assert "delete it" in decision.message


def test_a_failing_session_store_still_sends_the_full_session_start_message(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    store = MockSessionStore()
    store.error = FileFormatError("session.json: invalid JSON", "delete it")
    session = SessionStart(
        MockStatusStore(sample_status()), MockProgress(), store, MockNightReports()
    )
    hooks = LiveHooks(
        rig.layouts,
        session,
        rig.usage,
        rig.merge,
        rig.protection,
        rig.events,
        rig.files,
        store,
        rig.notices,
    )
    decision = hooks.handle(rig.event(HookKind.SESSION_START))
    assert decision.allow
    assert "could not run" not in decision.message
    assert decision.message.startswith("bull: stage 5")


def test_stop_records_idle_then_adds_one_stopped_notice_and_allows_silently(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    order: list[str] = []
    rig.notices.order = order
    original = rig.store.set_activity

    def recording(activity: Activity, *, clear_asking: bool = False) -> None:
        order.append("idle")
        original(activity, clear_asking=clear_asking)

    rig.store.set_activity = recording  # type: ignore[method-assign]
    event = rig.event(HookKind.STOP)
    decision = rig.hooks.handle(event)
    assert decision == HookDecision(True, "")
    assert order == ["idle", "notice"]
    assert rig.notices.calls == [("stopped", event)]


def _with_restarts(rig: _Rig) -> MockRestarts:
    restarts = MockRestarts()
    rig.hooks = LiveHooks(
        rig.layouts,
        rig.session,
        rig.usage,
        rig.merge,
        rig.protection,
        rig.events,
        rig.files,
        rig.store,
        rig.notices,
        restarts,
    )
    return restarts


def test_stop_without_restarts_behaves_as_before(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    event = rig.event(HookKind.STOP)
    assert rig.hooks.handle(event) == HookDecision(True, "")
    assert rig.notices.calls == [("stopped", event)]


def test_stop_asks_restarts_after_recording_idle_and_keeps_the_notice_when_none_started(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    restarts = _with_restarts(rig)
    restarts.stop_result = False
    order: list[str] = []
    rig.notices.order = order
    original = rig.store.set_activity

    def recording(activity: Activity, *, clear_asking: bool = False) -> None:
        order.append("idle")
        original(activity, clear_asking=clear_asking)

    rig.store.set_activity = recording  # type: ignore[method-assign]
    original_stop = restarts.on_stop

    def on_stop() -> bool:
        order.append("on_stop")
        return original_stop()

    restarts.on_stop = on_stop  # type: ignore[method-assign]
    event = rig.event(HookKind.STOP)
    assert rig.hooks.handle(event) == HookDecision(True, "")
    assert order[0] == "idle"
    assert order.index("on_stop") > order.index("idle")
    assert rig.notices.calls == [("stopped", event)]


def test_stop_adds_no_stopped_notice_when_a_restart_started(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    restarts = _with_restarts(rig)
    restarts.stop_result = True
    decision = rig.hooks.handle(rig.event(HookKind.STOP))
    assert decision == HookDecision(True, "")
    assert ("on_stop", ()) in restarts.calls
    assert rig.notices.calls == []
    assert rig.store.state.activity is Activity.IDLE


@pytest.mark.parametrize(
    "error", [BullError("tmux broken", "fix it"), OSError("no tmux")]
)
def test_a_failing_restart_on_stop_allows_with_the_message_and_keeps_idle(
    tmp_path: Path, error: Exception
) -> None:
    rig = _Rig(tmp_path)
    restarts = _with_restarts(rig)

    def boom() -> bool:
        raise error

    restarts.on_stop = boom  # type: ignore[method-assign]
    decision = rig.hooks.handle(rig.event(HookKind.STOP))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert ("tmux broken" in decision.message) or ("no tmux" in decision.message)
    assert rig.store.calls == [("set_activity", (Activity.IDLE, False))]
    assert rig.store.state.activity is Activity.IDLE


@pytest.mark.parametrize("kind", [k for k in HookKind if k is not HookKind.STOP])
def test_only_stop_asks_restarts(tmp_path: Path, kind: HookKind) -> None:
    rig = _Rig(tmp_path)
    restarts = _with_restarts(rig)
    rig.hooks.handle(
        rig.event(kind, agent="code-writer", command="git merge x", paths=(tmp_path,))
    )
    assert ("on_stop", ()) not in restarts.calls


def test_notification_adds_one_at_the_mac_notice_and_records_no_activity(
    tmp_path: Path,
) -> None:
    rig = _Rig(tmp_path)
    event = rig.event(HookKind.NOTIFICATION)
    decision = rig.hooks.handle(event)
    assert decision == HookDecision(True, "")
    assert rig.notices.calls == [("at_the_mac", event)]
    assert rig.store.calls == []


@pytest.mark.parametrize(
    "error", [BullError("outbox broken", "fix it"), OSError("disk full")]
)
def test_a_failing_stop_notice_allows_with_the_message_and_keeps_idle(
    tmp_path: Path, error: Exception
) -> None:
    rig = _Rig(tmp_path)
    rig.notices.error = error
    decision = rig.hooks.handle(rig.event(HookKind.STOP))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert ("outbox broken" in decision.message) or ("disk full" in decision.message)
    assert rig.store.calls == [("set_activity", (Activity.IDLE, False))]
    assert rig.store.state.activity is Activity.IDLE


@pytest.mark.parametrize(
    "error", [BullError("outbox broken", "fix it"), OSError("disk full")]
)
def test_a_failing_notification_never_blocks_and_gives_the_message(
    tmp_path: Path, error: Exception
) -> None:
    rig = _Rig(tmp_path)
    rig.notices.error = error
    decision = rig.hooks.handle(rig.event(HookKind.NOTIFICATION))
    assert decision.allow
    assert decision.message.startswith("bull safeguard could not run:")
    assert ("outbox broken" in decision.message) or ("disk full" in decision.message)
    assert rig.store.calls == []


@pytest.mark.parametrize(
    "kind", [k for k in HookKind if k not in (HookKind.STOP, HookKind.NOTIFICATION)]
)
def test_other_kinds_never_add_a_notice(tmp_path: Path, kind: HookKind) -> None:
    rig = _Rig(tmp_path)
    rig.hooks.handle(
        rig.event(kind, agent="code-writer", command="git merge x", paths=(tmp_path,))
    )
    assert rig.notices.calls == []
