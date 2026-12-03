"""Tests for `bull.Modules.features.cycle`: start, plan, accept and abandon.

Assumed constructor (the stub has none), following status's Live classes:
`LiveFeatureCycle(app, files, git, memo, store, refs)` with `app: AppLayout`, `files: Files`
(reads and writes `.bull/backlog.json` and reads the memo file), `git: Git`,
`memo: MemoReader`, `store: StatusStore`, `refs: Refs` (the trunk name). Refusals are `BullError`s.
The cycle writes the backlog file itself (the `Backlog` protocol cannot change an item's state).
"""

from __future__ import annotations

import json
from dataclasses import replace
from dataclasses import replace as dataclass_replace
from typing import Any

import pytest

from bull.Modules.features.Contracts import FeaturePlan, ItemState
from bull.Modules.features.cycle import LiveFeatureCycle
from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.foundation.mocks import MockFiles, sample_layout
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.memo.Contracts import Memo, ModuleEntry
from bull.Modules.memo.mocks import MockMemoReader, sample_memo
from bull.Modules.status.Contracts import (
    ActiveFeature,
    ModuleState,
    ModuleStatus,
    Status,
    Track,
    Unit,
    UnitKind,
    UnitState,
)
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

LAYOUT = sample_layout()
ROOT = LAYOUT.root
BACKLOG_PATH = ".bull/backlog.json"
TIME = "2026-11-07T12:00:00Z"


def _raw(slug: str, state: str = "queued") -> dict[str, str]:
    return {
        "slug": slug,
        "title": slug.replace("-", " ").title(),
        "description": f"About {slug}.",
        "state": state,
        "added": TIME,
        "brief": f"docs/features/{slug}.md",
    }


def _accepted_app() -> Status:
    base = sample_status()
    checkpoints = (*base.app.checkpoints, "app-accepted")
    return replace(base, app=Track(6, checkpoints))


def _with_feature(status: Status, slug: str, stage: int, *checkpoints: str) -> Status:
    return replace(status, feature=ActiveFeature(slug, Track(stage, checkpoints), ()))


class RecordingGit(MockGit):
    """MockGit that also notes the branch each commit lands on."""

    def __init__(self) -> None:
        super().__init__()
        self.commit_log: list[tuple[str | None, str]] = []

    def commit_all(self, root: Any, message: str) -> str | None:
        self.commit_log.append((self.branch, message))
        return super().commit_all(root, message)


def _queue_item(
    slug: str, state: str = "accepted", base: str | None = None
) -> dict[str, str | None]:
    raw: dict[str, str | None] = dict(_raw(slug, state))
    if base is not None:
        raw["from"] = base
    return raw


class Rig:
    def __init__(
        self,
        items: list[dict[str, str]] | None = None,
        status: Status | None = None,
    ) -> None:
        self.files = MockFiles()
        self.git = RecordingGit()
        self.memo = MockMemoReader()
        self.store = MockStatusStore(status if status is not None else _accepted_app())
        self.refs = MockRefs()
        self.set_backlog(
            items if items is not None else [_raw("reset-button"), _raw("dark-mode")]
        )
        self.files.texts[LAYOUT.memo_file] = "# memo\n"
        self.cycle = LiveFeatureCycle(
            LAYOUT, self.files, self.git, self.memo, self.store, self.refs
        )

    def set_backlog(self, items: list[dict[str, str]]) -> None:
        self.files.texts[LAYOUT.backlog_file] = (
            json.dumps({"format": 1, "items": items}, indent=2) + "\n"
        )

    def backlog(self) -> list[dict[str, Any]]:
        data = json.loads(self.files.texts[LAYOUT.backlog_file])
        items: list[dict[str, Any]] = data["items"]
        return items

    def states(self) -> dict[str, str]:
        return {i["slug"]: i["state"] for i in self.backlog()}

    def store_calls(self, name: str) -> list[tuple[object, ...]]:
        return [args for call, args in self.store.calls if call == name]

    def git_calls(self, name: str) -> list[tuple[object, ...]]:
        return [args for call, args in self.git.calls if call == name]

    def on_feature_branch(self, slug: str = "reset-button") -> None:
        branch = f"feature/{slug}/main"
        self.git.branches.add(branch)
        self.git.branch = branch


# --- start -------------------------------------------------------------------------------


def test_start_without_slug_takes_the_first_queued_item() -> None:
    rig = Rig()
    item = rig.cycle.start()
    assert item.slug == "reset-button"
    assert item.state is ItemState.ACTIVE
    assert rig.states() == {"reset-button": "active", "dark-mode": "queued"}


def test_start_with_slug_takes_that_queued_item() -> None:
    rig = Rig()
    item = rig.cycle.start("dark-mode")
    assert item.slug == "dark-mode"
    assert rig.states() == {"reset-button": "queued", "dark-mode": "active"}


def test_start_without_slug_skips_items_that_are_not_queued() -> None:
    rig = Rig([_raw("old", "dropped"), _raw("done", "accepted"), _raw("next")])
    assert rig.cycle.start().slug == "next"


def test_start_calls_status_start_feature_with_the_slug() -> None:
    rig = Rig()
    rig.cycle.start()
    assert rig.store_calls("start_feature") == [("reset-button",)]
    assert rig.store.status.feature is not None
    assert rig.store.status.feature.slug == "reset-button"


def test_start_commits_with_the_start_message() -> None:
    rig = Rig()
    rig.cycle.start()
    assert (ROOT, "chore: start feature reset-button") in rig.git_calls("commit_all")


def test_start_creates_and_switches_to_the_feature_branch_from_the_trunk() -> None:
    rig = Rig()
    rig.cycle.start()
    assert rig.git.branch == "feature/reset-button/main"
    assert "feature/reset-button/main" in rig.git.branches
    created = rig.git_calls("create_branch")
    assert len(created) == 1
    assert created[0][1] == "feature/reset-button/main"
    assert created[0][2] == "main"


def test_start_commits_before_branching_so_the_branch_holds_the_active_item() -> None:
    rig = Rig()
    rig.cycle.start()
    order = [
        name for name, _ in rig.git.calls if name in ("commit_all", "create_branch")
    ]
    assert order == ["commit_all", "create_branch"]


def _refused_cases() -> list[tuple[str, Any]]:
    def dirty(rig: Rig) -> None:
        rig.git.clean = False

    def off_trunk(rig: Rig) -> None:
        rig.git.branch = "module/Counter"

    def not_accepted(rig: Rig) -> None:
        rig.store.status = sample_status()

    def adopting(rig: Rig) -> None:
        rig.store.status = replace(rig.store.status, adoption=Track(2, ("setup",)))

    def feature_active(rig: Rig) -> None:
        rig.store.status = _with_feature(rig.store.status, "other", 3)

    def branch_exists(rig: Rig) -> None:
        rig.git.branches.add("feature/reset-button/main")

    return [
        ("branch-exists", branch_exists),
        ("dirty", dirty),
        ("off-trunk", off_trunk),
        ("not-accepted", not_accepted),
        ("adoption", adopting),
        ("feature-active", feature_active),
    ]


@pytest.mark.parametrize(
    "setup", [c[1] for c in _refused_cases()], ids=[c[0] for c in _refused_cases()]
)
def test_start_is_refused_and_changes_nothing_when_a_precondition_fails(
    setup: Any,
) -> None:
    rig = Rig()
    setup(rig)
    before = rig.files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError):
        rig.cycle.start()
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []
    assert rig.git_calls("create_branch") == []
    assert rig.files.texts[LAYOUT.backlog_file] == before


def test_start_during_an_adoption_is_refused_with_a_message_about_after_it_finishes() -> (
    None
):
    rig = Rig()
    rig.store.status = replace(rig.store.status, adoption=Track(2, ("setup",)))
    with pytest.raises(BullError, match="after the adoption finishes"):
        rig.cycle.start()


def test_start_during_an_adoption_without_app_accepted_names_the_adoption_not_acceptance() -> (
    None
):
    rig = Rig(status=replace(sample_status(), adoption=Track(2, ("setup",))))
    assert "app-accepted" not in rig.store.status.app.checkpoints
    before = rig.files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError) as raised:
        rig.cycle.start()
    message = str(raised.value).lower()
    assert "adoption" in message
    assert "after the adoption finishes" in message
    assert "accepted" not in message
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []
    assert rig.git_calls("create_branch") == []
    assert rig.files.texts[LAYOUT.backlog_file] == before


def test_start_with_slug_is_refused_when_that_feature_branch_exists() -> None:
    rig = Rig()
    rig.git.branches.add("feature/dark-mode/main")
    with pytest.raises(BullError):
        rig.cycle.start("dark-mode")
    assert rig.states() == {"reset-button": "queued", "dark-mode": "queued"}
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []
    assert rig.git_calls("create_branch") == []


def test_start_is_refused_when_nothing_is_queued() -> None:
    rig = Rig([_raw("old", "dropped")])
    with pytest.raises(BullError):
        rig.cycle.start()
    assert rig.store_calls("start_feature") == []


def test_start_is_refused_for_an_unknown_slug() -> None:
    rig = Rig()
    with pytest.raises(BullError):
        rig.cycle.start("no-such-feature")
    assert rig.store_calls("start_feature") == []


def test_start_is_refused_for_a_slug_that_is_not_queued() -> None:
    rig = Rig([_raw("old", "dropped"), _raw("next")])
    with pytest.raises(BullError):
        rig.cycle.start("old")
    assert rig.states() == {"old": "dropped", "next": "queued"}


def _publish_trunk_backlog(rig: Rig, items: list[dict[str, Any]]) -> None:
    rig.git.files_at[("main", BACKLOG_PATH)] = json.dumps({"format": 1, "items": items})


# --- merge_queue --------------------------------------------------------------------------


def test_merge_queue_lists_accepted_items_in_file_order() -> None:
    rig = Rig()
    _publish_trunk_backlog(
        rig,
        [
            _raw("b", "accepted"),
            _raw("x", "queued"),
            _raw("a", "accepted"),
            _raw("m", "merged"),
            _raw("d", "dropped"),
        ],
    )
    assert [i.slug for i in rig.cycle.merge_queue()] == ["b", "a"]


def test_merge_queue_skips_accepted_items_that_have_the_accepted_tag() -> None:
    rig = Rig()
    _publish_trunk_backlog(rig, [_raw("old", "accepted"), _raw("new", "accepted")])
    rig.git.tag_names.append("feature/old/accepted")
    assert [i.slug for i in rig.cycle.merge_queue()] == ["new"]


def test_merge_queue_reads_the_trunk_backlog_with_git_show_not_the_local_file() -> None:
    rig = Rig([_raw("local-only", "accepted")])
    rig.on_feature_branch()
    _publish_trunk_backlog(rig, [_raw("on-trunk", "accepted")])
    assert [i.slug for i in rig.cycle.merge_queue()] == ["on-trunk"]
    assert (ROOT, "main", BACKLOG_PATH) in rig.git_calls("show_file")


def test_merge_queue_is_the_same_from_any_branch() -> None:
    rig = Rig()
    _publish_trunk_backlog(rig, [_raw("a", "accepted"), _raw("q")])
    on_trunk = rig.cycle.merge_queue()
    rig.on_feature_branch()
    assert rig.cycle.merge_queue() == on_trunk


def test_merge_queue_carries_the_from_of_an_item() -> None:
    rig = Rig()
    _publish_trunk_backlog(rig, [_queue_item("a"), _queue_item("b", base="a")])
    queue = rig.cycle.merge_queue()
    assert [(i.slug, i.base) for i in queue] == [("a", None), ("b", "a")]


def test_merge_queue_is_empty_when_nothing_is_accepted() -> None:
    rig = Rig()
    _publish_trunk_backlog(rig, [_raw("q")])
    assert rig.cycle.merge_queue() == []


def test_merge_queue_is_empty_when_the_trunk_has_no_backlog() -> None:
    assert Rig().cycle.merge_queue() == []


# --- start with a base --------------------------------------------------------------------


def _based_rig() -> Rig:
    rig = Rig([_raw("base-feat", "accepted"), _raw("child")])
    _publish_trunk_backlog(rig, rig.backlog())
    rig.git.branches.add("feature/base-feat/main")
    return rig


def test_start_with_base_records_from_and_activates_the_item() -> None:
    rig = _based_rig()
    item = rig.cycle.start("child", "base-feat")
    assert item.slug == "child"
    assert item.state is ItemState.ACTIVE
    assert item.base == "base-feat"
    stored = {i["slug"]: i for i in rig.backlog()}
    assert stored["child"]["state"] == "active"
    assert stored["child"]["from"] == "base-feat"
    assert stored["base-feat"]["state"] == "accepted"


def test_start_with_base_creates_the_branch_from_the_base_branch_and_switches() -> None:
    rig = _based_rig()
    rig.cycle.start("child", "base-feat")
    assert rig.git.branch == "feature/child/main"
    created = rig.git_calls("create_branch")
    assert len(created) == 1
    assert created[0][1] == "feature/child/main"
    assert created[0][2] == "feature/base-feat/main"


def test_start_with_base_commits_on_the_trunk_then_on_the_new_branch() -> None:
    rig = _based_rig()
    rig.cycle.start("child", "base-feat")
    assert rig.git.commit_log == [
        ("main", "chore: start feature child"),
        ("feature/child/main", "chore: start feature child from base-feat"),
    ]


def test_start_with_base_marks_the_feature_started_in_status() -> None:
    rig = _based_rig()
    rig.cycle.start("child", "base-feat")
    assert ("child",) in rig.store_calls("start_feature")
    assert rig.store.status.feature is not None
    assert rig.store.status.feature.slug == "child"


def _branch_hook(rig: Rig, hook: Any) -> None:
    original = rig.git.create_branch

    def create_branch(root: Any, name: str, start: str, switch: bool = True) -> None:
        original(root, name, start, switch)
        hook()

    rig.git.create_branch = create_branch  # type: ignore[method-assign]


def test_start_with_base_repeats_the_status_change_on_the_new_branch() -> None:
    rig = _based_rig()
    _branch_hook(rig, lambda: setattr(rig.store, "status", _accepted_app()))
    rig.cycle.start("child", "base-feat")
    assert rig.store_calls("start_feature") == [("child",), ("child",)]


def test_start_with_base_does_not_repeat_the_status_change_when_already_active() -> (
    None
):
    rig = _based_rig()
    rig.cycle.start("child", "base-feat")
    assert rig.store_calls("start_feature") == [("child",)]


def test_start_with_base_adds_the_item_to_the_new_branchs_backlog() -> None:
    rig = _based_rig()
    _branch_hook(rig, lambda: rig.set_backlog([_raw("base-feat", "accepted")]))
    rig.cycle.start("child", "base-feat")
    stored = {i["slug"]: i for i in rig.backlog()}
    assert stored["child"]["state"] == "active"
    assert stored["child"]["from"] == "base-feat"
    assert stored["base-feat"]["state"] == "accepted"


def test_start_with_base_takes_the_first_queued_item_when_no_slug() -> None:
    rig = _based_rig()
    assert rig.cycle.start(None, "base-feat").slug == "child"


@pytest.mark.parametrize("case", ["not-accepted", "no-branch", "tagged", "unknown"])
def test_start_with_a_base_outside_the_merge_queue_is_refused_before_any_write(
    case: str,
) -> None:
    rig = _based_rig()
    base = "base-feat"
    if case == "not-accepted":
        rig.set_backlog([_raw("base-feat", "queued"), _raw("child")])
        _publish_trunk_backlog(rig, rig.backlog())
    elif case == "no-branch":
        rig.git.branches.discard("feature/base-feat/main")
    elif case == "tagged":
        rig.git.tag_names.append("feature/base-feat/accepted")
    else:
        base = "ghost"
    before = rig.files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError) as caught:
        rig.cycle.start("child", base)
    assert f"{base} is not in the merge queue" in caught.value.message
    assert "bull queue" in caught.value.fix
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []
    assert rig.git_calls("create_branch") == []
    assert rig.files.texts[LAYOUT.backlog_file] == before


def test_start_with_base_keeps_the_other_refusals() -> None:
    rig = _based_rig()
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.cycle.start("child", "base-feat")
    assert rig.git_calls("commit_all") == []


def test_start_without_base_records_no_from() -> None:
    rig = Rig()
    item = rig.cycle.start()
    assert item.base is None
    assert all("from" not in i or i["from"] is None for i in rig.backlog())
    assert rig.git.commit_log == [("main", "chore: start feature reset-button")]


# --- plan --------------------------------------------------------------------------------


class ReplacingStore(MockStatusStore):
    """`init_modules(replace=True)` as the spec describes: unchanged units keep their progress,
    changed or new units start pending, modules not yet in status are appended."""

    def __init__(self, status: Status) -> None:
        super().__init__(status)
        self.refuse = False

    def init_modules(self, memo: Memo, replace: bool = False) -> Status:
        self.calls.append(("init_modules", (memo, replace)))
        if self.refuse:
            raise BullError("The memo has problems.", "Fix them first.")
        modules = list(self.status.modules)
        for entry in memo.modules:
            known = next((m for m in modules if m.name == entry.name), None)
            old = known.units if known is not None else ()
            units = tuple(
                old[n - 1]
                if n <= len(old) and old[n - 1].files == files
                else Unit(n, files, UnitKind.CODE, UnitState.PENDING, 1)
                for n, files in enumerate(entry.units, start=1)
            )
            if known is None:
                modules.append(
                    ModuleStatus(
                        entry.name,
                        entry.part or "app",
                        entry.depends,
                        ModuleState.PENDING,
                        units,
                        False,
                        None,
                    )
                )
            else:
                modules[modules.index(known)] = dataclass_replace(known, units=units)
        self.status = dataclass_replace(self.status, modules=tuple(modules))
        return self.status


def _entry(name: str, **fields: Any) -> ModuleEntry:
    base = sample_memo().modules[1]
    return replace(base, name=name, **fields)


def _planning_rig(*entries: ModuleEntry) -> Rig:
    rig = Rig(
        [_raw("reset-button", "active"), _raw("dark-mode")],
        _with_feature(_accepted_app(), "reset-button", 2),
    )
    rig.store = ReplacingStore(rig.store.status)
    rig.cycle = LiveFeatureCycle(
        LAYOUT, rig.files, rig.git, rig.memo, rig.store, rig.refs
    )
    rig.on_feature_branch()
    base = sample_memo()
    rig.memo.memo = replace(base, modules=(base.modules[0], *entries))
    return rig


def test_plan_reopens_a_module_with_changes_for_the_slug() -> None:
    counter = _entry(
        "Counter", changes={"reset-button": ("counter.fx",)}, units=(("counter.fx",),)
    )
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert rig.store_calls("reopen") == [("Counter", ("counter.fx",))]
    assert plan.reopened == {"Counter": (1,)}


def test_plan_reports_the_reopened_unit_numbers_of_the_changed_files() -> None:
    # In the status, Counter's unit 1 holds counter.fx and unit 2 holds cli.fx.
    counter = _entry("Counter", changes={"reset-button": ("cli.fx",)})
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert rig.store_calls("reopen") == [("Counter", ("cli.fx",))]
    assert plan.reopened == {"Counter": (2,)}


def test_plan_ignores_changes_marked_for_another_slug() -> None:
    counter = _entry("Counter", changes={"dark-mode": ("counter.fx",)})
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert rig.store_calls("reopen") == []
    assert plan.reopened == {}
    assert plan.skeleton_needed is False


def test_plan_runs_init_modules_with_replace_on_the_parsed_memo() -> None:
    rig = _planning_rig(_entry("Counter"))
    rig.cycle.plan()
    assert rig.store_calls("init_modules") == [(rig.memo.memo, True)]


def test_plan_does_not_use_add_modules_directly() -> None:
    rig = _planning_rig(_entry("Export", depends=("Store",), units=(("export.fx",),)))
    rig.cycle.plan()
    assert rig.store_calls("add_modules") == []


def test_plan_initialises_modules_before_reopening() -> None:
    counter = _entry("Counter", changes={"reset-button": ("counter.fx",)})
    rig = _planning_rig(counter)
    rig.cycle.plan()
    order = [n for n, _ in rig.store.calls if n in ("init_modules", "reopen")]
    assert order == ["init_modules", "reopen"]


def test_plan_adds_modules_not_yet_in_status() -> None:
    export = _entry("Export", depends=("Store",), units=(("export.fx",),))
    rig = _planning_rig(export)
    plan = rig.cycle.plan()
    assert plan.new_modules == ("Export",)
    assert "Export" in {m.name for m in rig.store.status.modules}


def test_plan_does_not_add_modules_already_in_status() -> None:
    counter = _entry("Counter", changes={"reset-button": ("counter.fx",)})
    rig = _planning_rig(counter)
    before = [m.name for m in rig.store.status.modules]
    plan = rig.cycle.plan()
    assert plan.new_modules == ()
    assert [m.name for m in rig.store.status.modules] == before


def test_plan_reopens_a_file_new_to_an_existing_module_placed_in_an_existing_group() -> (
    None
):
    # The memo puts new.fx in Counter's second group (unit 2), next to cli.fx.
    counter = _entry(
        "Counter",
        units=(("Contracts/counter.fx", "counter.fx"), ("cli.fx", "new.fx")),
        changes={"reset-button": ("new.fx",)},
    )
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert rig.store_calls("reopen") == [("Counter", ("new.fx",))]
    assert plan.reopened == {"Counter": (2,)}
    units = {
        u.number: u
        for u in next(m for m in rig.store.status.modules if m.name == "Counter").units
    }
    assert units[1].state is UnitState.TESTS  # unchanged unit keeps its progress
    assert units[2].files == ("cli.fx", "new.fx")
    assert units[2].state is UnitState.PENDING
    assert plan.new_modules == ()


def test_plan_reopens_a_file_new_to_an_existing_module_placed_in_a_new_group() -> None:
    counter = _entry(
        "Counter",
        units=(
            ("Contracts/counter.fx", "counter.fx"),
            ("cli.fx",),
            ("new.fx",),
        ),
        changes={"reset-button": ("new.fx",)},
    )
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert rig.store_calls("reopen") == [("Counter", ("new.fx",))]
    assert plan.reopened == {"Counter": (3,)}
    module = next(m for m in rig.store.status.modules if m.name == "Counter")
    assert [u.files for u in module.units][-1] == ("new.fx",)
    assert module.units[0].state is UnitState.TESTS


def test_plan_memo_problems_refused_by_init_modules_reopen_nothing() -> None:
    counter = _entry("Counter", changes={"reset-button": ("counter.fx",)})
    rig = _planning_rig(counter)
    assert isinstance(rig.store, ReplacingStore)
    rig.store.refuse = True
    before = rig.store.status
    with pytest.raises(BullError):
        rig.cycle.plan()
    assert rig.store_calls("reopen") == []
    assert rig.store.status == before


def test_plan_lists_modules_with_contract_changes_for_the_slug() -> None:
    counter = _entry(
        "Counter",
        changes={"reset-button": ("counter.fx",)},
        contract_changes={"reset-button": "add reset()"},
    )
    rig = _planning_rig(counter)
    plan = rig.cycle.plan()
    assert plan.contract_changes == ("Counter",)


def test_plan_skeleton_is_needed_when_a_contract_changes() -> None:
    counter = _entry(
        "Counter",
        changes={"reset-button": ("counter.fx",)},
        contract_changes={"reset-button": "add reset()"},
    )
    assert _planning_rig(counter).cycle.plan().skeleton_needed is True


def test_plan_skeleton_is_needed_when_a_module_is_new() -> None:
    export = _entry("Export", units=(("export.fx",),))
    assert _planning_rig(export).cycle.plan().skeleton_needed is True


def test_plan_skeleton_is_not_needed_for_changes_without_contract_or_new_modules() -> (
    None
):
    counter = _entry("Counter", changes={"reset-button": ("counter.fx",)})
    plan = _planning_rig(counter).cycle.plan()
    assert plan == FeaturePlan(
        reopened={"Counter": (1,)},
        new_modules=(),
        contract_changes=(),
        skeleton_needed=False,
    )


def test_plan_parses_the_memo_file_text() -> None:
    rig = _planning_rig(_entry("Counter"))
    rig.files.texts[LAYOUT.memo_file] = "# the memo text\n"
    rig.cycle.plan()
    assert ("parse", ("# the memo text\n",)) in rig.memo.calls


def test_plan_is_refused_off_the_feature_branch() -> None:
    rig = _planning_rig(_entry("Counter", changes={"reset-button": ("cli.fx",)}))
    rig.git.branch = "main"
    with pytest.raises(BullError):
        rig.cycle.plan()
    assert rig.store_calls("reopen") == []
    assert rig.store_calls("init_modules") == []


def test_plan_is_refused_when_no_feature_is_active() -> None:
    rig = _planning_rig(_entry("Counter"))
    rig.store.status = _accepted_app()
    with pytest.raises(BullError):
        rig.cycle.plan()


# --- accept ------------------------------------------------------------------------------


def _accepting_rig(stage: int = 6, *checkpoints: str) -> Rig:
    rig = Rig(
        [_raw("old", "accepted"), _raw("reset-button", "active"), _raw("dark-mode")],
        _with_feature(_accepted_app(), "reset-button", stage, *checkpoints),
    )
    rig.files.texts[LAYOUT.memo_file] = "# memo\n"
    rig.git.branches.add("main")
    rig.on_feature_branch()
    return rig


def test_accept_marks_the_item_accepted_and_ends_the_feature() -> None:
    rig = _accepting_rig(6, "outline-approved", "accepted")
    item = rig.cycle.accept()
    assert item.slug == "reset-button"
    assert item.state is ItemState.ACCEPTED
    assert rig.states() == {
        "old": "accepted",
        "reset-button": "accepted",
        "dark-mode": "queued",
    }
    assert rig.store_calls("end_feature") != []
    assert rig.store.status.feature is None


@pytest.mark.parametrize(
    ("stage", "checkpoints"),
    [
        (5, ("accepted",)),
        (6, ("outline-approved",)),
        (6, ()),
        (2, ()),
    ],
)
def test_accept_is_refused_unless_stage_6_with_accepted_recorded(
    stage: int, checkpoints: tuple[str, ...]
) -> None:
    rig = _accepting_rig(stage, *checkpoints)
    with pytest.raises(BullError):
        rig.cycle.accept()
    assert rig.states()["reset-button"] == "active"
    assert rig.store_calls("end_feature") == []
    assert rig.git_calls("commit_all") == []


def test_accept_is_refused_when_no_feature_is_active() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.store.status = _accepted_app()
    with pytest.raises(BullError):
        rig.cycle.accept()


def test_accept_is_refused_off_the_feature_branch() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.git.branch = "main"
    with pytest.raises(BullError):
        rig.cycle.accept()
    assert rig.states()["reset-button"] == "active"
    assert rig.store_calls("end_feature") == []
    assert rig.git_calls("commit_all") == []


def test_accept_is_refused_on_a_dirty_tree() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.cycle.accept()
    assert rig.states()["reset-button"] == "active"
    assert rig.store_calls("end_feature") == []
    assert rig.git_calls("commit_all") == []


def test_accept_commits_on_the_feature_branch_then_on_the_trunk() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.cycle.accept()
    assert rig.git.commit_log == [
        ("feature/reset-button/main", "docs: feature reset-button accepted"),
        ("main", "docs: feature reset-button queued for merge"),
    ]


def test_accept_ends_on_the_trunk() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.cycle.accept()
    assert rig.git.branch == "main"
    assert "main" in [args[1] for args in rig.git_calls("switch")]


def test_accept_places_the_item_after_the_trunks_last_accepted_item() -> None:
    rig = Rig(
        [
            _raw("old", "accepted"),
            _raw("reset-button", "active"),
            _raw("dark-mode"),
            _raw("later", "accepted"),
        ],
        _with_feature(_accepted_app(), "reset-button", 6, "accepted"),
    )
    rig.on_feature_branch()
    rig.cycle.accept()
    assert [i["slug"] for i in rig.backlog()] == [
        "old",
        "dark-mode",
        "later",
        "reset-button",
    ]
    assert rig.states()["reset-button"] == "accepted"


def _reaccept_rig(items: list[dict[str, Any]]) -> Rig:
    rig = Rig(items, _with_feature(_accepted_app(), "shout", 6, "accepted"))  # type: ignore[arg-type]
    rig.on_feature_branch("shout")
    return rig


def _slugs(rig: Rig) -> list[str]:
    return [i["slug"] for i in rig.backlog()]


def test_accept_places_a_reaccepted_feature_before_its_queued_dependent() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("farewell", "accepted", "shout"),
            _queue_item("shout", "active"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "shout", "farewell"]
    assert rig.states()["shout"] == "accepted"


def test_accept_places_the_feature_before_a_dependent_listed_ahead_of_it_at_the_front() -> (
    None
):
    rig = _reaccept_rig(
        [
            _queue_item("shout", "active"),
            _queue_item("farewell", "accepted", "shout"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["shout", "farewell"]


def test_accept_counts_a_dependent_built_through_another_queued_item() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("c", "accepted", "b"),
            _queue_item("b", "accepted", "shout"),
            _queue_item("shout", "active"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "shout", "c", "b"]


def test_accept_goes_before_the_earliest_of_several_dependents() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("d1", "accepted", "shout"),
            _queue_item("mid"),
            _queue_item("d2", "accepted", "shout"),
            _queue_item("shout", "active"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "shout", "d1", "mid", "d2"]


def test_accept_still_goes_after_the_last_accepted_item_with_no_dependent_queued() -> (
    None
):
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("shout", "active"),
            _queue_item("other", "accepted"),
            _queue_item("unrelated", "accepted", "old"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "other", "unrelated", "shout"]


def test_accept_ignores_a_dependent_that_has_the_accepted_tag() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("farewell", "accepted", "shout"),
            _queue_item("shout", "active"),
        ]
    )
    rig.git.tag_names.append("feature/farewell/accepted")
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "farewell", "shout"]


def test_accept_ignores_a_dependent_that_is_not_accepted_yet() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("farewell", "queued", "shout"),
            _queue_item("shout", "active"),
            _queue_item("other", "accepted"),
        ]
    )
    rig.cycle.accept()
    assert _slugs(rig) == ["old", "farewell", "other", "shout"]


def test_accept_keeps_the_feature_branchs_own_backlog_order() -> None:
    rig = _reaccept_rig(
        [
            _queue_item("old"),
            _queue_item("farewell", "accepted", "shout"),
            _queue_item("shout", "active"),
        ]
    )
    seen: list[list[str]] = []
    original = rig.git.commit_all

    def commit_all(root: Any, message: str) -> str | None:
        seen.append(_slugs(rig))
        return original(root, message)

    rig.git.commit_all = commit_all  # type: ignore[method-assign]
    rig.cycle.accept()
    assert seen[0] == ["old", "farewell", "shout"]
    assert seen[1] == ["old", "shout", "farewell"]


def test_accept_ends_the_feature_on_the_trunk_when_it_is_still_active_there() -> None:
    rig = _accepting_rig(6, "accepted")
    original = rig.git.switch

    def switch(root: Any, name: str) -> None:
        original(root, name)
        if name == "main":
            rig.store.status = _with_feature(
                _accepted_app(), "reset-button", 6, "accepted"
            )

    rig.git.switch = switch  # type: ignore[method-assign]
    rig.cycle.accept()
    assert rig.store_calls("end_feature") == [(), ()]
    assert rig.store.status.feature is None


def test_accept_ends_the_feature_once_when_the_trunk_has_no_active_feature() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.cycle.accept()
    assert len(rig.store_calls("end_feature")) == 1


def test_accept_runs_no_gates_and_merges_nothing() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.cycle.accept()
    for name in ("merge", "fast_forward", "tag", "create_branch"):
        assert rig.git_calls(name) == []


def test_accept_leaves_the_feature_branch_in_place() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.cycle.accept()
    assert "feature/reset-button/main" in rig.git.branches


# --- abandon -----------------------------------------------------------------------------


def _abandoning_rig(branch_items: list[dict[str, str]] | None = None) -> Rig:
    rig = Rig(
        [_raw("reset-button", "active"), _raw("dark-mode")],
        _with_feature(_accepted_app(), "reset-button", 3),
    )
    rig.git.branches.add("feature/reset-button/main")
    rig.git.branch = "main"
    if branch_items is not None:
        rig.git.files_at[("feature/reset-button/main", BACKLOG_PATH)] = json.dumps(
            {"format": 1, "items": branch_items}
        )
    return rig


def test_abandon_marks_the_item_abandoned_and_ends_the_feature() -> None:
    rig = _abandoning_rig()
    item = rig.cycle.abandon()
    assert item.slug == "reset-button"
    assert item.state is ItemState.ABANDONED
    assert rig.states() == {"reset-button": "abandoned", "dark-mode": "queued"}
    assert rig.store_calls("end_feature") == [()]


def test_abandon_adds_branch_items_missing_on_the_trunk_as_queued() -> None:
    branch = [
        _raw("reset-button", "active"),
        _raw("dark-mode"),
        _raw("export-csv"),
        _raw("sound", "queued"),
    ]
    rig = _abandoning_rig(branch)
    rig.cycle.abandon()
    assert rig.states() == {
        "reset-button": "abandoned",
        "dark-mode": "queued",
        "export-csv": "queued",
        "sound": "queued",
    }


def test_abandon_reads_the_branch_backlog_with_git_show() -> None:
    rig = _abandoning_rig([_raw("export-csv")])
    rig.cycle.abandon()
    assert (ROOT, "feature/reset-button/main", BACKLOG_PATH) in rig.git_calls(
        "show_file"
    )


def test_abandon_keeps_trunk_items_already_present_without_duplicating() -> None:
    rig = _abandoning_rig([_raw("reset-button", "active"), _raw("dark-mode")])
    rig.cycle.abandon()
    slugs = [i["slug"] for i in rig.backlog()]
    assert sorted(slugs) == ["dark-mode", "reset-button"]


def test_abandon_works_when_the_branch_has_no_backlog_file() -> None:
    rig = _abandoning_rig(None)
    rig.cycle.abandon()
    assert rig.states() == {"reset-button": "abandoned", "dark-mode": "queued"}


def test_abandon_leaves_the_branch_itself_alone() -> None:
    rig = _abandoning_rig([_raw("export-csv")])
    rig.cycle.abandon()
    assert "feature/reset-button/main" in rig.git.branches
    assert rig.git.branch == "main"


def test_abandon_is_refused_off_the_trunk() -> None:
    rig = _abandoning_rig([_raw("export-csv")])
    rig.on_feature_branch()
    with pytest.raises(BullError):
        rig.cycle.abandon()
    assert rig.states()["reset-button"] == "active"
    assert rig.store_calls("end_feature") == []


def test_abandon_is_refused_when_no_feature_is_active() -> None:
    rig = _abandoning_rig()
    rig.store.status = _accepted_app()
    with pytest.raises(BullError):
        rig.cycle.abandon()


# --- guards (coverage triage) -------------------------------------------------------------


def test_plan_without_a_memo_file_is_refused_and_changes_nothing() -> None:
    rig = _planning_rig(_entry("Counter", changes={"reset-button": ("cli.fx",)}))
    del rig.files.texts[LAYOUT.memo_file]
    with pytest.raises(BullError) as caught:
        rig.cycle.plan()
    assert (
        "write the memo first" in f"{caught.value.message} {caught.value.fix}".lower()
    )
    assert rig.store_calls("init_modules") == []
    assert rig.store_calls("reopen") == []


def test_accept_is_refused_when_the_active_slug_is_not_in_the_backlog() -> None:
    rig = _accepting_rig(6, "accepted")
    rig.set_backlog([_raw("dark-mode")])
    with pytest.raises(BullError):
        rig.cycle.accept()
    assert rig.store_calls("end_feature") == []
    assert rig.git_calls("commit_all") == []


def test_abandon_is_refused_when_the_active_slug_is_not_in_the_backlog() -> None:
    rig = _abandoning_rig()
    rig.set_backlog([_raw("dark-mode")])
    with pytest.raises(BullError):
        rig.cycle.abandon()
    assert rig.store_calls("end_feature") == []


def test_abandon_with_invalid_json_on_the_feature_branch_names_branch_and_path() -> (
    None
):
    rig = _abandoning_rig()
    rig.git.files_at[("feature/reset-button/main", BACKLOG_PATH)] = "{not json"
    with pytest.raises(
        FileFormatError, match=f"feature/reset-button/main:{BACKLOG_PATH}"
    ):
        rig.cycle.abandon()
    assert rig.store_calls("end_feature") == []


# --- tweaks (feature tweak-flow) ---------------------------------------------------------


def _tweak_raw(slug: str, state: str = "queued") -> dict[str, Any]:
    return {**_raw(slug, state), "tweak": True}


def _tweak_rig() -> Rig:
    return Rig([_tweak_raw("bolder-board"), _raw("dark-mode")])


def test_start_tweak_activates_the_tweak_item() -> None:
    rig = _tweak_rig()
    item = rig.cycle.start("bolder-board", None, True)
    assert item.slug == "bolder-board"
    assert item.state is ItemState.ACTIVE
    assert rig.states() == {"bolder-board": "active", "dark-mode": "queued"}


def test_start_tweak_calls_status_start_feature_with_tweak() -> None:
    rig = _tweak_rig()
    rig.cycle.start("bolder-board", None, True)
    assert rig.store_calls("start_feature") == [("bolder-board", True)]
    assert rig.store.status.feature is not None
    assert rig.store.status.feature.standalone_tweak is True


def test_start_tweak_commits_and_branches_like_an_ordinary_start() -> None:
    rig = _tweak_rig()
    rig.cycle.start("bolder-board", None, True)
    assert (ROOT, "chore: start feature bolder-board") in rig.git_calls("commit_all")
    assert rig.git.branch == "feature/bolder-board/main"
    created = rig.git_calls("create_branch")
    assert created[0][1:3] == ("feature/bolder-board/main", "main")


def test_start_tweak_keeps_the_ordinary_refusals() -> None:
    rig = _tweak_rig()
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.cycle.start("bolder-board", None, True)
    assert rig.store_calls("start_feature") == []


def test_start_tweak_of_an_item_that_is_not_a_tweak_is_refused() -> None:
    rig = _tweak_rig()
    with pytest.raises(BullError, match="dark-mode is not a tweak"):
        rig.cycle.start("dark-mode", None, True)
    assert rig.states() == {"bolder-board": "queued", "dark-mode": "queued"}
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []


def test_start_tweak_with_a_base_is_refused() -> None:
    rig = _tweak_rig()
    _publish_trunk_backlog(rig, [_raw("base-feat", "accepted")])
    rig.git.branches.add("feature/base-feat/main")
    with pytest.raises(BullError):
        rig.cycle.start("bolder-board", "base-feat", True)
    assert rig.store_calls("start_feature") == []
    assert rig.states()["bolder-board"] == "queued"


def test_start_of_a_tweak_item_without_tweak_is_refused() -> None:
    rig = _tweak_rig()
    with pytest.raises(
        BullError, match="bolder-board is a tweak: start it with `bull tweak start`"
    ):
        rig.cycle.start("bolder-board")
    assert rig.states() == {"bolder-board": "queued", "dark-mode": "queued"}
    assert rig.store_calls("start_feature") == []
    assert rig.git_calls("commit_all") == []


def test_start_without_slug_skips_queued_tweak_items() -> None:
    rig = _tweak_rig()
    item = rig.cycle.start()
    assert item.slug == "dark-mode"
    assert rig.states() == {"bolder-board": "queued", "dark-mode": "active"}
    assert rig.store_calls("start_feature") == [("dark-mode",)]


def test_start_without_slug_is_refused_when_only_tweak_items_are_queued() -> None:
    rig = Rig([_tweak_raw("bolder-board")])
    with pytest.raises(BullError):
        rig.cycle.start()
    assert rig.store_calls("start_feature") == []
