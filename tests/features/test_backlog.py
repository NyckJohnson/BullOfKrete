"""Tests for `bull.Modules.features.backlog`: the queue in `.bull/backlog.json`.

Assumed constructor (the stub has none): `LiveBacklog(app, files, clock, ideas)` with
`app: AppLayout`, `files: Files`, `clock: Clock`, `ideas: IdeaReader` (used for slugs).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from bull.Modules.features.backlog import LiveBacklog
from bull.Modules.features.Contracts import BacklogItem, Idea, ItemState
from bull.Modules.features.mocks import MockIdeaReader
from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.foundation.mocks import (
    SAMPLE_TIME,
    MockClock,
    MockFiles,
    sample_layout,
)

LAYOUT = sample_layout()


def _make(
    existing: Sequence[dict[str, Any]] | None = None,
) -> tuple[LiveBacklog, MockFiles, MockClock]:
    files = MockFiles()
    clock = MockClock()
    if existing is not None:
        files.texts[LAYOUT.backlog_file] = (
            json.dumps({"format": 1, "items": list(existing)}, indent=2) + "\n"
        )
    return LiveBacklog(LAYOUT, files, clock, MockIdeaReader()), files, clock


def _raw(slug: str, state: str = "queued", title: str | None = None) -> dict[str, Any]:
    return {
        "slug": slug,
        "title": title or slug.replace("-", " ").capitalize(),
        "description": f"about {slug}",
        "state": state,
        "added": "2026-11-07T12:00:00Z",
        "brief": f"docs/features/{slug}.md",
    }


def _saved(files: MockFiles) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(files.texts[LAYOUT.backlog_file])
    return data


def _slugs(backlog: LiveBacklog) -> list[str]:
    return [i.slug for i in backlog.items()]


def _queued(backlog: LiveBacklog) -> list[str]:
    return [i.slug for i in backlog.items() if i.state is ItemState.QUEUED]


# items / file format


def test_items_is_empty_when_no_backlog_file_exists() -> None:
    backlog, _, _ = _make()
    assert backlog.items() == []


def test_items_reads_backlog_json_in_queue_order() -> None:
    backlog, _, _ = _make([_raw("b"), _raw("a", "accepted")])
    items = backlog.items()
    assert [i.slug for i in items] == ["b", "a"]
    assert items[0] == BacklogItem(
        slug="b",
        title="B",
        description="about b",
        state=ItemState.QUEUED,
        added=SAMPLE_TIME,
        brief="docs/features/b.md",
    )
    assert items[1].state is ItemState.ACCEPTED


def test_items_parses_every_state_value() -> None:
    states = ["queued", "active", "accepted", "abandoned", "dropped"]
    backlog, _, _ = _make([_raw(f"s{n}", s) for n, s in enumerate(states)])
    assert [i.state for i in backlog.items()] == [
        ItemState.QUEUED,
        ItemState.ACTIVE,
        ItemState.ACCEPTED,
        ItemState.ABANDONED,
        ItemState.DROPPED,
    ]


def test_add_writes_backlog_json_with_format_and_item_fields() -> None:
    backlog, files, _ = _make()
    backlog.add(Idea("Reset button", "Sets the counter to zero."))
    assert _saved(files) == {
        "format": 1,
        "items": [
            {
                "slug": "reset-button",
                "title": "Reset button",
                "description": "Sets the counter to zero.",
                "state": "queued",
                "added": "2026-11-07T12:00:00Z",
                "brief": "docs/features/reset-button.md",
            }
        ],
    }


def test_backlog_file_is_indented_sorted_and_ends_with_newline() -> None:
    backlog, files, _ = _make()
    backlog.add(Idea("Reset button", "zero"))
    text = files.texts[LAYOUT.backlog_file]
    assert text.endswith("\n")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


def test_added_items_survive_a_round_trip_through_the_file() -> None:
    backlog, files, clock = _make()
    added = backlog.add(Idea("Reset button", "zero"))
    other = LiveBacklog(LAYOUT, files, clock, MockIdeaReader())
    assert other.items() == [added]


# add


def test_add_returns_queued_item_stamped_with_clock_time() -> None:
    backlog, _, _ = _make()
    item = backlog.add(Idea("Reset button", "Sets the counter to zero."))
    assert item == BacklogItem(
        slug="reset-button",
        title="Reset button",
        description="Sets the counter to zero.",
        state=ItemState.QUEUED,
        added=SAMPLE_TIME,
        brief="docs/features/reset-button.md",
    )


def test_add_appends_at_the_end_by_default() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b")])
    backlog.add(Idea("Cee", ""))
    assert _slugs(backlog) == ["a", "b", "cee"]


def test_add_with_top_queues_first() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b")])
    backlog.add(Idea("Cee", ""), top=True)
    assert _slugs(backlog) == ["cee", "a", "b"]


def test_add_with_taken_slug_gets_numeric_suffix() -> None:
    backlog, _, _ = _make([_raw("export")])
    first = backlog.add(Idea("Export", "csv"))
    second = backlog.add(Idea("Export", "json"))
    assert first.slug == "export-2"
    assert second.slug == "export-3"


def test_add_counts_dropped_items_as_taken_slugs() -> None:
    backlog, _, _ = _make([_raw("export", "dropped")])
    assert backlog.add(Idea("Export", "")).slug == "export-2"


def test_add_writes_the_brief_file() -> None:
    backlog, files, _ = _make()
    backlog.add(Idea("Reset button", "zero"))
    text = files.texts[LAYOUT.features_dir / "reset-button.md"]
    assert text.startswith("# Reset button")
    for heading in ("## Idea", "## Discussion notes", "## Agreed scope"):
        assert heading in text


def test_add_queues_the_item_and_writes_its_brief_while_an_adoption_is_in_progress() -> (
    None
):
    # The backlog never consults status, so an adoption in progress cannot stop add.
    backlog, files, _ = _make([_raw("a")])
    item = backlog.add(Idea("Reset button", "zero"))
    assert item.state is ItemState.QUEUED
    assert _queued(backlog) == ["a", "reset-button"]
    assert (LAYOUT.features_dir / "reset-button.md") in files.texts


# import_ideas


def test_import_adds_all_new_ideas_in_order_and_returns_them() -> None:
    backlog, _, _ = _make([_raw("a")])
    added = backlog.import_ideas([Idea("Bee", "b"), Idea("Cee", "c")])
    assert [i.slug for i in added] == ["bee", "cee"]
    assert _slugs(backlog) == ["a", "bee", "cee"]
    assert all(i.state is ItemState.QUEUED for i in added)


def test_import_skips_idea_whose_slug_is_already_in_backlog() -> None:
    backlog, _, _ = _make([_raw("reset-button", title="Reset button")])
    added = backlog.import_ideas([Idea("Reset-Button!", "x"), Idea("Dark mode", "y")])
    assert [i.slug for i in added] == ["dark-mode"]
    assert _slugs(backlog) == ["reset-button", "dark-mode"]


def test_import_skips_idea_whose_title_matches_case_insensitively() -> None:
    backlog, _, _ = _make([_raw("rb", title="Reset Button")])
    added = backlog.import_ideas([Idea("reset button", "again")])
    assert added == []
    assert _slugs(backlog) == ["rb"]


def test_import_skips_ideas_matching_dropped_or_accepted_items() -> None:
    backlog, _, _ = _make([_raw("old-one", "dropped"), _raw("done-one", "accepted")])
    assert backlog.import_ideas([Idea("Old one", ""), Idea("Done one", "")]) == []


def test_import_of_nothing_returns_empty_and_changes_nothing() -> None:
    backlog, _, _ = _make([_raw("a")])
    assert backlog.import_ideas([]) == []
    assert _slugs(backlog) == ["a"]


def test_import_writes_a_brief_for_each_added_idea_only() -> None:
    backlog, files, _ = _make([_raw("a")])
    backlog.import_ideas([Idea("A", ""), Idea("Bee", "b")])
    assert (LAYOUT.features_dir / "bee.md") in files.texts
    assert (LAYOUT.features_dir / "a.md") not in files.texts


# move


def test_move_to_position_1_puts_item_first() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    backlog.move("c", 1)
    assert _queued(backlog) == ["c", "a", "b"]


def test_move_to_last_position_puts_item_last() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    backlog.move("a", 3)
    assert _queued(backlog) == ["b", "c", "a"]


def test_move_to_middle_position() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    backlog.move("a", 2)
    assert _queued(backlog) == ["b", "a", "c"]


def test_move_positions_count_only_queued_items() -> None:
    backlog, _, _ = _make(
        [_raw("a"), _raw("x", "accepted"), _raw("b"), _raw("y", "dropped"), _raw("c")]
    )
    backlog.move("c", 2)
    assert _queued(backlog) == ["a", "c", "b"]


def test_move_leaves_non_queued_items_in_the_file() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("x", "accepted"), _raw("b")])
    backlog.move("b", 1)
    assert sorted(_slugs(backlog)) == ["a", "b", "x"]
    assert {i.slug: i.state for i in backlog.items()}["x"] is ItemState.ACCEPTED


def test_move_is_saved_to_the_file() -> None:
    backlog, files, _ = _make([_raw("a"), _raw("b")])
    backlog.move("b", 1)
    assert [i["slug"] for i in _saved(files)["items"] if i["state"] == "queued"] == [
        "b",
        "a",
    ]


# drop


def test_drop_marks_queued_item_dropped() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b")])
    backlog.drop("a")
    states = {i.slug: i.state for i in backlog.items()}
    assert states == {"a": ItemState.DROPPED, "b": ItemState.QUEUED}


def test_drop_keeps_the_item_in_the_file_and_its_other_fields() -> None:
    backlog, files, _ = _make([_raw("a")])
    backlog.drop("a")
    saved = _saved(files)["items"]
    assert saved == [{**_raw("a"), "state": "dropped"}]


def test_drop_removes_item_from_the_queue() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b")])
    backlog.drop("a")
    assert _queued(backlog) == ["b"]


# --- guards (coverage triage) -------------------------------------------------------------


def _bad_files() -> dict[str, str]:
    good = _raw("a")
    return {
        "not-an-object": json.dumps([good]),
        "format-2": json.dumps({"format": 2, "items": [good]}),
        "format-missing": json.dumps({"items": [good]}),
        "items-not-a-list": json.dumps({"format": 1, "items": {"a": good}}),
        "items-missing": json.dumps({"format": 1}),
        "item-not-an-object": json.dumps({"format": 1, "items": ["a"]}),
        "missing-field": json.dumps(
            {"format": 1, "items": [{k: v for k, v in good.items() if k != "brief"}]}
        ),
        "non-string-field": json.dumps({"format": 1, "items": [{**good, "title": 7}]}),
        "unknown-state": json.dumps(
            {"format": 1, "items": [{**good, "state": "paused"}]}
        ),
        "bad-time": json.dumps(
            {"format": 1, "items": [{**good, "added": "yesterday"}]}
        ),
    }


@pytest.mark.parametrize("text", list(_bad_files().values()), ids=list(_bad_files()))
def test_malformed_backlog_file_raises_file_format_error_naming_the_file(
    text: str,
) -> None:
    backlog, files, _ = _make()
    files.texts[LAYOUT.backlog_file] = text
    with pytest.raises(FileFormatError, match="backlog.json"):
        backlog.items()


@pytest.mark.parametrize("op", ["move", "drop"])
@pytest.mark.parametrize("slug", ["ghost", "old", "done"])
def test_move_and_drop_refuse_unknown_and_non_queued_slugs(op: str, slug: str) -> None:
    backlog, files, _ = _make(
        [_raw("a"), _raw("old", "dropped"), _raw("done", "accepted")]
    )
    before = files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError, match=rf"No queued feature.*{slug}"):
        if op == "move":
            backlog.move(slug, 1)
        else:
            backlog.drop(slug)
    assert files.texts[LAYOUT.backlog_file] == before


@pytest.mark.parametrize("position", [0, 3, -1])
def test_move_refuses_a_position_outside_one_to_queued_count(position: int) -> None:
    backlog, files, _ = _make([_raw("a"), _raw("b"), _raw("x", "dropped")])
    before = files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError):
        backlog.move("a", position)
    assert files.texts[LAYOUT.backlog_file] == before


# --- merge queue (feature merge-queue-and-night-run) ---------------------------------------


def test_merged_state_round_trips_through_the_file() -> None:
    backlog, files, _ = _make([_raw("a", "accepted")])
    backlog.set_state("a", ItemState.MERGED)
    assert _saved(files)["items"][0]["state"] == "merged"
    assert backlog.items()[0].state is ItemState.MERGED
    assert _saved(files)["format"] == 1


def test_missing_from_reads_as_none() -> None:
    backlog, _, _ = _make([_raw("a")])
    assert backlog.items()[0].base is None


def test_from_key_reads_into_base() -> None:
    backlog, _, _ = _make([{**_raw("b"), "from": "a"}])
    assert backlog.items()[0].base == "a"


def test_from_is_not_written_when_unset() -> None:
    backlog, files, _ = _make([_raw("a")])
    backlog.drop("a")
    assert "from" not in _saved(files)["items"][0]


def test_non_string_from_raises_file_format_error_naming_the_file() -> None:
    backlog, _, _ = _make([{**_raw("a"), "from": 7}])
    with pytest.raises(FileFormatError, match="backlog.json"):
        backlog.items()


def test_set_state_changes_the_state_and_returns_the_item() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b")])
    item = backlog.set_state("a", ItemState.ACTIVE)
    assert item.slug == "a"
    assert item.state is ItemState.ACTIVE
    assert {i.slug: i.state for i in backlog.items()} == {
        "a": ItemState.ACTIVE,
        "b": ItemState.QUEUED,
    }


def test_set_state_is_persisted_to_backlog_json() -> None:
    backlog, files, _ = _make([_raw("a")])
    backlog.set_state("a", ItemState.ACCEPTED)
    assert _saved(files)["items"] == [{**_raw("a"), "state": "accepted"}]


def test_set_state_with_base_records_from() -> None:
    backlog, files, _ = _make([_raw("a", "accepted"), _raw("b")])
    item = backlog.set_state("b", ItemState.ACTIVE, "a")
    assert item.base == "a"
    assert _saved(files)["items"][1]["from"] == "a"
    assert backlog.items()[1].base == "a"


def test_set_state_without_base_keeps_an_existing_from() -> None:
    backlog, files, _ = _make([{**_raw("b", "active"), "from": "a"}])
    item = backlog.set_state("b", ItemState.ACCEPTED)
    assert item.base == "a"
    assert _saved(files)["items"][0]["from"] == "a"


def test_set_state_refuses_an_unknown_slug_and_writes_nothing() -> None:
    backlog, files, _ = _make([_raw("a")])
    before = files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError):
        backlog.set_state("ghost", ItemState.ACTIVE)
    assert files.texts[LAYOUT.backlog_file] == before


def test_set_state_refuses_a_base_equal_to_the_items_own_slug() -> None:
    backlog, files, _ = _make([_raw("a")])
    before = files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError):
        backlog.set_state("a", ItemState.ACTIVE, "a")
    assert files.texts[LAYOUT.backlog_file] == before


def test_place_moves_item_to_just_after_another() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c"), _raw("d")])
    backlog.place("a", "c")
    assert _slugs(backlog) == ["b", "c", "a", "d"]


def test_place_moves_item_backward_to_just_after_another() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c"), _raw("d")])
    backlog.place("d", "a")
    assert _slugs(backlog) == ["a", "d", "b", "c"]


def test_place_after_the_last_item_moves_to_the_end() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    backlog.place("a", "c")
    assert _slugs(backlog) == ["b", "c", "a"]


def test_place_with_none_moves_item_first() -> None:
    backlog, _, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    backlog.place("c", None)
    assert _slugs(backlog) == ["c", "a", "b"]


def test_place_works_on_items_in_any_state_and_persists() -> None:
    backlog, files, _ = _make([_raw("a", "accepted"), _raw("b"), _raw("c", "dropped")])
    backlog.place("c", "a")
    assert [i["slug"] for i in _saved(files)["items"]] == ["a", "c", "b"]


@pytest.mark.parametrize(("slug", "after"), [("ghost", "a"), ("a", "ghost")])
def test_place_refuses_an_unknown_slug_or_after(slug: str, after: str) -> None:
    backlog, files, _ = _make([_raw("a"), _raw("b")])
    before = files.texts[LAYOUT.backlog_file]
    with pytest.raises(BullError):
        backlog.place(slug, after)
    assert files.texts[LAYOUT.backlog_file] == before


@pytest.mark.parametrize(
    ("slug", "after"), [("a", None), ("b", "a"), ("c", "b"), ("b", "b")]
)
def test_place_that_leaves_the_order_unchanged_writes_nothing(
    slug: str, after: str | None
) -> None:
    backlog, files, _ = _make([_raw("a"), _raw("b"), _raw("c")])
    before = files.texts[LAYOUT.backlog_file]
    backlog.place(slug, after)
    assert files.texts[LAYOUT.backlog_file] == before


# --- tweaks (feature tweak-flow) ------------------------------------------------------------


def test_add_with_tweak_returns_an_item_marked_as_a_tweak() -> None:
    backlog, _, _ = _make()
    item = backlog.add(Idea("Bolder board", "bold"), tweak=True)
    assert item.tweak is True
    assert backlog.items()[0].tweak is True


def test_add_with_tweak_writes_tweak_true_to_backlog_json() -> None:
    backlog, files, _ = _make()
    backlog.add(Idea("Bolder board", "bold"), tweak=True)
    assert _saved(files)["items"][0]["tweak"] is True


def test_add_with_tweak_and_top_queues_first_and_keeps_the_mark() -> None:
    backlog, _, _ = _make([_raw("a")])
    backlog.add(Idea("Bolder board", ""), top=True, tweak=True)
    items = backlog.items()
    assert [i.slug for i in items] == ["bolder-board", "a"]
    assert items[0].tweak is True
    assert items[1].tweak is False


def test_ordinary_add_is_not_a_tweak_and_writes_no_tweak_key() -> None:
    backlog, files, _ = _make()
    item = backlog.add(Idea("Reset button", "zero"))
    assert item.tweak is False
    assert "tweak" not in _saved(files)["items"][0]


def test_missing_tweak_reads_as_false() -> None:
    backlog, _, _ = _make([_raw("a")])
    assert backlog.items()[0].tweak is False


def test_tweak_true_in_the_file_reads_as_a_tweak() -> None:
    backlog, _, _ = _make([{**_raw("a"), "tweak": True}])
    assert backlog.items()[0].tweak is True


@pytest.mark.parametrize("value", ["yes", 1, None, []])
def test_non_bool_tweak_raises_file_format_error_naming_the_file(value: object) -> None:
    backlog, _, _ = _make([{**_raw("a"), "tweak": value}])
    with pytest.raises(FileFormatError, match="backlog.json"):
        backlog.items()


def test_move_keeps_the_tweak_flag() -> None:
    backlog, files, _ = _make([_raw("a"), {**_raw("b"), "tweak": True}])
    backlog.move("b", 1)
    assert {i.slug: i.tweak for i in backlog.items()} == {"a": False, "b": True}
    assert "tweak" not in next(i for i in _saved(files)["items"] if i["slug"] == "a")


def test_drop_keeps_the_tweak_flag() -> None:
    backlog, files, _ = _make([{**_raw("a"), "tweak": True}])
    backlog.drop("a")
    assert _saved(files)["items"] == [{**_raw("a"), "state": "dropped", "tweak": True}]


def test_set_state_keeps_the_tweak_flag() -> None:
    backlog, files, _ = _make([{**_raw("a"), "tweak": True}])
    item = backlog.set_state("a", ItemState.ACTIVE)
    assert item.tweak is True
    assert _saved(files)["items"][0]["tweak"] is True


def test_place_keeps_the_tweak_flag() -> None:
    backlog, _, _ = _make([{**_raw("a"), "tweak": True}, _raw("b")])
    backlog.place("a", "b")
    assert {i.slug: i.tweak for i in backlog.items()} == {"b": False, "a": True}
