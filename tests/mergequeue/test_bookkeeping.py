"""Tests for mergequeue's bookkeeping merges (feature merge-queue-and-night-run)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError, FileFormatError
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.memo.Contracts import BuildEntry, Memo, ModuleEntry
from bull.Modules.memo.mocks import MockMemoReader, sample_memo
from bull.Modules.mergequeue.bookkeeping import LiveBookkeeping

STATUS = ".bull/status.json"
BACKLOG = ".bull/backlog.json"
MEMO = "docs/outline.md"


def make(tmp_path: Path) -> tuple[LiveBookkeeping, MockGit, MockMemoReader]:
    git = MockGit()
    reader = MockMemoReader()
    return LiveBookkeeping(git, tmp_path, reader), git, reader


def dump(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def item(slug: str, state: str = "queued", **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "slug": slug,
        "title": slug.title(),
        "description": f"about {slug}",
        "state": state,
        "added": "2026-11-01T10:00:00Z",
        "brief": f"docs/features/{slug}.md",
        "from": None,
    }
    base.update(extra)
    return base


def backlog(*items: dict[str, Any]) -> str:
    return dump({"format": 1, "items": list(items)})


def unit(number: int, files: list[str], state: str = "done", attempts: int = 1) -> dict:
    return {
        "number": number,
        "files": files,
        "kind": "code",
        "state": state,
        "attempts": attempts,
    }


def module(name: str, state: str = "done", units: list | None = None, **extra: Any):
    data: dict[str, Any] = {
        "name": name,
        "part": "main",
        "depends": [],
        "state": state,
        "reference_tests": False,
        "scan": None,
        "units": units if units is not None else [unit(1, ["a.py"])],
    }
    data.update(extra)
    return data


def status(*modules: dict[str, Any], **fields: Any) -> str:
    data: dict[str, Any] = {
        "format": 1,
        "kind": "app",
        "stage": 6,
        "checkpoints": ["app-accepted"],
        "modules": list(modules),
        "pause": None,
        "waiting": None,
        "approvals": [],
        "plan": None,
        "feature": None,
        "adoption": None,
    }
    data.update(fields)
    return dump(data)


def entry(name: str, units: tuple[tuple[str, ...], ...]) -> ModuleEntry:
    return ModuleEntry(
        name=name,
        line=1,
        part=None,
        depends=(),
        units=units,
        legacy_files=(),
        legacy_tests=(),
        callers=(),
        reference_tests=(),
        changes={},
        contract_changes={},
    )


def memo_of(order: list[str], units: dict[str, tuple[tuple[str, ...], ...]]) -> Memo:
    return Memo(
        build_order=tuple(BuildEntry(n, (), i + 1) for i, n in enumerate(order)),
        modules=tuple(entry(n, u) for n, u in units.items()),
        journeys=(),
        interfaces=(),
        parts=(),
        unmapped_reference_tests=(),
        legacy=None,
    )


def test_paths_lists_the_three_bookkeeping_files(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    assert book.paths() == (STATUS, BACKLOG, MEMO)


# ---------------------------------------------------------------- backlog.json


def test_backlog_one_side_changed_takes_that_side(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"), item("b"))
    ours = base
    theirs = backlog(item("a", "accepted"), item("b"))
    merged = book.merge(BACKLOG, base, ours, theirs)
    assert merged.conflicts == ()
    assert json.loads(merged.text)["items"][0]["state"] == "accepted"


def test_backlog_our_change_kept_when_theirs_unchanged(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"))
    ours = backlog(item("a", "merged"))
    merged = book.merge(BACKLOG, base, ours, base)
    assert json.loads(merged.text)["items"][0]["state"] == "merged"


def test_backlog_both_changed_takes_ours(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"))
    ours = backlog(item("a", "merged"))
    theirs = backlog(item("a", "abandoned"))
    merged = book.merge(BACKLOG, base, ours, theirs)
    assert merged.conflicts == ()
    assert json.loads(merged.text)["items"][0]["state"] == "merged"


def test_backlog_order_is_ours_then_items_only_theirs_has(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"))
    ours = backlog(item("b"), item("a"))
    theirs = backlog(item("a"), item("d"), item("c"))
    merged = book.merge(BACKLOG, base, ours, theirs)
    slugs = [i["slug"] for i in json.loads(merged.text)["items"]]
    assert slugs == ["b", "a", "d", "c"]


def test_backlog_is_written_in_bulls_json_format(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"))
    theirs = backlog(item("a"), item("b"))
    merged = book.merge(BACKLOG, base, base, theirs)
    assert merged.text == dump(json.loads(merged.text))
    assert merged.text.endswith("}\n")
    assert json.loads(merged.text)["format"] == 1


def test_backlog_missing_sides_count_as_empty(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    merged = book.merge(BACKLOG, None, None, backlog(item("a")))
    assert merged.conflicts == ()
    assert [i["slug"] for i in json.loads(merged.text)["items"]] == ["a"]


def test_backlog_all_sides_missing_gives_no_items(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    merged = book.merge(BACKLOG, None, None, None)
    assert merged.conflicts == ()
    assert json.loads(merged.text).get("items", []) == []


def test_backlog_item_only_ours_has_is_kept(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = backlog(item("a"))
    ours = backlog(item("a"), item("z"))
    merged = book.merge(BACKLOG, base, ours, base)
    assert [i["slug"] for i in json.loads(merged.text)["items"]] == ["a", "z"]


# ----------------------------------------------------------------- status.json


def test_status_fields_other_than_modules_come_from_ours(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A"))
    ours = status(module("A"), stage=5, checkpoints=["setup"])
    theirs = status(module("A"), stage=2, pause={"reason": "x"})
    merged = json.loads(book.merge(STATUS, base, ours, theirs).text)
    assert merged["stage"] == 5
    assert merged["checkpoints"] == ["setup"]
    assert merged["pause"] is None


def test_status_module_changed_only_on_their_side_takes_theirs(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A", "pending"), module("B", "pending"))
    ours = base
    theirs = status(module("A", "pending"), module("B", "in_progress"))
    merged = book.merge(STATUS, base, ours, theirs)
    assert merged.conflicts == ()
    states = {m["name"]: m["state"] for m in json.loads(merged.text)["modules"]}
    assert states == {"A": "pending", "B": "in_progress"}


def test_status_module_changed_only_on_our_side_takes_ours(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A", "pending"))
    ours = status(module("A", "done"))
    merged = book.merge(STATUS, base, ours, base)
    assert json.loads(merged.text)["modules"][0]["state"] == "done"


def test_status_module_changed_on_both_sides_is_rebuilt_from_memo(
    tmp_path: Path,
) -> None:
    book, _, reader = make(tmp_path)
    reader.memo = memo_of(["A"], {"A": (("x.py", "y.py"), ("z.py",))})
    scan = {"time": "t", "covered": 3, "missed": 0, "contradicts": 0, "not_in_spec": 0}
    base = status(module("A", "pending", units=[unit(1, ["x.py"], "pending")]))
    ours = status(module("A", scan=scan, units=[unit(1, ["x.py"], attempts=2)]))
    theirs = status(module("A", units=[unit(1, ["y.py"], attempts=3)]))
    merged = book.merge(STATUS, base, ours, theirs, memo="MEMO TEXT")
    assert merged.conflicts == ()
    mod = json.loads(merged.text)["modules"][0]
    assert mod["state"] == "done"
    assert mod["scan"] == scan
    assert [
        (u["number"], u["files"], u["state"], u["attempts"]) for u in mod["units"]
    ] == [
        (1, ["x.py", "y.py"], "done", 1),
        (2, ["z.py"], "done", 1),
    ]
    assert any(c[0] == "parse" and c[1] == ("MEMO TEXT",) for c in reader.calls)


def test_status_both_changed_but_not_done_on_both_is_a_conflict(tmp_path: Path) -> None:
    book, _, reader = make(tmp_path)
    reader.memo = memo_of(["A"], {"A": (("x.py",),)})
    base = status(module("A", "pending"))
    ours = status(module("A", "done"))
    theirs = status(module("A", "in_progress"))
    merged = book.merge(STATUS, base, ours, theirs, memo="m")
    assert merged.conflicts == ("module A is not done on both sides",)


def test_status_module_order_is_memo_build_order_then_unlisted_in_ours_order(
    tmp_path: Path,
) -> None:
    book, _, reader = make(tmp_path)
    reader.memo = memo_of(["C", "A"], {"C": (("c.py",),), "A": (("a.py",),)})
    base = status(module("A"), module("Z"))
    ours = status(module("A"), module("Y"), module("Z"))
    theirs = status(module("A"), module("C"), module("Z"))
    merged = book.merge(STATUS, base, ours, theirs, memo="m")
    assert [m["name"] for m in json.loads(merged.text)["modules"]] == [
        "C",
        "A",
        "Y",
        "Z",
    ]


def test_status_is_written_in_bulls_json_format(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A"))
    merged = book.merge(STATUS, base, base, base)
    assert merged.text == dump(json.loads(merged.text))


def test_status_missing_base_and_theirs_count_as_empty(tmp_path: Path) -> None:
    book, _, reader = make(tmp_path)
    reader.memo = sample_memo()
    ours = status(module("A"))
    merged = book.merge(STATUS, None, ours, None, memo="m")
    assert merged.conflicts == ()
    data = json.loads(merged.text)
    assert data["stage"] == 6
    assert [m["name"] for m in data["modules"]] == ["A"]


def test_status_format_is_1_when_ours_is_missing(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    theirs = status(module("A"))
    merged = book.merge(STATUS, None, None, theirs)
    assert json.loads(merged.text)["format"] == 1


def test_status_module_added_on_their_side_is_kept(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A"))
    theirs = status(module("A"), module("N", "pending"))
    merged = book.merge(STATUS, base, base, theirs, memo="m")
    assert {m["name"] for m in json.loads(merged.text)["modules"]} == {"A", "N"}


# ------------------------------------------------------------- docs/outline.md

PREAMBLE = "# App outline\n\nIntro text.\n\n"


def memo_text(*sections: tuple[str, list[str]], preamble: str = PREAMBLE) -> str:
    out = preamble
    for heading, lines in sections:
        out += f"## {heading}\n" + "".join(f"{line}\n" for line in lines) + "\n"
    return out


@pytest.mark.parametrize("heading", ["Decisions log", "Features"])
def test_append_sections_keep_base_then_ours_then_theirs_added(
    tmp_path: Path, heading: str
) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text((heading, ["- base one", "- base two"]))
    ours = memo_text((heading, ["- base one", "- base two", "- ours added"]))
    theirs = memo_text((heading, ["- base one", "- base two", "- theirs added"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert merged.conflicts == ()
    lines = [ln for ln in merged.text.splitlines() if ln.startswith("- ")]
    assert lines == ["- base one", "- base two", "- ours added", "- theirs added"]


def test_append_section_skips_theirs_lines_ours_already_has(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Decisions log", ["- one"]))
    ours = memo_text(("Decisions log", ["- one", "- shared", "- ours"]))
    theirs = memo_text(("Decisions log", ["- one", "- shared", "- theirs"]))
    merged = book.merge(MEMO, base, ours, theirs)
    lines = [ln for ln in merged.text.splitlines() if ln.startswith("- ")]
    assert lines == ["- one", "- shared", "- ours", "- theirs"]


def test_append_section_never_drops_a_base_line(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Decisions log", ["- one", "- two"]))
    ours = memo_text(("Decisions log", ["- one"]))
    theirs = memo_text(("Decisions log", ["- one", "- two", "- three"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert "- two" in merged.text.splitlines()
    assert "- three" in merged.text.splitlines()


def test_other_section_clean_merge_uses_git_merge_text(tmp_path: Path) -> None:
    book, git, _ = make(tmp_path)
    git.merged_text = ("## Purpose\nMERGED BODY\n", True)
    base = memo_text(("Purpose", ["old"]))
    ours = memo_text(("Purpose", ["ours"]))
    theirs = memo_text(("Purpose", ["theirs"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert merged.conflicts == ()
    assert "MERGED BODY" in merged.text
    call = next(c for c in git.calls if c[0] == "merge_text")
    _, base_arg, ours_arg, theirs_arg = call[1]
    assert "old" in str(base_arg)
    assert "ours" in str(ours_arg)
    assert "theirs" in str(theirs_arg)


def test_other_section_conflict_is_reported_with_its_heading(tmp_path: Path) -> None:
    book, git, _ = make(tmp_path)
    marked = "## Purpose\n<<<<<<< ours\nA\n=======\nB\n>>>>>>> theirs\n"
    git.merged_text = (marked, False)
    base = memo_text(("Purpose", ["old"]))
    ours = memo_text(("Purpose", ["A"]))
    theirs = memo_text(("Purpose", ["B"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert merged.conflicts == ("docs/outline.md § Purpose",)
    assert "<<<<<<< ours" in merged.text
    assert ">>>>>>> theirs" in merged.text


def test_section_only_ours_has_is_kept(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Purpose", ["same"]))
    ours = memo_text(("Purpose", ["same"]), ("Extra", ["only ours here"]))
    merged = book.merge(MEMO, base, ours, base)
    assert "## Extra" in merged.text
    assert "only ours here" in merged.text
    assert merged.conflicts == ()


def test_section_only_theirs_has_is_kept(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Purpose", ["same"]))
    theirs = memo_text(("Purpose", ["same"]), ("Extra", ["only theirs here"]))
    merged = book.merge(MEMO, base, base, theirs)
    assert "## Extra" in merged.text
    assert "only theirs here" in merged.text
    assert merged.conflicts == ()


def test_preamble_before_first_heading_is_kept(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Purpose", ["same"]))
    merged = book.merge(MEMO, base, base, base)
    assert merged.text.startswith("# App outline")
    assert "Intro text." in merged.text


def test_memo_missing_sides_count_as_empty(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    theirs = memo_text(("Decisions log", ["- from theirs"]))
    merged = book.merge(MEMO, None, None, theirs)
    assert merged.conflicts == ()
    assert "- from theirs" in merged.text.splitlines()


def test_memo_all_sides_missing_gives_empty_clean_result(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    merged = book.merge(MEMO, None, None, None)
    assert merged.conflicts == ()
    assert merged.text.strip() == ""


# ---------------------------------------------------------------------- guards


def test_merge_of_a_path_that_is_not_bookkeeping_is_refused(tmp_path: Path) -> None:
    book, _, _ = make(tmp_path)
    with pytest.raises(BullError, match="not a bookkeeping file"):
        book.merge("src/app.py", "a", "b", "c")


@pytest.mark.parametrize("path", [STATUS, BACKLOG])
@pytest.mark.parametrize("side", ["base", "ours", "theirs"])
def test_json_side_that_does_not_parse_is_a_file_format_error_naming_the_path(
    tmp_path: Path, path: str, side: str
) -> None:
    book, _, _ = make(tmp_path)
    good = backlog() if path == BACKLOG else status()
    sides = {"base": good, "ours": good, "theirs": good}
    sides[side] = "{not json"
    with pytest.raises(FileFormatError) as e:
        book.merge(path, sides["base"], sides["ours"], sides["theirs"], memo="m")
    assert path in e.value.message


@pytest.mark.parametrize("path", [STATUS, BACKLOG])
def test_json_side_that_is_not_an_object_is_a_file_format_error(
    tmp_path: Path, path: str
) -> None:
    book, _, _ = make(tmp_path)
    good = backlog() if path == BACKLOG else status()
    with pytest.raises(FileFormatError) as e:
        book.merge(path, good, good, "[1, 2]", memo="m")
    assert path in e.value.message


@pytest.mark.parametrize(("path", "key"), [(BACKLOG, "items"), (STATUS, "modules")])
def test_items_or_modules_that_is_not_a_list_is_a_file_format_error(
    tmp_path: Path, path: str, key: str
) -> None:
    book, _, _ = make(tmp_path)
    good = json.loads(backlog() if path == BACKLOG else status())
    bad = dict(good)
    bad[key] = {"x": 1}
    with pytest.raises(FileFormatError) as e:
        book.merge(path, dump(good), dump(good), dump(bad), memo="m")
    assert path in e.value.message


@pytest.mark.parametrize(
    ("path", "key", "record"),
    [
        (BACKLOG, "items", {"title": "no slug"}),
        (BACKLOG, "items", {"slug": 7}),
        (STATUS, "modules", {"state": "done"}),
        (STATUS, "modules", {"name": None}),
    ],
)
def test_a_record_without_a_string_slug_or_name_is_a_file_format_error(
    tmp_path: Path, path: str, key: str, record: dict[str, Any]
) -> None:
    book, _, _ = make(tmp_path)
    good = json.loads(backlog() if path == BACKLOG else status())
    bad = dict(good)
    bad[key] = [record]
    with pytest.raises(FileFormatError) as e:
        book.merge(path, dump(good), dump(good), dump(bad), memo="m")
    assert path in e.value.message


def test_status_both_changed_without_a_memo_keeps_ours_and_names_the_module(
    tmp_path: Path,
) -> None:
    book, _, _ = make(tmp_path)
    base = status(module("A", "pending"))
    ours = status(module("A", "done", attempts_note="ours"))
    theirs = status(module("A", "done", attempts_note="theirs"))
    merged = book.merge(STATUS, base, ours, theirs, memo=None)
    assert len(merged.conflicts) == 1
    assert "A" in merged.conflicts[0]
    mod = json.loads(merged.text)["modules"][0]
    assert mod["state"] == "done"
    assert mod["attempts_note"] == "ours"


def test_status_both_changed_and_missing_from_the_merged_memo_keeps_ours(
    tmp_path: Path,
) -> None:
    book, _, reader = make(tmp_path)
    reader.memo = memo_of(["Other"], {"Other": (("o.py",),)})
    base = status(module("A", "pending"))
    ours = status(module("A", "done", attempts_note="ours"))
    theirs = status(module("A", "done", attempts_note="theirs"))
    merged = book.merge(STATUS, base, ours, theirs, memo="m")
    assert len(merged.conflicts) == 1
    assert "A" in merged.conflicts[0]
    mod = json.loads(merged.text)["modules"][0]
    assert mod["state"] == "done"
    assert mod["attempts_note"] == "ours"


def test_heading_line_inside_a_fenced_block_stays_in_its_section(
    tmp_path: Path,
) -> None:
    book, _, _ = make(tmp_path)
    fenced = ["- one", "```", "## not a heading", "```"]
    base = memo_text(("Decisions log", fenced))
    ours = memo_text(("Decisions log", [*fenced, "- ours added"]))
    theirs = memo_text(("Decisions log", [*fenced, "- theirs added"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert merged.conflicts == ()
    lines = merged.text.splitlines()
    assert lines.count("## not a heading") == 1
    assert lines.count("## Decisions log") == 1
    fence_at = lines.index("## not a heading")
    assert lines[fence_at - 1] == "```"
    assert lines[fence_at + 1] == "```"
    assert lines.index("- one") < fence_at < lines.index("- ours added")
    assert lines.index("- ours added") < lines.index("- theirs added")


def test_heading_after_a_part_without_trailing_newline_starts_its_own_line(
    tmp_path: Path,
) -> None:
    book, _, _ = make(tmp_path)
    base = memo_text(("Purpose", ["same"]))
    ours = base.rstrip("\n")
    theirs = memo_text(("Purpose", ["same"]), ("Extra", ["only theirs here"]))
    merged = book.merge(MEMO, base, ours, theirs)
    assert merged.conflicts == ()
    assert "\n## Extra\n" in merged.text
    assert "same## Extra" not in merged.text
    assert "only theirs here" in merged.text
