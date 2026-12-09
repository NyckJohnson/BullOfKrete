"""Tests for the status mocks other modules' tests rely on."""

from __future__ import annotations

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.memo.mocks import sample_memo
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Activity,
    Mode,
    ModuleState,
    Parked,
    Progress,
    Refs,
    SessionState,
    SessionStore,
    Status,
    StatusError,
    StatusStore,
    Track,
    Tweak,
    TweakRound,
    UnitState,
)
from bull.Modules.status.mocks import (
    SAMPLE_TIME,
    MockProgress,
    MockRefs,
    MockSessionStore,
    MockStatusStore,
    sample_session,
    sample_status,
    sample_tweak,
)


def _unit_state(status: Status, module: str, number: int) -> UnitState:
    mod = next(m for m in status.modules if m.name == module)
    return next(u for u in mod.units if u.number == number).state


def test_sample_status_has_store_done_and_counter_in_progress() -> None:
    status = sample_status()
    assert status.app.stage == 5
    states = {m.name: m.state for m in status.modules}
    assert states == {"Store": ModuleState.DONE, "Counter": ModuleState.IN_PROGRESS}
    assert _unit_state(status, "Counter", 1) is UnitState.TESTS
    assert _unit_state(status, "Counter", 2) is UnitState.PENDING


def test_mocks_satisfy_their_protocols() -> None:
    store: StatusStore = MockStatusStore()
    refs: Refs = MockRefs()
    progress: Progress = MockProgress()
    assert store.mode() is Mode.APP
    assert isinstance(refs.trunk(), str) and refs.trunk()
    assert isinstance(progress.summary(), str)


def test_store_starts_with_the_sample_status_and_records_calls() -> None:
    store = MockStatusStore()
    assert store.load() == sample_status()
    assert store.calls == [("load", ())]


def test_store_can_start_from_a_given_status() -> None:
    status = sample_status()
    other = Status(1, Track(2, ()), (), None, None, (), None, None, None)
    assert MockStatusStore(other).load() == other
    assert MockStatusStore(status).load() is status


def test_create_resets_to_stage_zero_with_no_modules() -> None:
    store = MockStatusStore()
    status = store.create()
    assert status.app == Track(0, ())
    assert status.modules == ()


def test_mode_is_app_feature_or_adopt() -> None:
    store = MockStatusStore()
    assert store.mode() is Mode.APP
    store.start_feature("dark")
    assert store.mode() is Mode.FEATURE
    store.end_feature()
    store.start_adoption()
    assert store.mode() is Mode.ADOPT


def test_set_stage_changes_the_app_stage() -> None:
    assert MockStatusStore().set_stage(6).app.stage == 6


def test_checkpoint_appends_once() -> None:
    store = MockStatusStore()
    store.checkpoint("app-accepted")
    status = store.checkpoint("app-accepted")
    assert status.app.checkpoints.count("app-accepted") == 1


def test_init_modules_adds_the_memo_modules_as_pending() -> None:
    store = MockStatusStore(
        Status(1, Track(2, ()), (), None, None, (), None, None, None)
    )
    status = store.init_modules(sample_memo())
    entries = sample_memo().modules
    assert [m.name for m in status.modules] == [e.name for e in entries]
    assert all(m.state is ModuleState.PENDING for m in status.modules)
    for module, entry in zip(status.modules, entries):
        assert module.depends == entry.depends
        assert [u.number for u in module.units] == list(range(1, len(entry.units) + 1))
        assert [u.files for u in module.units] == list(entry.units)
        if entry.part is not None:
            assert module.part == entry.part


def test_set_module_changes_module_state() -> None:
    status = MockStatusStore().set_module("Counter", ModuleState.BLOCKED)
    counter = next(m for m in status.modules if m.name == "Counter")
    assert counter.state is ModuleState.BLOCKED


def test_set_unit_changes_unit_state() -> None:
    status = MockStatusStore().set_unit("Counter", 1, UnitState.CODE)
    assert _unit_state(status, "Counter", 1) is UnitState.CODE


def test_attempt_increments_attempts_and_returns_the_unit() -> None:
    store = MockStatusStore()
    unit = store.attempt("Counter", 1)
    assert unit.attempts == 2
    assert unit.number == 1


def test_unblock_resets_attempts_to_one() -> None:
    store = MockStatusStore()
    store.attempt("Counter", 1)
    status = store.unblock("Counter", 1)
    counter = next(m for m in status.modules if m.name == "Counter")
    assert counter.units[0].attempts == 1
    assert counter.units[0].state is not UnitState.BLOCKED


def test_pause_and_resume_set_and_clear_the_pause() -> None:
    store = MockStatusStore()
    paused = store.pause("usage")
    assert paused.pause is not None
    assert paused.pause.reason == "usage"
    assert paused.pause.since == SAMPLE_TIME
    assert store.resume().pause is None


def test_wait_records_what_the_module_waits_for() -> None:
    waiting = MockStatusStore().wait("Counter", "contract change").waiting
    assert waiting is not None
    assert (waiting.module, waiting.what) == ("Counter", "contract change")


def test_approve_clears_the_wait_and_logs_the_approval() -> None:
    store = MockStatusStore()
    store.wait("Counter", "contract change")
    status = store.approve("Counter", "ok")
    assert status.waiting is None
    assert [(a.module, a.note) for a in status.approvals] == [("Counter", "ok")]


def test_take_approval_returns_and_removes_the_approval() -> None:
    store = MockStatusStore()
    store.approve("Counter", "ok")
    taken = store.take_approval("Counter")
    assert taken is not None and taken.note == "ok"
    assert store.take_approval("Counter") is None
    assert store.load().approvals == ()


def test_take_approval_for_unknown_module_returns_none() -> None:
    assert MockStatusStore().take_approval("Nope") is None


def test_record_scan_stores_the_counts_on_the_module() -> None:
    status = MockStatusStore().record_scan("Counter", 4, 3, 2, 1)
    scan = next(m for m in status.modules if m.name == "Counter").scan
    assert scan is not None
    assert (scan.covered, scan.missed, scan.contradicts, scan.not_in_spec) == (
        4,
        3,
        2,
        1,
    )


def test_plan_set_tick_and_clear() -> None:
    store = MockStatusStore()
    plan = store.set_plan("proto", ["a", "b"]).plan
    assert plan is not None
    assert plan.label == "proto"
    assert [(i.name, i.done) for i in plan.items] == [("a", False), ("b", False)]
    ticked = store.tick("a").plan
    assert ticked is not None
    assert [(i.name, i.done) for i in ticked.items] == [("a", True), ("b", False)]
    assert store.clear_plan().plan is None


def test_tick_without_a_plan_changes_nothing() -> None:
    store = MockStatusStore()
    assert store.tick("a").plan is None


def test_feature_start_end_and_mark_contract_applied() -> None:
    store = MockStatusStore()
    feature = store.start_feature("dark").feature
    assert feature is not None and feature.slug == "dark"
    applied = store.mark_contract_applied("Counter").feature
    assert applied is not None and applied.applied_contracts == ("Counter",)
    assert store.end_feature().feature is None


def test_resume_feature_opens_the_feature_at_stage_six_for_a_verify_fix() -> None:
    store = MockStatusStore()
    feature = store.resume_feature("dark").feature
    assert feature is not None and feature.slug == "dark"
    assert feature.track.stage == 6
    assert feature.track.checkpoints == (
        "outline-approved",
        "setup",
        "skeleton",
        "ui-approved",
    )
    assert "accepted" not in feature.track.checkpoints
    assert feature.applied_contracts == ()
    assert ("resume_feature", ("dark",)) in store.calls


def test_mark_contract_applied_without_a_feature_changes_nothing() -> None:
    store = MockStatusStore()
    assert store.mark_contract_applied("Counter").feature is None


def test_reopen_sets_units_with_those_files_pending_with_one_attempt() -> None:
    store = MockStatusStore()
    status = store.reopen("Counter", ["cli.fx"])
    counter = next(m for m in status.modules if m.name == "Counter")
    assert counter.state is ModuleState.PENDING
    assert counter.units[1].state is UnitState.PENDING
    assert counter.units[1].attempts == 1
    assert counter.units[0].state is UnitState.TESTS


def test_add_modules_appends_pending_modules() -> None:
    store = MockStatusStore()
    entry = sample_memo().modules[0]
    status = store.add_modules([entry])
    assert status.modules[-1].name == entry.name
    assert status.modules[-1].state is ModuleState.PENDING


def test_adoption_start_finish_and_abandon() -> None:
    store = MockStatusStore()
    assert store.start_adoption().adoption is not None
    finished = store.finish_adoption()
    assert finished.adoption is None
    assert "app-accepted" in finished.app.checkpoints
    store.start_adoption()
    assert store.abandon_adoption().adoption is None


def test_store_calls_are_recorded_in_order() -> None:
    store = MockStatusStore()
    store.pause("x")
    store.resume()
    assert [name for name, _ in store.calls] == ["pause", "resume"]
    assert store.calls[0] == ("pause", ("x",))


def test_refs_default_to_the_main_trunk() -> None:
    refs = MockRefs()
    assert refs.trunk() == "main"
    assert refs.base() == "main"
    assert refs.module_branch("Store") == "module/Store"
    assert refs.tag("skeleton") == "skeleton"


def test_refs_with_a_prefix_prefix_branches_and_tags() -> None:
    refs = MockRefs("adopt/")
    assert refs.trunk() == "main"
    assert refs.base() == "adopt/main"
    assert refs.module_branch("Store") == "adopt/module/Store"
    assert refs.tag("setup") == "adopt/setup"


def test_refs_adopted_tag_is_never_prefixed() -> None:
    assert MockRefs("adopt/").tag("adopted") == "adopted"


def test_refs_module_for_branch_inverts_module_branch() -> None:
    refs = MockRefs("feature/x/")
    assert refs.module_for_branch(refs.module_branch("Store")) == "Store"
    assert refs.module_for_branch("main") is None


def test_refs_module_for_branch_parses_a_fix_branch() -> None:
    refs = MockRefs()
    assert refs.module_for_branch(refs.fix_branch("Store")) == "Store"
    assert refs.module_for_branch("fix/Store/1") == "Store"


def test_refs_module_for_branch_parses_a_multi_digit_fix_number() -> None:
    assert MockRefs().module_for_branch("fix/Store/12") == "Store"


@pytest.mark.parametrize("branch", ["fix/Store/0", "fix/Store/x", "fix//1"])
def test_refs_module_for_branch_rejects_malformed_fix_branches(branch: str) -> None:
    assert MockRefs().module_for_branch(branch) is None
    assert MockRefs("feature/x/").module_for_branch("feature/x/" + branch) is None


def test_refs_module_for_branch_parses_a_prefixed_fix_branch() -> None:
    refs = MockRefs("feature/x/")
    assert refs.module_for_branch(refs.fix_branch("Store")) == "Store"
    assert refs.module_for_branch("feature/x/fix/Store/12") == "Store"


def test_refs_module_for_branch_rejects_an_unprefixed_fix_branch_under_a_prefix() -> (
    None
):
    assert MockRefs("feature/x/").module_for_branch("fix/Store/1") is None


def test_refs_record_calls() -> None:
    refs = MockRefs()
    refs.tag("setup")
    assert refs.calls == [("tag", ("setup",))]


def test_progress_next_step_returns_its_step() -> None:
    progress = MockProgress()
    assert progress.next_step() == progress.step
    assert progress.step.mode is Mode.APP


def test_progress_summary_includes_the_next_step_text() -> None:
    progress = MockProgress()
    assert f"next: {progress.step.text}" in progress.summary()


def test_progress_as_json_reflects_the_step() -> None:
    progress = MockProgress()
    data = progress.as_json()
    assert data["next"] == progress.step.text
    assert data["mode"] == "app"
    assert data["format"] == 1


def test_progress_tags_are_sorted() -> None:
    progress = MockProgress()
    tags = progress.tags()
    assert tags == sorted(progress.tag_names)
    assert "module/Store" in tags


def test_session_store_mock_satisfies_its_protocol() -> None:
    store: SessionStore = MockSessionStore()
    assert isinstance(store.load(), SessionState)


def test_sample_session_has_an_open_question_and_idle_activity() -> None:
    state = sample_session()
    assert state.asking is not None
    assert state.asking.what
    assert state.activity is Activity.IDLE


def test_session_load_returns_the_state() -> None:
    store = MockSessionStore()
    assert store.load() == sample_session()


def test_session_ask_trims_and_sets_asking_with_the_mock_time() -> None:
    store = MockSessionStore()
    before = store.load().activity
    state = store.ask("  which module first?  ")
    assert state.asking is not None
    assert state.asking.what == "which module first?"
    assert state.asking.since == store.now
    assert state.activity is before
    assert store.load() == state


def test_session_ask_replaces_an_earlier_question() -> None:
    store = MockSessionStore()
    store.ask("first?")
    state = store.ask("second?")
    assert state.asking is not None
    assert state.asking.what == "second?"


def test_session_clear_asking_sets_none() -> None:
    store = MockSessionStore()
    state = store.clear_asking()
    assert state.asking is None
    assert state.activity is Activity.IDLE


def test_session_set_activity_keeps_asking_by_default() -> None:
    store = MockSessionStore()
    asking = store.load().asking
    state = store.set_activity(Activity.WORKING)
    assert state.activity is Activity.WORKING
    assert state.activity_since == store.now
    assert state.asking == asking


def test_session_set_activity_clears_asking_when_asked() -> None:
    store = MockSessionStore()
    state = store.set_activity(Activity.WORKING, clear_asking=True)
    assert state.asking is None
    assert state.activity is Activity.WORKING


def test_session_calls_are_recorded() -> None:
    store = MockSessionStore()
    store.load()
    store.ask("q?")
    store.clear_asking()
    store.set_activity(Activity.IDLE, True)
    assert store.calls == [
        ("load", ()),
        ("ask", ("q?",)),
        ("clear_asking", ()),
        ("set_activity", (Activity.IDLE, True)),
    ]


@pytest.mark.parametrize("call", ["load", "ask", "clear_asking", "set_activity"])
def test_session_error_makes_every_call_raise(call: str) -> None:
    store = MockSessionStore()
    store.error = BullError("boom")
    with pytest.raises(BullError, match="boom"):
        if call == "ask":
            store.ask("q?")
        elif call == "set_activity":
            store.set_activity(Activity.IDLE)
        else:
            getattr(store, call)()


@pytest.mark.parametrize("what", ["", "   "])
def test_session_ask_rejects_an_empty_question_and_keeps_state(what: str) -> None:
    store = MockSessionStore()
    before = store.state
    with pytest.raises(StatusError, match="say what you are asking"):
        store.ask(what)
    assert store.state == before


def test_start_feature_as_a_tweak_starts_at_stage_four_as_standalone() -> None:
    store = MockStatusStore()
    feature = store.start_feature("bold", tweak=True).feature
    assert feature is not None and feature.slug == "bold"
    assert feature.standalone_tweak is True
    assert feature.track.stage == 4
    assert feature.track.checkpoints == ("outline-approved", "setup", "skeleton")
    assert ("start_feature", ("bold", True)) in store.calls


def test_start_feature_without_tweak_is_not_standalone() -> None:
    feature = MockStatusStore().start_feature("dark").feature
    assert feature is not None
    assert feature.standalone_tweak is False
    assert feature.track.stage == 1


def test_sample_status_has_no_open_tweak_and_sample_tweak_has_two_rounds() -> None:
    assert sample_status().tweak is None
    tweak = sample_tweak()
    assert len(tweak.rounds) == 2
    assert tweak.rounds[0].before == tweak.start


def test_open_tweak_sets_empty_rounds_and_records_the_call() -> None:
    store = MockStatusStore()
    status = store.open_tweak("abc", "app")
    assert status.tweak == Tweak("abc", "app", ())
    assert store.load().tweak == Tweak("abc", "app", ())
    assert ("open_tweak", ("abc", "app")) in store.calls


def test_set_rounds_replaces_the_rounds_of_the_open_tweak() -> None:
    store = MockStatusStore()
    store.open_tweak("abc", "app")
    rounds = [TweakRound("abc", "bold"), TweakRound("def", "wide")]
    status = store.set_rounds(rounds)
    assert status.tweak == Tweak("abc", "app", tuple(rounds))
    status = store.set_rounds([TweakRound("abc", "bold")])
    assert status.tweak is not None and len(status.tweak.rounds) == 1
    assert ("set_rounds", ((TweakRound("abc", "bold"),),)) in store.calls


def test_close_tweak_clears_the_tweak() -> None:
    store = MockStatusStore()
    store.open_tweak("abc", "app")
    assert store.close_tweak().tweak is None
    assert store.load().tweak is None
    assert ("close_tweak", ()) in store.calls


@pytest.mark.parametrize("call", ["open_tweak", "set_rounds", "close_tweak"])
def test_tweak_methods_raise_the_error_that_is_set(call: str) -> None:
    store = MockStatusStore()
    store.error = StatusError("no tweak rounds are open")
    args = {"open_tweak": ("abc", "app"), "set_rounds": ([],), "close_tweak": ()}
    with pytest.raises(StatusError, match="no tweak rounds are open"):
        getattr(store, call)(*args[call])
    assert store.status.tweak is None


@pytest.mark.parametrize("call", ["set_rounds", "close_tweak"])
def test_set_rounds_and_close_tweak_are_refused_when_no_tweak_is_open(
    call: str,
) -> None:
    store = MockStatusStore()
    before = store.status
    args = {"set_rounds": ([TweakRound("abc", "bold")],), "close_tweak": ()}
    with pytest.raises(StatusError, match="no tweak rounds are open"):
        getattr(store, call)(*args[call])
    assert store.status == before
    assert store.status.tweak is None


def test_resume_feature_with_a_track_opens_the_feature_on_that_track() -> None:
    store = MockStatusStore()
    track = Track(4, ("outline-approved", "setup"))
    feature = store.resume_feature("dark", track).feature
    assert feature is not None and feature.slug == "dark"
    assert feature.track == track
    assert feature.applied_contracts == ()
    assert ("resume_feature", ("dark", track)) in store.calls


def test_reopen_unit_sets_the_unit_pending_with_one_attempt() -> None:
    store = MockStatusStore()
    status = store.reopen_unit("Store", 1, "bug found")
    store_module = next(m for m in status.modules if m.name == "Store")
    assert store_module.units[0].state is UnitState.PENDING
    assert store_module.units[0].attempts == 1
    assert ("reopen_unit", ("Store", 1, "bug found")) in store.calls


def test_reopen_unit_puts_the_module_in_progress_and_keeps_the_stage() -> None:
    store = MockStatusStore()
    before = store.status
    status = store.reopen_unit("Store", 1, "bug found")
    store_module = next(m for m in status.modules if m.name == "Store")
    assert store_module.state is ModuleState.IN_PROGRESS
    assert status.app == before.app


def test_reopen_unit_leaves_the_other_units_alone() -> None:
    store = MockStatusStore()
    status = store.reopen_unit("Store", 1, "bug found")
    counter = next(m for m in status.modules if m.name == "Counter")
    assert counter.units[0].state is UnitState.TESTS
    assert counter.units[1].state is UnitState.PENDING


def test_reopen_unit_resets_attempts_of_a_unit_with_several() -> None:
    store = MockStatusStore()
    store.set_unit("Store", 1, UnitState.DONE)
    store.attempt("Store", 1)
    store.set_unit("Store", 1, UnitState.DONE)
    status = store.reopen_unit("Store", 1, "again")
    store_module = next(m for m in status.modules if m.name == "Store")
    assert store_module.units[0].attempts == 1
    assert store_module.units[0].state is UnitState.PENDING


def test_refs_fix_branch_is_fix_module_one_with_no_fix_tagged_yet() -> None:
    assert MockRefs().fix_branch("Store") == "fix/Store/1"


def test_refs_fix_branch_follows_the_prefix() -> None:
    assert MockRefs("feature/x/").fix_branch("Store") == "feature/x/fix/Store/1"


def test_refs_fixed_tag_of_the_fix_branch_is_prefixed() -> None:
    refs = MockRefs("feature/x/")
    assert refs.tag("fixed/Store/1") == "feature/x/fixed/Store/1"


def test_refs_work_branch_is_the_fix_branch_for_a_done_module() -> None:
    refs = MockRefs()
    assert refs.work_branch("Store") == refs.fix_branch("Store")


def test_refs_work_branch_is_the_module_branch_for_a_module_not_done() -> None:
    refs = MockRefs()
    assert refs.work_branch("Counter") == refs.module_branch("Counter")


def test_refs_fix_and_work_branch_record_calls() -> None:
    refs = MockRefs()
    refs.fix_branch("Store")
    refs.work_branch("Counter")
    assert refs.calls == [("fix_branch", ("Store",)), ("work_branch", ("Counter",))]


def _feature() -> ActiveFeature:
    return ActiveFeature("dark", Track(5, ("outline-approved",)), ("Counter",))


def test_park_feature_moves_the_feature_to_parked() -> None:
    store = MockStatusStore()
    store.start_feature("dark")
    feature = _feature()
    status = store.park_feature(
        feature, "feature/dark/module/Counter", "bull park dark"
    )
    assert status.feature is None
    assert status.parked == Parked(
        feature, "feature/dark/module/Counter", "bull park dark"
    )
    assert store.load() == status
    assert (
        "park_feature",
        (feature, "feature/dark/module/Counter", "bull park dark"),
    ) in store.calls


def test_park_feature_accepts_no_stash() -> None:
    parked = MockStatusStore().park_feature(_feature(), "b", None).parked
    assert parked is not None and parked.stash is None


def test_unpark_feature_brings_the_feature_back() -> None:
    store = MockStatusStore()
    feature = _feature()
    store.park_feature(feature, "b", "s")
    status = store.unpark_feature()
    assert status.feature == feature
    assert status.parked is None
    assert ("unpark_feature", ()) in store.calls


def test_unpark_feature_with_nothing_parked_raises() -> None:
    store = MockStatusStore()
    with pytest.raises(StatusError):
        store.unpark_feature()
    assert ("unpark_feature", ()) in store.calls


def test_park_and_unpark_raise_the_mocks_error() -> None:
    store = MockStatusStore()
    store.error = StatusError("boom")
    with pytest.raises(StatusError, match="boom"):
        store.park_feature(_feature(), "b", None)
    with pytest.raises(StatusError, match="boom"):
        store.unpark_feature()
    assert store.status.parked is None


def test_set_aside_feature_returns_the_held_feature_and_clears_it() -> None:
    store = MockStatusStore()
    store.start_feature("dark")
    held = store.status.feature
    assert held is not None
    assert store.set_aside_feature() == held
    assert store.status.feature is None
    assert ("set_aside_feature", ()) in store.calls


def test_set_aside_feature_returns_none_when_no_feature_is_active() -> None:
    store = MockStatusStore()
    assert store.set_aside_feature() is None
    assert store.status.feature is None
    assert ("set_aside_feature", ()) in store.calls


def test_restore_feature_puts_the_given_feature_back_exactly() -> None:
    store = MockStatusStore()
    feature = _feature()
    status = store.restore_feature(feature)
    assert status.feature == feature
    assert store.status.feature == feature
    assert ("restore_feature", (feature,)) in store.calls


def test_set_aside_then_restore_round_trips_the_feature() -> None:
    store = MockStatusStore()
    store.start_feature("dark")
    before = store.status.feature
    held = store.set_aside_feature()
    assert held is not None
    store.restore_feature(held)
    assert store.status.feature == before


def test_set_aside_and_restore_raise_the_mocks_error() -> None:
    store = MockStatusStore()
    store.start_feature("dark")
    store.error = StatusError("boom")
    with pytest.raises(StatusError, match="boom"):
        store.set_aside_feature()
    with pytest.raises(StatusError, match="boom"):
        store.restore_feature(_feature())
    assert store.status.feature is not None
    assert store.status.feature.slug == "dark"
