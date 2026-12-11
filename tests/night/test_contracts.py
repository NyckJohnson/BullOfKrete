"""Tests for the night contract declarations."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.night import Contracts as c


def _fields(cls: type) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


def _params(fn: object) -> dict[str, object]:
    sig = inspect.signature(fn)  # type: ignore[arg-type]
    return {n: p.default for n, p in sig.parameters.items() if n != "self"}


def test_night_outcome_members_and_values() -> None:
    assert {m.name: m.value for m in c.NightOutcome} == {
        "RAN": "ran",
        "NOTHING": "nothing-queued",
        "MISSED": "missed",
        "SKIPPED": "skipped",
    }


def test_session_outcome_members_and_values() -> None:
    assert {m.name: m.value for m in c.SessionOutcome} == {
        "FINISHED": "finished",
        "USAGE_LIMIT": "usage-limit",
        "CUT_OFF": "cut-off",
        "FAILED": "failed",
    }


def test_night_error_is_a_bull_error() -> None:
    assert issubclass(c.NightError, BullError)
    err = c.NightError("boom", "do this")
    assert isinstance(err, BullError)
    assert "boom" in str(err)


@pytest.mark.parametrize(
    ("cls", "names"),
    [
        (c.Merged, ["slug", "sha", "tag"]),
        (c.Waiting, ["slug", "outcome", "detail"]),
        (c.Question, ["slug", "text"]),
        (c.SessionRun, ["outcome", "detail"]),
        (c.AfterMerge, ["argv", "exit_code", "output"]),
        (
            c.NightRecord,
            [
                "name",
                "app",
                "started",
                "finished",
                "outcome",
                "reason",
                "night_branch",
                "main_moved",
                "main_reason",
                "merged",
                "fixed",
                "fixes_used",
                "waiting",
                "questions",
                "session",
                "worktree_kept",
                "after_merge",
                "set_aside",
                "push",  # signature updated (feature push-after-merge)
            ],
        ),
    ],
)
def test_dataclass_fields_in_order(cls: type, names: list[str]) -> None:
    assert _fields(cls) == names


@pytest.mark.parametrize(
    "cls",
    [c.Merged, c.Waiting, c.Question, c.SessionRun, c.AfterMerge, c.NightRecord],
)
def test_dataclasses_are_frozen(cls: type) -> None:
    assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_merged_cannot_be_changed() -> None:
    m = c.Merged("a", "sha", "tag")
    with pytest.raises(dataclasses.FrozenInstanceError):
        m.slug = "b"  # type: ignore[misc]


def test_night_record_builds_with_all_fields() -> None:
    rec = c.NightRecord(
        name="2026-12-08",
        app=Path("/a"),
        started=datetime(2026, 12, 8, tzinfo=UTC),
        finished=None,
        outcome=c.NightOutcome.NOTHING,
        reason="",
        night_branch=None,
        main_moved=False,
        main_reason="",
        merged=(),
        fixed=(),
        fixes_used=0,
        waiting=(),
        questions=(),
        session=None,
        worktree_kept=None,
        after_merge=None,
        set_aside=None,
    )
    assert rec.outcome is c.NightOutcome.NOTHING
    assert rec.finished is None


def _record(**extra: object) -> c.NightRecord:
    return c.NightRecord(
        name="2026-12-08",
        app=Path("/a"),
        started=datetime(2026, 12, 8, tzinfo=UTC),
        finished=None,
        outcome=c.NightOutcome.NOTHING,
        reason="",
        night_branch=None,
        main_moved=False,
        main_reason="",
        merged=(),
        fixed=(),
        fixes_used=0,
        waiting=(),
        questions=(),
        session=None,
        worktree_kept=None,
        after_merge=None,
        set_aside=None,
        **extra,  # type: ignore[arg-type]
    )


def test_night_record_push_is_the_last_field_and_defaults_to_none() -> None:
    assert _fields(c.NightRecord)[-1] == "push"
    assert _record().push is None


def test_night_record_holds_a_push_result() -> None:
    result = PushResult(PushOutcome.PUSHED, "origin", ("main",), ())
    rec = _record(push=result)
    assert rec.push is result


def test_headless_launcher_methods() -> None:
    assert list(_params(c.HeadlessLauncher.prepare)) == ["app", "worktree"]
    assert list(_params(c.HeadlessLauncher.run)) == [
        "worktree",
        "command",
        "env",
        "timeout",
    ]


def test_night_reports_methods() -> None:
    assert list(_params(c.NightReports.latest)) == ["app"]
    assert list(_params(c.NightReports.unseen_line)) == ["app"]
    assert list(_params(c.NightReports.summary_line)) == ["app"]
    assert list(_params(c.NightReports.mark_seen)) == ["app"]
    assert list(_params(c.NightReports.machine_summary)) == []


def test_night_run_defaults() -> None:
    params = _params(c.Night.run)
    assert list(params) == ["apps", "scheduled"]
    assert params["apps"] is None
    assert params["scheduled"] is False


def test_night_session_methods() -> None:
    assert list(_params(c.NightSession.budget)) == []
    assert list(_params(c.NightSession.fix)) == ["slug"]
    assert list(_params(c.NightSession.merge)) == ["slug"]
    assert list(_params(c.NightSession.ask)) == ["slug", "text"]
