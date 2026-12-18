"""Tests for `bull.Modules.status.cli` (`bull status ...`).

Shapes chosen here (for the code-writer), following the decisions-log `cli.py` convention:
  - `register(commands, store, refs, progress, usage, memo)`: five zero-argument providers,
    called only when a command runs. Adds a `status` parser; `bull status` alone runs the
    summary. Every leaf sets `run(args, out) -> int`.
  - `status` prints `progress.summary()`; `status --json` writes `progress.as_json()` as JSON.
  - `status next` prints `progress.next_step().text`.
  - `status stage <n>`, `checkpoint <name>`, `init-modules [--replace]` (passes the memo),
    `module <M> <state>`, `unit <M> <n> <state>`, `attempt <M> <n>`, `unblock <M> <n>`,
    `pause <reason>`, `resume`, `wait <M> <what>`, `approve <M> <note>`,
    `refscan <M> --covered --missed --contradicts --not-in-spec`, `plan <label> <item>...`
    or `plan <label> --clear`, `tick <item>` call the store method of that name, return 0.
  - `status ref trunk|base|module <M>|tag <label>` prints the name from `refs`.
  - `status tags [--json]` prints one tag per line; `--json` a list.
  - `status usage-check [--json]` prints `OK|PAUSE|UNKNOWN: <reason>`, always exit 0; `--json`
    writes `{"verdict", "reason", "resets_at"}`.
  - Refusals are raised (`StatusError`), never printed.
"""

from __future__ import annotations

import argparse
import io
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.memo.mocks import sample_memo
from bull.Modules.status.Contracts import (
    ModuleState,
    StatusError,
    UnitState,
)
from bull.Modules.status.mocks import (
    MockProgress,
    MockRefs,
    MockSessionStore,
    MockStatusStore,
)
from bull.Modules.usage.Contracts import UsageCheck, UsageVerdict
from bull.Modules.usage.mocks import MockUsage

MEMO = sample_memo()
RESETS = datetime(2026, 11, 7, 15, 0, 0, tzinfo=UTC)


class Rig:
    def __init__(self, **hooks: Any) -> None:
        self.store = MockStatusStore()
        self.refs = MockRefs()
        self.progress = MockProgress()
        self.usage = MockUsage()
        self.session = MockSessionStore()
        self.provided: list[str] = []
        # imported here so the file collects while `cli.py` is still a stub
        from bull.Modules.status.cli import register

        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        register(
            commands,
            lambda: self._note("store", self.store),
            lambda: self._note("refs", self.refs),
            lambda: self._note("progress", self.progress),
            lambda: self._note("usage", self.usage),
            lambda: self._note("memo", MEMO),
            session=lambda: self._note("session", self.session),
            **hooks,
        )

    def _note(self, name: str, value: Any) -> Any:
        self.provided.append(name)
        return value

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["status", *argv])
        out = io.StringIO()
        code = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig()


def called(rig: Rig) -> list[tuple[str, tuple[object, ...]]]:
    return rig.store.calls


# --- registration ------------------------------------------------------------------------


def test_register_does_not_call_any_provider(rig: Rig) -> None:
    rig.parser.parse_args(["status"])
    rig.parser.parse_args(["status", "tags"])
    rig.parser.parse_args(["status", "usage-check"])
    rig.parser.parse_args(["status", "stage", "3"])
    rig.parser.parse_args(["status", "asking", "why?"])
    assert rig.provided == []


# --- summary and next --------------------------------------------------------------------


def test_status_prints_the_summary(rig: Rig) -> None:
    code, text = rig.run()
    assert code == 0
    assert rig.progress.summary().strip() in text


def test_status_json_writes_only_the_json_view(rig: Rig) -> None:
    code, text = rig.run("--json")
    assert code == 0
    assert json.loads(text) == rig.progress.as_json()


def test_status_next_prints_the_next_step(rig: Rig) -> None:
    code, text = rig.run("next")
    assert code == 0
    assert rig.progress.step.text in text


# --- store commands ----------------------------------------------------------------------


def test_stage_sets_the_stage_as_an_int(rig: Rig) -> None:
    code, _ = rig.run("stage", "6")
    assert code == 0
    assert called(rig) == [("set_stage", (6,))]


def test_stage_rejects_a_non_number(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "stage", "five"])


def test_checkpoint_records_the_name(rig: Rig) -> None:
    code, _ = rig.run("checkpoint", "app-accepted")
    assert code == 0
    assert called(rig) == [("checkpoint", ("app-accepted",))]


def test_init_modules_passes_the_memo_and_no_replace(rig: Rig) -> None:
    code, _ = rig.run("init-modules")
    assert code == 0
    assert called(rig) == [
        ("init_modules", (MEMO, False)),
        ("add_modules", (MEMO.modules,)),
    ]


def test_init_modules_replace_flag(rig: Rig) -> None:
    rig.run("init-modules", "--replace")
    assert called(rig)[0] == ("init_modules", (MEMO, True))


@pytest.mark.parametrize("state", [s.value for s in ModuleState])
def test_module_sets_the_state_enum(rig: Rig, state: str) -> None:
    code, _ = rig.run("module", "Counter", state)
    assert code == 0
    assert called(rig) == [("set_module", ("Counter", ModuleState(state)))]


def test_module_rejects_an_unknown_state(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "module", "Counter", "finished"])


@pytest.mark.parametrize("state", [s.value for s in UnitState])
def test_unit_sets_number_and_state(rig: Rig, state: str) -> None:
    code, _ = rig.run("unit", "Counter", "2", state)
    assert code == 0
    assert called(rig) == [("set_unit", ("Counter", 2, UnitState(state)))]


def test_unit_rejects_an_unknown_state(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "unit", "Counter", "1", "nope"])


def test_attempt_calls_the_store_with_an_int_unit(rig: Rig) -> None:
    code, _ = rig.run("attempt", "Counter", "1")
    assert code == 0
    assert called(rig) == [("attempt", ("Counter", 1))]


def test_unblock_calls_the_store(rig: Rig) -> None:
    code, _ = rig.run("unblock", "Counter", "1")
    assert code == 0
    assert called(rig) == [("unblock", ("Counter", 1))]


def test_pause_passes_the_reason(rig: Rig) -> None:
    code, _ = rig.run("pause", "usage at 90%")
    assert code == 0
    assert called(rig) == [("pause", ("usage at 90%",))]


def test_resume_calls_the_store(rig: Rig) -> None:
    code, _ = rig.run("resume")
    assert code == 0
    assert called(rig) == [("resume", ())]


def test_pause_prints_the_line_after_pause_returns(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig(after_pause=lambda: "restarts at 15:00")
    code, out = rig.run("pause", "usage")
    assert code == 0
    assert called(rig) == [("pause", ("usage",))]
    assert out.endswith("restarts at 15:00\n")
    assert out.splitlines()[-1] == "restarts at 15:00"


def test_pause_prints_nothing_extra_without_after_pause(rig: Rig) -> None:
    code, out = rig.run("pause", "usage")
    assert code == 0
    assert out == ""


def test_pause_after_pause_runs_once_the_pause_is_recorded() -> None:
    seen: list[list[tuple[str, tuple[object, ...]]]] = []
    holder: list[Rig] = []

    def after() -> str:
        seen.append(list(holder[0].store.calls))
        return "x"

    rig = Rig(after_pause=after)
    holder.append(rig)
    rig.run("pause", "usage")
    assert seen == [[("pause", ("usage",))]]


def test_pause_reports_a_bull_error_from_after_pause_on_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom() -> str:
        raise BullError("cannot schedule restart")

    rig = Rig(after_pause=boom)
    code, _ = rig.run("pause", "usage")
    assert code == 0
    assert called(rig) == [("pause", ("usage",))]
    err = capsys.readouterr().err
    assert "cannot schedule restart" in err
    assert len(err.strip().splitlines()) == 1


def test_pause_with_another_reason_does_not_call_after_pause(rig: Rig) -> None:
    _, plain = rig.run("pause", "stopping for the day")
    calls: list[str] = []

    def after() -> str:
        calls.append("called")
        return "restarts at 15:00"

    other = Rig(after_pause=after)
    code, out = other.run("pause", "stopping for the day")
    assert code == 0
    assert calls == []
    assert called(other) == [("pause", ("stopping for the day",))]
    assert out == plain == ""


def test_resume_calls_after_resume_after_resuming() -> None:
    holder: list[Rig] = []
    seen: list[list[tuple[str, tuple[object, ...]]]] = []

    def after() -> None:
        seen.append(list(holder[0].store.calls))

    rig = Rig(after_resume=after)
    holder.append(rig)
    code, _ = rig.run("resume")
    assert code == 0
    assert seen == [[("resume", ())]]


def test_resume_without_after_resume_does_nothing_extra(rig: Rig) -> None:
    code, out = rig.run("resume")
    assert code == 0
    assert out == ""
    assert called(rig) == [("resume", ())]


def test_resume_reports_a_bull_error_from_after_resume_on_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom() -> None:
        raise BullError("cannot cancel timer")

    rig = Rig(after_resume=boom)
    code, _ = rig.run("resume")
    assert code == 0
    assert called(rig) == [("resume", ())]
    err = capsys.readouterr().err
    assert "cannot cancel timer" in err
    assert len(err.strip().splitlines()) == 1


def test_wait_passes_module_and_what(rig: Rig) -> None:
    code, _ = rig.run("wait", "Counter", "contract change")
    assert code == 0
    assert called(rig) == [("wait", ("Counter", "contract change"))]


def test_approve_passes_module_and_note(rig: Rig) -> None:
    code, _ = rig.run("approve", "Counter", "ok by human")
    assert code == 0
    assert called(rig) == [("approve", ("Counter", "ok by human"))]


def test_refscan_passes_the_four_counts(rig: Rig) -> None:
    code, _ = rig.run(
        "refscan", "Store", "--covered", "5", "--missed", "2",
        "--contradicts", "1", "--not-in-spec", "3",
    )  # fmt: skip
    assert code == 0
    assert called(rig) == [("record_scan", ("Store", 5, 2, 1, 3))]


def test_refscan_requires_all_counts(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "refscan", "Store", "--covered", "5"])


def test_plan_sets_label_and_items(rig: Rig) -> None:
    code, _ = rig.run("plan", "verify", "login", "export", "share")
    assert code == 0
    assert called(rig) == [("set_plan", ("verify", ("login", "export", "share")))]


def test_plan_clear_clears_the_plan(rig: Rig) -> None:
    code, _ = rig.run("plan", "verify", "--clear")
    assert code == 0
    assert called(rig) == [("clear_plan", ())]


def test_tick_passes_the_item(rig: Rig) -> None:
    code, _ = rig.run("tick", "login")
    assert code == 0
    assert called(rig) == [("tick", ("login",))]


# --- ref ---------------------------------------------------------------------------------


def test_ref_trunk_prints_the_trunk(rig: Rig) -> None:
    code, text = rig.run("ref", "trunk")
    assert code == 0
    assert text.strip() == "main"
    assert rig.refs.calls == [("trunk", ())]


def test_ref_base_prints_the_base(rig: Rig) -> None:
    rig.refs = MockRefs(prefix="feature/dark/")
    code, text = rig.run("ref", "base")
    assert code == 0
    assert text.strip() == "feature/dark/main"


def test_ref_module_prints_the_module_branch(rig: Rig) -> None:
    code, text = rig.run("ref", "module", "Counter")
    assert code == 0
    assert text.strip() == "module/Counter"
    assert rig.refs.calls == [("module_branch", ("Counter",))]


def test_ref_tag_prints_the_tag_name(rig: Rig) -> None:
    rig.refs = MockRefs(prefix="adopt/")
    code, text = rig.run("ref", "tag", "baseline")
    assert code == 0
    assert text.strip() == "adopt/baseline"


def test_ref_tag_adopted_stays_unprefixed(rig: Rig) -> None:
    rig.refs = MockRefs(prefix="adopt/")
    _, text = rig.run("ref", "tag", "adopted")
    assert text.strip() == "adopted"


def test_ref_rejects_an_unknown_kind() -> None:
    rig = Rig()
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "ref", "branch"])


# --- tags --------------------------------------------------------------------------------


def test_tags_prints_one_per_line(rig: Rig) -> None:
    code, text = rig.run("tags")
    assert code == 0
    assert text.split() == rig.progress.tags()


def test_tags_json_is_a_list(rig: Rig) -> None:
    code, text = rig.run("tags", "--json")
    assert code == 0
    assert json.loads(text) == rig.progress.tags()


def test_tags_json_empty_is_an_empty_list(rig: Rig) -> None:
    rig.progress.tag_names = []
    _, text = rig.run("tags", "--json")
    assert json.loads(text) == []


# --- usage-check -------------------------------------------------------------------------


def test_usage_check_ok_prints_verdict_and_reason(rig: Rig) -> None:
    code, text = rig.run("usage-check")
    assert code == 0
    assert text.strip() == f"OK: {rig.usage.check().reason}"


def test_usage_check_pause_prints_pause_and_exits_zero(rig: Rig) -> None:
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "5-hour usage 90% ≥ 85%", RESETS)
    code, text = rig.run("usage-check")
    assert code == 0
    assert text.strip().startswith("PAUSE: ")
    assert "5-hour usage 90% ≥ 85%" in text


def test_usage_check_unknown_prints_unknown_and_exits_zero(rig: Rig) -> None:
    rig.usage.sample = None
    code, text = rig.run("usage-check")
    assert code == 0
    assert text.strip() == "UNKNOWN: no usage data yet"


def test_usage_check_json_gives_the_fields(rig: Rig) -> None:
    rig.usage.result = UsageCheck(UsageVerdict.PAUSE, "too high", RESETS)
    code, text = rig.run("usage-check", "--json")
    assert code == 0
    data = json.loads(text)
    assert data["verdict"].lower() == "pause"
    assert data["reason"] == "too high"
    assert data["resets_at"].startswith("2026-11-07T15:00")


def test_usage_check_json_has_null_resets_at_when_none(rig: Rig) -> None:
    code, text = rig.run("usage-check", "--json")
    assert code == 0
    data = json.loads(text)
    assert data["verdict"].lower() == "ok"
    assert data["resets_at"] is None


def test_usage_check_json_exit_zero_for_unknown(rig: Rig) -> None:
    rig.usage.sample = None
    code, text = rig.run("usage-check", "--json")
    assert code == 0
    assert json.loads(text)["verdict"].lower() == "unknown"


# --- asking (feature gui) -----------------------------------------------------------------


def run_for_code(rig: Rig, *argv: str) -> int:
    """Exit code of a command, whether `run` returns it or argparse exits with it."""
    try:
        code, _ = rig.run(*argv)
    except SystemExit as exit_:
        return int(exit_.code or 0)
    return code


def test_asking_sets_the_question_and_prints_it(rig: Rig) -> None:
    code, text = rig.run("asking", "approve the memo")
    assert code == 0
    assert text.strip() == "asking: approve the memo"
    assert rig.session.calls == [("ask", ("approve the memo",))]
    assert rig.session.state.asking is not None
    assert rig.session.state.asking.what == "approve the memo"


def test_asking_prints_the_trimmed_question(rig: Rig) -> None:
    code, text = rig.run("asking", "  approve the memo  ")
    assert code == 0
    assert text.strip() == "asking: approve the memo"


def test_asking_clear_clears_the_question(rig: Rig) -> None:
    code, text = rig.run("asking", "--clear")
    assert code == 0
    assert text.strip() == "no open question"
    assert rig.session.calls == [("clear_asking", ())]
    assert rig.session.state.asking is None


def test_asking_with_a_question_and_clear_is_a_usage_error(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_for_code(rig, "asking", "why?", "--clear") == 2
    assert rig.session.calls == []
    assert "give a question or --clear (not both)" in capsys.readouterr().err


def test_asking_with_neither_is_a_usage_error(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_for_code(rig, "asking") == 2
    assert rig.session.calls == []
    assert "give a question or --clear (not both)" in capsys.readouterr().err


def test_asking_with_an_empty_question_is_refused_with_the_reason(rig: Rig) -> None:
    args = rig.parser.parse_args(["status", "asking", "   "])
    out = io.StringIO()
    with pytest.raises(StatusError, match="say what you are asking"):
        args.run(args, out)
    assert out.getvalue() == ""


def test_asking_clear_refusal_is_raised(rig: Rig) -> None:
    rig.session.error = StatusError("session file is locked")
    args = rig.parser.parse_args(["status", "asking", "--clear"])
    with pytest.raises(StatusError, match="locked"):
        args.run(args, io.StringIO())


def test_asking_only_asks_for_the_session(rig: Rig) -> None:
    rig.run("asking", "a question")
    assert rig.provided == ["session"]


def test_asking_does_not_touch_the_status_store(rig: Rig) -> None:
    rig.run("asking", "a question")
    assert rig.store.calls == []


# --- providers are lazy ------------------------------------------------------------------


def test_a_store_command_only_asks_for_what_it_needs(rig: Rig) -> None:
    rig.run("stage", "3")
    assert "store" in rig.provided
    assert "usage" not in rig.provided
    assert "memo" not in rig.provided


def test_usage_check_only_asks_for_usage(rig: Rig) -> None:
    rig.run("usage-check")
    assert rig.provided
    assert set(rig.provided) == {"usage"}


# --- refusals propagate ------------------------------------------------------------------

REFUSABLE: list[tuple[str, list[str]]] = [
    ("set_stage", ["stage", "4"]),
    ("checkpoint", ["checkpoint", "skeleton"]),
    ("init_modules", ["init-modules"]),
    ("set_module", ["module", "Counter", "done"]),
    ("set_unit", ["unit", "Counter", "1", "done"]),
    ("attempt", ["attempt", "Counter", "1"]),
    ("unblock", ["unblock", "Counter", "1"]),
    ("pause", ["pause", "why"]),
    ("resume", ["resume"]),
    ("wait", ["wait", "Counter", "x"]),
    ("approve", ["approve", "Counter", "x"]),
    ("record_scan", ["refscan", "Store", "--covered", "1", "--missed", "0",
                     "--contradicts", "0", "--not-in-spec", "0"]),
    ("set_plan", ["plan", "p", "a"]),
    ("clear_plan", ["plan", "p", "--clear"]),
    ("tick", ["tick", "a"]),
]  # fmt: skip


@pytest.mark.parametrize(("method", "argv"), REFUSABLE)
def test_a_refusal_is_raised_not_printed(
    rig: Rig, method: str, argv: list[str]
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise StatusError("refused for a reason")

    setattr(rig.store, method, refuse)
    args = rig.parser.parse_args(["status", *argv])
    out = io.StringIO()
    with pytest.raises(BullError, match="refused for a reason"):
        args.run(args, out)
    assert out.getvalue() == ""


def test_summary_refusal_propagates(rig: Rig) -> None:
    def refuse() -> str:
        raise StatusError("this is a stack repo")

    rig.progress.summary = refuse  # type: ignore[method-assign]
    args = rig.parser.parse_args(["status"])
    with pytest.raises(StatusError, match="stack repo"):
        args.run(args, io.StringIO())


def test_store_load_refusal_propagates_from_next(rig: Rig) -> None:
    def refuse() -> Any:
        raise StatusError("not a bull app (no .bull/status.json)")

    rig.progress.next_step = refuse  # type: ignore[method-assign]
    args = rig.parser.parse_args(["status", "next"])
    with pytest.raises(StatusError, match="not a bull app"):
        args.run(args, io.StringIO())


# --- coverage triage: plan needs items or --clear ----------------------------------------


def test_plan_without_items_and_without_clear_is_refused(rig: Rig) -> None:
    with pytest.raises(StatusError):
        rig.run("plan", "verify")
    assert called(rig) == []


# --- reopen and ref fix (feature reopen-finished-units) ----------------------------------


def test_reopen_calls_the_store_and_prints_the_next_command(rig: Rig) -> None:
    code, text = rig.run("reopen", "Store", "1", "reset leaves the count")
    assert code == 0
    assert called(rig) == [("reopen_unit", ("Store", 1, "reset leaves the count"))]
    assert text.strip() == "reopened Store unit 1: run `bull status next`"


def test_reopen_refusal_is_raised_with_the_reason(rig: Rig) -> None:
    class Refusing(MockStatusStore):
        def reopen_unit(self, module: str, number: int, reason: str) -> Any:
            raise StatusError(
                "Store unit 1 is pending; only a done unit can be reopened"
            )

    rig.store = Refusing()
    with pytest.raises(StatusError, match="only a done unit can be reopened"):
        rig.run("reopen", "Store", "1", "why")


@pytest.mark.parametrize(
    "argv",
    [
        ["reopen"],
        ["reopen", "Store"],
        ["reopen", "Store", "1"],
        ["reopen", "Store", "one", "why"],
    ],
)
def test_reopen_with_missing_or_bad_arguments_is_a_usage_error(
    rig: Rig, argv: list[str]
) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", *argv])
    assert called(rig) == []


def test_ref_fix_prints_the_fix_branch(rig: Rig) -> None:
    code, text = rig.run("ref", "fix", "Counter")
    assert code == 0
    assert text.strip() == "fix/Counter/1"
    assert rig.refs.calls == [("fix_branch", ("Counter",))]


def test_ref_fix_follows_the_mode_prefix(rig: Rig) -> None:
    rig.refs = MockRefs(prefix="feature/dark/")
    rig.refs.fix_number = 2
    _, text = rig.run("ref", "fix", "Counter")
    assert text.strip() == "feature/dark/fix/Counter/2"


def test_ref_fix_needs_a_module() -> None:
    rig = Rig()
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["status", "ref", "fix"])
