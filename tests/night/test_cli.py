"""Tests for `bull.Modules.night.cli` (`bull night ...`), feature night-run.

Shapes chosen here: `register(commands, night, reports, session)` with zero-argument providers
called only when a command runs; every leaf sets `run(args, out) -> int`; `night seen` marks the
app in the current folder; `night ask` reads the question from `sys.stdin`; refusals are raised
(`BullError`), never printed.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    Outcome,
    PushOutcome,
    PushResult,
    QueueRun,
)
from bull.Modules.night.Contracts import (
    NightOutcome,
    NightRecord,
    Waiting,
)
from bull.Modules.night.mocks import (
    MockNight,
    MockNightReports,
    MockNightSession,
    sample_record,
)


class Rig:
    def __init__(self, app_root: Callable[[], Path] | None = None) -> None:
        self.night = MockNight()
        self.reports = MockNightReports()
        self.session = MockNightSession()
        self.provided: list[str] = []
        from bull.Modules.night.cli import register

        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        extra: dict[str, Any] = {} if app_root is None else {"app_root": app_root}
        register(
            commands,
            lambda: self._get("night", self.night),
            lambda: self._get("reports", self.reports),
            lambda: self._get("session", self.session),
            **extra,
        )

    def _get(self, name: str, value: Any) -> Any:
        self.provided.append(name)
        return value

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["night", *argv])
        out = io.StringIO()
        code: Any = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig()


def rec(app: Path, outcome: NightOutcome, waiting: bool = False) -> NightRecord:
    base = sample_record(app)
    from dataclasses import replace

    return replace(
        base,
        outcome=outcome,
        waiting=(Waiting("x", "failed", ()),) if waiting else (),
        questions=(),
    )


def stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


def test_register_does_not_call_any_provider(rig: Rig) -> None:
    for argv in (
        ["night"],
        ["night", "--scheduled"],
        ["night", "report"],
        ["night", "seen"],
        ["night", "budget"],
        ["night", "fix", "a"],
        ["night", "merge", "a"],
        ["night", "ask", "a"],
    ):
        rig.parser.parse_args(argv)
    assert rig.provided == []


# --- bull night ----------------------------------------------------------------------------


def test_night_runs_every_app_when_none_is_given(rig: Rig) -> None:
    rig.run()
    assert rig.night.calls == [("run", (None, False))]


def test_night_app_option_runs_that_app_only(rig: Rig, tmp_path: Path) -> None:
    rig.night.records = [rec(tmp_path, NightOutcome.NOTHING)]
    rig.run("--app", str(tmp_path))
    assert rig.night.calls == [("run", ((tmp_path,), False))]


def test_night_scheduled_flag_is_passed_on(rig: Rig) -> None:
    rig.run("--scheduled")
    assert rig.night.calls == [("run", (None, True))]


def test_night_prints_one_unseen_line_per_app(rig: Rig, tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    rig.night.records = [rec(a, NightOutcome.RAN), rec(b, NightOutcome.RAN)]
    rig.reports.line = "Night 2026-12-08: 1 merged, 0 fixed, 0 waiting"
    _, text = rig.run()
    assert text.strip().splitlines() == [rig.reports.line] * 2
    assert [c for c in rig.reports.calls if c[0] == "unseen_line"] == [
        ("unseen_line", (a,)),
        ("unseen_line", (b,)),
    ]


def test_night_exits_zero_when_every_app_ran_with_nothing_waiting(
    rig: Rig, tmp_path: Path
) -> None:
    rig.night.records = [
        rec(tmp_path / "a", NightOutcome.RAN),
        rec(tmp_path / "b", NightOutcome.NOTHING),
    ]
    code, _ = rig.run()
    assert code == 0


def test_night_exits_one_when_an_app_has_something_waiting(
    rig: Rig, tmp_path: Path
) -> None:
    rig.night.records = [rec(tmp_path, NightOutcome.RAN, waiting=True)]
    code, _ = rig.run()
    assert code == 1


@pytest.mark.parametrize("outcome", [NightOutcome.MISSED, NightOutcome.SKIPPED])
def test_night_exits_one_when_an_app_was_missed_or_skipped(
    rig: Rig, tmp_path: Path, outcome: NightOutcome
) -> None:
    rig.night.records = [
        rec(tmp_path / "a", NightOutcome.RAN),
        rec(tmp_path / "b", outcome),
    ]
    code, _ = rig.run()
    assert code == 1


def pushed(app: Path, outcome: PushOutcome) -> NightRecord:
    from dataclasses import replace

    return replace(
        rec(app, NightOutcome.RAN),
        push=PushResult(outcome, "origin", ("main",), ("rejected",)),
    )


def test_night_exits_one_when_an_apps_push_failed(rig: Rig, tmp_path: Path) -> None:
    rig.night.records = [pushed(tmp_path, PushOutcome.FAILED)]
    code, _ = rig.run()
    assert code == 1


@pytest.mark.parametrize(
    "outcome", [PushOutcome.PUSHED, PushOutcome.UP_TO_DATE, PushOutcome.NO_REMOTE]
)
def test_night_exits_zero_when_the_push_did_not_fail(
    rig: Rig, tmp_path: Path, outcome: PushOutcome
) -> None:
    rig.night.records = [pushed(tmp_path, outcome)]
    code, _ = rig.run()
    assert code == 0


# --- night report --------------------------------------------------------------------------


def test_report_prints_the_machine_summary_lines(rig: Rig) -> None:
    code, text = rig.run("report")
    assert code == 0
    assert text.strip().splitlines() == rig.reports.summary


def test_report_says_so_when_nothing_is_unread(rig: Rig) -> None:
    rig.reports.summary = []
    code, text = rig.run("report")
    assert code == 0
    assert text.strip() == "no unread night reports"


def test_report_json_lists_each_app_with_its_name_and_line(rig: Rig) -> None:
    rig.reports.summary = ["pomodoro: Night 2026-12-08: 1 merged", "recipes: Night x"]
    code, text = rig.run("report", "--json")
    assert code == 0
    apps = json.loads(text)["apps"]
    assert [a["name"] for a in apps] == ["pomodoro", "recipes"]
    assert [a["line"] for a in apps] == ["Night 2026-12-08: 1 merged", "Night x"]
    assert all({"path", "name", "line"} == set(a) for a in apps)


def test_report_json_of_nothing_unread_has_no_apps(rig: Rig) -> None:
    rig.reports.summary = []
    _, text = rig.run("report", "--json")
    assert json.loads(text) == {"apps": []}


def test_report_prints_an_entry_without_a_folder_prefix_as_is(rig: Rig) -> None:
    rig.reports.summary = ["no colon here"]
    code, text = rig.run("report")
    assert code == 0
    assert text.strip().splitlines() == ["no colon here"]


def test_report_json_keeps_an_entry_without_a_folder_prefix_as_its_line(
    rig: Rig,
) -> None:
    rig.reports.summary = ["no colon here"]
    _, text = rig.run("report", "--json")
    apps = json.loads(text)["apps"]
    assert len(apps) == 1
    assert apps[0]["line"] == "no colon here"


# --- night seen ----------------------------------------------------------------------------


def test_seen_marks_the_current_app_and_names_the_record(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    code, text = rig.run("seen")
    assert code == 0
    assert rig.reports.calls == [("mark_seen", (Path.cwd(),))]
    assert text.strip() == f"marked {rig.reports.record.name} as read"  # type: ignore[union-attr]


def test_seen_says_so_when_there_is_no_report(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    rig.reports.record = None
    code, text = rig.run("seen")
    assert code == 0
    assert text.strip() == "no night report"


def test_seen_marks_the_app_root_not_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "app"
    sub = app / "deep" / "er"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    rig = Rig(app_root=lambda: app)
    code, text = rig.run("seen")
    assert code == 0
    assert rig.reports.calls == [("mark_seen", (app,))]
    assert text.strip() == f"marked {rig.reports.record.name} as read"  # type: ignore[union-attr]


def test_seen_says_no_report_for_the_app_root_not_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "app"
    sub = app / "sub"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    rig = Rig(app_root=lambda: app)
    rig.reports.record = None
    code, text = rig.run("seen")
    assert code == 0
    assert rig.reports.calls == [("mark_seen", (app,))]
    assert text.strip() == "no night report"


# --- night budget --------------------------------------------------------------------------


def test_budget_prints_go_and_exits_zero(rig: Rig) -> None:
    code, text = rig.run("budget")
    assert (code, text.strip()) == (0, "GO")


def test_budget_prints_stop_with_the_reason_and_exits_one(rig: Rig) -> None:
    rig.session.stop = "the fix cap (3) is reached"
    code, text = rig.run("budget")
    assert (code, text.strip()) == (1, "STOP: the fix cap (3) is reached")


# --- night fix / merge / ask ---------------------------------------------------------------


def test_fix_prints_what_it_did_and_exits_zero_when_clean(rig: Rig) -> None:
    code, text = rig.run("fix", "dark-mode")
    assert code == 0
    assert rig.session.calls == [("fix", ("dark-mode",))]
    assert "dark-mode" in text


def test_fix_with_conflicts_lists_them_and_exits_one(rig: Rig) -> None:
    rig.session.fix_result = FixResult(
        "dark-mode", "feature/dark-mode/main", ("src/a.py",)
    )
    code, text = rig.run("fix", "dark-mode")
    assert code == 1
    assert "src/a.py" in text
    assert "resolve these through their modules, then commit the merge" in text


def test_fix_refusal_is_raised(rig: Rig) -> None:
    rig.session.errors["fix"] = BullError("the fix cap (3) is reached")
    with pytest.raises(BullError, match="fix cap"):
        rig.run("fix", "dark-mode")


def test_merge_prints_the_queues_render_of_the_run(rig: Rig) -> None:
    run = QueueRun(
        (EntryResult("dark-mode", Outcome.MERGED, "queue/x", "ab" * 20, ()),)
    )
    rig.session.merge_run = run
    _, text = rig.run("merge", "dark-mode")
    assert rig.session.calls[0] == ("merge", ("dark-mode",))
    assert "dark-mode" in text


def test_ask_passes_the_question_read_from_stdin(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stdin(monkeypatch, "Where we are: night.\nRecommendation: 1.\n")
    code, _ = rig.run("ask", "export-csv")
    assert code == 0
    (name, args) = rig.session.calls[0]
    assert name == "ask"
    assert args[0] == "export-csv"
    assert isinstance(args[1], str)
    assert "Where we are: night." in args[1]
    assert "Recommendation: 1." in args[1]


def test_ask_refuses_an_empty_question(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stdin(monkeypatch, "")
    with pytest.raises(BullError):
        rig.run("ask", "export-csv")
    assert rig.session.calls == []


def test_ask_refusal_from_the_session_is_raised(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stdin(monkeypatch, "a question")
    rig.session.errors["ask"] = BullError("only the night run uses this")
    with pytest.raises(BullError, match="only the night run"):
        rig.run("ask", "export-csv")


# --- night merge output (coverage triage) --------------------------------------------------


def test_merge_of_an_empty_run_says_the_queue_is_empty(rig: Rig) -> None:
    rig.session.merge_run = QueueRun(())
    code, text = rig.run("merge", "dark-mode")
    assert code == 0
    assert text.strip() == "The merge queue is empty."


def test_merge_prints_a_failed_entry_with_its_detail(
    rig: Rig,
) -> None:
    rig.session.merge_run = QueueRun(
        (
            EntryResult(
                "export-csv",
                Outcome.FAILED,
                "queue/2026-12-08/export-csv",
                None,
                ("tests: 2 failed", "branch feature/export-csv/main is missing"),
            ),
        )
    )
    _, text = rig.run("merge", "export-csv")
    assert "failed export-csv" in text
    assert "queue/2026-12-08/export-csv" in text
    assert "tests: 2 failed" in text
    assert "branch feature/export-csv/main is missing" in text


def test_merge_prints_a_conflict_entry_with_its_paths(rig: Rig) -> None:
    rig.session.merge_run = QueueRun(
        (
            EntryResult(
                "dark-mode",
                Outcome.CONFLICT,
                None,
                None,
                ("src/a.py", "src/b.py"),
            ),
        )
    )
    _, text = rig.run("merge", "dark-mode")
    assert "conflict dark-mode" in text
    assert "src/a.py" in text and "src/b.py" in text


def test_merge_prints_a_held_entry_with_its_reason(rig: Rig) -> None:
    rig.session.merge_run = QueueRun(
        (EntryResult("reset", Outcome.HELD, None, None, ("waits for dark-mode",)),)
    )
    _, text = rig.run("merge", "reset")
    assert "held reset: waits for dark-mode" in text


def test_merge_ends_with_how_many_merged_and_how_many_are_left(rig: Rig) -> None:
    rig.session.merge_run = QueueRun(
        (
            EntryResult("a", Outcome.MERGED, "queue/x/a", "ab" * 20, ()),
            EntryResult("b", Outcome.FAILED, "queue/x/b", None, ("tests: 1 failed",)),
            EntryResult("c", Outcome.HELD, None, None, ("waits for b",)),
        )
    )
    _, text = rig.run("merge", "a")
    assert text.strip().splitlines()[-1] == "1 merged, 2 left in the queue"
