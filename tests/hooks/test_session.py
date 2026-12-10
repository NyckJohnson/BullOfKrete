"""Tests for `bull.Modules.hooks.session`: the session-start context."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.foundation.mocks import sample_layout
from bull.Modules.hooks.Contracts import HookDecision, HookEvent, HookKind
from bull.Modules.hooks.session import SessionStart
from bull.Modules.night.mocks import MockNightReports
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    Mode,
    NextStep,
    Pause,
    SessionState,
    Track,
    Waiting,
)
from bull.Modules.status.mocks import (
    MockProgress,
    MockSessionStore,
    MockStatusStore,
    sample_status,
)

NOW = datetime(2026, 11, 7, 12, 0, 0, tzinfo=UTC)


def _quiet_night() -> MockNightReports:
    night = MockNightReports()
    night.line = None
    night.summary = []
    return night


def _start(
    store: MockStatusStore,
    progress: MockProgress,
    tmp_path: Path,
    session: MockSessionStore | None = None,
    night: MockNightReports | None = None,
) -> HookDecision:
    app = sample_layout(tmp_path)
    event = HookEvent(HookKind.SESSION_START, tmp_path, None, None, None, None, ())
    return SessionStart(
        store,
        progress,
        session if session is not None else MockSessionStore(),
        night if night is not None else _quiet_night(),
    ).check(app, event)


def test_message_names_stage_and_mode(tmp_path: Path) -> None:
    decision = _start(MockStatusStore(sample_status()), MockProgress(), tmp_path)
    assert decision.allow
    first = decision.message.splitlines()[0]
    assert "stage 5" in first
    assert "mode app" in first
    assert "feature" not in first


def test_message_names_a_feature_mode(tmp_path: Path) -> None:
    status = replace(
        sample_status(),
        feature=ActiveFeature("dark-mode", Track(2, ()), ()),
    )
    progress = MockProgress()
    progress.step = NextStep("go", Mode.FEATURE)
    decision = _start(MockStatusStore(status), progress, tmp_path)
    first = decision.message.splitlines()[0]
    assert "stage 2" in first
    assert "mode feature" in first
    assert "dark-mode" in first


def test_message_names_an_adopt_mode_and_the_adoption_stage(tmp_path: Path) -> None:
    status = replace(sample_status(), adoption=Track(3, ()))
    progress = MockProgress()
    progress.step = NextStep("go", Mode.ADOPT)
    decision = _start(MockStatusStore(status), progress, tmp_path)
    first = decision.message.splitlines()[0]
    assert "stage 3" in first
    assert "mode adopt" in first


def test_message_includes_the_next_step(tmp_path: Path) -> None:
    progress = MockProgress()
    progress.step = NextStep("Counter unit 2: reviewer", Mode.APP)
    decision = _start(MockStatusStore(sample_status()), progress, tmp_path)
    assert "Counter unit 2: reviewer" in decision.message


def test_paused_message_has_unit_reason_and_resume_command(tmp_path: Path) -> None:
    status = replace(
        sample_status(),
        pause=Pause("5-hour usage 90% ≥ 85%", NOW, "Counter unit 2"),
    )
    decision = _start(MockStatusStore(status), MockProgress(), tmp_path)
    assert decision.allow
    assert "Counter unit 2" in decision.message
    assert "5-hour usage 90% ≥ 85%" in decision.message
    assert "run `/bull:resume`" in decision.message


def test_paused_without_a_unit_still_gives_reason_and_resume(tmp_path: Path) -> None:
    status = replace(sample_status(), pause=Pause("weekly limit", NOW, None))
    decision = _start(MockStatusStore(status), MockProgress(), tmp_path)
    assert "weekly limit" in decision.message
    assert "/bull:resume" in decision.message


def test_not_paused_message_does_not_mention_resume(tmp_path: Path) -> None:
    decision = _start(MockStatusStore(sample_status()), MockProgress(), tmp_path)
    assert "/bull:resume" not in decision.message


def test_waiting_approval_is_in_the_message(tmp_path: Path) -> None:
    status = replace(sample_status(), waiting=Waiting("Counter", "api changed", NOW))
    decision = _start(MockStatusStore(status), MockProgress(), tmp_path)
    assert "Counter" in decision.message
    assert "approv" in decision.message


def test_session_start_records_the_session_as_idle_and_clears_the_question(
    tmp_path: Path,
) -> None:
    session = MockSessionStore()
    decision = _start(
        MockStatusStore(sample_status()), MockProgress(), tmp_path, session
    )
    assert decision.allow
    assert ("set_activity", (Activity.IDLE, True)) in session.calls
    assert session.state.asking is None
    assert session.state.activity is Activity.IDLE


def test_session_start_message_is_unchanged_by_recording_the_session(
    tmp_path: Path,
) -> None:
    progress = MockProgress()
    progress.step = NextStep("Counter unit 2: reviewer", Mode.APP)
    decision = _start(MockStatusStore(sample_status()), progress, tmp_path)
    lines = decision.message.splitlines()
    assert lines[0] == "bull: stage 5, mode app"
    assert lines[-1] == "Next step: Counter unit 2: reviewer"


class _OSErrorSession(MockSessionStore):
    def set_activity(
        self, activity: Activity, clear_asking: bool = False
    ) -> SessionState:
        raise OSError("disk full")


def _full_message(tmp_path: Path) -> str:
    progress = MockProgress()
    progress.step = NextStep("Counter unit 2: reviewer", Mode.APP)
    return _start(MockStatusStore(sample_status()), progress, tmp_path).message


def test_a_session_file_bull_error_is_skipped_and_the_message_is_full(
    tmp_path: Path,
) -> None:
    session = MockSessionStore()
    session.error = FileFormatError("session.json: invalid JSON", "delete it")
    progress = MockProgress()
    progress.step = NextStep("Counter unit 2: reviewer", Mode.APP)
    decision = _start(MockStatusStore(sample_status()), progress, tmp_path, session)
    assert decision.allow
    assert decision.message == _full_message(tmp_path)
    assert decision.message.splitlines()[0] == "bull: stage 5, mode app"
    assert "Next step: Counter unit 2: reviewer" in decision.message
    assert "could not run" not in decision.message


def test_a_session_file_generic_bull_error_is_skipped(tmp_path: Path) -> None:
    session = MockSessionStore()
    session.error = BullError("boom")
    decision = _start(
        MockStatusStore(sample_status()), MockProgress(), tmp_path, session
    )
    assert decision.allow
    assert "could not run" not in decision.message
    assert decision.message.startswith("bull: stage 5")


def test_a_session_file_os_error_is_skipped_and_the_message_is_full(
    tmp_path: Path,
) -> None:
    progress = MockProgress()
    progress.step = NextStep("Counter unit 2: reviewer", Mode.APP)
    decision = _start(
        MockStatusStore(sample_status()), progress, tmp_path, _OSErrorSession()
    )
    assert decision.allow
    assert decision.message == _full_message(tmp_path)
    assert "could not run" not in decision.message


def _night_start(
    tmp_path: Path, night: MockNightReports, step: str = "Counter unit 2: reviewer"
) -> HookDecision:
    progress = MockProgress()
    progress.step = NextStep(step, Mode.APP)
    return _start(MockStatusStore(sample_status()), progress, tmp_path, None, night)


def test_message_ends_with_the_apps_unseen_night_line(tmp_path: Path) -> None:
    night = _quiet_night()
    night.line = "Night 2026-12-08: 2 merged, 1 fixed, 0 waiting"
    decision = _night_start(tmp_path, night)
    assert decision.allow
    lines = decision.message.splitlines()
    assert lines[-1] == "Night 2026-12-08: 2 merged, 1 fixed, 0 waiting"
    assert "Next step: Counter unit 2: reviewer" in lines
    assert ("unseen_line", (tmp_path,)) in night.calls


def test_message_names_other_apps_with_unseen_reports(tmp_path: Path) -> None:
    night = _quiet_night()
    night.summary = ["pomodoro: Night x", "recipes: Night y"]
    decision = _night_start(tmp_path, night)
    assert decision.allow
    assert decision.message.splitlines()[-1] == (
        "Night reports for other apps: pomodoro, recipes (`bull night report`)"
    )


def test_the_current_app_is_not_repeated_in_the_other_apps_line(
    tmp_path: Path,
) -> None:
    night = _quiet_night()
    night.line = "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"
    night.summary = [f"{tmp_path.name}: Night z", "recipes: Night y"]
    decision = _night_start(tmp_path, night)
    lines = decision.message.splitlines()
    assert "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting" in lines
    assert lines[-1] == "Night reports for other apps: recipes (`bull night report`)"
    assert "other apps: " + tmp_path.name not in decision.message


def test_only_the_current_app_unseen_adds_no_other_apps_line(tmp_path: Path) -> None:
    night = _quiet_night()
    night.summary = [f"{tmp_path.name}: Night z"]
    decision = _night_start(tmp_path, night)
    assert "Night reports for other apps" not in decision.message


def test_the_apps_line_comes_before_the_other_apps_line(tmp_path: Path) -> None:
    night = _quiet_night()
    night.line = "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"
    night.summary = ["recipes: Night y"]
    lines = _night_start(tmp_path, night).message.splitlines()
    assert lines[-2] == "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"
    assert lines[-1].startswith("Night reports for other apps: recipes")


def test_nothing_unseen_adds_no_night_lines(tmp_path: Path) -> None:
    decision = _night_start(tmp_path, _quiet_night())
    assert decision.message.splitlines()[-1] == "Next step: Counter unit 2: reviewer"
    assert "Night" not in decision.message


class _OSErrorNight(MockNightReports):
    def unseen_line(self, app: Path) -> str | None:
        raise OSError("unreadable")


def test_a_night_bull_error_is_skipped_and_the_message_is_full(
    tmp_path: Path,
) -> None:
    night = _quiet_night()
    night.errors["unseen_line"] = BullError("bad record")
    night.errors["machine_summary"] = BullError("bad record")
    decision = _night_start(tmp_path, night)
    assert decision.allow
    assert decision.message == _full_message(tmp_path)
    assert "could not run" not in decision.message


def test_a_night_machine_summary_error_is_skipped_and_the_rest_goes_out(
    tmp_path: Path,
) -> None:
    night = _quiet_night()
    night.errors["machine_summary"] = BullError("bad list")
    decision = _night_start(tmp_path, night)
    assert decision.allow
    assert decision.message == _full_message(tmp_path)


def test_a_night_os_error_is_skipped_and_the_message_is_full(tmp_path: Path) -> None:
    night = _OSErrorNight()
    night.line = None
    night.summary = []
    decision = _night_start(tmp_path, night)
    assert decision.allow
    assert decision.message == _full_message(tmp_path)


_WARNING = "bull: night record unreadable, skipped: "


class _FailingNight(MockNightReports):
    def __init__(self, error: Exception, which: str) -> None:
        super().__init__()
        self.line = None
        self.summary = []
        self._error = error
        self._which = which

    def unseen_line(self, app: Path) -> str | None:
        if self._which in ("line", "both"):
            raise self._error
        return super().unseen_line(app)

    def machine_summary(self) -> list[str]:
        if self._which in ("summary", "both"):
            raise self._error
        return super().machine_summary()


_ERRORS = [
    (BullError("bad record"), "bad record"),
    (BullError("bad record", "run it again"), "bad record (run it again)"),
    (OSError("unreadable"), "OSError: unreadable"),
]


@pytest.mark.parametrize(("error", "text"), _ERRORS)
@pytest.mark.parametrize("which", ["line", "summary"])
def test_an_unreadable_night_record_warns_once_on_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    text: str,
    which: str,
) -> None:
    decision = _night_start(tmp_path, _FailingNight(error, which))
    assert decision.allow
    assert decision.message == _full_message(tmp_path)
    captured = capsys.readouterr()
    assert captured.err == f"{_WARNING}{text}\n"


def test_both_night_reads_failing_warn_with_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    decision = _night_start(tmp_path, _FailingNight(BullError("bad record"), "both"))
    assert decision.allow
    assert decision.message == _full_message(tmp_path)
    err_lines = capsys.readouterr().err.splitlines()
    assert err_lines == [f"{_WARNING}bad record"]


def test_a_readable_night_record_writes_nothing_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    night = _quiet_night()
    night.line = "Night 2026-12-08: 2 merged, 1 fixed, 0 waiting"
    night.summary = ["recipes: Night y"]
    _night_start(tmp_path, night)
    assert capsys.readouterr().err == ""


def test_the_warning_does_not_appear_in_the_message(tmp_path: Path) -> None:
    decision = _night_start(tmp_path, _FailingNight(BullError("bad record"), "line"))
    assert "unreadable" not in decision.message
