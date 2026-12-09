"""Tests for the status contract: enums, frozen models, StatusError and the Protocols."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    Approval,
    Asking,
    Mode,
    ModuleState,
    ModuleStatus,
    NextStep,
    Parked,
    Pause,
    Plan,
    PlanItem,
    Progress,
    Refs,
    ScanRecord,
    SessionState,
    SessionStore,
    Status,
    StatusError,
    StatusStore,
    Track,
    Tweak,
    TweakRound,
    Unit,
    UnitKind,
    UnitState,
    Waiting,
)

T = datetime(2026, 1, 1, tzinfo=UTC)


def _names(cls: type) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


@pytest.mark.parametrize(
    ("enum", "values"),
    [
        (Mode, {"APP": "app", "FEATURE": "feature", "ADOPT": "adopt"}),
        (
            UnitState,
            {
                "PENDING": "pending",
                "TESTS": "tests",
                "CODE": "code",
                "DONE": "done",
                "BLOCKED": "blocked",
            },
        ),
        (
            ModuleState,
            {
                "PENDING": "pending",
                "IN_PROGRESS": "in_progress",
                "DONE": "done",
                "BLOCKED": "blocked",
            },
        ),
        (UnitKind, {"CODE": "code", "SWITCH_OVER": "switch-over"}),
    ],
)
def test_enum_members_carry_their_status_json_values(
    enum: Any, values: dict[str, str]
) -> None:
    assert {m.name: m.value for m in enum} == values


def test_status_error_is_a_bull_error_with_message_and_fix() -> None:
    err = StatusError("bad", "do this")
    assert isinstance(err, BullError)
    assert err.message == "bad"
    assert err.fix == "do this"


@pytest.mark.parametrize(
    ("cls", "fields"),
    [
        (Unit, ["number", "files", "kind", "state", "attempts"]),
        (ScanRecord, ["time", "covered", "missed", "contradicts", "not_in_spec"]),
        (
            ModuleStatus,
            [
                "name",
                "part",
                "depends",
                "state",
                "units",
                "reference_tests",
                "scan",
            ],
        ),
        (Track, ["stage", "checkpoints"]),
        (Pause, ["reason", "since", "unit"]),
        (Waiting, ["module", "what", "since"]),
        (Approval, ["module", "note", "time"]),
        (PlanItem, ["name", "done"]),
        (Plan, ["label", "items"]),
        (ActiveFeature, ["slug", "track", "applied_contracts", "standalone_tweak"]),
        (
            Status,
            [
                "format",
                "app",
                "modules",
                "pause",
                "waiting",
                "approvals",
                "plan",
                "feature",
                "adoption",
                "tweak",
                "parked",
            ],
        ),
        (NextStep, ["text", "mode"]),
        (TweakRound, ["before", "what"]),
        (Tweak, ["start", "part", "rounds"]),
        (Parked, ["feature", "branch", "stash"]),
    ],
)
def test_model_fields_are_in_the_documented_order(cls: type, fields: list[str]) -> None:
    assert dataclasses.is_dataclass(cls)
    assert _names(cls) == fields


@pytest.mark.parametrize(
    "instance",
    [
        Unit(1, ("a.py",), UnitKind.CODE, UnitState.PENDING, 1),
        ScanRecord(T, 1, 2, 3, 4),
        Track(1, ()),
        Pause("usage", T, None),
        Waiting("M", "x", T),
        Approval("M", "ok", T),
        PlanItem("a", False),
        Plan("p", ()),
        ActiveFeature("f", Track(1, ()), ()),
        TweakRound("abc", "bold"),
        Tweak("abc", "app", ()),
        Parked(ActiveFeature("f", Track(1, ()), ()), "b", None),
        NextStep("go", Mode.APP),
    ],
)
def test_models_are_frozen(instance: Any) -> None:
    field = dataclasses.fields(instance)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(instance, field, None)


def test_status_and_module_status_are_frozen() -> None:
    module = ModuleStatus("M", "app", (), ModuleState.PENDING, (), False, None)
    status = Status(1, Track(0, ()), (module,), None, None, (), None, None, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        status.format = 2  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        module.name = "N"  # type: ignore[misc]


def test_equal_models_compare_equal() -> None:
    a = Unit(1, ("a.py",), UnitKind.CODE, UnitState.DONE, 2)
    b = Unit(1, ("a.py",), UnitKind.CODE, UnitState.DONE, 2)
    assert a == b


def test_optional_status_parts_can_be_none() -> None:
    status = Status(1, Track(0, ()), (), None, None, (), None, None, None)
    assert status.pause is None
    assert status.waiting is None
    assert status.plan is None
    assert status.feature is None
    assert status.adoption is None


@pytest.mark.parametrize(
    ("proto", "members"),
    [
        (
            StatusStore,
            [
                "load",
                "create",
                "mode",
                "set_stage",
                "checkpoint",
                "init_modules",
                "set_module",
                "set_unit",
                "attempt",
                "unblock",
                "pause",
                "resume",
                "wait",
                "approve",
                "take_approval",
                "record_scan",
                "set_plan",
                "tick",
                "clear_plan",
                "start_feature",
                "end_feature",
                "resume_feature",
                "reopen_unit",
                "mark_contract_applied",
                "reopen",
                "add_modules",
                "start_adoption",
                "finish_adoption",
                "abandon_adoption",
                "open_tweak",
                "set_rounds",
                "close_tweak",
            ],
        ),
        (
            Refs,
            [
                "trunk",
                "base",
                "module_branch",
                "tag",
                "module_for_branch",
                "fix_branch",
                "work_branch",
            ],
        ),
        (Progress, ["next_step", "summary", "as_json", "tags"]),
    ],
)
def test_protocol_declares_its_members(proto: type, members: list[str]) -> None:
    for member in members:
        assert callable(getattr(proto, member)), member


def test_activity_values_are_idle_and_working() -> None:
    assert {a.name: a.value for a in Activity} == {"IDLE": "idle", "WORKING": "working"}


def test_asking_is_frozen_with_what_and_since() -> None:
    since = datetime(2026, 11, 7, tzinfo=UTC)
    asking = Asking("approve?", since)
    assert (asking.what, asking.since) == ("approve?", since)
    with pytest.raises(dataclasses.FrozenInstanceError):
        asking.what = "x"  # type: ignore[misc]


def test_session_state_is_frozen_with_its_fields() -> None:
    assert [f.name for f in dataclasses.fields(SessionState)] == [
        "asking",
        "activity",
        "activity_since",
    ]
    state = SessionState(None, None, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.asking = None  # type: ignore[misc]


def test_session_store_declares_its_members() -> None:
    for member in ["load", "ask", "clear_asking", "set_activity"]:
        assert callable(getattr(SessionStore, member)), member


def test_active_feature_is_not_a_standalone_tweak_by_default() -> None:
    assert ActiveFeature("f", Track(1, ()), ()).standalone_tweak is False
    assert ActiveFeature("f", Track(4, ()), (), True).standalone_tweak is True


def test_status_has_no_open_tweak_by_default() -> None:
    status = Status(1, Track(0, ()), (), None, None, (), None, None, None)
    assert status.tweak is None
    tweak = Tweak("abc", "app", (TweakRound("abc", "bold"),))
    assert (
        Status(1, Track(0, ()), (), None, None, (), None, None, None, tweak).tweak
        == tweak
    )


def test_tweak_models_hold_their_values() -> None:
    rnd = TweakRound("abc", "bold title")
    tweak = Tweak("abc", "app", (rnd,))
    assert (rnd.before, rnd.what) == ("abc", "bold title")
    assert (tweak.start, tweak.part, tweak.rounds) == ("abc", "app", (rnd,))


def test_start_feature_takes_tweak_as_a_last_parameter_defaulting_to_false() -> None:
    params = list(inspect.signature(StatusStore.start_feature).parameters.values())
    assert [p.name for p in params] == ["self", "slug", "tweak"]
    assert params[-1].default is False


def test_tweak_store_methods_take_their_documented_parameters() -> None:
    def names(fn: Any) -> list[str]:
        return list(inspect.signature(fn).parameters)

    assert names(StatusStore.open_tweak) == ["self", "start", "part"]
    assert names(StatusStore.set_rounds) == ["self", "rounds"]
    assert names(StatusStore.close_tweak) == ["self"]


def test_reopen_unit_takes_module_number_and_reason() -> None:
    params = list(inspect.signature(StatusStore.reopen_unit).parameters)
    assert params == ["self", "module", "number", "reason"]


def test_resume_feature_takes_an_optional_track_defaulting_to_none() -> None:
    params = inspect.signature(StatusStore.resume_feature).parameters
    assert list(params) == ["self", "slug", "track"]
    assert params["track"].default is None


@pytest.mark.parametrize("name", ["fix_branch", "work_branch"])
def test_refs_branch_methods_take_a_module(name: str) -> None:
    params = list(inspect.signature(getattr(Refs, name)).parameters)
    assert params == ["self", "module"]


def test_status_parked_defaults_to_none() -> None:
    status = Status(1, Track(0, ()), (), None, None, (), None, None, None)
    assert status.parked is None
    parked = Parked(
        ActiveFeature("f", Track(5, ()), ()), "feature/f/main", "bull park f"
    )
    with_parked = Status(
        1, Track(0, ()), (), None, None, (), None, None, None, None, parked
    )
    assert with_parked.parked == parked


def test_parked_holds_its_values_and_allows_no_stash() -> None:
    feature = ActiveFeature("f", Track(5, ()), ())
    parked = Parked(feature, "feature/f/main", None)
    assert (parked.feature, parked.branch, parked.stash) == (
        feature,
        "feature/f/main",
        None,
    )


def test_park_store_methods_take_their_documented_parameters() -> None:
    assert list(inspect.signature(StatusStore.park_feature).parameters) == [
        "self",
        "feature",
        "branch",
        "stash",
    ]
    assert list(inspect.signature(StatusStore.unpark_feature).parameters) == ["self"]


def test_set_aside_and_restore_store_methods_are_declared() -> None:
    assert list(inspect.signature(StatusStore.set_aside_feature).parameters) == ["self"]
    assert list(inspect.signature(StatusStore.restore_feature).parameters) == [
        "self",
        "feature",
    ]
    aside = inspect.signature(StatusStore.set_aside_feature)
    assert aside.return_annotation == "ActiveFeature | None"
    restore = inspect.signature(StatusStore.restore_feature)
    assert restore.return_annotation == "Status"
    assert restore.parameters["feature"].annotation == "ActiveFeature"
