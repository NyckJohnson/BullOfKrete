"""Tests for `bull.Modules.mergequeue.cli` (`bull queue ...`), feature merge-queue-and-night-run.

Shapes chosen here (for the code-writer), following the features cli convention:
  - `register(commands, queue)`: `queue` is a zero-argument provider of a `MergeQueue`, called
    only when a command runs. Adds a `queue` parser (bare `queue` lists); every leaf sets
    `run(args, out) -> int`.
  - Listing prints one line per entry: position, slug, `from` (or `-`), title, whitespace
    separated. `--json` writes `{"entries": [{position, slug, title, branch, from}]}`.
  - `run --json` writes `{"results": [{slug, outcome, queue_branch, sha, detail}]}`.
  - Refusals are raised (`BullError`), never printed.
"""

from __future__ import annotations

import argparse
import io
import json
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    Outcome,
    QueueEntry,
    QueueRun,
)
from bull.Modules.mergequeue.mocks import MockMergeQueue, sample_run


class Rig:
    def __init__(self) -> None:
        self.queue = MockMergeQueue()
        self.provided = 0
        # imported here so the file collects while `cli.py` is still a stub
        from bull.Modules.mergequeue.cli import register

        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        register(commands, self._provide)

    def _provide(self) -> MockMergeQueue:
        self.provided += 1
        return self.queue

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["queue", *argv])
        out = io.StringIO()
        code: Any = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig()


def names(rig: Rig) -> list[str]:
    return [n for n, _ in rig.queue.calls]


def test_register_does_not_call_the_provider(rig: Rig) -> None:
    for argv in (["queue"], ["queue", "move", "a", "1"], ["queue", "run"]):
        rig.parser.parse_args(argv)
    assert rig.provided == 0


# --- list ----------------------------------------------------------------------------------


def test_bare_queue_lists_position_slug_from_and_title(rig: Rig) -> None:
    code, text = rig.run()
    assert code == 0
    rows = [line.split() for line in text.strip().splitlines()]
    assert rows == [
        ["1", "reset-button", "-", "Reset", "button"],
        ["2", "dark-mode", "-", "Dark", "mode"],
        ["3", "export-csv", "dark-mode", "Export", "to", "CSV"],
    ]


def test_empty_queue_says_so(rig: Rig) -> None:
    rig.queue.queue = []
    code, text = rig.run()
    assert code == 0
    assert text.strip() == "The merge queue is empty."


def test_list_json_has_entries_with_from(rig: Rig) -> None:
    code, text = rig.run("--json")
    assert code == 0
    assert json.loads(text) == {
        "entries": [
            {
                "position": 1,
                "slug": "reset-button",
                "title": "Reset button",
                "branch": "feature/reset-button/main",
                "from": None,
            },
            {
                "position": 2,
                "slug": "dark-mode",
                "title": "Dark mode",
                "branch": "feature/dark-mode/main",
                "from": None,
            },
            {
                "position": 3,
                "slug": "export-csv",
                "title": "Export to CSV",
                "branch": "feature/export-csv/main",
                "from": "dark-mode",
            },
        ]
    }


def test_list_json_of_an_empty_queue_has_no_entries(rig: Rig) -> None:
    rig.queue.queue = []
    _, text = rig.run("--json")
    assert json.loads(text) == {"entries": []}


# --- move / remove -------------------------------------------------------------------------


def test_move_passes_the_slug_and_position_as_a_number(rig: Rig) -> None:
    code, text = rig.run("move", "export-csv", "1")
    assert code == 0
    assert rig.queue.calls[0] == ("move", ("export-csv", 1))
    assert "export-csv" in text


def test_remove_prints_the_features_now_held(rig: Rig) -> None:
    code, text = rig.run("remove", "dark-mode")
    assert code == 0
    assert rig.queue.calls == [("remove", ("dark-mode",))]
    assert "dark-mode" in text
    assert "export-csv" in text
    assert "held" in text.lower()


def test_remove_with_no_dependents_prints_no_held_list(rig: Rig) -> None:
    rig.queue.removed_held = []
    code, text = rig.run("remove", "reset-button")
    assert code == 0
    assert "reset-button" in text
    assert "held" not in text.lower()


def test_move_refusal_is_raised_not_printed(rig: Rig) -> None:
    rig.queue.errors["move"] = BullError("ghost is not in the merge queue")
    with pytest.raises(BullError):
        rig.run("move", "ghost", "1")


def entry(position: int, slug: str, base: str | None = None) -> QueueEntry:
    return QueueEntry(position, slug, slug, f"feature/{slug}/main", base)


def test_move_prints_no_warning_when_every_base_still_runs_first(rig: Rig) -> None:
    _, text = rig.run("move", "reset-button", "3")
    assert "still runs after" not in text


def test_move_warns_about_a_feature_listed_before_its_base(rig: Rig) -> None:
    rig.queue.queue = [
        entry(1, "export-csv", "dark-mode"),
        entry(2, "dark-mode"),
        entry(3, "reset-button"),
    ]
    code, text = rig.run("move", "export-csv", "1")
    assert code == 0
    assert ("entries", ()) in rig.queue.calls
    assert "export-csv still runs after its base dark-mode" in text
    assert text.count("still runs after") == 1


def test_move_warns_once_for_each_feature_listed_before_its_base(rig: Rig) -> None:
    rig.queue.queue = [
        entry(1, "b", "a"),
        entry(2, "c", "a"),
        entry(3, "a"),
    ]
    _, text = rig.run("move", "a", "3")
    assert "b still runs after its base a" in text
    assert "c still runs after its base a" in text


def test_move_does_not_warn_when_the_base_is_no_longer_in_the_queue(rig: Rig) -> None:
    rig.queue.queue = [entry(1, "export-csv", "merged-long-ago"), entry(2, "other")]
    _, text = rig.run("move", "export-csv", "1")
    assert "still runs after" not in text


def test_remove_prints_how_to_bring_the_feature_back(rig: Rig) -> None:
    _, text = rig.run("remove", "dark-mode")
    assert "bring it back with `bull queue fix dark-mode`" in text


def test_remove_with_no_dependents_still_prints_the_bring_back_hint(rig: Rig) -> None:
    rig.queue.removed_held = []
    _, text = rig.run("remove", "reset-button")
    assert "bring it back with `bull queue fix reset-button`" in text


# --- fix -----------------------------------------------------------------------------------


def test_fix_prints_what_it_did_and_exits_zero_when_clean(rig: Rig) -> None:
    code, text = rig.run("fix", "dark-mode")
    assert code == 0
    assert rig.queue.calls == [("fix", ("dark-mode",))]
    assert "dark-mode" in text


def test_fix_with_conflicts_lists_them_and_exits_one(rig: Rig) -> None:
    rig.queue.fix_result = FixResult(
        "dark-mode", "feature/dark-mode/main", ("src/a.py", "docs/outline.md § Intro")
    )
    code, text = rig.run("fix", "dark-mode")
    assert code == 1
    assert "src/a.py" in text
    assert "docs/outline.md § Intro" in text
    assert "resolve these through their modules, then commit the merge" in text


# --- run -----------------------------------------------------------------------------------


def test_run_prints_the_rendered_run_and_exits_one_when_something_failed(
    rig: Rig,
) -> None:
    code, text = rig.run("run")
    assert code == 1
    assert text == rig.queue.rendered
    assert rig.queue.calls == [("run", (None,)), ("render", (sample_run(),))]


def test_run_with_a_slug_passes_it_on(rig: Rig) -> None:
    rig.run("run", "dark-mode")
    assert rig.queue.calls[0] == ("run", ("dark-mode",))


def test_run_exits_zero_when_every_entry_merged(rig: Rig) -> None:
    rig.queue.queue_run = QueueRun(
        (EntryResult("a", Outcome.MERGED, "queue/x/a", "1" * 40, ()),)
    )
    code, _ = rig.run("run")
    assert code == 0


def test_run_exits_zero_when_nothing_was_queued(rig: Rig) -> None:
    rig.queue.queue_run = QueueRun(())
    rig.queue.rendered = "The merge queue is empty.\n"
    code, text = rig.run("run")
    assert code == 0
    assert text == "The merge queue is empty.\n"


@pytest.mark.parametrize("outcome", [Outcome.FAILED, Outcome.CONFLICT, Outcome.HELD])
def test_run_exits_one_for_each_kind_of_not_merged_entry(
    rig: Rig, outcome: Outcome
) -> None:
    rig.queue.queue_run = QueueRun((EntryResult("a", outcome, None, None, ("x",)),))
    code, _ = rig.run("run")
    assert code == 1


def test_run_json_lists_each_result(rig: Rig) -> None:
    code, text = rig.run("run", "--json")
    assert code == 1
    data = json.loads(text)
    assert [r["slug"] for r in data["results"]] == [
        "reset-button",
        "dark-mode",
        "export-csv",
    ]
    assert data["results"][0] == {
        "slug": "reset-button",
        "outcome": "merged",
        "queue_branch": "queue/2026-11-30/reset-button",
        "sha": "8d41c07b2e9f3a6c5d1e4b7a0f2c9e8d6b3a1f05",
        "detail": [],
    }
    assert data["results"][1]["outcome"] == "failed"
    assert data["results"][1]["sha"] is None
    assert data["results"][1]["detail"] == [
        "test: tests/theme/test_palette.py::test_contrast"
    ]
    assert data["results"][2]["queue_branch"] is None
    assert data["results"][2]["outcome"] == "held"


def test_run_refusal_is_raised_not_printed(rig: Rig) -> None:
    rig.queue.errors["run"] = BullError("The tree has uncommitted changes.")
    with pytest.raises(BullError):
        rig.run("run")
