"""Tests for `bull.Modules.features.cli` (`bull feature ...`).

Shapes chosen here (for the code-writer), following the decisions-log `cli.py` convention:
  - `register(commands, backlog, ideas, cycle)`: three zero-argument providers
    (`Callable[[], Backlog]`, `Callable[[], IdeaReader]`, `Callable[[], FeatureCycle]`), called
    only when a command that needs them runs. Adds a `feature` parser; every leaf sets
    `run(args, out) -> int`.
  - `feature add "<Title>: <desc>" [--top]` splits at the first colon (no colon: the whole text
    is the title, empty description) and calls `backlog.add(Idea(title, desc), top)`.
  - `feature import <file> [--section <heading>] [--dry-run]` reads the file, calls
    `ideas.read(text, section)`, then `backlog.import_ideas(ideas)`; prints the added titles.
    `--dry-run` prints the ideas that would be added (not already in the backlog by slug or
    case-insensitive title) and calls neither `add` nor `import_ideas`.
  - `feature list` prints one line per item in file order: position, slug, state, title. The
    position is the 1-based position among queued items (what `move` takes); `-` when not queued.
    `list --json` writes a list of objects with `position` (null when not queued), `slug`,
    `state` (state value string), `title`.
  - `move <slug> <pos>`, `drop <slug>` call the backlog; `start [<slug>]`, `plan`, `accept`,
    `abandon` call the cycle; each prints the slug (or plan summary) and returns 0.
  - Refusals are raised (`BullError`), never printed.
"""

from __future__ import annotations

import argparse
import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.features.Contracts import (
    FeaturePlan,
    Idea,
    ItemState,
    ParkResult,
    ResumeResult,
)
from bull.Modules.features.mocks import (
    MockBacklog,
    MockFeatureCycle,
    MockFeatureParker,
    MockFeatureResumer,
    MockIdeaReader,
    sample_item,
)
from bull.Modules.foundation.Contracts import BullError


class Rig:
    def __init__(self) -> None:
        self.backlog = MockBacklog()
        self.ideas = MockIdeaReader()
        self.cycle = MockFeatureCycle()
        self.resumer = MockFeatureResumer()
        self.parker = MockFeatureParker()
        self.provided: list[str] = []
        self.parked_slug: str | None = None
        self.parked_error: Exception | None = None
        # imported here so the file collects while `cli.py` is still a stub
        from bull.Modules.features.cli import register

        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        register(
            commands,
            lambda: self._note("backlog", self.backlog),
            lambda: self._note("ideas", self.ideas),
            lambda: self._note("cycle", self.cycle),
            # new keyword argument (feature reopen-finished-units)
            resumer=lambda: self._note("resumer", self.resumer),
            # new keyword argument (feature park-and-unpark)
            parker=lambda: self._note("parker", self.parker),
            # new keyword argument (feature park-and-unpark, hands-on)
            parked=self._parked,
        )

    def _parked(self) -> str | None:
        self.provided.append("parked")
        if self.parked_error is not None:
            raise self.parked_error
        return self.parked_slug

    def _note(self, name: str, value: Any) -> Any:
        self.provided.append(name)
        return value

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["feature", *argv])
        out = io.StringIO()
        code = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig()


def names(calls: list[tuple[str, tuple[object, ...]]]) -> list[str]:
    return [name for name, _ in calls]


# --- registration ------------------------------------------------------------------------


def test_register_does_not_call_any_provider(rig: Rig) -> None:
    rig.parser.parse_args(["feature", "list"])
    rig.parser.parse_args(["feature", "add", "A: b"])
    rig.parser.parse_args(["feature", "start"])
    rig.parser.parse_args(["feature", "plan"])
    assert rig.provided == []


# --- add ---------------------------------------------------------------------------------


def test_add_splits_title_and_description_at_the_first_colon(rig: Rig) -> None:
    code, text = rig.run("add", "Sound: Beep: loudly.")
    assert code == 0
    assert rig.backlog.calls == [("add", (Idea("Sound", "Beep: loudly."), False))]
    assert "sound" in text.lower()


def test_add_without_a_colon_uses_the_whole_text_as_the_title(rig: Rig) -> None:
    rig.run("add", "Sound effects")
    assert rig.backlog.calls == [("add", (Idea("Sound effects", ""), False))]


def test_add_top_puts_the_item_first(rig: Rig) -> None:
    rig.run("add", "Sound: A beep.", "--top")
    assert rig.backlog.calls == [("add", (Idea("Sound", "A beep."), True))]
    assert rig.backlog.backlog[0].title == "Sound"


# --- import ------------------------------------------------------------------------------


def _ideas_file(tmp_path: Path) -> Path:
    path = tmp_path / "ideas.md"
    path.write_text("## Reset button\nx\n## Export\ny\n", encoding="utf-8")
    return path


def test_import_reads_the_file_and_imports_the_ideas(rig: Rig, tmp_path: Path) -> None:
    path = _ideas_file(tmp_path)
    code, text = rig.run("import", str(path))
    assert code == 0
    assert rig.ideas.calls == [("read", (path.read_text(encoding="utf-8"), None))]
    assert names(rig.backlog.calls)[0] == "import_ideas"
    assert rig.backlog.calls[0][1] == (tuple(rig.ideas.ideas),)
    assert "Export" in text


def test_import_prints_only_the_ideas_that_were_added(rig: Rig, tmp_path: Path) -> None:
    _, text = rig.run("import", str(_ideas_file(tmp_path)))
    # MockBacklog already holds "Reset button" and "Dark mode"
    assert "Export" in text
    assert "Dark mode" not in text


def test_import_section_is_passed_to_the_reader(rig: Rig, tmp_path: Path) -> None:
    path = _ideas_file(tmp_path)
    rig.run("import", str(path), "--section", "Later features")
    assert rig.ideas.calls == [
        ("read", (path.read_text(encoding="utf-8"), "Later features"))
    ]


def test_import_dry_run_lists_new_ideas_without_writing(
    rig: Rig, tmp_path: Path
) -> None:
    code, text = rig.run("import", str(_ideas_file(tmp_path)), "--dry-run")
    assert code == 0
    assert "Export" in text
    assert "Dark mode" not in text
    assert "import_ideas" not in names(rig.backlog.calls)
    assert "add" not in names(rig.backlog.calls)


def test_import_dry_run_skips_titles_already_queued_ignoring_case(
    rig: Rig, tmp_path: Path
) -> None:
    rig.ideas.ideas = [Idea("RESET BUTTON", "dup"), Idea("Sound", "new")]
    _, text = rig.run("import", str(_ideas_file(tmp_path)), "--dry-run")
    assert "Sound" in text
    assert "RESET BUTTON" not in text


def test_import_of_a_missing_file_is_refused(rig: Rig, tmp_path: Path) -> None:
    with pytest.raises(BullError):
        rig.run("import", str(tmp_path / "missing.md"))
    assert rig.backlog.calls == []


def test_import_with_nothing_found_adds_nothing(rig: Rig, tmp_path: Path) -> None:
    rig.ideas.ideas = []
    code, _ = rig.run("import", str(_ideas_file(tmp_path)))
    assert code == 0
    assert rig.backlog.backlog and len(rig.backlog.backlog) == 2


# --- list --------------------------------------------------------------------------------


def test_list_shows_position_slug_state_and_title(rig: Rig) -> None:
    code, text = rig.run("list")
    assert code == 0
    lines = [line for line in text.splitlines() if line.strip()]
    first = next(line for line in lines if "reset-button" in line)
    second = next(line for line in lines if "dark-mode" in line)
    assert "1" in first and "queued" in first and "Reset button" in first
    assert "2" in second and "queued" in second and "Dark mode" in second
    assert lines.index(first) < lines.index(second)


def test_list_json_writes_only_the_items_as_json(rig: Rig) -> None:
    code, text = rig.run("list", "--json")
    assert code == 0
    data = json.loads(text)
    assert [d["slug"] for d in data] == ["reset-button", "dark-mode"]
    assert [d["title"] for d in data] == ["Reset button", "Dark mode"]
    assert [d["state"] for d in data] == ["queued", "queued"]


def _with_dropped_first(rig: Rig) -> None:
    rig.backlog.backlog = [
        replace(sample_item("old-idea", "Old idea"), state=ItemState.DROPPED),
        sample_item("reset-button", "Reset button"),
        replace(sample_item("shipped", "Shipped"), state=ItemState.ACCEPTED),
        sample_item("dark-mode", "Dark mode"),
    ]


def test_list_numbers_queued_items_only_and_marks_others_with_a_dash(rig: Rig) -> None:
    _with_dropped_first(rig)
    _, text = rig.run("list")
    lines = {
        slug: next(line for line in text.splitlines() if slug in line)
        for slug in ("old-idea", "reset-button", "shipped", "dark-mode")
    }
    assert lines["old-idea"].split()[0] == "-"
    assert lines["shipped"].split()[0] == "-"
    assert lines["reset-button"].split()[0] == "1"
    assert lines["dark-mode"].split()[0] == "2"
    order = [text.index(slug) for slug in lines]
    assert order == sorted(order)


def test_list_json_carries_position_null_when_not_queued(rig: Rig) -> None:
    _with_dropped_first(rig)
    _, text = rig.run("list", "--json")
    data = json.loads(text)
    assert [d["slug"] for d in data] == [
        "old-idea",
        "reset-button",
        "shipped",
        "dark-mode",
    ]
    assert [d["position"] for d in data] == [None, 1, None, 2]
    assert [d["state"] for d in data] == ["dropped", "queued", "accepted", "queued"]
    assert [d["title"] for d in data] == [
        "Old idea",
        "Reset button",
        "Shipped",
        "Dark mode",
    ]


def test_list_json_positions_of_queued_items_are_one_based(rig: Rig) -> None:
    _, text = rig.run("list", "--json")
    assert [d["position"] for d in json.loads(text)] == [1, 2]


def test_list_of_an_empty_backlog_succeeds(rig: Rig) -> None:
    rig.backlog.backlog = []
    code, text = rig.run("list")
    assert code == 0
    assert "reset-button" not in text
    _, as_json = rig.run("list", "--json")
    assert json.loads(as_json) == []


# --- move and drop -----------------------------------------------------------------------


def test_move_passes_slug_and_position(rig: Rig) -> None:
    code, _ = rig.run("move", "dark-mode", "1")
    assert code == 0
    assert rig.backlog.calls == [("move", ("dark-mode", 1))]


def test_move_rejects_a_non_numeric_position(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.run("move", "dark-mode", "first")


def test_drop_passes_the_slug(rig: Rig) -> None:
    code, _ = rig.run("drop", "dark-mode")
    assert code == 0
    assert rig.backlog.calls == [("drop", ("dark-mode",))]


def test_backlog_refusals_are_raised_not_printed(rig: Rig) -> None:
    def refuse(slug: str) -> None:
        raise BullError("No queued feature.", "Run `bull feature list`.")

    rig.backlog.drop = refuse  # type: ignore[method-assign]
    with pytest.raises(BullError):
        rig.run("drop", "nope")


# --- cycle commands ----------------------------------------------------------------------


def test_start_without_slug_starts_the_first_queued(rig: Rig) -> None:
    code, text = rig.run("start")
    assert code == 0
    assert rig.cycle.calls == [("start", (None,))]
    assert "reset-button" in text


def test_start_with_slug_passes_it_on(rig: Rig) -> None:
    rig.run("start", "dark-mode")
    assert rig.cycle.calls == [("start", ("dark-mode",))]


def test_start_from_passes_the_queued_slug_as_the_base(rig: Rig) -> None:
    code, text = rig.run("start", "dark-mode", "--from", "reset-button")
    assert code == 0
    assert rig.cycle.calls == [("start", ("dark-mode", "reset-button"))]
    assert "dark-mode" in text


def test_start_from_without_a_slug_uses_the_first_queued(rig: Rig) -> None:
    rig.run("start", "--from", "reset-button")
    assert rig.cycle.calls == [("start", (None, "reset-button"))]


def test_plan_calls_the_cycle_and_reports_the_plan(rig: Rig) -> None:
    code, text = rig.run("plan")
    assert code == 0
    assert rig.cycle.calls == [("plan", ())]
    assert "Counter" in text


def test_accept_calls_the_cycle(rig: Rig) -> None:
    code, text = rig.run("accept")
    assert code == 0
    assert rig.cycle.calls[0] == ("accept", ())
    assert "reset-button" in text


def test_accept_reports_the_merge_queue_position_and_the_command_to_merge(
    rig: Rig,
) -> None:
    _, text = rig.run("accept")
    assert (
        "reset-button is in the merge queue at position 1; "
        "run `bull queue run reset-button` to merge it now"
    ) in text


def test_accept_reports_a_later_position_for_a_later_queue_entry(rig: Rig) -> None:
    rig.cycle.item = sample_item("dark-mode", "Dark mode")
    _, text = rig.run("accept")
    assert (
        "dark-mode is in the merge queue at position 2; "
        "run `bull queue run dark-mode` to merge it now"
    ) in text


def test_abandon_calls_the_cycle(rig: Rig) -> None:
    code, text = rig.run("abandon")
    assert code == 0
    assert rig.cycle.calls == [("abandon", ())]
    assert "reset-button" in text


def test_cycle_refusals_are_raised_not_printed(rig: Rig) -> None:
    def refuse(slug: str | None = None) -> Any:
        raise BullError("Not on a clean trunk.", "Commit or stash first.")

    rig.cycle.start = refuse  # type: ignore[method-assign]
    with pytest.raises(BullError):
        rig.run("start")


def test_import_of_an_unreadable_file_is_refused_naming_the_path(
    rig: Rig, tmp_path: Path
) -> None:
    path = tmp_path / "ideas.md"
    path.write_bytes(b"## Idea\n\xff\xfe\x80 not utf-8\n")
    with pytest.raises(BullError) as caught:
        rig.run("import", str(path))
    assert str(path) in caught.value.message
    assert rig.backlog.calls == []


# --- plan output -------------------------------------------------------------------------


def _plan_lines(rig: Rig, plan: FeaturePlan) -> list[str]:
    rig.cycle.feature_plan = plan
    _, text = rig.run("plan")
    return [line for line in text.splitlines() if line.strip()]


def test_plan_output_has_one_reopened_line_per_module_and_skeleton_line_last(
    rig: Rig,
) -> None:
    lines = _plan_lines(
        rig,
        FeaturePlan(
            reopened={"Counter": (1,), "Export": (2,)},
            new_modules=(),
            contract_changes=(),
            skeleton_needed=False,
        ),
    )
    assert any(line.startswith("Reopened Counter: unit 1") for line in lines)
    assert any(line.startswith("Reopened Export: unit 2") for line in lines)
    assert lines[-1] == "Skeleton needed: no"
    assert "Nothing to reopen or add." not in lines


def test_plan_output_lists_new_modules_when_there_are_some(rig: Rig) -> None:
    lines = _plan_lines(
        rig,
        FeaturePlan(
            reopened={},
            new_modules=("Export",),
            contract_changes=(),
            skeleton_needed=True,
        ),
    )
    assert any(line.startswith("New modules:") and "Export" in line for line in lines)
    assert not any(line.startswith("Contract changes:") for line in lines)
    assert "Nothing to reopen or add." not in lines
    assert lines[-1] == "Skeleton needed: yes"


def test_plan_output_lists_contract_changes_when_there_are_some(rig: Rig) -> None:
    lines = _plan_lines(
        rig,
        FeaturePlan(
            reopened={},
            new_modules=(),
            contract_changes=("Counter",),
            skeleton_needed=True,
        ),
    )
    assert any(
        line.startswith("Contract changes:") and "Counter" in line for line in lines
    )
    assert not any(line.startswith("New modules:") for line in lines)
    assert lines[-1] == "Skeleton needed: yes"


def test_plan_output_says_nothing_to_reopen_when_everything_is_empty(rig: Rig) -> None:
    lines = _plan_lines(
        rig,
        FeaturePlan(
            reopened={},
            new_modules=(),
            contract_changes=(),
            skeleton_needed=False,
        ),
    )
    assert lines == ["Nothing to reopen or add.", "Skeleton needed: no"]


# --- list: merged items and from (merge queue) -------------------------------------------


def _with_merged_and_based(rig: Rig) -> None:
    rig.backlog.backlog = [
        replace(sample_item("landed", "Landed"), state=ItemState.MERGED),
        sample_item("reset-button", "Reset button"),
        replace(sample_item("child", "Child"), base="landed"),
    ]


def test_list_shows_merged_items_with_a_dash_position(rig: Rig) -> None:
    _with_merged_and_based(rig)
    _, text = rig.run("list")
    landed = next(line for line in text.splitlines() if "landed" in line)
    assert landed.split()[0] == "-"
    assert "merged" in landed
    first = next(line for line in text.splitlines() if "reset-button" in line)
    assert first.split()[0] == "1"


def test_list_json_has_null_position_for_merged_items(rig: Rig) -> None:
    _with_merged_and_based(rig)
    data = json.loads(rig.run("list", "--json")[1])
    assert data[0]["state"] == "merged"
    assert data[0]["position"] is None
    assert [d["position"] for d in data[1:]] == [1, 2]


def test_list_json_adds_from_null_when_not_set_and_the_base_when_set(rig: Rig) -> None:
    _with_merged_and_based(rig)
    data = json.loads(rig.run("list", "--json")[1])
    assert [d["from"] for d in data] == [None, None, "landed"]
    assert all("from" in d for d in data)


# --- list: tweak items (feature tweak-flow) ----------------------------------------------


def _with_tweak(rig: Rig) -> None:
    rig.backlog.backlog = [
        replace(
            sample_item("bolder-board", "Bolder board"),
            state=ItemState.ACTIVE,
            tweak=True,
        ),
        sample_item("reset-button", "Reset button"),
    ]


def test_list_shows_tweak_after_the_state_of_a_tweak_item(rig: Rig) -> None:
    _with_tweak(rig)
    _, text = rig.run("list")
    tweak_line = next(line for line in text.splitlines() if "bolder-board" in line)
    assert "active tweak" in tweak_line
    assert tweak_line.index("active") < tweak_line.index("tweak ")


def test_list_does_not_show_tweak_for_an_ordinary_item(rig: Rig) -> None:
    _with_tweak(rig)
    _, text = rig.run("list")
    other = next(line for line in text.splitlines() if "reset-button" in line)
    assert "tweak" not in other


def test_list_json_adds_tweak_true_for_a_tweak_and_false_for_others(rig: Rig) -> None:
    _with_tweak(rig)
    data = json.loads(rig.run("list", "--json")[1])
    assert [d["tweak"] for d in data] == [True, False]
    assert all(isinstance(d["tweak"], bool) for d in data)


# --- resume (feature reopen-finished-units) -----------------------------------------------


def test_resume_calls_the_resumer_and_prints_the_stage_and_branch(rig: Rig) -> None:
    rig.resumer.result = ResumeResult(
        slug="dark-mode", branch="feature/dark-mode/main", stage=6, conflicts=()
    )
    code, text = rig.run("resume", "dark-mode")
    assert code == 0
    assert rig.resumer.calls == [("resume", ("dark-mode",))]
    assert "resumed dark-mode at stage 6 on feature/dark-mode/main" in text
    assert rig.provided == ["resumer"]


def test_resume_with_conflicts_lists_them_and_exits_1(rig: Rig) -> None:
    rig.resumer.result = ResumeResult(
        slug="dark-mode",
        branch="feature/dark-mode/main",
        stage=5,
        conflicts=("src/a.py", "docs/outline.md"),
    )
    code, text = rig.run("resume", "dark-mode")
    assert code == 1
    assert "src/a.py" in text
    assert "docs/outline.md" in text
    assert "resolve these through their modules, then commit the merge" in text


def test_resume_refusals_are_raised_not_printed(rig: Rig) -> None:
    rig.resumer.error = BullError("No feature branch.", "Check the slug.")
    with pytest.raises(BullError):
        rig.run("resume", "dark-mode")


def test_resume_without_a_slug_is_a_usage_error(rig: Rig) -> None:
    with pytest.raises(SystemExit):
        rig.parser.parse_args(["feature", "resume"])
    assert rig.resumer.calls == []


def test_other_commands_never_call_the_resumer(rig: Rig) -> None:
    rig.run("list")
    rig.run("abandon")
    rig.run("plan")
    assert "resumer" not in rig.provided
    assert rig.resumer.calls == []


# --- park and unpark (feature park-and-unpark) -----------------------------------------


def test_park_calls_the_parker_and_prints_the_stash(rig: Rig) -> None:
    code, text = rig.run("park")
    assert code == 0
    assert rig.parker.calls == [("park", ())]
    assert (
        "parked dark-mode from feature/dark-mode/module/Counter "
        "(stash `bull park dark-mode`): `bull feature unpark` brings it back"
    ) in text
    assert rig.provided == ["parker"]


def test_park_with_nothing_stashed_says_so(rig: Rig) -> None:
    rig.parker.result = ParkResult(
        slug="dark-mode",
        branch="feature/dark-mode/main",
        stage=3,
        stash=None,
    )
    code, text = rig.run("park")
    assert code == 0
    assert (
        "parked dark-mode from feature/dark-mode/main (nothing to stash): "
        "`bull feature unpark` brings it back"
    ) in text


def test_unpark_calls_the_parker_with_the_stash_and_prints_branch_and_stage(
    rig: Rig,
) -> None:
    code, text = rig.run("unpark")
    assert code == 0
    assert rig.parker.calls == [("unpark", (False,))]
    assert "unparked dark-mode: on feature/dark-mode/module/Counter at stage 5" in text
    assert rig.provided == ["parker"]


def test_unpark_no_stash_passes_without_stash(rig: Rig) -> None:
    code, text = rig.run("unpark", "--no-stash")
    assert code == 0
    assert rig.parker.calls == [("unpark", (True,))]
    assert "unparked dark-mode: on feature/dark-mode/module/Counter at stage 5" in text


def test_unpark_prints_the_result_stage(rig: Rig) -> None:
    rig.parker.result = ParkResult(
        slug="big-font", branch="feature/big-font/main", stage=2, stash=None
    )
    _, text = rig.run("unpark")
    assert "unparked big-font: on feature/big-font/main at stage 2" in text


def test_park_refusals_are_raised_not_printed(rig: Rig) -> None:
    rig.parker.error = BullError("dark-mode is already parked.", "Unpark it first.")
    with pytest.raises(BullError):
        rig.run("park")


def test_unpark_refusals_are_raised_not_printed(rig: Rig) -> None:
    rig.parker.error = BullError("no feature is parked", "Nothing to do.")
    with pytest.raises(BullError):
        rig.run("unpark")
    with pytest.raises(BullError):
        rig.run("unpark", "--no-stash")


def test_other_commands_never_call_the_parker(rig: Rig) -> None:
    rig.run("list")
    rig.run("abandon")
    rig.run("plan")
    assert "parker" not in rig.provided
    assert rig.parker.calls == []


# --- list: the parked feature (feature park-and-unpark, hands-on) -------------------------


def _with_parked(rig: Rig, slug: str = "reset-button") -> None:
    rig.backlog.backlog = [
        replace(sample_item("reset-button", "Reset button"), state=ItemState.ACTIVE),
        sample_item("dark-mode", "Dark mode"),
    ]
    rig.parked_slug = slug


def test_list_marks_the_parked_feature_as_active_parked(rig: Rig) -> None:
    _with_parked(rig)
    _, text = rig.run("list")
    line = next(line for line in text.splitlines() if "reset-button" in line)
    assert "active (parked)" in line


def test_list_leaves_other_items_unchanged_when_one_is_parked(rig: Rig) -> None:
    _with_parked(rig)
    _, text = rig.run("list")
    other = next(line for line in text.splitlines() if "dark-mode" in line)
    assert "queued" in other
    assert "parked" not in other


def test_list_with_no_parked_feature_changes_nothing(rig: Rig) -> None:
    _with_parked(rig)
    rig.parked_slug = None
    _, text = rig.run("list")
    assert "parked" not in text
    assert "active" in next(
        line for line in text.splitlines() if "reset-button" in line
    )


def test_list_json_carries_parked_true_for_the_parked_item_only(rig: Rig) -> None:
    _with_parked(rig)
    data = json.loads(rig.run("list", "--json")[1])
    assert {d["slug"]: d["parked"] for d in data} == {
        "reset-button": True,
        "dark-mode": False,
    }
    assert all(isinstance(d["parked"], bool) for d in data)


def test_list_json_parked_is_false_for_all_when_nothing_is_parked(rig: Rig) -> None:
    _with_parked(rig)
    rig.parked_slug = None
    data = json.loads(rig.run("list", "--json")[1])
    assert [d["parked"] for d in data] == [False, False]


def test_list_json_state_stays_the_plain_state_value_for_the_parked_item(
    rig: Rig,
) -> None:
    _with_parked(rig)
    data = json.loads(rig.run("list", "--json")[1])
    assert next(d for d in data if d["slug"] == "reset-button")["state"] == "active"


def test_the_parked_provider_is_called_when_list_runs(rig: Rig) -> None:
    rig.run("list")
    assert "parked" in rig.provided


def test_other_commands_never_call_the_parked_provider(rig: Rig) -> None:
    rig.parked_error = RuntimeError("no status here")
    rig.run("add", "A thing: with text")
    rig.run("plan")
    rig.run("abandon")
    assert "parked" not in rig.provided
