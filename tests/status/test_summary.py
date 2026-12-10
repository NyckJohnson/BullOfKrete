"""Tests for `bull.Modules.status.summary` (`LiveProgress`).

Shapes chosen here: `LiveProgress(app=, store=, refs=, git=)`; output wording is free, so tests
look for the facts the spec lists (stage, checkpoints, units done/total, module states, ...).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import sample_layout
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    Asking,
    Mode,
    ModuleState,
    Parked,
    Plan,
    PlanItem,
    SessionState,
    Track,
    Waiting,
)
from bull.Modules.status.mocks import (
    SAMPLE_TIME,
    MockRefs,
    MockSessionStore,
    MockStatusStore,
)
from bull.Modules.status.model import status_to_json
from bull.Modules.status.summary import LiveProgress
from bull.Modules.usage.mocks import MockUsage

APP = sample_layout(Path("/tmp/apps/tally"))


class Rig:
    def __init__(self) -> None:
        self.store = MockStatusStore()
        self.refs = MockRefs()
        self.git = MockGit()
        self.usage = MockUsage()
        self.session = MockSessionStore()
        self.progress = LiveProgress(
            app=APP,
            store=self.store,
            refs=self.refs,
            git=self.git,
            usage=self.usage,
            session=self.session,
        )


@pytest.fixture
def rig() -> Rig:
    return Rig()


# --- next_step ---------------------------------------------------------------------------


def test_next_step_reads_the_current_branch_of_the_app_root(rig: Rig) -> None:
    rig.git.branch = "module/Counter"
    step = rig.progress.next_step()
    assert ("current_branch", (APP.root,)) in rig.git.calls
    assert step.mode is Mode.APP
    assert "Counter" in step.text
    assert not step.text.startswith("switch to")


def test_next_step_on_an_unrelated_branch_says_to_switch(rig: Rig) -> None:
    rig.git.branch = "scratch"
    assert rig.progress.next_step().text.startswith("switch to")


def test_next_step_with_unknown_branch_does_not_ask_to_switch(rig: Rig) -> None:
    rig.git.branch = None
    step = rig.progress.next_step()
    assert not step.text.startswith("switch to")
    assert "Counter" in step.text


def test_next_step_mode_follows_the_store(rig: Rig) -> None:
    feature = ActiveFeature("dark-mode", Track(5, ()), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    step = rig.progress.next_step()
    assert step.mode is Mode.FEATURE
    assert "dark-mode" in step.text


# --- summary -----------------------------------------------------------------------------


def test_summary_shows_stage_and_mode(rig: Rig) -> None:
    text = rig.progress.summary().lower()
    assert "stage 5" in text
    assert "app" in text


def test_summary_shows_the_active_features_stage_and_mode() -> None:
    rig = Rig()
    feature = ActiveFeature("dark-mode", Track(2, ("outline-approved",)), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    text = rig.progress.summary().lower()
    assert "stage 2" in text
    assert "feature" in text
    assert "dark-mode" in text


def test_summary_lists_the_checkpoints(rig: Rig) -> None:
    text = rig.progress.summary()
    for name in ("outline-approved", "setup", "skeleton", "ui-approved"):
        assert name in text


def test_summary_shows_units_done_over_total(rig: Rig) -> None:
    assert "1/3" in rig.progress.summary()


def test_summary_shows_each_module_with_state_and_units(rig: Rig) -> None:
    lines = rig.progress.summary().splitlines()
    store_line = next(line for line in lines if "Store" in line)
    counter_lines = " ".join(line for line in lines if "Counter" in line)
    assert "done" in store_line
    assert "in_progress" in counter_lines
    assert "tests" in counter_lines
    assert "pending" in counter_lines


def test_summary_shows_pause_reason(rig: Rig) -> None:
    rig.store.pause("5-hour usage 90%")
    assert "5-hour usage 90%" in rig.progress.summary()


def test_summary_shows_the_wait(rig: Rig) -> None:
    waiting = Waiting("Counter", "contract change to Counter", SAMPLE_TIME)
    rig.store.status = replace(rig.store.status, waiting=waiting)
    text = rig.progress.summary()
    assert "Counter" in text
    assert "contract change to Counter" in text


def test_summary_shows_the_plan_label_and_items(rig: Rig) -> None:
    plan = Plan("verify", (PlanItem("login", True), PlanItem("export", False)))
    rig.store.status = replace(rig.store.status, plan=plan)
    text = rig.progress.summary()
    assert "verify" in text
    assert "login" in text
    assert "export" in text


def test_summary_without_pause_wait_or_plan_omits_them(rig: Rig) -> None:
    text = rig.progress.summary().lower()
    assert "paused" not in text
    assert "waiting" not in text


def test_summary_ends_with_the_next_step(rig: Rig) -> None:
    rig.git.branch = "main"
    expected = rig.progress.next_step().text
    assert expected in rig.progress.summary()


# --- as_json -----------------------------------------------------------------------------


def test_as_json_adds_mode_next_and_unit_counts(rig: Rig) -> None:
    data = rig.progress.as_json()
    assert data["mode"] == "app"
    assert data["next"] == rig.progress.next_step().text
    assert data["units_done"] == 1
    assert data["units_total"] == 3


def test_as_json_contains_the_status_file_content(rig: Rig) -> None:
    data = rig.progress.as_json()
    for key, value in status_to_json(rig.store.status).items():
        assert data[key] == value


def test_as_json_mode_is_feature_during_a_feature() -> None:
    rig = Rig()
    feature = ActiveFeature("dark-mode", Track(5, ()), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    assert rig.progress.as_json()["mode"] == "feature"


def test_as_json_counts_zero_units_for_an_empty_status() -> None:
    rig = Rig()
    rig.store.create()
    data = rig.progress.as_json()
    assert data["units_done"] == 0
    assert data["units_total"] == 0


# --- feature gui: the open question, public JSON ---------------------------------------


def test_summary_shows_the_open_question_with_its_time(rig: Rig) -> None:
    lines = rig.progress.summary().splitlines()
    asking = [line for line in lines if line.startswith("Asking:")]
    assert len(asking) == 1
    assert "approve the Counter contract change?" in asking[0]
    assert "(since " in asking[0]
    assert "2026-11-07" in asking[0]


def test_summary_without_an_open_question_has_no_asking_line(rig: Rig) -> None:
    rig.session.state = replace(rig.session.state, asking=None)
    assert "Asking:" not in rig.progress.summary()


def test_as_json_has_schema_version_one(rig: Rig) -> None:
    assert rig.progress.as_json()["schema_version"] == 1


def test_as_json_usage_is_the_latest_sample_without_format(rig: Rig) -> None:
    sample = rig.usage.sample
    assert sample is not None
    usage = rig.progress.as_json()["usage"]
    assert isinstance(usage, dict)
    assert "format" not in usage
    assert usage["five_hour"] == sample.five_hour
    assert usage["weekly"] == sample.weekly
    assert usage["context"] == sample.context
    assert usage["time"] == sample.time.isoformat().replace("+00:00", "Z")
    assert set(usage) == {
        "time",
        "five_hour",
        "weekly",
        "five_hour_resets",
        "weekly_resets",
        "context",
    }


def test_as_json_usage_times_use_the_z_form(rig: Rig) -> None:
    usage = rig.progress.as_json()["usage"]
    assert isinstance(usage, dict)
    for key in ("time", "five_hour_resets", "weekly_resets"):
        value = usage[key]
        assert value is None or (isinstance(value, str) and value.endswith("Z"))


def test_as_json_usage_is_null_without_a_sample(rig: Rig) -> None:
    rig.usage.sample = None
    data = rig.progress.as_json()
    assert "usage" in data
    assert data["usage"] is None


def test_as_json_session_carries_the_question_and_activity(rig: Rig) -> None:
    assert rig.progress.as_json()["session"] == {
        "asking": {
            "what": "approve the Counter contract change?",
            "since": "2026-11-07T12:00:00Z",
        },
        "activity": "idle",
        "activity_since": "2026-11-07T12:00:00Z",
    }


def test_as_json_session_with_working_activity_and_no_question(rig: Rig) -> None:
    rig.session.state = SessionState(None, Activity.WORKING, SAMPLE_TIME)
    assert rig.progress.as_json()["session"] == {
        "asking": None,
        "activity": "working",
        "activity_since": "2026-11-07T12:00:00Z",
    }


def test_as_json_session_is_never_null_for_an_empty_state(rig: Rig) -> None:
    rig.session.state = SessionState(None, None, None)
    assert rig.progress.as_json()["session"] == {
        "asking": None,
        "activity": None,
        "activity_since": None,
    }


def test_as_json_keeps_the_existing_keys(rig: Rig) -> None:
    data = rig.progress.as_json()
    assert data["mode"] == "app"
    assert data["units_done"] == 1
    assert data["units_total"] == 3
    assert data["next"] == rig.progress.next_step().text
    for key in status_to_json(rig.store.status):
        assert key in data


def test_as_json_asking_since_is_the_question_time() -> None:
    rig = Rig()
    later = SAMPLE_TIME.replace(hour=15, minute=30)
    rig.session.state = SessionState(Asking("ok?", later), None, None)
    session = rig.progress.as_json()["session"]
    assert isinstance(session, dict)
    assert session["asking"] == {"what": "ok?", "since": "2026-11-07T15:30:00Z"}


# --- tags --------------------------------------------------------------------------------


def test_tags_keeps_only_the_pipelines_names_sorted(rig: Rig) -> None:
    rig.git.tag_names = [
        "v1.0",
        "module/Store",
        "skeleton",
        "release-2",
        "feature/dark-mode/outline-approved",
        "adopt/baseline",
        "adopted",
        "app-accepted",
        "outline-approved",
        "setup",
        "ui-approved",
        "module/Counter",
        "wip",
    ]
    assert rig.progress.tags() == sorted(
        [
            "adopt/baseline",
            "adopted",
            "app-accepted",
            "feature/dark-mode/outline-approved",
            "module/Counter",
            "module/Store",
            "outline-approved",
            "setup",
            "skeleton",
            "ui-approved",
        ]
    )


def test_tags_lists_finished_module_tags_named_done_with_any_prefix(rig: Rig) -> None:
    rig.git.tag_names = [
        "done/Store",
        "feature/dark-mode/done/Counter",
        "adopt/done/Parser",
        "module/Old",
        "v1.0",
        "done",
        "donezo/Store",
    ]
    assert rig.progress.tags() == sorted(
        [
            "adopt/done/Parser",
            "done/Store",
            "feature/dark-mode/done/Counter",
            "module/Old",
        ]
    )


def test_tags_asks_git_in_the_app_root(rig: Rig) -> None:
    rig.progress.tags()
    assert any(name == "tags" and args[0] == APP.root for name, args in rig.git.calls)


def test_tags_is_empty_when_the_repo_has_none_of_them(rig: Rig) -> None:
    rig.git.tag_names = ["v1.0", "release"]
    assert rig.progress.tags() == []


def test_tags_has_no_duplicates(rig: Rig) -> None:
    rig.git.tag_names = ["setup", "module/Store"]
    result = rig.progress.tags()
    assert result == sorted(set(result))


# --- coverage triage: an active adoption -----------------------------------------------------


def adopting() -> Rig:
    rig = Rig()
    adoption = Track(3, ("outline-approved", "setup"))
    rig.store.status = replace(rig.store.status, adoption=adoption)
    return rig


def test_summary_shows_the_adoptions_stage_mode_and_checkpoints() -> None:
    text = adopting().progress.summary()
    assert "stage 3" in text.lower()
    assert "adopt" in text.lower()
    assert "outline-approved" in text
    assert "setup" in text
    assert "skeleton" not in text


def test_as_json_with_an_adoption_has_the_adopt_mode_and_adoption_track() -> None:
    data = adopting().progress.as_json()
    assert data["mode"] == "adopt"
    assert data["adoption"] == {
        "stage": 3,
        "checkpoints": ["outline-approved", "setup"],
    }


class DisagreeingStore(MockStatusStore):
    """`mode()` claims FEATURE while `load()` has neither a feature nor an adoption."""

    def mode(self) -> Mode:
        return Mode.FEATURE


def test_progress_follows_the_loaded_status_when_mode_disagrees() -> None:
    store = DisagreeingStore()
    expected = LiveProgress(
        app=APP,
        store=MockStatusStore(),
        refs=MockRefs(),
        git=MockGit(),
        usage=MockUsage(),
        session=MockSessionStore(),
    )
    actual = LiveProgress(
        app=APP,
        store=store,
        refs=MockRefs(),
        git=MockGit(),
        usage=MockUsage(),
        session=MockSessionStore(),
    )
    assert actual.summary() == expected.summary()
    assert actual.next_step() == expected.next_step()
    assert actual.as_json() == expected.as_json()


# --- feature reopen-finished-units ---------------------------------------------------------


def test_tags_lists_fixed_tags_with_and_without_a_mode_prefix(rig: Rig) -> None:
    rig.git.tag_names = [
        "fixed/Counter/1",
        "feature/dark-mode/fixed/Store/2",
        "adopt/fixed/Parser/1",
        "done/Store",
        "v1.0",
        "fixed",
        "fixedly/Store",
    ]
    assert rig.progress.tags() == sorted(
        [
            "adopt/fixed/Parser/1",
            "done/Store",
            "feature/dark-mode/fixed/Store/2",
            "fixed/Counter/1",
        ]
    )


def test_tags_keeps_the_others_and_stays_sorted_with_fixed_tags(rig: Rig) -> None:
    rig.git.tag_names = ["fixed/Store/1", "setup", "done/Counter", "fixed/Counter/1"]
    result = rig.progress.tags()
    assert result == sorted(
        ["fixed/Store/1", "setup", "done/Counter", "fixed/Counter/1"]
    )


def test_next_step_on_the_base_with_the_work_branch_missing_says_to_create_it(
    rig: Rig,
) -> None:
    rig.git.branch = "main"
    rig.git.branches = {"main"}
    text = rig.progress.next_step().text
    assert text.startswith("create module/Counter from main, then ")
    assert ("branch_exists", (APP.root, "module/Counter")) in rig.git.calls


def test_next_step_on_the_base_with_the_work_branch_present_has_no_prefix(
    rig: Rig,
) -> None:
    rig.git.branch = "main"
    rig.git.branches = {"main", "module/Counter"}
    text = rig.progress.next_step().text
    assert not text.startswith("create")
    assert "Counter" in text


def test_next_step_checks_the_fix_branch_when_the_work_branch_is_a_fix_branch(
    rig: Rig,
) -> None:
    rig.refs.done_modules = {"Store", "Counter"}
    rig.git.branch = "main"
    rig.git.branches = {"main"}
    text = rig.progress.next_step().text
    assert text.startswith("create fix/Counter/1 from main, then ")
    assert ("branch_exists", (APP.root, "fix/Counter/1")) in rig.git.calls
    rig.git.branches.add("fix/Counter/1")
    assert not rig.progress.next_step().text.startswith("create")


def test_next_step_with_no_module_in_progress_never_asks_for_a_branch(
    rig: Rig,
) -> None:
    rig.store.status = replace(
        rig.store.status,
        modules=tuple(
            replace(m, state=ModuleState.DONE) for m in rig.store.status.modules
        ),
        app=Track(6, ("outline-approved", "setup", "skeleton", "ui-approved")),
    )
    rig.git.branch = "main"
    rig.git.branches = {"main"}
    text = rig.progress.next_step().text
    assert not text.startswith("create")
    assert "/bull:verify" in text
    assert not any(name == "branch_exists" for name, _ in rig.git.calls)


# --- feature park-and-unpark -------------------------------------------------------------


def _parked_rig(stash: str | None) -> Rig:
    rig = Rig()
    feature = ActiveFeature("dark-mode", Track(5, ("outline-approved",)), ())
    parked = Parked(feature, "feature/dark-mode/module/Counter", stash)
    rig.store.status = replace(rig.store.status, parked=parked)
    return rig


def test_summary_shows_the_parked_feature_with_its_stash() -> None:
    rig = _parked_rig("bull park dark-mode")
    lines = [x for x in rig.progress.summary().splitlines() if x.startswith("Parked:")]
    head = "Parked: feature dark-mode at stage 5 on feature/dark-mode/module/Counter, "
    assert lines == [
        head + "stash `bull park dark-mode`: `bull feature unpark` brings it back"
    ]


def test_summary_shows_nothing_stashed_when_the_parked_feature_has_no_stash() -> None:
    rig = _parked_rig(None)
    lines = [x for x in rig.progress.summary().splitlines() if x.startswith("Parked:")]
    head = "Parked: feature dark-mode at stage 5 on feature/dark-mode/module/Counter, "
    assert lines == [head + "nothing stashed: `bull feature unpark` brings it back"]


def test_summary_has_no_parked_line_when_nothing_is_parked(rig: Rig) -> None:
    assert "Parked:" not in rig.progress.summary()


def test_as_json_parked_is_null_when_nothing_is_parked(rig: Rig) -> None:
    data = rig.progress.as_json()
    assert "parked" in data
    assert data["parked"] is None
    assert data["schema_version"] == 1


def test_as_json_carries_the_parked_record_with_branch_and_stash() -> None:
    rig = _parked_rig("bull park dark-mode")
    data = rig.progress.as_json()
    parked = data["parked"]
    assert isinstance(parked, dict)
    assert parked["slug"] == "dark-mode"
    assert parked["stage"] == 5
    assert parked["branch"] == "feature/dark-mode/module/Counter"
    assert parked["stash"] == "bull park dark-mode"
    assert parked == status_to_json(rig.store.status)["parked"]
    assert data["schema_version"] == 1


def test_as_json_parked_stash_is_null_when_nothing_was_stashed() -> None:
    parked = _parked_rig(None).progress.as_json()["parked"]
    assert isinstance(parked, dict)
    assert parked["stash"] is None


# --- feature night-run: notices and extra JSON keys --------------------------------------


def _rig_with(
    *,
    notices: Callable[[], Sequence[str]] = lambda: (),
    extra_json: Callable[[], Mapping[str, object]] = dict,
) -> Rig:
    rig = Rig()
    rig.progress = LiveProgress(
        app=APP,
        store=rig.store,
        refs=rig.refs,
        git=rig.git,
        usage=rig.usage,
        session=rig.session,
        notices=notices,
        extra_json=extra_json,
    )
    return rig


def test_default_construction_prints_no_notice_and_adds_no_json_keys(rig: Rig) -> None:
    rig.git.branch = "main"
    plain = rig.progress.summary()
    assert plain.rstrip().endswith(rig.progress.next_step().text)
    data = rig.progress.as_json()
    assert data["schema_version"] == 1
    assert "night" not in data


def test_summary_prints_each_notice_after_the_next_step_in_order() -> None:
    rig = _rig_with(notices=lambda: ("night: 2 merged", "night: 1 fixed"))
    rig.git.branch = "main"
    text = rig.progress.summary()
    step = text.index(rig.progress.next_step().text)
    first = text.index("night: 2 merged")
    second = text.index("night: 1 fixed")
    assert step < first < second


def test_summary_with_no_notice_lines_equals_the_default_summary() -> None:
    plain = Rig()
    plain.git.branch = "main"
    empty = _rig_with(notices=lambda: ())
    empty.git.branch = "main"
    assert empty.progress.summary() == plain.progress.summary()


def test_as_json_carries_the_extra_keys_and_keeps_schema_version_one() -> None:
    night = {"line": "2 merged", "merged": 2}
    rig = _rig_with(extra_json=lambda: {"night": night})
    data = rig.progress.as_json()
    assert data["night"] == night
    assert data["schema_version"] == 1


def test_as_json_with_extra_keys_keeps_the_existing_keys() -> None:
    plain = Rig().progress.as_json()
    data = _rig_with(extra_json=lambda: {"night": {}}).progress.as_json()
    assert {k: v for k, v in data.items() if k != "night"} == plain


def _raiser(error: Exception) -> Callable[[], tuple[str, ...]]:
    def broken() -> tuple[str, ...]:
        raise error

    return broken


@pytest.mark.parametrize("error", [BullError("no report"), OSError("unreadable")])
def test_summary_still_prints_when_the_notice_source_raises_bull_or_os_error(
    error: Exception,
) -> None:
    rig = _rig_with(notices=_raiser(error))
    rig.git.branch = "main"
    plain = Rig()
    plain.git.branch = "main"
    assert rig.progress.summary() == plain.progress.summary()


@pytest.mark.parametrize("error", [ValueError("bad"), RuntimeError("no report")])
def test_summary_lets_other_notice_source_errors_propagate(error: Exception) -> None:
    rig = _rig_with(notices=_raiser(error))
    rig.git.branch = "main"
    with pytest.raises(type(error)):
        rig.progress.summary()
