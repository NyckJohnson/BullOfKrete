"""Tests for `bull.Modules.status.transitions`: stage, checkpoint, unit and attempt rules."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from bull.Modules.status import transitions
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Approval,
    ModuleState,
    ModuleStatus,
    Parked,
    Pause,
    Plan,
    PlanItem,
    ScanRecord,
    Status,
    StatusError,
    Track,
    Tweak,
    TweakRound,
    Unit,
    UnitKind,
    UnitState,
    Waiting,
)
from bull.Modules.status.mocks import SAMPLE_TIME, sample_status

NOW = datetime(2026, 11, 8, 9, 30, 0, tzinfo=UTC)
APP_CPS = ("outline-approved", "setup", "skeleton", "ui-approved")
EMPTY = Status(1, Track(0, ()), (), None, None, (), None, None, None)


def reason(error: pytest.ExceptionInfo[StatusError]) -> str:
    return f"{error.value.message} {error.value.fix}"


def unit(
    number: int,
    state: UnitState = UnitState.PENDING,
    attempts: int = 1,
    kind: UnitKind = UnitKind.CODE,
) -> Unit:
    return Unit(number, (f"f{number}.py",), kind, state, attempts)


def module(
    name: str,
    state: ModuleState = ModuleState.PENDING,
    units: tuple[Unit, ...] = (),
    reference_tests: bool = False,
) -> ModuleStatus:
    return ModuleStatus(name, "app", (), state, units, reference_tests, None)


def at(
    stage: int,
    checkpoints: tuple[str, ...] = (),
    modules: tuple[ModuleStatus, ...] = (),
    **extra: object,
) -> Status:
    return replace(EMPTY, app=Track(stage, checkpoints), modules=modules, **extra)  # type: ignore[arg-type]


def with_unit(state: UnitState, attempts: int = 1) -> Status:
    """A status whose `Counter` unit 1 is in `state` with `attempts`."""
    return at(
        5,
        APP_CPS,
        (
            module(
                "Counter", ModuleState.IN_PROGRESS, (unit(1, state, attempts), unit(2))
            ),
        ),
    )


def unit_of(status: Status, name: str = "Counter", number: int = 1) -> Unit:
    mod = next(m for m in status.modules if m.name == name)
    return next(u for u in mod.units if u.number == number)


# --- set_stage ---------------------------------------------------------------------------


@pytest.mark.parametrize("stage", [-1, 7, 100])
def test_set_stage_refuses_a_stage_outside_0_to_6(stage: int) -> None:
    with pytest.raises(StatusError):
        transitions.set_stage(at(2, APP_CPS), stage)


@pytest.mark.parametrize("stage", [0, 1, 2])
def test_set_stage_moves_to_early_stages_without_checkpoints(stage: int) -> None:
    assert transitions.set_stage(at(1), stage).app.stage == stage


def test_set_stage_keeps_the_rest_of_the_status() -> None:
    new = transitions.set_stage(sample_status(), 4)
    assert new.app.checkpoints == sample_status().app.checkpoints
    assert new.modules == sample_status().modules


@pytest.mark.parametrize(
    ("checkpoints", "missing"),
    [
        ((), "outline-approved"),
        (("setup",), "outline-approved"),
        (("outline-approved",), "setup"),
    ],
)
def test_set_stage_3_needs_outline_approved_and_setup(
    checkpoints: tuple[str, ...], missing: str
) -> None:
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(at(2, checkpoints), 3)
    assert missing in reason(caught)


def test_set_stage_3_allowed_with_outline_approved_and_setup() -> None:
    new = transitions.set_stage(at(2, ("outline-approved", "setup")), 3)
    assert new.app.stage == 3


def test_set_stage_4_needs_skeleton() -> None:
    cps = ("outline-approved", "setup")
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(at(3, cps), 4)
    assert "skeleton" in reason(caught)
    assert transitions.set_stage(at(3, (*cps, "skeleton")), 4).app.stage == 4


def test_set_stage_5_needs_ui_approved() -> None:
    cps = ("outline-approved", "setup", "skeleton")
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(at(4, cps), 5)
    assert "ui-approved" in reason(caught)
    assert transitions.set_stage(at(4, (*cps, "ui-approved")), 5).app.stage == 5


def test_set_stage_6_refused_while_a_module_is_not_done() -> None:
    mods = (
        module("Store", ModuleState.DONE),
        module("Counter", ModuleState.IN_PROGRESS),
    )
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(at(5, APP_CPS, mods), 6)
    assert "Counter" in reason(caught)


def test_set_stage_6_allowed_when_every_module_is_done() -> None:
    mods = (module("Store", ModuleState.DONE), module("Counter", ModuleState.DONE))
    assert transitions.set_stage(at(5, APP_CPS, mods), 6).app.stage == 6


def test_set_stage_back_is_allowed_without_checkpoints() -> None:
    assert transitions.set_stage(at(5, ()), 2).app.stage == 2


def test_set_stage_in_feature_mode_changes_only_the_feature_track() -> None:
    feature = ActiveFeature("dark-mode", Track(1, ()), ())
    base = at(6, (*APP_CPS, "app-accepted"), feature=feature)
    new = transitions.set_stage(base, 2)
    assert new.feature is not None
    assert new.feature.track.stage == 2
    assert new.app == base.app


def test_set_stage_in_feature_mode_checks_the_feature_checkpoints() -> None:
    feature = ActiveFeature("dark-mode", Track(2, ("outline-approved",)), ())
    base = at(6, (*APP_CPS, "app-accepted"), feature=feature)
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(base, 3)
    assert "setup" in reason(caught)


def test_set_stage_in_adopt_mode_changes_only_the_adoption_track() -> None:
    base = at(0, adoption=Track(1, ()))
    new = transitions.set_stage(base, 2)
    assert new.adoption == Track(2, ())
    assert new.app == base.app


@pytest.mark.parametrize(
    ("stage", "have", "need"),
    [
        (3, ("outline-approved",), "setup"),
        (4, ("outline-approved", "setup"), "baseline"),
        (5, ("outline-approved", "setup", "baseline"), "scaffold"),
    ],
)
def test_set_stage_in_adopt_mode_needs_the_adopt_checkpoints(
    stage: int, have: tuple[str, ...], need: str
) -> None:
    base = at(0, adoption=Track(stage - 1, have))
    with pytest.raises(StatusError) as caught:
        transitions.set_stage(base, stage)
    assert need in reason(caught)
    ok = replace(base, adoption=Track(stage - 1, (*have, need)))
    assert transitions.set_stage(ok, stage).adoption == Track(stage, (*have, need))


def test_set_stage_in_adopt_mode_ignores_the_app_skeleton_checkpoint() -> None:
    base = at(0, APP_CPS, adoption=Track(3, ("outline-approved", "setup")))
    with pytest.raises(StatusError):
        transitions.set_stage(base, 4)


def test_set_stage_6_in_adopt_mode_needs_every_module_done() -> None:
    cps = ("outline-approved", "setup", "baseline", "scaffold")
    mods = (module("Store", ModuleState.PENDING),)
    with pytest.raises(StatusError):
        transitions.set_stage(at(0, modules=mods, adoption=Track(5, cps)), 6)
    done = (module("Store", ModuleState.DONE),)
    new = transitions.set_stage(at(0, modules=done, adoption=Track(5, cps)), 6)
    assert new.adoption == Track(6, cps)


# --- checkpoint --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["outline-approved", "setup", "skeleton", "ui-approved"]
)
def test_checkpoint_records_an_app_checkpoint(name: str) -> None:
    new = transitions.checkpoint(at(2), name)
    assert new.app.checkpoints == (name,)


def test_checkpoint_appends_after_existing_checkpoints() -> None:
    new = transitions.checkpoint(at(2, ("outline-approved",)), "setup")
    assert new.app.checkpoints == ("outline-approved", "setup")


@pytest.mark.parametrize(
    "name", ["bogus", "", "accepted", "adopted", "baseline", "scaffold"]
)
def test_checkpoint_refuses_a_name_outside_the_app_list(name: str) -> None:
    with pytest.raises(StatusError):
        transitions.checkpoint(at(6), name)


def test_checkpoint_app_accepted_needs_stage_6() -> None:
    with pytest.raises(StatusError):
        transitions.checkpoint(at(5, APP_CPS), "app-accepted")
    new = transitions.checkpoint(at(6, APP_CPS), "app-accepted")
    assert "app-accepted" in new.app.checkpoints


def test_checkpoint_twice_is_a_no_op() -> None:
    once = transitions.checkpoint(at(2), "setup")
    assert transitions.checkpoint(once, "setup") == once


def test_checkpoint_app_accepted_twice_is_a_no_op() -> None:
    once = transitions.checkpoint(at(6, APP_CPS), "app-accepted")
    assert transitions.checkpoint(once, "app-accepted") == once


def test_checkpoint_in_feature_mode_goes_on_the_feature_track() -> None:
    feature = ActiveFeature("dark-mode", Track(2, ()), ())
    base = at(6, APP_CPS, feature=feature)
    new = transitions.checkpoint(base, "outline-approved")
    assert new.feature is not None
    assert new.feature.track.checkpoints == ("outline-approved",)
    assert new.app == base.app


def test_checkpoint_feature_accepted_needs_feature_stage_6() -> None:
    low = at(6, APP_CPS, feature=ActiveFeature("dark-mode", Track(5, ()), ()))
    with pytest.raises(StatusError):
        transitions.checkpoint(low, "accepted")
    high = at(6, APP_CPS, feature=ActiveFeature("dark-mode", Track(6, ()), ()))
    new = transitions.checkpoint(high, "accepted")
    assert new.feature is not None
    assert "accepted" in new.feature.track.checkpoints


def test_checkpoint_in_feature_mode_refuses_adopt_names() -> None:
    base = at(6, APP_CPS, feature=ActiveFeature("dark-mode", Track(6, ()), ()))
    with pytest.raises(StatusError):
        transitions.checkpoint(base, "adopted")


@pytest.mark.parametrize("name", ["outline-approved", "setup", "baseline", "scaffold"])
def test_checkpoint_in_adopt_mode_records_adopt_names(name: str) -> None:
    new = transitions.checkpoint(at(0, adoption=Track(2, ())), name)
    assert new.adoption == Track(2, (name,))


@pytest.mark.parametrize(
    "name", ["skeleton", "ui-approved", "app-accepted", "accepted"]
)
def test_checkpoint_in_adopt_mode_refuses_names_outside_its_list(name: str) -> None:
    with pytest.raises(StatusError):
        transitions.checkpoint(at(0, adoption=Track(6, ())), name)


def test_checkpoint_adopted_needs_adoption_stage_6() -> None:
    with pytest.raises(StatusError):
        transitions.checkpoint(at(0, adoption=Track(5, ())), "adopted")
    new = transitions.checkpoint(at(0, adoption=Track(6, ())), "adopted")
    assert new.adoption == Track(6, ("adopted",))


# --- set_unit ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (UnitState.PENDING, UnitState.TESTS),
        (UnitState.TESTS, UnitState.CODE),
        (UnitState.CODE, UnitState.DONE),
        (UnitState.CODE, UnitState.TESTS),
    ],
)
def test_set_unit_allows_the_forward_order_and_code_back_to_tests(
    before: UnitState, after: UnitState
) -> None:
    new = transitions.set_unit(with_unit(before), "Counter", 1, after)
    assert unit_of(new).state == after


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (UnitState.PENDING, UnitState.CODE),
        (UnitState.PENDING, UnitState.DONE),
        (UnitState.TESTS, UnitState.DONE),
    ],
)
def test_set_unit_refuses_skipping_a_state(before: UnitState, after: UnitState) -> None:
    with pytest.raises(StatusError):
        transitions.set_unit(with_unit(before), "Counter", 1, after)


@pytest.mark.parametrize("after", [UnitState.TESTS, UnitState.CODE, UnitState.DONE])
def test_set_unit_refuses_any_change_of_a_blocked_unit(after: UnitState) -> None:
    with pytest.raises(StatusError) as caught:
        transitions.set_unit(with_unit(UnitState.BLOCKED), "Counter", 1, after)
    assert "blocked" in reason(caught)


def test_set_unit_changes_only_the_named_unit() -> None:
    base = with_unit(UnitState.PENDING)
    new = transitions.set_unit(base, "Counter", 1, UnitState.TESTS)
    assert unit_of(new, number=2) == unit_of(base, number=2)
    assert unit_of(new).attempts == 1


def test_set_unit_refuses_an_unknown_module() -> None:
    with pytest.raises(StatusError):
        transitions.set_unit(with_unit(UnitState.PENDING), "Nope", 1, UnitState.TESTS)


def test_set_unit_refuses_an_unknown_unit_number() -> None:
    with pytest.raises(StatusError):
        transitions.set_unit(
            with_unit(UnitState.PENDING), "Counter", 9, UnitState.TESTS
        )


# --- attempt / unblock -------------------------------------------------------------------


def test_attempt_adds_one_and_returns_the_unit_back_at_tests() -> None:
    new, changed = transitions.attempt(
        with_unit(UnitState.CODE, 1), "Counter", 1, max_attempts=3
    )
    assert changed.attempts == 2
    assert changed.state == UnitState.TESTS
    assert unit_of(new) == changed


def test_attempt_allows_reaching_the_limit() -> None:
    new, changed = transitions.attempt(
        with_unit(UnitState.CODE, 2), "Counter", 1, max_attempts=3
    )
    assert changed.attempts == 3
    assert changed.state == UnitState.TESTS
    assert unit_of(new).state == UnitState.TESTS


def test_attempt_at_the_limit_blocks_the_unit_in_the_returned_status() -> None:
    new, changed = transitions.attempt(
        with_unit(UnitState.CODE, 3), "Counter", 1, max_attempts=3
    )
    assert changed.state == UnitState.BLOCKED
    assert unit_of(new).state == UnitState.BLOCKED
    assert unit_of(new).attempts == 3


def test_attempt_respects_a_lower_max_attempts() -> None:
    _, changed = transitions.attempt(
        with_unit(UnitState.CODE, 1), "Counter", 1, max_attempts=1
    )
    assert changed.state == UnitState.BLOCKED


def test_attempt_leaves_other_units_alone() -> None:
    base = with_unit(UnitState.CODE, 1)
    new, _ = transitions.attempt(base, "Counter", 1, max_attempts=3)
    assert unit_of(new, number=2) == unit_of(base, number=2)


def test_attempt_refuses_an_unknown_module() -> None:
    with pytest.raises(StatusError):
        transitions.attempt(with_unit(UnitState.CODE), "Nope", 1, max_attempts=3)


def test_unblock_returns_the_unit_to_tests_with_one_attempt() -> None:
    new = transitions.unblock(with_unit(UnitState.BLOCKED, 3), "Counter", 1)
    assert unit_of(new).state == UnitState.TESTS
    assert unit_of(new).attempts == 1


# --- pause / resume ----------------------------------------------------------------------


def test_pause_records_reason_time_and_the_unit_in_progress() -> None:
    new = transitions.pause(sample_status(), "usage limit", now=NOW)
    assert new.pause == Pause("usage limit", NOW, "Counter unit 1")


def test_pause_names_the_first_unfinished_unit() -> None:
    base = transitions.set_unit(sample_status(), "Counter", 1, UnitState.CODE)
    base = transitions.set_unit(base, "Counter", 1, UnitState.DONE)
    assert transitions.pause(base, "usage", now=NOW).pause == Pause(
        "usage", NOW, "Counter unit 2"
    )


def test_pause_without_a_module_in_progress_has_no_unit() -> None:
    new = transitions.pause(at(2), "usage", now=NOW)
    assert new.pause == Pause("usage", NOW, None)


def test_resume_clears_the_pause() -> None:
    paused = replace(sample_status(), pause=Pause("usage", SAMPLE_TIME, None))
    assert transitions.resume(paused).pause is None


def test_resume_when_not_paused_changes_nothing() -> None:
    assert transitions.resume(sample_status()) == sample_status()


# --- wait / approve / take_approval ------------------------------------------------------


def test_wait_records_module_what_and_time() -> None:
    new = transitions.wait(sample_status(), "Store", "contract change", now=NOW)
    assert new.waiting == Waiting("Store", "contract change", NOW)


def test_approve_clears_a_matching_wait_and_appends_an_approval() -> None:
    base = replace(
        sample_status(), waiting=Waiting("Store", "contract change", SAMPLE_TIME)
    )
    new = transitions.approve(base, "Store", "fine", now=NOW)
    assert new.waiting is None
    assert new.approvals == (Approval("Store", "fine", NOW),)


def test_approve_keeps_a_wait_for_another_module() -> None:
    wait = Waiting("Counter", "contract change", SAMPLE_TIME)
    new = transitions.approve(
        replace(sample_status(), waiting=wait), "Store", "fine", now=NOW
    )
    assert new.waiting == wait
    assert new.approvals == (Approval("Store", "fine", NOW),)


def test_approve_appends_after_earlier_approvals() -> None:
    first = Approval("Store", "one", SAMPLE_TIME)
    new = transitions.approve(
        replace(sample_status(), approvals=(first,)), "Store", "two", now=NOW
    )
    assert new.approvals == (first, Approval("Store", "two", NOW))


def test_take_approval_returns_the_oldest_for_the_module_and_removes_it() -> None:
    old = Approval("Store", "old", SAMPLE_TIME)
    other = Approval("Counter", "other", SAMPLE_TIME)
    newer = Approval("Store", "newer", NOW)
    base = replace(sample_status(), approvals=(old, other, newer))
    new, taken = transitions.take_approval(base, "Store")
    assert taken == old
    assert new.approvals == (other, newer)


def test_take_approval_with_none_returns_none_and_the_same_status() -> None:
    base = replace(sample_status(), approvals=(Approval("Counter", "x", SAMPLE_TIME),))
    new, taken = transitions.take_approval(base, "Store")
    assert taken is None
    assert new == base


# --- record_scan -------------------------------------------------------------------------


def scanned_base() -> Status:
    return at(
        5, APP_CPS, (module("Counter", ModuleState.IN_PROGRESS, (unit(1),), True),)
    )


def test_record_scan_stores_the_counts_and_time() -> None:
    new = transitions.record_scan(scanned_base(), "Counter", 4, 3, 2, 1, now=NOW)
    assert new.modules[0].scan == ScanRecord(NOW, 4, 3, 2, 1)


def test_record_scan_accepts_zero_counts() -> None:
    new = transitions.record_scan(scanned_base(), "Counter", 0, 0, 0, 0, now=NOW)
    assert new.modules[0].scan == ScanRecord(NOW, 0, 0, 0, 0)


def test_record_scan_refuses_a_module_without_reference_tests() -> None:
    with pytest.raises(StatusError):
        transitions.record_scan(sample_status(), "Counter", 1, 0, 0, 0, now=NOW)


@pytest.mark.parametrize(
    "counts", [(-1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -1, 0), (0, 0, 0, -1)]
)
def test_record_scan_refuses_a_negative_count(
    counts: tuple[int, int, int, int],
) -> None:
    with pytest.raises(StatusError):
        transitions.record_scan(scanned_base(), "Counter", *counts, now=NOW)


def test_record_scan_refuses_an_unknown_module() -> None:
    with pytest.raises(StatusError):
        transitions.record_scan(scanned_base(), "Nope", 1, 0, 0, 0, now=NOW)


# --- plan --------------------------------------------------------------------------------


def test_set_plan_lists_every_item_not_done() -> None:
    new = transitions.set_plan(sample_status(), "verify", ["a", "b"])
    assert new.plan == Plan("verify", (PlanItem("a", False), PlanItem("b", False)))


def test_set_plan_replaces_an_existing_plan() -> None:
    first = transitions.set_plan(sample_status(), "one", ["a"])
    assert transitions.set_plan(first, "two", ["b"]).plan == Plan(
        "two", (PlanItem("b", False),)
    )


def test_tick_marks_only_that_item_done() -> None:
    base = transitions.set_plan(sample_status(), "verify", ["a", "b"])
    new = transitions.tick(base, "b")
    assert new.plan == Plan("verify", (PlanItem("a", False), PlanItem("b", True)))


def test_tick_of_an_unknown_item_is_refused() -> None:
    base = transitions.set_plan(sample_status(), "verify", ["a"])
    with pytest.raises(StatusError) as caught:
        transitions.tick(base, "zzz")
    assert "zzz" in reason(caught)


def test_tick_without_a_plan_is_refused() -> None:
    with pytest.raises(StatusError):
        transitions.tick(sample_status(), "a")


def test_clear_plan_removes_the_plan() -> None:
    base = transitions.set_plan(sample_status(), "verify", ["a"])
    assert transitions.clear_plan(base).plan is None


# --- features ----------------------------------------------------------------------------


ACCEPTED = at(6, (*APP_CPS, "app-accepted"))


def test_start_feature_begins_the_feature_track_at_stage_1() -> None:
    new = transitions.start_feature(ACCEPTED, "dark-mode")
    assert new.feature == ActiveFeature("dark-mode", Track(1, ()), ())


def test_start_feature_refused_before_app_accepted() -> None:
    with pytest.raises(StatusError) as caught:
        transitions.start_feature(at(6, APP_CPS), "dark-mode")
    assert "app-accepted" in reason(caught)


def test_start_feature_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.start_feature(replace(ACCEPTED, adoption=Track(1, ())), "dark-mode")


def test_start_feature_refused_while_another_is_active() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(2, ()), ()))
    with pytest.raises(StatusError) as caught:
        transitions.start_feature(active, "two")
    assert "one" in reason(caught)


def test_resume_feature_reopens_the_feature_at_stage_6_without_accepted() -> None:
    new = transitions.resume_feature(ACCEPTED, "dark-mode")
    assert new.feature == ActiveFeature("dark-mode", Track(6, APP_CPS), ())
    assert new.app == ACCEPTED.app


def test_resume_feature_refused_before_app_accepted() -> None:
    with pytest.raises(StatusError) as caught:
        transitions.resume_feature(at(6, APP_CPS), "dark-mode")
    assert "app-accepted" in reason(caught)


def test_resume_feature_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.resume_feature(
            replace(ACCEPTED, adoption=Track(1, ())), "dark-mode"
        )


def test_resume_feature_refused_while_another_is_active() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(2, ()), ()))
    with pytest.raises(StatusError) as caught:
        transitions.resume_feature(active, "two")
    assert "one" in reason(caught)


def test_end_feature_clears_the_active_feature() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(2, ()), ()))
    assert transitions.end_feature(active).feature is None


def test_mark_contract_applied_records_the_module() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(3, ()), ()))
    new = transitions.mark_contract_applied(active, "Store")
    assert new.feature is not None
    assert new.feature.applied_contracts == ("Store",)


def test_mark_contract_applied_keeps_earlier_modules() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(3, ()), ("Store",)))
    new = transitions.mark_contract_applied(active, "Counter")
    assert new.feature is not None
    assert new.feature.applied_contracts == ("Store", "Counter")


# --- adoption ----------------------------------------------------------------------------


def test_start_adoption_begins_the_adoption_track_at_stage_1() -> None:
    assert transitions.start_adoption(EMPTY).adoption == Track(1, ())


def test_start_adoption_refused_when_modules_exist() -> None:
    with pytest.raises(StatusError):
        transitions.start_adoption(at(0, modules=(module("Store"),)))


def test_start_adoption_refused_when_the_app_track_is_past_stage_0() -> None:
    with pytest.raises(StatusError):
        transitions.start_adoption(at(1))


def test_finish_adoption_needs_adoption_stage_6() -> None:
    with pytest.raises(StatusError):
        transitions.finish_adoption(at(0, adoption=Track(5, ())))


def test_finish_adoption_without_an_adoption_is_refused() -> None:
    with pytest.raises(StatusError):
        transitions.finish_adoption(EMPTY)


def test_finish_adoption_records_app_accepted_at_stage_6_and_clears_the_adoption() -> (
    None
):
    base = at(
        0, adoption=Track(6, ("outline-approved", "setup", "baseline", "scaffold"))
    )
    new = transitions.finish_adoption(base)
    assert new.adoption is None
    assert new.app.stage == 6
    assert "app-accepted" in new.app.checkpoints


def test_abandon_adoption_clears_the_adoption() -> None:
    new = transitions.abandon_adoption(at(0, adoption=Track(3, ("setup",))))
    assert new.adoption is None
    assert new.app.stage == 0


# --- coverage triage: feature and adoption guards ------------------------------------------


def test_end_feature_without_an_active_feature_is_refused() -> None:
    with pytest.raises(StatusError):
        transitions.end_feature(ACCEPTED)


def test_mark_contract_applied_without_an_active_feature_is_refused() -> None:
    with pytest.raises(StatusError):
        transitions.mark_contract_applied(ACCEPTED, "Store")


def test_mark_contract_applied_twice_is_a_no_op() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(3, ()), ("Store",)))
    assert transitions.mark_contract_applied(active, "Store") == active


def test_start_adoption_refused_while_an_adoption_is_active() -> None:
    with pytest.raises(StatusError):
        transitions.start_adoption(at(0, adoption=Track(1, ())))


def test_start_adoption_refused_while_a_feature_is_active() -> None:
    active = ActiveFeature("one", Track(2, ()), ())
    with pytest.raises(StatusError):
        transitions.start_adoption(at(0, feature=active))


def test_abandon_adoption_leaves_the_app_track_as_it_was() -> None:
    base = at(2, ("outline-approved",), adoption=Track(3, ("setup",)))
    new = transitions.abandon_adoption(base)
    assert new.adoption is None
    assert new.app == Track(2, ("outline-approved",))


def test_abandon_adoption_without_an_adoption_is_refused() -> None:
    with pytest.raises(StatusError):
        transitions.abandon_adoption(EMPTY)


# --- tweaks (feature tweak-flow) -----------------------------------------------------------

TWEAK_CPS = ("outline-approved", "setup", "skeleton")
OPEN_TWEAK = Tweak("abc123", "app", ())


def with_feature(stage: int, cps: tuple[str, ...] = ()) -> Status:
    return replace(ACCEPTED, feature=ActiveFeature("one", Track(stage, cps), ()))


def test_start_feature_tweak_starts_at_stage_4_with_three_checkpoints() -> None:
    new = transitions.start_feature(ACCEPTED, "bolder", tweak=True)
    assert new.feature == ActiveFeature(
        "bolder", Track(4, TWEAK_CPS), (), standalone_tweak=True
    )


def test_start_feature_without_tweak_is_not_a_standalone_tweak() -> None:
    new = transitions.start_feature(ACCEPTED, "dark-mode")
    assert new.feature is not None
    assert new.feature.standalone_tweak is False


def test_start_feature_tweak_refused_before_app_accepted() -> None:
    with pytest.raises(StatusError):
        transitions.start_feature(at(6, APP_CPS), "bolder", tweak=True)


def test_start_feature_tweak_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.start_feature(
            replace(ACCEPTED, adoption=Track(1, ())), "bolder", tweak=True
        )


def test_start_feature_tweak_refused_while_another_is_active() -> None:
    with pytest.raises(StatusError):
        transitions.start_feature(with_feature(2), "bolder", tweak=True)


@pytest.mark.parametrize("stage", [4, 6])
def test_open_tweak_with_no_feature_before_app_accepted_sets_an_empty_tweak(
    stage: int,
) -> None:
    new = transitions.open_tweak(at(stage, APP_CPS), "abc123", "app")
    assert new.tweak == Tweak("abc123", "app", ())


@pytest.mark.parametrize("stage", [1, 2, 3, 5])
def test_open_tweak_with_no_feature_refused_at_other_app_stages(stage: int) -> None:
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(at(stage, ("outline-approved",)), "abc123", "app")
    text = reason(error)
    assert "tweaks run at the prototype stage (4) or verify (6)" in text
    assert str(stage) in text


def test_open_tweak_with_no_feature_after_app_accepted_needs_a_feature() -> None:
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(ACCEPTED, "abc123", "app")
    assert 'bull tweak start "<Title>"' in reason(error)


@pytest.mark.parametrize(
    ("stage", "cps"), [(4, ()), (6, ()), (6, ("outline-approved", "ui-approved"))]
)
def test_open_tweak_allowed_at_feature_stage_4_or_unaccepted_stage_6(
    stage: int, cps: tuple[str, ...]
) -> None:
    new = transitions.open_tweak(with_feature(stage, cps), "abc123", "app")
    assert new.tweak == Tweak("abc123", "app", ())


@pytest.mark.parametrize("stage", [1, 2, 3, 5])
def test_open_tweak_refused_at_other_feature_stages(stage: int) -> None:
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(with_feature(stage), "abc123", "app")
    assert "tweaks run at a feature's prototype stage (4) or verify (6)" in reason(
        error
    )


def test_open_tweak_refused_at_stage_6_once_the_feature_is_accepted() -> None:
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(with_feature(6, ("accepted",)), "abc123", "app")
    assert "tweaks run at a feature's prototype stage (4) or verify (6)" in reason(
        error
    )


def test_open_tweak_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.open_tweak(
            replace(ACCEPTED, adoption=Track(1, ())), "abc123", "app"
        )


@pytest.mark.parametrize("stage", [4, 6])
def test_open_tweak_refused_while_a_module_is_in_progress(stage: int) -> None:
    mods = (
        module("Store", ModuleState.DONE, (unit(1, UnitState.DONE),)),
        module("Counter", ModuleState.IN_PROGRESS, (unit(1),)),
    )
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(at(stage, APP_CPS, mods), "abc123", "app")
    assert "finish Counter first" in reason(error)


def test_open_tweak_refused_in_a_feature_while_a_module_is_in_progress() -> None:
    mods = (module("Store", ModuleState.IN_PROGRESS, (unit(1),)),)
    status = replace(with_feature(6, ("outline-approved",)), modules=mods)
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(status, "abc123", "app")
    assert "finish Store first" in reason(error)


def test_open_tweak_allowed_when_modules_are_pending_or_done() -> None:
    mods = (
        module("Store", ModuleState.DONE, (unit(1, UnitState.DONE),)),
        module("Counter", ModuleState.PENDING, (unit(1),)),
    )
    new = transitions.open_tweak(at(6, APP_CPS, mods), "abc123", "app")
    assert new.tweak == Tweak("abc123", "app", ())


def test_open_tweak_refused_while_a_tweak_is_open() -> None:
    with pytest.raises(StatusError) as error:
        transitions.open_tweak(replace(ACCEPTED, tweak=OPEN_TWEAK), "def456", "app")
    assert "tweak rounds are already open" in reason(error)


def test_set_rounds_replaces_the_open_tweaks_rounds() -> None:
    first = replace(ACCEPTED, tweak=OPEN_TWEAK)
    rounds = (TweakRound("abc123", "bold title"), TweakRound("def456", "margins"))
    second = transitions.set_rounds(first, rounds)
    assert second.tweak == Tweak("abc123", "app", rounds)
    third = transitions.set_rounds(second, rounds[:1])
    assert third.tweak == Tweak("abc123", "app", rounds[:1])
    assert transitions.set_rounds(third, ()).tweak == OPEN_TWEAK


def test_set_rounds_refused_when_no_tweak_is_open() -> None:
    with pytest.raises(StatusError) as error:
        transitions.set_rounds(ACCEPTED, (TweakRound("abc123", "x"),))
    assert "no tweak rounds are open" in reason(error)


def test_close_tweak_clears_the_tweak() -> None:
    assert transitions.close_tweak(replace(ACCEPTED, tweak=OPEN_TWEAK)).tweak is None


def test_close_tweak_refused_when_no_tweak_is_open() -> None:
    with pytest.raises(StatusError) as error:
        transitions.close_tweak(ACCEPTED)
    assert "no tweak rounds are open" in reason(error)


def test_end_feature_refused_while_a_tweak_is_open() -> None:
    active = replace(with_feature(4), tweak=OPEN_TWEAK)
    with pytest.raises(StatusError) as error:
        transitions.end_feature(active)
    assert "accept or discard the tweak first" in reason(error)


def test_end_feature_with_a_tweak_open_and_no_feature_names_the_tweak() -> None:
    with pytest.raises(StatusError) as error:
        transitions.end_feature(replace(ACCEPTED, tweak=OPEN_TWEAK))
    assert "accept or discard the tweak first" in reason(error)


def test_end_feature_allowed_after_the_tweak_is_closed() -> None:
    active = replace(with_feature(4), tweak=OPEN_TWEAK)
    closed = transitions.close_tweak(active)
    assert transitions.end_feature(closed).feature is None


# --- resume_feature with a track (feature reopen-finished-units) --------------------------


@pytest.mark.parametrize(
    "track",
    [
        Track(1, ()),
        Track(2, ()),
        Track(2, ("outline-approved",)),
        Track(5, APP_CPS[:3]),
        Track(6, APP_CPS),
    ],
)
def test_resume_feature_with_a_track_uses_that_track_and_no_applied_contracts(
    track: Track,
) -> None:
    new = transitions.resume_feature(ACCEPTED, "dark-mode", track)
    assert new.feature == ActiveFeature("dark-mode", track, ())
    assert new.app == ACCEPTED.app


def test_resume_feature_with_a_track_is_refused_before_app_accepted() -> None:
    with pytest.raises(StatusError) as caught:
        transitions.resume_feature(at(6, APP_CPS), "dark-mode", Track(6, APP_CPS))
    assert "app-accepted" in reason(caught)


def test_resume_feature_with_a_track_is_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.resume_feature(
            replace(ACCEPTED, adoption=Track(1, ())), "dark-mode", Track(2, ())
        )


def test_resume_feature_with_a_track_is_refused_while_another_is_active() -> None:
    active = replace(ACCEPTED, feature=ActiveFeature("one", Track(2, ()), ()))
    with pytest.raises(StatusError) as caught:
        transitions.resume_feature(active, "two", Track(2, ()))
    assert "one" in reason(caught)


def test_resume_feature_refuses_a_track_holding_accepted() -> None:
    with pytest.raises(StatusError):
        transitions.resume_feature(
            ACCEPTED, "dark-mode", Track(6, (*APP_CPS, "accepted"))
        )


@pytest.mark.parametrize("stage", [-1, 0, 7])
def test_resume_feature_refuses_a_stage_outside_1_to_6(stage: int) -> None:
    with pytest.raises(StatusError):
        transitions.resume_feature(ACCEPTED, "dark-mode", Track(stage, ()))


@pytest.mark.parametrize("name", ["baseline", "scaffold", "adopted", "nonsense"])
def test_resume_feature_refuses_a_checkpoint_not_in_the_feature_list(
    name: str,
) -> None:
    with pytest.raises(StatusError):
        transitions.resume_feature(ACCEPTED, "dark-mode", Track(6, (name,)))


# --- checkpoint waits for unfinished modules (feature reopen-finished-units) --------------

UNFINISHED = (
    module("Store", ModuleState.DONE, (unit(1, UnitState.DONE),)),
    module("Counter", ModuleState.IN_PROGRESS, (unit(1),)),
)


def test_checkpoint_app_accepted_refused_while_a_module_is_not_done() -> None:
    with pytest.raises(StatusError) as caught:
        transitions.checkpoint(at(6, APP_CPS, UNFINISHED), "app-accepted")
    assert "Counter is in_progress: finish it first" in reason(caught)


def test_checkpoint_app_accepted_names_the_state_of_the_unfinished_module() -> None:
    mods = (module("Counter", ModuleState.PENDING),)
    with pytest.raises(StatusError) as caught:
        transitions.checkpoint(at(6, APP_CPS, mods), "app-accepted")
    assert "Counter is pending: finish it first" in reason(caught)


def test_checkpoint_app_accepted_allowed_when_every_module_is_done() -> None:
    mods = (module("Store", ModuleState.DONE), module("Counter", ModuleState.DONE))
    new = transitions.checkpoint(at(6, APP_CPS, mods), "app-accepted")
    assert "app-accepted" in new.app.checkpoints


def test_checkpoint_accepted_refused_while_a_module_is_not_done() -> None:
    feature = ActiveFeature("dark-mode", Track(6, APP_CPS), ())
    base = at(6, (*APP_CPS, "app-accepted"), UNFINISHED, feature=feature)
    with pytest.raises(StatusError) as caught:
        transitions.checkpoint(base, "accepted")
    assert "Counter is in_progress: finish it first" in reason(caught)


def test_checkpoint_adopted_refused_while_a_module_is_not_done() -> None:
    base = at(0, modules=UNFINISHED, adoption=Track(6, ()))
    with pytest.raises(StatusError) as caught:
        transitions.checkpoint(base, "adopted")
    assert "Counter is in_progress: finish it first" in reason(caught)


def test_checkpoint_other_names_ignore_unfinished_modules() -> None:
    new = transitions.checkpoint(at(4, APP_CPS[:3], UNFINISHED), "ui-approved")
    assert new.app.checkpoints == (*APP_CPS[:3], "ui-approved")


# --- reopen_unit (feature reopen-finished-units) ------------------------------------------

SCAN = ScanRecord(SAMPLE_TIME, 2, 1, 0, 0)


def finished(stage: int = 6, cps: tuple[str, ...] = APP_CPS, **extra: object) -> Status:
    """Store and Counter done; Counter has two done units and a scan record."""
    mods = (
        module("Store", ModuleState.DONE, (unit(1, UnitState.DONE),)),
        replace(
            module(
                "Counter",
                ModuleState.DONE,
                (unit(1, UnitState.DONE, 2), unit(2, UnitState.DONE, 3)),
                reference_tests=True,
            ),
            scan=SCAN,
        ),
    )
    return at(stage, cps, mods, **extra)


def test_reopen_unit_sends_the_unit_back_to_pending_with_one_attempt() -> None:
    new = transitions.reopen_unit(finished(), "Counter", 1, "reset leaves the count")
    assert unit_of(new, "Counter", 1) == unit(1, UnitState.PENDING, 1)


def test_reopen_unit_leaves_the_other_units_and_modules_alone() -> None:
    before = finished()
    new = transitions.reopen_unit(before, "Counter", 1, "why")
    assert unit_of(new, "Counter", 2) == unit_of(before, "Counter", 2)
    assert new.modules[0] == before.modules[0]


def test_reopen_unit_puts_the_module_in_progress_and_keeps_its_scan() -> None:
    new = transitions.reopen_unit(finished(), "Counter", 2, "why")
    counter = new.modules[1]
    assert counter.state == ModuleState.IN_PROGRESS
    assert counter.scan == SCAN
    assert counter.reference_tests is True


def test_reopen_unit_never_moves_the_stage_or_checkpoints() -> None:
    before = finished()
    new = transitions.reopen_unit(before, "Counter", 1, "why")
    assert new.app == before.app == Track(6, APP_CPS)
    assert new.feature is None
    assert new.adoption is None


def test_reopen_unit_accepts_a_reason_with_surrounding_whitespace() -> None:
    new = transitions.reopen_unit(finished(), "Counter", 1, "  needs a fix \n")
    assert unit_of(new, "Counter", 1).state == UnitState.PENDING


def test_reopen_unit_allows_a_second_unit_of_the_module_in_progress() -> None:
    once = transitions.reopen_unit(finished(), "Counter", 1, "first")
    twice = transitions.reopen_unit(once, "Counter", 2, "second")
    assert unit_of(twice, "Counter", 1).state == UnitState.PENDING
    assert unit_of(twice, "Counter", 2) == unit(2, UnitState.PENDING, 1)
    assert twice.modules[1].state == ModuleState.IN_PROGRESS


def test_reopen_unit_works_during_the_first_build_before_acceptance() -> None:
    new = transitions.reopen_unit(finished(5, APP_CPS), "Store", 1, "why")
    assert new.app == Track(5, APP_CPS)
    assert unit_of(new, "Store", 1).state == UnitState.PENDING


def test_reopen_unit_works_in_feature_mode_on_an_accepted_app() -> None:
    feature = ActiveFeature("reset-button", Track(6, APP_CPS), ())
    before = finished(6, (*APP_CPS, "app-accepted"), feature=feature)
    new = transitions.reopen_unit(before, "Counter", 1, "why")
    assert new.feature == feature
    assert new.app == before.app
    assert unit_of(new, "Counter", 1).state == UnitState.PENDING
    assert new.modules[1].state == ModuleState.IN_PROGRESS


def test_reopen_unit_works_in_adopt_mode() -> None:
    before = replace(finished(0, ()), adoption=Track(6, ("outline-approved",)))
    new = transitions.reopen_unit(before, "Store", 1, "why")
    assert new.adoption == before.adoption
    assert unit_of(new, "Store", 1).state == UnitState.PENDING


def refused_reopen(
    status: Status, name: str = "Counter", number: int = 1, why: str = "a reason"
) -> str:
    with pytest.raises(StatusError) as caught:
        transitions.reopen_unit(status, name, number, why)
    return reason(caught)


@pytest.mark.parametrize("why", ["", "   ", "\n\t "])
def test_reopen_unit_refuses_an_empty_reason(why: str) -> None:
    assert "say why the unit is reopened" in refused_reopen(finished(), why=why)


def test_reopen_unit_refuses_on_an_accepted_app_with_no_active_feature() -> None:
    text = refused_reopen(finished(6, (*APP_CPS, "app-accepted")))
    assert "the app is accepted: a change now is a feature" in text
    assert "/bull:feature" in text


def test_reopen_unit_refuses_an_unknown_module_with_a_did_you_mean() -> None:
    assert "did you mean `Counter`?" in refused_reopen(finished(), "counter")


def test_reopen_unit_refuses_an_unknown_module_and_lists_the_modules() -> None:
    text = refused_reopen(finished(), "Nope")
    assert "Store" in text
    assert "Counter" in text
    assert "did you mean" not in text


def test_reopen_unit_refuses_an_unknown_unit() -> None:
    assert "Counter has no unit 9" in refused_reopen(finished(), number=9)


@pytest.mark.parametrize(
    "state", [UnitState.PENDING, UnitState.TESTS, UnitState.CODE, UnitState.BLOCKED]
)
def test_reopen_unit_refuses_a_unit_that_is_not_done(state: UnitState) -> None:
    mods = (
        module("Counter", ModuleState.DONE, (unit(1, state), unit(2, UnitState.DONE))),
    )
    text = refused_reopen(at(6, APP_CPS, mods))
    assert f"Counter unit 1 is {state.value}; only a done unit can be reopened" in text


def test_reopen_unit_refuses_while_another_module_is_in_progress() -> None:
    mods = (
        module("Store", ModuleState.IN_PROGRESS, (unit(1, UnitState.TESTS),)),
        module("Counter", ModuleState.DONE, (unit(1, UnitState.DONE),)),
    )
    assert "finish Store first" in refused_reopen(at(6, APP_CPS, mods))


def test_reopen_unit_hints_to_reopen_it_once_the_other_module_is_done() -> None:
    mods = (
        module("Store", ModuleState.IN_PROGRESS, (unit(1, UnitState.TESTS),)),
        module("Counter", ModuleState.DONE, (unit(1, UnitState.DONE),)),
    )
    with pytest.raises(StatusError) as caught:
        transitions.reopen_unit(at(6, APP_CPS, mods), "Counter", 1, "a reason")
    assert "reopen it once Store is done" in caught.value.fix
    assert "reopen this unit once it is done" not in caught.value.fix


@pytest.mark.parametrize(
    ("name", "number", "why"),
    [("Counter", 1, ""), ("Nope", 1, "why"), ("Counter", 9, "why")],
)
def test_a_refused_reopen_unit_changes_nothing(
    name: str, number: int, why: str
) -> None:
    before = finished()
    with pytest.raises(StatusError):
        transitions.reopen_unit(before, name, number, why)
    assert before == finished()


# --- park_feature and unpark_feature (feature park-and-unpark) ----------------------------

BRANCH = "feature/dark-mode/module/Counter"
STASH = "bull park dark-mode"
DARK = ActiveFeature("dark-mode", Track(5, ("outline-approved", "setup")), ("Store",))


def active_dark() -> Status:
    return replace(ACCEPTED, feature=DARK)


def parked_dark(**extra: object) -> Status:
    return replace(ACCEPTED, parked=Parked(DARK, BRANCH, STASH), **extra)  # type: ignore[arg-type]


def test_park_feature_moves_the_feature_into_parked() -> None:
    new = transitions.park_feature(active_dark(), DARK, BRANCH, STASH)
    assert new.parked == Parked(DARK, BRANCH, STASH)
    assert new.feature is None


def test_park_feature_records_the_given_track_not_the_statuss() -> None:
    branch_track = ActiveFeature("dark-mode", Track(3, ("outline-approved",)), ())
    new = transitions.park_feature(active_dark(), branch_track, BRANCH, STASH)
    assert new.parked == Parked(branch_track, BRANCH, STASH)


def test_park_feature_allows_a_null_stash() -> None:
    new = transitions.park_feature(active_dark(), DARK, BRANCH, None)
    assert new.parked == Parked(DARK, BRANCH, None)


def test_park_feature_keeps_a_standalone_tweak_flag() -> None:
    tweaker = replace(DARK, standalone_tweak=True)
    new = transitions.park_feature(
        replace(ACCEPTED, feature=tweaker), tweaker, BRANCH, STASH
    )
    assert new.parked is not None
    assert new.parked.feature.standalone_tweak is True


def test_park_feature_leaves_the_rest_of_the_status_alone() -> None:
    before = active_dark()
    new = transitions.park_feature(before, DARK, BRANCH, STASH)
    assert replace(new, parked=None, feature=DARK) == before


def test_park_feature_refused_without_an_active_feature() -> None:
    with pytest.raises(StatusError) as error:
        transitions.park_feature(ACCEPTED, DARK, BRANCH, STASH)
    assert "no feature is active" in reason(error)


def test_park_feature_refused_for_another_slug() -> None:
    other = ActiveFeature("big-font", Track(5, ()), ())
    with pytest.raises(StatusError) as error:
        transitions.park_feature(active_dark(), other, BRANCH, STASH)
    assert "the active feature is dark-mode" in reason(error)


def test_park_feature_refused_while_another_is_parked() -> None:
    other = ActiveFeature("big-font", Track(5, ()), ())
    status = replace(parked_dark(), feature=other)
    with pytest.raises(StatusError) as error:
        transitions.park_feature(status, other, "feature/big-font/main", None)
    assert "dark-mode is already parked" in reason(error)


def test_park_feature_refused_while_a_tweak_is_open() -> None:
    status = replace(active_dark(), tweak=OPEN_TWEAK)
    with pytest.raises(StatusError) as error:
        transitions.park_feature(status, DARK, BRANCH, STASH)
    assert "accept or discard the tweak first" in reason(error)


def test_park_feature_refused_for_an_empty_branch() -> None:
    with pytest.raises(StatusError):
        transitions.park_feature(active_dark(), DARK, "", STASH)


def test_unpark_feature_restores_the_parked_feature() -> None:
    new = transitions.unpark_feature(parked_dark())
    assert new.feature == DARK
    assert new.parked is None


def test_unpark_feature_restores_a_standalone_tweak_flag() -> None:
    tweaker = replace(DARK, standalone_tweak=True)
    status = replace(ACCEPTED, parked=Parked(tweaker, BRANCH, None))
    new = transitions.unpark_feature(status)
    assert new.feature == tweaker


def test_park_then_unpark_round_trips() -> None:
    before = active_dark()
    parked = transitions.park_feature(before, DARK, BRANCH, STASH)
    assert transitions.unpark_feature(parked) == before


def test_unpark_feature_refused_when_nothing_is_parked() -> None:
    with pytest.raises(StatusError) as error:
        transitions.unpark_feature(ACCEPTED)
    assert "no feature is parked" in reason(error)


def test_unpark_feature_refused_while_a_feature_is_active() -> None:
    other = ActiveFeature("big-font", Track(5, ()), ())
    with pytest.raises(StatusError) as error:
        transitions.unpark_feature(replace(parked_dark(), feature=other))
    assert "accept or abandon big-font first" in reason(error)


def test_unpark_feature_refused_during_an_adoption() -> None:
    with pytest.raises(StatusError):
        transitions.unpark_feature(replace(parked_dark(), adoption=Track(2, ())))


def test_start_feature_works_while_one_is_parked() -> None:
    new = transitions.start_feature(parked_dark(), "big-font")
    assert new.feature is not None
    assert new.feature.slug == "big-font"
    assert new.parked == Parked(DARK, BRANCH, STASH)


def test_resume_feature_works_while_one_is_parked() -> None:
    new = transitions.resume_feature(parked_dark(), "big-font", Track(5, ()))
    assert new.feature is not None
    assert new.feature.slug == "big-font"
    assert new.parked == Parked(DARK, BRANCH, STASH)


def test_end_feature_works_while_another_is_parked() -> None:
    status = replace(parked_dark(), feature=ActiveFeature("big-font", Track(6, ()), ()))
    new = transitions.end_feature(status)
    assert new.feature is None
    assert new.parked == Parked(DARK, BRANCH, STASH)


# --- set_aside_feature and restore_feature (feature night-run) ----------------------------

PAUSE = Pause("usage limit", NOW, None)
WAIT = Waiting("Counter", "contract change", NOW)


def test_set_aside_feature_clears_the_feature_and_keeps_the_rest() -> None:
    before = active_dark()
    new = transitions.set_aside_feature(before)
    assert new.feature is None
    assert replace(new, feature=DARK) == before


def test_set_aside_feature_leaves_a_parked_feature_alone() -> None:
    status = replace(parked_dark(), feature=ActiveFeature("big-font", Track(5, ()), ()))
    new = transitions.set_aside_feature(status)
    assert new.feature is None
    assert new.parked == Parked(DARK, BRANCH, STASH)


def test_set_aside_feature_without_a_feature_changes_nothing() -> None:
    assert transitions.set_aside_feature(ACCEPTED) == ACCEPTED


def test_set_aside_feature_refused_while_tweak_rounds_are_open() -> None:
    status = replace(active_dark(), tweak=OPEN_TWEAK)
    with pytest.raises(StatusError) as error:
        transitions.set_aside_feature(status)
    assert "accept or discard the tweak first" in reason(error)


def test_set_aside_feature_refused_while_a_pause_is_recorded() -> None:
    with pytest.raises(StatusError):
        transitions.set_aside_feature(replace(active_dark(), pause=PAUSE))


def test_set_aside_feature_refused_while_an_approval_wait_is_recorded() -> None:
    with pytest.raises(StatusError):
        transitions.set_aside_feature(replace(active_dark(), waiting=WAIT))


def test_set_aside_feature_refuses_a_tweak_even_with_no_feature() -> None:
    with pytest.raises(StatusError) as error:
        transitions.set_aside_feature(replace(ACCEPTED, tweak=OPEN_TWEAK))
    assert "accept or discard the tweak first" in reason(error)


def test_set_aside_feature_refuses_a_pause_even_with_no_feature() -> None:
    with pytest.raises(StatusError):
        transitions.set_aside_feature(replace(ACCEPTED, pause=PAUSE))


def test_set_aside_feature_refuses_a_wait_even_with_no_feature() -> None:
    with pytest.raises(StatusError):
        transitions.set_aside_feature(replace(ACCEPTED, waiting=WAIT))


def test_restore_feature_sets_exactly_the_given_feature() -> None:
    tweaker = ActiveFeature("dark-mode", Track(4, ("setup",)), ("Store",), True)
    new = transitions.restore_feature(ACCEPTED, tweaker)
    assert new.feature == tweaker
    assert replace(new, feature=None) == ACCEPTED


def test_set_aside_then_restore_round_trips() -> None:
    before = active_dark()
    assert (
        transitions.restore_feature(transitions.set_aside_feature(before), DARK)
        == before
    )


def test_restore_feature_refused_when_a_feature_is_active() -> None:
    other = ActiveFeature("big-font", Track(5, ()), ())
    with pytest.raises(StatusError) as error:
        transitions.restore_feature(active_dark(), other)
    assert "dark-mode is active" in reason(error)
