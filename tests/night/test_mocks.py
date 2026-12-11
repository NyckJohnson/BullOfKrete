"""Tests for the night mocks."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.mergequeue.Contracts import FixResult, Outcome, QueueRun
from bull.Modules.night.Contracts import (
    NightOutcome,
    NightRecord,
    SessionOutcome,
    SessionRun,
)
from bull.Modules.night.mocks import (
    SAMPLE_APP,
    SAMPLE_LINE,
    MockHeadlessLauncher,
    MockNight,
    MockNightReports,
    MockNightSession,
    sample_record,
)


def test_sample_record_is_a_ran_night_with_merges_and_a_question() -> None:
    rec = sample_record()
    assert isinstance(rec, NightRecord)
    assert rec.outcome is NightOutcome.RAN
    assert rec.app == SAMPLE_APP
    assert len(rec.merged) == 2
    assert rec.questions[0].slug == rec.waiting[0].slug


def test_sample_record_has_no_push_result() -> None:
    assert sample_record().push is None


def test_sample_record_uses_the_app_given() -> None:
    assert sample_record(Path("/x")).app == Path("/x")


def test_launcher_records_prepare_and_run() -> None:
    m = MockHeadlessLauncher()
    m.prepare(Path("/a"), Path("/w"))
    out = m.run(Path("/w"), "/bull:night", {"K": "V"}, 30.0)
    assert out.outcome is SessionOutcome.FINISHED
    assert m.calls == [
        ("prepare", (Path("/a"), Path("/w"))),
        ("run", (Path("/w"), "/bull:night", {"K": "V"}, 30.0)),
    ]


def test_launcher_returns_configured_result() -> None:
    m = MockHeadlessLauncher()
    m.result = SessionRun(SessionOutcome.USAGE_LIMIT, "limit")
    assert m.run(Path("/w"), "c", {}, 1.0) == m.result


def test_launcher_raises_configured_error_and_records_call() -> None:
    m = MockHeadlessLauncher()
    m.errors["run"] = RuntimeError("no claude")
    with pytest.raises(RuntimeError, match="no claude"):
        m.run(Path("/w"), "c", {}, 1.0)
    assert m.calls[0][0] == "run"
    m.prepare(Path("/a"), Path("/w"))  # unconfigured method still works


def test_reports_latest_returns_record_and_records_call() -> None:
    m = MockNightReports()
    assert m.latest(Path("/a")) is m.record
    assert m.calls == [("latest", (Path("/a"),))]


def test_reports_latest_can_be_none() -> None:
    m = MockNightReports()
    m.record = None
    assert m.latest(Path("/a")) is None


def test_reports_unseen_line_default_and_none() -> None:
    m = MockNightReports()
    assert m.unseen_line(Path("/a")) == SAMPLE_LINE
    m.line = None
    assert m.unseen_line(Path("/a")) is None


def test_reports_summary_line_is_the_unseen_line_without_its_tail() -> None:
    m = MockNightReports()
    expected = "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
    assert SAMPLE_LINE.split(" — ")[0] == expected
    assert m.summary_line(SAMPLE_APP) == expected
    assert m.calls == [("summary_line", (SAMPLE_APP,))]


def test_reports_summary_line_survives_mark_seen() -> None:
    m = MockNightReports()
    m.mark_seen(SAMPLE_APP)
    assert m.unseen_line(SAMPLE_APP) is None
    assert (
        m.summary_line(SAMPLE_APP) == "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
    )


def test_reports_summary_line_is_none_without_a_record() -> None:
    m = MockNightReports()
    m.record = None
    assert m.summary_line(SAMPLE_APP) is None


def test_reports_summary_line_raises_configured_error() -> None:
    m = MockNightReports()
    m.errors["summary_line"] = ValueError("bad")
    with pytest.raises(ValueError, match="bad"):
        m.summary_line(Path("/a"))
    assert m.calls == [("summary_line", (Path("/a"),))]


def test_reports_mark_seen_returns_record_name_or_none() -> None:
    m = MockNightReports()
    assert m.mark_seen(Path("/a")) == "2026-12-08"
    m.record = None
    assert m.mark_seen(Path("/a")) is None
    assert [c[0] for c in m.calls] == ["mark_seen", "mark_seen"]


def test_reports_default_line_and_summary_agree_with_the_sample_record() -> None:
    rec = sample_record()
    counts = (
        f"{len(rec.merged)} merged, {len(rec.fixed)} fixed, {len(rec.waiting)} waiting"
    )
    assert counts == "2 merged, 1 fixed, 1 waiting"
    m = MockNightReports()
    line = m.unseen_line(SAMPLE_APP)
    assert line is not None
    assert counts in line
    assert counts in m.machine_summary()[0]


def test_reports_mark_seen_clears_the_unseen_line_and_summary_entry() -> None:
    m = MockNightReports()
    assert m.mark_seen(SAMPLE_APP) == "2026-12-08"
    assert m.unseen_line(SAMPLE_APP) is None
    assert not any(
        entry.startswith(f"{SAMPLE_APP.name}:") for entry in m.machine_summary()
    )


def test_reports_machine_summary_returns_configured_lines() -> None:
    m = MockNightReports()
    assert len(m.machine_summary()) == 2
    m.summary = ["a"]
    assert m.machine_summary() == ["a"]
    assert m.calls[-1] == ("machine_summary", ())


def test_reports_machine_summary_returns_a_copy() -> None:
    m = MockNightReports()
    m.machine_summary().append("x")
    assert "x" not in m.machine_summary()


def test_reports_raise_configured_error() -> None:
    m = MockNightReports()
    m.errors["unseen_line"] = ValueError("bad")
    with pytest.raises(ValueError, match="bad"):
        m.unseen_line(Path("/a"))
    assert m.calls == [("unseen_line", (Path("/a"),))]


def test_night_run_defaults_to_one_sample_record() -> None:
    m = MockNight()
    out = m.run()
    assert len(out) == 1
    assert out[0].app == SAMPLE_APP
    assert m.calls == [("run", (None, False))]


def test_night_run_returns_one_record_per_app_and_records_scheduled() -> None:
    m = MockNight()
    out = m.run([Path("/a"), Path("/b")], scheduled=True)
    assert [r.app for r in out] == [Path("/a"), Path("/b")]
    assert m.calls == [("run", ((Path("/a"), Path("/b")), True))]


def test_night_run_returns_configured_records() -> None:
    m = MockNight()
    m.records = []
    assert m.run([Path("/a")]) == []


def test_night_run_raises_configured_error() -> None:
    m = MockNight()
    m.errors["run"] = RuntimeError("x")
    with pytest.raises(RuntimeError):
        m.run()
    assert len(m.calls) == 1


def test_session_budget_default_none_and_configured() -> None:
    m = MockNightSession()
    assert m.budget() is None
    m.stop = "usage low"
    assert m.budget() == "usage low"
    assert m.calls == [("budget", ()), ("budget", ())]


def test_session_fix_and_merge_return_configured_values() -> None:
    m = MockNightSession()
    fr = m.fix("dark-mode")
    assert isinstance(fr, FixResult)
    assert fr.slug == "dark-mode"
    run = m.merge("dark-mode")
    assert isinstance(run, QueueRun)
    assert run.results[0].outcome is Outcome.MERGED
    m.fix_result = FixResult("x", "b", ("f.py",))
    assert m.fix("x").conflicts == ("f.py",)
    assert m.calls[:2] == [("fix", ("dark-mode",)), ("merge", ("dark-mode",))]


def test_session_ask_records_slug_and_text() -> None:
    m = MockNightSession()
    assert m.ask("export-csv", "why?") is None
    assert m.calls == [("ask", ("export-csv", "why?"))]


@pytest.mark.parametrize("method", ["budget", "fix", "merge", "ask"])
def test_session_raises_configured_error(method: str) -> None:
    m = MockNightSession()
    m.errors[method] = RuntimeError(method)
    with pytest.raises(RuntimeError, match=method):
        if method == "budget":
            m.budget()
        elif method == "ask":
            m.ask("s", "t")
        else:
            getattr(m, method)("s")
    assert m.calls[0][0] == method
