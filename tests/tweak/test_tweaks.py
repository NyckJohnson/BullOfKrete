"""Tests for `bull.Modules.tweak.tweaks` (`LiveTweaks`, feature tweak-flow).

The rig gives `LiveTweaks` the dependency mocks. The real `FeatureCycle.start` creates and
switches to the feature branch and starts the feature in the status; `FakeCycle` does the same
over the mocks. Look files that are written back go through `Files.write_atomic` (the in-memory
`MockFiles`); a look file that did not exist is deleted from the disk under the temporary app
folder. `current_text` reads either place.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.features.Contracts import BacklogItem, Idea, ItemState
from bull.Modules.features.mocks import (
    MockBacklog,
    MockFeatureCycle,
    MockIdeaReader,
    sample_item,
)
from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.foundation.mocks import MockFiles, sample_layout
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.parts.Contracts import Part
from bull.Modules.parts.mocks import MockParts
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.status.Contracts import (
    ActiveFeature,
    ModuleState,
    ModuleStatus,
    Status,
    StatusError,
    Track,
    Tweak,
    TweakRound,
    Unit,
    UnitKind,
    UnitState,
)
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_tweak
from bull.Modules.tweak.Contracts import TweakAccepted, TweakInfo
from bull.Modules.tweak.mocks import MockLookFiles

HEAD0 = "c0" * 20
FEATURE_HEAD = "fe" * 20  # the head once FeatureCycle.start has committed on the trunk
START = sample_tweak().start
ROUND2_BEFORE = sample_tweak().rounds[1].before

SRC = "src/app"
BOARD = f"{SRC}/Modules/display/Views/board.fx"
LEGEND = f"{SRC}/Modules/display/Views/legend.fx"
COUNTER_VIEW = f"{SRC}/Modules/counter/Views/main.fx"
COLORS = f"{SRC}/Assets/colors.fx"
OUTLINE = "docs/outline.md"
LOGIC = f"{SRC}/Modules/display/display.fx"

MEMO = """# Memo

## Modules

### display
- Purpose: shows things.
- Files: Contracts/__init__.py, display.fx | Views/board.fx, Views/legend.fx

### counter
- Purpose: counts.
- Files: counter.fx, Views/main.fx

## Other
text
"""

STORE_WRITES = {
    "set_rounds",
    "open_tweak",
    "close_tweak",
    "reopen",
    "set_stage",
    "checkpoint",
    "start_feature",
    "end_feature",
}


def _module(name: str, *units: tuple[str, ...]) -> ModuleStatus:
    return ModuleStatus(
        name=name,
        part="app",
        depends=(),
        state=ModuleState.DONE,
        units=tuple(
            Unit(n, files, UnitKind.CODE, UnitState.DONE, 1)
            for n, files in enumerate(units, start=1)
        ),
        reference_tests=False,
        scan=None,
    )


class FakeCycle(MockFeatureCycle):
    """The real cycle's visible effects: the feature branch exists and is current, the
    feature is active in the status."""

    def __init__(self, git: MockGit, store: MockStatusStore) -> None:
        super().__init__()
        self.git = git
        self.store = store
        self.error: BullError | None = None

    def start(
        self, slug: str | None = None, base: str | None = None, tweak: bool = False
    ) -> BacklogItem:
        item = super().start(slug, base, tweak)
        if self.error is not None:
            raise self.error
        assert slug is not None
        self.item = replace(item, slug=slug)
        branch = f"feature/{slug}/main"
        self.git.branches.add(branch)
        self.git.branch = branch
        self.git.heads["HEAD"] = (
            FEATURE_HEAD  # the real start commits (the feature's brief)
        )
        self.git.heads[branch] = FEATURE_HEAD
        self.store.start_feature(slug, tweak=tweak)
        return self.item


class Rig:
    def __init__(
        self,
        tmp_path: Path,
        *,
        slug: str = "bolder-board",
        feature: bool = True,
        standalone: bool = True,
        stage: int = 4,
        tweak_open: bool = True,
        accepted: bool = True,
        app_stage: int | None = None,
    ) -> None:
        from bull.Modules.tweak.tweaks import LiveTweaks

        self.slug = slug
        self.app: AppLayout = sample_layout(tmp_path)
        self.git = MockGit()
        self.git.heads["HEAD"] = HEAD0
        self.git.branch = f"feature/{slug}/main" if feature else "main"
        self.git.branches.add(self.git.branch)
        self.git.changed = [BOARD, LEGEND, OUTLINE]
        self.files = MockFiles()
        self.files.texts[self.app.memo_file] = MEMO
        checkpoints = ("outline-approved", "setup", "skeleton")
        app_cps = (*checkpoints, "ui-approved") + (
            ("app-accepted",) if accepted else ()
        )
        active = (
            ActiveFeature(slug, Track(stage, checkpoints), (), standalone)
            if feature
            else None
        )
        status = Status(
            format=1,
            app=Track(app_stage or (6 if accepted else 5), app_cps),
            modules=(
                _module(
                    "display",
                    ("Contracts/__init__.py", "display.fx"),
                    ("Views/board.fx", "Views/legend.fx"),
                ),
                _module("counter", ("counter.fx", "Views/main.fx")),
            ),
            pause=None,
            waiting=None,
            approvals=(),
            plan=None,
            feature=active,
            adoption=None,
            tweak=sample_tweak() if tweak_open else None,
        )
        self.store = MockStatusStore(status)
        self.refs = MockRefs(prefix=f"feature/{slug}/" if feature else "")
        self.backlog = MockBacklog()
        self.ideas = MockIdeaReader()
        self.cycle = FakeCycle(self.git, self.store)
        self.look = MockLookFiles()
        self.look.source_dir = SRC
        self.look.globs = ("Modules/*/Views/*.fx", "Assets/*.fx")
        self.parts = MockParts()
        self.parts.parts = [
            Part("app", "fixture", ".", tmp_path, Path(SRC), Path("tests"))
        ]
        self.settings = MockSettings()
        self.tweaks = LiveTweaks(
            self.app,
            self.git,
            self.files,
            self.store,
            self.refs,
            self.backlog,
            self.cycle,
            self.look,
            self.parts,
            self.settings,
            self.ideas,
        )

    def set_status(self, **changes: Any) -> None:
        self.store.status = replace(self.store.status, **changes)

    def write(self, rel: str, text: str) -> None:
        path = self.app.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def current_text(self, rel: str) -> str | None:
        path = self.app.root / rel
        if path in self.files.texts:
            return self.files.texts[path]
        return path.read_text(encoding="utf-8") if path.exists() else None

    def commits(self) -> list[str]:
        return [str(a[1]) for n, a in self.git.calls if n == "commit_all"]

    def backlog_writes(self) -> list[tuple[str, tuple[object, ...]]]:
        """Backlog calls except the read-only `items`."""
        return [c for c in self.backlog.calls if c[0] != "items"]

    def store_writes(self) -> list[str]:
        return [n for n, _ in self.store.calls if n in STORE_WRITES]

    def assert_untouched(self) -> None:
        """A refusal wrote nothing: no commit, no switch, no status change, no file."""
        git_writes = {"commit_all", "switch", "create_branch", "stage"}
        assert not [n for n, _ in self.git.calls if n in git_writes]
        assert self.store_writes() == []
        assert not [n for n, _ in self.files.calls if n == "write_atomic"]
        assert self.backlog_writes() == []
        assert self.cycle.calls == []


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def refused(rig: Rig, call: Any, *needles: str) -> BullError:
    with pytest.raises(BullError) as caught:
        call()
    for needle in needles:
        assert needle in caught.value.message
    rig.assert_untouched()
    return caught.value


# --- the common rules ------------------------------------------------------------------

COMMANDS = ["round", "undo", "restart", "accept", "discard"]


def _call(rig: Rig, name: str) -> Any:
    if name == "round":
        return lambda: rig.tweaks.round("x")
    return getattr(rig.tweaks, name)


@pytest.mark.parametrize("name", ["start", *COMMANDS])
def test_refuses_during_an_adoption(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path)
    rig.set_status(adoption=Track(1, ()))
    call = (lambda: rig.tweaks.start("T")) if name == "start" else _call(rig, name)
    refused(rig, call)


@pytest.mark.parametrize("name", COMMANDS)
def test_needs_open_rounds(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path, tweak_open=False)
    error = refused(rig, _call(rig, name), "no tweak rounds are open")
    assert "bull tweak start" in error.fix


@pytest.mark.parametrize("name", COMMANDS)
def test_needs_the_feature_branch(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path)
    rig.git.branch = "main"
    refused(rig, _call(rig, name), "switch to feature/bolder-board/main first")


# --- start: stand-alone ----------------------------------------------------------------


def _standalone_start_rig(tmp_path: Path) -> Rig:
    rig = Rig(tmp_path, feature=False, tweak_open=False)
    rig.git.branch = "main"
    real_add = rig.backlog.add

    def add(idea: Idea, top: bool = False, tweak: bool = False) -> Any:
        # like the real Backlog.add: the returned item carries the slug it chose, a
        # suffix when the base slug is taken by any item
        taken = {i.slug for i in rig.backlog.backlog}
        base = idea.title.lower().replace(" ", "-")
        slug, n = base, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        return replace(real_add(idea, top, tweak), slug=slug)

    rig.backlog.add = add  # type: ignore[method-assign]
    return rig


def test_standalone_start_adds_a_tweak_item_and_starts_it(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.tweaks.start("Bolder board")
    assert rig.backlog_writes() == [
        ("add", (Idea("Bolder board", "Stand-alone tweak."), False, True))
    ]
    assert rig.cycle.calls == [("start", ("bolder-board", None, True))]


def test_standalone_start_opens_the_rounds_at_the_head_and_commits(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    info = rig.tweaks.start("Bolder board")
    # the rounds' start is the head when they open: on the feature branch, after the
    # queue commit and FeatureCycle.start (not the head the trunk had before)
    assert ("open_tweak", (FEATURE_HEAD, "app")) in rig.store.calls
    assert ("open_tweak", (HEAD0, "app")) not in rig.store.calls
    assert rig.commits() == [
        "docs: queue feature bolder-board",
        "chore(bolder-board): tweak rounds open",
    ]
    assert info == TweakInfo("bolder-board", "app", True, FEATURE_HEAD, (), ())


def test_standalone_start_writes_in_order_add_commit_start_then_open(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    order: list[str] = []
    add, commit, start, open_tweak = (
        rig.backlog.add,
        rig.git.commit_all,
        rig.cycle.start,
        rig.store.open_tweak,
    )

    def logged_add(*args: Any, **kwargs: Any) -> Any:
        order.append("add")
        return add(*args, **kwargs)

    def logged_commit(root: Path, message: str) -> Any:
        order.append(f"commit: {message}")
        return commit(root, message)

    def logged_start(*args: Any, **kwargs: Any) -> Any:
        order.append("start")
        return start(*args, **kwargs)

    def logged_open(*args: Any, **kwargs: Any) -> Any:
        order.append("open_tweak")
        return open_tweak(*args, **kwargs)

    rig.backlog.add = logged_add  # type: ignore[method-assign]
    rig.git.commit_all = logged_commit  # type: ignore[method-assign]
    rig.cycle.start = logged_start  # type: ignore[method-assign]
    rig.store.open_tweak = logged_open  # type: ignore[method-assign]
    rig.tweaks.start("Bolder board")
    assert order == [
        "add",
        "commit: docs: queue feature bolder-board",
        "start",
        "open_tweak",
        "commit: chore(bolder-board): tweak rounds open",
    ]


def test_standalone_start_refuses_an_existing_feature_branch_before_any_write(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.git.branches.add("feature/bolder-board/main")
    rig.ideas.slug = lambda title, taken: "from-the-reader"  # type: ignore[method-assign]
    rig.git.branches.add("feature/from-the-reader/main")
    refused(rig, lambda: rig.tweaks.start("Bolder board"))


def test_standalone_start_uses_the_slug_the_backlog_add_returns(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.ideas.slug = lambda title, taken: "from-the-reader"  # type: ignore[method-assign]
    real_add = rig.backlog.add

    def add(idea: Idea, top: bool = False, tweak: bool = False) -> Any:
        return replace(real_add(idea, top, tweak), slug="from-the-backlog")

    rig.backlog.add = add  # type: ignore[method-assign]
    info = rig.tweaks.start("Bolder board")
    assert info.slug == "from-the-backlog"
    assert rig.cycle.calls == [("start", ("from-the-backlog", None, True))]
    assert rig.commits()[0] == "docs: queue feature from-the-backlog"
    assert rig.commits()[1] == "chore(from-the-backlog): tweak rounds open"
    assert rig.git.branch == "feature/from-the-backlog/main"


def test_standalone_start_computes_the_slug_over_every_backlog_slug(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    states = list(ItemState)
    rig.backlog.backlog = [
        replace(sample_item(f"item-{n}", f"Item {n}"), state=state)
        for n, state in enumerate(states)
    ]
    rig.tweaks.start("Bolder board")
    slug_calls = [a for n, a in rig.ideas.calls if n == "slug"]
    assert len(slug_calls) >= 1
    title, taken = slug_calls[0]
    assert title == "Bolder board"
    assert sorted(taken) == sorted(f"item-{n}" for n in range(len(states)))


def test_standalone_start_gets_a_suffix_when_the_base_slug_is_taken(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.backlog.backlog = [
        replace(sample_item("bolder-board", "Bolder board"), state=ItemState.DROPPED)
    ]
    rig.git.branches.add("feature/bolder-board/main")
    info = rig.tweaks.start("Bolder board")
    assert info.slug == "bolder-board-2"
    assert rig.cycle.calls == [("start", ("bolder-board-2", None, True))]
    assert rig.commits() == [
        "docs: queue feature bolder-board-2",
        "chore(bolder-board-2): tweak rounds open",
    ]
    assert rig.git.branch == "feature/bolder-board-2/main"


def test_standalone_start_refuses_when_the_suffixed_branch_exists(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.backlog.backlog = [sample_item("bolder-board", "Bolder board")]
    rig.git.branches.add("feature/bolder-board-2/main")
    refused(rig, lambda: rig.tweaks.start("Bolder board"))


def test_standalone_start_refuses_a_title_without_letters_or_digits(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    refused(
        rig,
        lambda: rig.tweaks.start("!!! ???"),
        "give the tweak a title with letters or digits",
    )


def test_standalone_start_refuses_without_a_title(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    refused(rig, rig.tweaks.start, "give a title for a stand-alone tweak")


def test_standalone_start_needs_the_trunk(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.git.branch = "other"
    rig.git.branches.add("other")
    refused(
        rig,
        lambda: rig.tweaks.start("Bolder board"),
        f"switch to {rig.refs.trunk()} first",
    )


def test_start_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.git.clean = False
    refused(rig, lambda: rig.tweaks.start("Bolder board"), "commit first")


def test_start_refuses_when_rounds_are_already_open(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    refused(
        rig,
        rig.tweaks.start,
        "tweak rounds are already open: accept or discard them first",
    )


def test_start_refuses_a_stack_without_look_files(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.look.globs = ()
    refused(
        rig,
        lambda: rig.tweaks.start("Bolder board"),
        "the fixture stack declares no look files (`tweak_glob`), so it can't be tweaked",
    )


def test_start_in_an_app_with_parts_needs_the_part(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.parts.parts.append(
        Part("web", "fixture", "web", tmp_path / "web", Path(SRC), Path("t"))
    )
    refused(
        rig,
        lambda: rig.tweaks.start("Bolder board"),
        "say which part: `--part <name>`",
    )


def test_start_with_an_unknown_part_names_the_known_parts(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.parts.parts.append(
        Part("web", "fixture", "web", tmp_path / "web", Path(SRC), Path("t"))
    )
    refused(rig, lambda: rig.tweaks.start("Bolder board", "ghost"), "no part named")
    with pytest.raises(BullError) as caught:
        rig.tweaks.start("Bolder board", "ghost")
    assert "app" in caught.value.message
    assert "web" in caught.value.message


def test_start_refuses_a_repository_with_no_commit(tmp_path: Path) -> None:
    rig = Rig(tmp_path, slug="login", standalone=False, tweak_open=False)
    del rig.git.heads["HEAD"]
    error = refused(rig, rig.tweaks.start, "the repository has no commit yet")
    assert "commit once" in error.fix


def test_start_with_a_part_opens_the_rounds_for_that_part(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.parts.parts.append(
        Part("web", "fixture", "web", tmp_path / "web", Path(SRC), Path("t"))
    )
    info = rig.tweaks.start("Bolder board", "web")
    assert info.part == "web"
    assert ("open_tweak", (FEATURE_HEAD, "web")) in rig.store.calls


def test_start_passes_on_a_refusal_of_the_feature_cycle(tmp_path: Path) -> None:
    rig = _standalone_start_rig(tmp_path)
    rig.cycle.error = BullError("the branch exists")
    with pytest.raises(BullError, match="the branch exists"):
        rig.tweaks.start("Bolder board")
    assert [n for n in rig.store_writes() if n == "open_tweak"] == []
    assert "chore(bolder-board): tweak rounds open" not in rig.commits()
    # the queued item's commit stays on the trunk: the refusal came after it
    assert rig.commits() == ["docs: queue feature bolder-board"]
    assert rig.git.branch == "main"


# --- start: inside a feature -----------------------------------------------------------


def _feature_start_rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path, slug="login", standalone=False, tweak_open=False)


def test_start_inside_a_feature_opens_the_rounds_and_commits(tmp_path: Path) -> None:
    rig = _feature_start_rig(tmp_path)
    info = rig.tweaks.start()
    assert ("open_tweak", (HEAD0, "app")) in rig.store.calls
    assert rig.commits() == ["chore(login): tweak rounds open"]
    assert info == TweakInfo("login", "app", False, HEAD0, (), ())
    assert rig.backlog.calls == []
    assert rig.cycle.calls == []


def test_start_inside_a_feature_refuses_a_title(tmp_path: Path) -> None:
    rig = _feature_start_rig(tmp_path)
    error = refused(
        rig, lambda: rig.tweaks.start("Bolder board"), "a feature is active (login)"
    )
    assert "bull tweak start" in error.message + error.fix


def test_start_inside_a_feature_needs_its_branch(tmp_path: Path) -> None:
    rig = _feature_start_rig(tmp_path)
    rig.git.branch = "main"
    refused(rig, rig.tweaks.start, "switch to feature/login/main first")


def test_start_inside_a_feature_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _feature_start_rig(tmp_path)
    rig.git.clean = False
    refused(rig, rig.tweaks.start, "commit first")


def test_start_inside_a_feature_passes_on_the_status_stage_refusal(
    tmp_path: Path,
) -> None:
    rig = _feature_start_rig(tmp_path)
    rig.store.error = StatusError("tweak rounds need stage 4")
    with pytest.raises(StatusError, match="stage 4"):
        rig.tweaks.start()
    assert rig.commits() == []


# --- round -----------------------------------------------------------------------------


def test_round_records_the_head_before_and_the_what(rig: Rig) -> None:
    rig.git.dirty = [BOARD]
    rig.tweaks.round("bold title")
    rounds = rig.store.status.tweak.rounds  # type: ignore[union-attr]
    assert rounds[-1] == TweakRound(HEAD0, "bold title")
    assert rounds[:-1] == sample_tweak().rounds
    assert (
        "set_rounds",
        ((*sample_tweak().rounds, TweakRound(HEAD0, "bold title")),),
    ) in rig.store.calls


def test_round_commits_with_the_what(rig: Rig) -> None:
    rig.git.dirty = [BOARD, LEGEND]
    rig.tweaks.round("bold title")
    assert rig.commits() == ["tweak(bolder-board): bold title"]


def test_round_trims_the_what(rig: Rig) -> None:
    rig.git.dirty = [BOARD]
    rig.tweaks.round("  bold title \n")
    assert rig.commits() == ["tweak(bolder-board): bold title"]
    assert rig.store.status.tweak.rounds[-1].what == "bold title"  # type: ignore[union-attr]


def test_round_returns_the_info_with_the_new_round_and_touched_files(rig: Rig) -> None:
    rig.git.dirty = [BOARD]
    info = rig.tweaks.round("bold title")
    assert len(info.rounds) == 3
    assert info.rounds[-1] == TweakRound(HEAD0, "bold title")
    assert info.touched == (BOARD, LEGEND)
    assert (info.slug, info.part, info.standalone, info.start) == (
        "bolder-board",
        "app",
        True,
        START,
    )


@pytest.mark.parametrize("what", ["", "   ", "\n\t"])
def test_round_refuses_an_empty_what(rig: Rig, what: str) -> None:
    rig.git.dirty = [BOARD]
    refused(rig, lambda: rig.tweaks.round(what), "say what the round changed")


def test_round_refuses_changes_outside_the_look_files(rig: Rig) -> None:
    rig.git.dirty = [BOARD, OUTLINE, f"{SRC}/Modules/display/display.fx"]
    refused(
        rig,
        lambda: rig.tweaks.round("bold title"),
        "a tweak round holds only view and style files",
        OUTLINE,
        f"{SRC}/Modules/display/display.fx",
    )


def test_round_refusal_for_other_files_hints_at_committing_or_a_feature(
    rig: Rig,
) -> None:
    rig.git.dirty = [BOARD, OUTLINE]
    error = refused(rig, lambda: rig.tweaks.round("bold title"))
    assert error.fix == (
        "commit memo or brief edits first; undo other changes, "
        "or make them in a feature (`bull feature add`)"
    )


def test_round_refusal_does_not_list_the_look_files(rig: Rig) -> None:
    rig.git.dirty = [BOARD, OUTLINE]
    with pytest.raises(BullError) as caught:
        rig.tweaks.round("bold title")
    assert BOARD not in caught.value.message


def test_round_refuses_when_nothing_changed(rig: Rig) -> None:
    rig.git.dirty = []
    refused(
        rig,
        lambda: rig.tweaks.round("bold title"),
        "nothing changed since the last round",
    )


# --- undo and restart --------------------------------------------------------------------


def _changed_rig(tmp_path: Path) -> Rig:
    """Two look files changed since the rounds opened: board existed before, legend is new."""
    rig = Rig(tmp_path)
    rig.git.changed = [BOARD, LEGEND, LOGIC]
    rig.write(BOARD, "new board")
    rig.write(LEGEND, "new legend")
    rig.write(LOGIC, "the logic")
    for before in (ROUND2_BEFORE, START):
        rig.git.files_at[(before, BOARD)] = f"board at {before[:4]}"
        rig.git.files_at[(before, LOGIC)] = "an old logic"
    return rig


def test_undo_puts_back_the_look_files_as_before_the_last_round(
    tmp_path: Path,
) -> None:
    rig = _changed_rig(tmp_path)
    rig.tweaks.undo()
    assert rig.current_text(BOARD) == f"board at {ROUND2_BEFORE[:4]}"
    assert (
        "show_file",
        (rig.app.root, ROUND2_BEFORE, BOARD),
    ) in rig.git.calls


def test_undo_deletes_a_look_file_that_did_not_exist_before(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.tweaks.undo()
    assert rig.current_text(LEGEND) is None
    assert not (rig.app.root / LEGEND).exists()


def test_undo_leaves_other_files_alone(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.tweaks.undo()
    assert rig.current_text(LOGIC) == "the logic"


def test_undo_drops_the_last_round_and_commits(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    info = rig.tweaks.undo()
    assert rig.store.status.tweak.rounds == sample_tweak().rounds[:1]  # type: ignore[union-attr]
    assert info.rounds == sample_tweak().rounds[:1]
    assert rig.commits() == ["tweak(bolder-board): undo wider margins"]


def test_undo_reads_the_changes_since_the_last_rounds_before(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.tweaks.undo()
    calls = [a for n, a in rig.git.calls if n == "changed_paths"]
    assert any(a[1] == ROUND2_BEFORE for a in calls)


def test_undo_refuses_when_there_is_no_round(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.set_status(tweak=Tweak(START, "app", ()))
    refused(rig, rig.tweaks.undo, "no round to undo")


def test_undo_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.git.clean = False
    refused(rig, rig.tweaks.undo, "commit the round with `bull tweak round` first")
    assert rig.current_text(BOARD) == "new board"


def test_restart_puts_back_the_look_files_as_when_the_rounds_opened(
    tmp_path: Path,
) -> None:
    rig = _changed_rig(tmp_path)
    rig.tweaks.restart()
    assert rig.current_text(BOARD) == f"board at {START[:4]}"
    assert rig.current_text(LEGEND) is None
    assert rig.current_text(LOGIC) == "the logic"
    assert ("show_file", (rig.app.root, START, BOARD)) in rig.git.calls


def test_restart_clears_every_round_and_commits(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    info = rig.tweaks.restart()
    assert rig.store.status.tweak.rounds == ()  # type: ignore[union-attr]
    assert info.rounds == ()
    assert info.start == START
    assert rig.commits() == ["tweak(bolder-board): start over"]


def test_restart_refuses_when_there_are_no_rounds(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.set_status(tweak=Tweak(START, "app", ()))
    refused(rig, rig.tweaks.restart, "nothing to start over")


def test_restart_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.git.clean = False
    refused(rig, rig.tweaks.restart, "commit the round with `bull tweak round` first")


# --- info ------------------------------------------------------------------------------


def test_info_gives_the_open_rounds(rig: Rig) -> None:
    rig.git.changed = [BOARD, LEGEND, OUTLINE, f"{SRC}/Modules/display/display.fx"]
    assert rig.tweaks.info() == TweakInfo(
        "bolder-board", "app", True, START, sample_tweak().rounds, (BOARD, LEGEND)
    )


def test_info_reads_the_changes_since_the_start(rig: Rig) -> None:
    rig.tweaks.info()
    calls = [a for n, a in rig.git.calls if n == "changed_paths"]
    assert any(a[1] == START for a in calls)


def test_info_standalone_follows_the_active_feature(tmp_path: Path) -> None:
    rig = Rig(tmp_path, standalone=False)
    info = rig.tweaks.info()
    assert info is not None
    assert info.standalone is False


def test_info_is_none_when_no_rounds_are_open(tmp_path: Path) -> None:
    assert Rig(tmp_path, tweak_open=False).tweaks.info() is None


def test_info_is_none_outside_a_feature_with_no_rounds_open(tmp_path: Path) -> None:
    rig = Rig(tmp_path, feature=False, tweak_open=False)
    assert rig.tweaks.info() is None


def test_info_writes_nothing(rig: Rig) -> None:
    rig.tweaks.info()
    rig.assert_untouched()


# --- touched and accept ------------------------------------------------------------------


def test_accept_reopens_the_units_holding_the_touched_files(rig: Rig) -> None:
    rig.git.changed = [BOARD, LEGEND, OUTLINE]
    done = rig.tweaks.accept()
    assert isinstance(done, TweakAccepted)
    assert done.slug == "bolder-board"
    assert done.touched == (BOARD, LEGEND)
    assert done.reopened == {"display": (2,)}
    assert done.outside_modules == ()
    reopens = [a for n, a in rig.store.calls if n == "reopen"]
    assert reopens == [("display", ("Views/board.fx", "Views/legend.fx"))]


def test_accept_reopens_each_module_with_its_own_files(rig: Rig) -> None:
    rig.git.changed = [BOARD, COUNTER_VIEW]
    done = rig.tweaks.accept()
    reopens = sorted(a for n, a in rig.store.calls if n == "reopen")
    assert reopens == [
        ("counter", ("Views/main.fx",)),
        ("display", ("Views/board.fx",)),
    ]
    assert done.reopened == {"counter": (1,), "display": (2,)}


def test_accept_reopens_every_unit_that_holds_a_touched_file(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.set_status(
        modules=(
            _module(
                "display", ("Views/board.fx",), ("Views/legend.fx",), ("display.fx",)
            ),
            _module("counter", ("counter.fx", "Views/main.fx")),
        )
    )
    rig.git.changed = [BOARD, LEGEND]
    done = rig.tweaks.accept()
    assert done.reopened == {"display": (1, 2)}


def test_accept_lists_touched_files_outside_the_modules(rig: Rig) -> None:
    rig.git.changed = [BOARD, COLORS]
    done = rig.tweaks.accept()
    assert done.outside_modules == (COLORS,)
    assert done.touched == (COLORS, BOARD)
    assert done.reopened == {"display": (2,)}
    reopens = [a for n, a in rig.store.calls if n == "reopen"]
    assert reopens == [("display", ("Views/board.fx",))]


def test_accept_of_only_outside_files_reopens_nothing(rig: Rig) -> None:
    rig.git.changed = [COLORS]
    done = rig.tweaks.accept()
    assert done.reopened == {}
    assert done.outside_modules == (COLORS,)
    assert [n for n, _ in rig.store.calls if n == "reopen"] == []
    assert ("close_tweak", ()) in rig.store.calls
    assert rig.commits() == ["docs(bolder-board): tweak accepted"]


def test_accept_writes_the_changes_line_into_the_memo(rig: Rig) -> None:
    rig.git.changed = [BOARD, LEGEND, COLORS]
    rig.tweaks.accept()
    memo = rig.files.texts[rig.app.memo_file]
    assert (
        "- Files: Contracts/__init__.py, display.fx | Views/board.fx, Views/legend.fx\n"
        "- Changes (bolder-board): Views/board.fx, Views/legend.fx\n"
    ) in memo
    assert (
        "### counter\n- Purpose: counts.\n- Files: counter.fx, Views/main.fx\n\n"
        in memo
    )
    assert "Changes (bolder-board)" not in memo.split("### counter")[1]


def test_accept_adds_to_an_existing_changes_line_of_the_slug(rig: Rig) -> None:
    rig.files.texts[rig.app.memo_file] = MEMO.replace(
        "- Files: Contracts/__init__.py, display.fx | Views/board.fx, Views/legend.fx\n",
        "- Files: Contracts/__init__.py, display.fx | Views/board.fx, Views/legend.fx\n"
        "- Changes (bolder-board): Views/board.fx\n",
    )
    rig.git.changed = [LEGEND, BOARD]
    rig.tweaks.accept()
    memo = rig.files.texts[rig.app.memo_file]
    assert memo.count("Changes (bolder-board)") == 1
    assert "- Changes (bolder-board): Views/board.fx, Views/legend.fx\n" in memo


def test_accept_closes_the_rounds_and_commits(rig: Rig) -> None:
    rig.git.changed = [BOARD]
    rig.tweaks.accept()
    assert ("close_tweak", ()) in rig.store.calls
    assert rig.store.status.tweak is None
    assert rig.commits() == ["docs(bolder-board): tweak accepted"]


def test_accept_of_a_standalone_tweak_approves_the_ui_and_goes_to_stage_5(
    rig: Rig,
) -> None:
    rig.git.changed = [BOARD]
    done = rig.tweaks.accept()
    assert ("checkpoint", ("ui-approved",)) in rig.store.calls
    assert ("set_stage", (5,)) in rig.store.calls
    assert done.stage == 5


def test_accept_inside_a_feature_at_stage_6_keeps_the_stage(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path, standalone=False, stage=6)
    rig.git.changed = [BOARD]
    done = rig.tweaks.accept()
    assert [n for n, _ in rig.store.calls if n in ("set_stage", "checkpoint")] == []
    assert [a for n, a in rig.store.calls if n == "reopen"] == [
        ("display", ("Views/board.fx",))
    ]
    assert done.stage == 6


def test_accept_inside_a_feature_at_stage_4_keeps_the_stage(tmp_path: Path) -> None:
    rig = Rig(tmp_path, standalone=False, stage=4)
    rig.git.changed = [BOARD]
    done = rig.tweaks.accept()
    assert [n for n, _ in rig.store.calls if n in ("set_stage", "checkpoint")] == []
    assert done.stage == 4
    assert rig.commits() == ["docs(bolder-board): tweak accepted"]


def test_accept_refuses_a_dirty_tree(rig: Rig) -> None:
    rig.git.changed = [BOARD]
    rig.git.clean = False
    refused(rig, rig.tweaks.accept, "commit the round with `bull tweak round` first")


def test_accept_refuses_when_nothing_is_touched(rig: Rig) -> None:
    rig.git.changed = [OUTLINE]
    error = refused(rig, rig.tweaks.accept, "nothing changed since the tweak started")
    assert "bull tweak discard" in error.message + error.fix


def test_accept_lists_a_look_file_directly_under_modules_as_outside(rig: Rig) -> None:
    shared = f"{SRC}/Modules/Shared.fx"
    rig.look.globs = ("Modules/*.fx",)
    rig.git.changed = [shared]
    done = rig.tweaks.accept()
    assert done.outside_modules == (shared,)
    assert done.touched == (shared,)
    assert done.reopened == {}
    assert [n for n, _ in rig.store.calls if n == "reopen"] == []


def test_accept_refuses_a_source_folder_outside_the_app(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.parts.parts = [
        Part("app", "fixture", ".", tmp_path, Path("../x"), Path("tests"))
    ]
    rig.git.changed = [BOARD]
    refused(rig, rig.tweaks.accept, "the app part's source folder is outside the app")


def test_accept_refuses_when_the_memo_cannot_be_read(rig: Rig) -> None:
    rig.git.changed = [BOARD]
    del rig.files.texts[rig.app.memo_file]
    error = refused(rig, rig.tweaks.accept, "is missing")
    assert str(rig.app.memo_file) in error.message
    assert "git" in error.fix


def test_accept_refuses_a_look_file_no_unit_holds(rig: Rig) -> None:
    new = f"{SRC}/Modules/display/Views/other.fx"
    memo_before = rig.files.texts[rig.app.memo_file]
    rig.git.changed = [BOARD, new]
    error = refused(rig, rig.tweaks.accept, new)
    text = error.message + error.fix
    assert "list it in a new unit of display in docs/outline.md" in text
    assert "bull feature plan" in text
    assert rig.files.texts[rig.app.memo_file] == memo_before


def test_accept_refuses_a_folder_that_is_not_a_module(rig: Rig) -> None:
    ghost = f"{SRC}/Modules/ghost/Views/a.fx"
    rig.git.changed = [BOARD, ghost]
    refused(rig, rig.tweaks.accept, ghost)


def test_accept_refusal_lists_every_unlisted_file(rig: Rig) -> None:
    one = f"{SRC}/Modules/display/Views/other.fx"
    two = f"{SRC}/Modules/ghost/Views/a.fx"
    rig.git.changed = [one, two, BOARD]
    refused(rig, rig.tweaks.accept, one, two)


# --- discard -----------------------------------------------------------------------------


def test_discard_inside_a_feature_puts_back_every_look_file_and_closes(
    tmp_path: Path,
) -> None:
    rig = _changed_rig(tmp_path)
    rig.set_status(feature=ActiveFeature("bolder-board", Track(4, ()), (), False))
    slug = rig.tweaks.discard()
    assert slug == "bolder-board"
    assert rig.current_text(BOARD) == f"board at {START[:4]}"
    assert rig.current_text(LEGEND) is None
    assert rig.current_text(LOGIC) == "the logic"
    assert rig.store.status.tweak is None
    assert rig.commits() == ["tweak(bolder-board): discard"]
    assert [n for n, _ in rig.git.calls if n == "switch"] == []
    assert rig.cycle.calls == []


def test_discard_of_a_standalone_tweak_abandons_the_feature_on_the_trunk(
    tmp_path: Path,
) -> None:
    rig = _changed_rig(tmp_path)
    slug = rig.tweaks.discard()
    assert slug == "bolder-board"
    assert rig.current_text(BOARD) == f"board at {START[:4]}"
    assert rig.current_text(LEGEND) is None
    assert rig.store.status.tweak is None
    assert rig.commits() == [
        "tweak(bolder-board): discard",
        "chore: abandon feature bolder-board",
    ]
    assert ("switch", (rig.app.root, "main")) in rig.git.calls
    assert rig.git.branch == "main"
    assert rig.cycle.calls == [("abandon", ())]
    steps = [n for n, _ in rig.git.calls if n in ("commit_all", "switch")]
    assert steps == ["commit_all", "switch", "commit_all"]
    assert rig.git.branches >= {"feature/bolder-board/main"}


def test_discard_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _changed_rig(tmp_path)
    rig.git.clean = False
    refused(rig, rig.tweaks.discard, "commit the round with `bull tweak round` first")
    assert rig.current_text(BOARD) == "new board"


# --- the first build (no feature, before app-accepted; widened 2026-12-03) -------------


def _first_build_rig(tmp_path: Path, *, stage: int = 4, tweak_open: bool = True) -> Rig:
    rig = Rig(
        tmp_path,
        feature=False,
        accepted=False,
        app_stage=stage,
        tweak_open=tweak_open,
    )
    rig.git.branch = "main"
    return rig


def test_first_build_start_opens_the_rounds_on_the_trunk_and_commits(
    tmp_path: Path,
) -> None:
    rig = _first_build_rig(tmp_path, tweak_open=False)
    info = rig.tweaks.start()
    assert ("open_tweak", (HEAD0, "app")) in rig.store.calls
    assert rig.commits() == ["chore: tweak rounds open"]
    assert info == TweakInfo(None, "app", False, HEAD0, (), ())
    assert rig.backlog.calls == []
    assert rig.cycle.calls == []


def test_first_build_start_refuses_a_title(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, tweak_open=False)
    error = refused(
        rig,
        lambda: rig.tweaks.start("Bolder board"),
        "a stand-alone tweak needs an accepted app",
    )
    assert "bull tweak start" in error.fix


def test_first_build_start_needs_the_trunk(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, tweak_open=False)
    rig.git.branch = "other"
    rig.git.branches.add("other")
    refused(rig, rig.tweaks.start, "switch to main first")


def test_first_build_start_refuses_a_dirty_tree(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, tweak_open=False)
    rig.git.clean = False
    refused(rig, rig.tweaks.start, "commit first")


def test_first_build_start_passes_on_the_status_stage_refusal(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, stage=5, tweak_open=False)
    rig.store.error = StatusError("tweak rounds need stage 4 or 6")
    with pytest.raises(StatusError, match="stage 4"):
        rig.tweaks.start()
    assert rig.commits() == []


def test_first_build_start_refuses_when_rounds_are_already_open(
    tmp_path: Path,
) -> None:
    rig = _first_build_rig(tmp_path)
    refused(rig, rig.tweaks.start, "tweak rounds are already open")


def test_after_acceptance_start_without_a_title_is_still_refused(
    tmp_path: Path,
) -> None:
    rig = _standalone_start_rig(tmp_path)
    refused(rig, rig.tweaks.start, "give a title for a stand-alone tweak")


@pytest.mark.parametrize("name", COMMANDS)
def test_first_build_commands_need_the_trunk(tmp_path: Path, name: str) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.branch = "other"
    rig.git.branches.add("other")
    refused(rig, _call(rig, name), "switch to main first")


@pytest.mark.parametrize("name", COMMANDS)
def test_first_build_commands_need_open_rounds(tmp_path: Path, name: str) -> None:
    rig = _first_build_rig(tmp_path, tweak_open=False)
    error = refused(rig, _call(rig, name), "no tweak rounds are open")
    assert "bull tweak start" in error.fix


def test_first_build_round_commits_without_a_slug(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.dirty = [BOARD]
    info = rig.tweaks.round("bold title")
    assert rig.commits() == ["tweak: bold title"]
    assert info.slug is None
    assert info.standalone is False


def test_first_build_undo_commits_without_a_slug(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.changed = [BOARD]
    rig.write(BOARD, "new board")
    rig.git.files_at[(ROUND2_BEFORE, BOARD)] = "old board"
    what = sample_tweak().rounds[-1].what
    info = rig.tweaks.undo()
    assert rig.commits() == [f"tweak: undo {what}"]
    assert info.slug is None


def test_first_build_restart_commits_without_a_slug(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.changed = [BOARD]
    rig.write(BOARD, "new board")
    rig.git.files_at[(START, BOARD)] = "old board"
    info = rig.tweaks.restart()
    assert rig.commits() == ["tweak: start over"]
    assert info.rounds == ()
    assert info.slug is None


def test_first_build_info_has_no_slug_and_is_not_standalone(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.changed = [BOARD, LEGEND, OUTLINE]
    assert rig.tweaks.info() == TweakInfo(
        None, "app", False, START, sample_tweak().rounds, (BOARD, LEGEND)
    )


def test_first_build_accept_reopens_units_and_leaves_the_memo_unchanged(
    tmp_path: Path,
) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.changed = [BOARD, LEGEND, OUTLINE]
    memo_before = rig.files.texts[rig.app.memo_file]
    done = rig.tweaks.accept()
    assert done.slug is None
    assert done.touched == (BOARD, LEGEND)
    assert done.reopened == {"display": (2,)}
    reopens = [a for n, a in rig.store.calls if n == "reopen"]
    assert reopens == [("display", ("Views/board.fx", "Views/legend.fx"))]
    assert rig.files.texts[rig.app.memo_file] == memo_before
    assert not [n for n, _ in rig.files.calls if n == "write_atomic"]
    assert ("close_tweak", ()) in rig.store.calls
    assert rig.commits() == ["chore: tweak accepted"]


def test_first_build_accept_at_stage_6_keeps_the_stage(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, stage=6)
    rig.git.changed = [BOARD]
    done = rig.tweaks.accept()
    assert [n for n, _ in rig.store.calls if n in ("set_stage", "checkpoint")] == []
    assert [a for n, a in rig.store.calls if n == "reopen"] == [
        ("display", ("Views/board.fx",))
    ]
    assert done.stage == 6


def test_first_build_accept_at_stage_4_keeps_the_stage(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path, stage=4)
    rig.git.changed = [BOARD]
    done = rig.tweaks.accept()
    assert [n for n, _ in rig.store.calls if n in ("set_stage", "checkpoint")] == []
    assert done.stage == 4


def test_first_build_accept_refusal_names_init_modules_replace(
    tmp_path: Path,
) -> None:
    rig = _first_build_rig(tmp_path)
    new = f"{SRC}/Modules/display/Views/other.fx"
    rig.git.changed = [BOARD, new]
    error = refused(rig, rig.tweaks.accept, new)
    text = error.message + error.fix
    assert "bull status init-modules --replace" in text
    assert "bull feature plan" not in text


def test_first_build_discard_reverts_and_returns_none(tmp_path: Path) -> None:
    rig = _first_build_rig(tmp_path)
    rig.git.changed = [BOARD, LEGEND, LOGIC]
    rig.write(BOARD, "new board")
    rig.write(LEGEND, "new legend")
    rig.git.files_at[(START, BOARD)] = "old board"
    assert rig.tweaks.discard() is None
    assert rig.current_text(BOARD) == "old board"
    assert rig.current_text(LEGEND) is None
    assert rig.store.status.tweak is None
    assert rig.commits() == ["tweak: discard"]
    assert [n for n, _ in rig.git.calls if n == "switch"] == []
    assert rig.cycle.calls == []


def test_info_is_none_with_open_rounds_after_acceptance_and_no_feature(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path, feature=False, accepted=True, tweak_open=True)
    rig.git.branch = "main"
    assert rig.store.status.tweak is not None
    assert rig.tweaks.info() is None
    rig.assert_untouched()
