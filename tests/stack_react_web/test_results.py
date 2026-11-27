"""Tests for `bull.Modules.stack_react_web.react_web.results` and the readers that pass through.

Choices where the spec is open (the code must match these):
- Tests come from `{results}/junit.xml` as Vitest writes it: one `<testcase classname=<test
  file> name=<full test name>>` per test; a `<failure>` child marks a failed one. `count` is
  the number of `<testcase>` elements; a failed id is `<classname>::<name>`, in file order.
- Coverage comes from `{results}/coverage/coverage-final.json` (istanbul: keys are absolute
  source paths, `statementMap` gives start/end lines, `s` the hit counts). A statement with
  count 0 marks its start line through its end line; lines are unique and ascending.
- Result keys are the given source paths; a fully covered source is in neither `uncovered`
  nor `no_data`; a source absent from the data, or every source when the file is missing,
  is in `no_data`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.stack_react_web.react_web import readers, results
from bull.Modules.stacks.Contracts import TestRun

_HEAD = '<?xml version="1.0" encoding="UTF-8" ?>\n'


def _case(file: str, name: str, failure: str | None = None) -> str:
    if failure is None:
        return f'    <testcase classname="{file}" name="{name}" time="0.001">\n    </testcase>\n'
    return (
        f'    <testcase classname="{file}" name="{name}" time="0.002">\n'
        f'      <failure message="{failure}" type="AssertionError">trace</failure>\n'
        "    </testcase>\n"
    )


def _suite(file: str, *cases: str) -> str:
    return (
        f'  <testsuite name="{file}" tests="{len(cases)}">\n'
        + "".join(cases)
        + "  </testsuite>\n"
    )


def _junit(*suites: str) -> str:
    return (
        _HEAD
        + '<testsuites name="vitest tests">\n'
        + "".join(suites)
        + "</testsuites>\n"
    )


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "results"
    path.mkdir()
    return path


# --- test_results --------------------------------------------------------------------------


def test_missing_junit_file_gives_none(folder: Path) -> None:
    assert results.test_results(folder) is None


def test_missing_results_folder_gives_none(tmp_path: Path) -> None:
    assert results.test_results(tmp_path / "nowhere") is None


def test_counts_every_test_case_across_suites(folder: Path) -> None:
    (folder / "junit.xml").write_text(
        _junit(
            _suite(
                "tests/a/a.test.ts",
                _case("tests/a/a.test.ts", "one"),
                _case("tests/a/a.test.ts", "two"),
            ),
            _suite("tests/b/b.test.tsx", _case("tests/b/b.test.tsx", "three")),
        )
    )
    assert results.test_results(folder) == TestRun(count=3, failed=())


def test_empty_run_has_zero_tests(folder: Path) -> None:
    (folder / "junit.xml").write_text(_junit())
    assert results.test_results(folder) == TestRun(count=0, failed=())


def test_failed_ids_are_file_then_test_name(folder: Path) -> None:
    f = "tests/counter/counter.test.ts"
    (folder / "junit.xml").write_text(
        _junit(
            _suite(
                f,
                _case(f, "adds one"),
                _case(f, "Counter > resets to zero", failure="expected 1 to be 0"),
                _case(f, "subtracts", failure="boom"),
            )
        )
    )
    assert results.test_results(folder) == TestRun(
        count=3,
        failed=(f + "::Counter > resets to zero", f + "::subtracts"),
    )


def test_failures_in_several_files_keep_file_order(folder: Path) -> None:
    (folder / "junit.xml").write_text(
        _junit(
            _suite("tests/a/a.test.ts", _case("tests/a/a.test.ts", "x", failure="f")),
            _suite("tests/b/b.test.tsx", _case("tests/b/b.test.tsx", "y", failure="f")),
        )
    )
    run = results.test_results(folder)
    assert run is not None
    assert run.failed == ("tests/a/a.test.ts::x", "tests/b/b.test.tsx::y")


def test_names_with_xml_escapes_are_unescaped(folder: Path) -> None:
    f = "tests/a/a.test.ts"
    (folder / "junit.xml").write_text(
        _junit(_suite(f, _case(f, "shows &quot;5&quot; &amp; more", failure="f")))
    )
    run = results.test_results(folder)
    assert run is not None
    assert run.failed == (f + '::shows "5" & more',)


def test_readers_test_results_passes_through(folder: Path) -> None:
    f = "tests/a/a.test.ts"
    (folder / "junit.xml").write_text(_junit(_suite(f, _case(f, "t", failure="f"))))
    assert readers.test_results(folder) == TestRun(count=1, failed=(f + "::t",))


# --- uncovered -----------------------------------------------------------------------------


def _stmt(start: int, end: int | None = None) -> dict[str, Any]:
    return {
        "start": {"line": start, "column": 0},
        "end": {"line": end if end is not None else start, "column": 10},
    }


def _entry(path: Path, statements: list[tuple[dict[str, Any], int]]) -> dict[str, Any]:
    return {
        "path": str(path),
        "statementMap": {str(i): s for i, (s, _) in enumerate(statements)},
        "s": {str(i): n for i, (_, n) in enumerate(statements)},
        "fnMap": {},
        "f": {},
        "branchMap": {},
        "b": {},
    }


def _write_coverage(folder: Path, data: dict[str, Any]) -> None:
    (folder / "coverage").mkdir(exist_ok=True)
    (folder / "coverage" / "coverage-final.json").write_text(json.dumps(data))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    part = tmp_path.resolve() / "part"
    (part / "src").mkdir(parents=True)
    return part


def test_unhit_statement_marks_its_start_line(root: Path, folder: Path) -> None:
    src = root / "src" / "a.ts"
    _write_coverage(
        folder, {str(src): _entry(src, [(_stmt(1), 3), (_stmt(4), 0), (_stmt(6), 2)])}
    )
    data = results.uncovered(root, [src], folder)
    assert dict(data.uncovered) == {src: (4,)}
    assert data.no_data == ()


def test_multiline_unhit_statement_marks_start_through_end(
    root: Path, folder: Path
) -> None:
    src = root / "src" / "a.ts"
    _write_coverage(folder, {str(src): _entry(src, [(_stmt(2, 5), 0), (_stmt(8), 1)])})
    data = results.uncovered(root, [src], folder)
    assert dict(data.uncovered) == {src: (2, 3, 4, 5)}


def test_overlapping_unhit_statements_give_ascending_unique_lines(
    root: Path, folder: Path
) -> None:
    src = root / "src" / "a.ts"
    _write_coverage(
        folder,
        {str(src): _entry(src, [(_stmt(7, 9), 0), (_stmt(2, 3), 0), (_stmt(8), 0)])},
    )
    data = results.uncovered(root, [src], folder)
    assert dict(data.uncovered) == {src: (2, 3, 7, 8, 9)}


def test_fully_covered_source_is_in_neither_list(root: Path, folder: Path) -> None:
    src = root / "src" / "a.ts"
    _write_coverage(folder, {str(src): _entry(src, [(_stmt(1), 1), (_stmt(2), 5)])})
    data = results.uncovered(root, [src], folder)
    assert src not in data.uncovered
    assert data.no_data == ()


def test_source_absent_from_the_data_is_no_data(root: Path, folder: Path) -> None:
    seen = root / "src" / "a.ts"
    absent = root / "src" / "b.ts"
    _write_coverage(folder, {str(seen): _entry(seen, [(_stmt(1), 0)])})
    data = results.uncovered(root, [seen, absent], folder)
    assert dict(data.uncovered) == {seen: (1,)}
    assert data.no_data == (absent,)


@pytest.mark.parametrize(
    "damage",
    [
        {"statementMap": None},
        {"statementMap": []},
        {"s": None},
        {"s": "oops"},
        {"statementMap": "oops"},
    ],
)
def test_entry_with_a_missing_or_malformed_statement_table_is_no_data(
    root: Path, folder: Path, damage: dict[str, Any]
) -> None:
    src = root / "src" / "a.ts"
    entry = _entry(src, [(_stmt(1), 0)])
    entry.update(damage)
    _write_coverage(folder, {str(src): entry})
    data = results.uncovered(root, [src], folder)
    assert src not in dict(data.uncovered)
    assert data.no_data == (src,)


@pytest.mark.parametrize("key", ["statementMap", "s"])
def test_entry_without_a_statement_table_key_is_no_data(
    root: Path, folder: Path, key: str
) -> None:
    src = root / "src" / "a.ts"
    entry = _entry(src, [(_stmt(1), 0)])
    del entry[key]
    _write_coverage(folder, {str(src): entry})
    data = results.uncovered(root, [src], folder)
    assert src not in dict(data.uncovered)
    assert data.no_data == (src,)


def test_two_sources_each_get_their_own_lines(root: Path, folder: Path) -> None:
    a = root / "src" / "a.ts"
    b = root / "src" / "b.tsx"
    _write_coverage(
        folder,
        {
            str(a): _entry(a, [(_stmt(3), 0)]),
            str(b): _entry(b, [(_stmt(1), 0), (_stmt(2), 1)]),
        },
    )
    data = results.uncovered(root, [a, b], folder)
    assert dict(data.uncovered) == {a: (3,), b: (1,)}


def test_missing_coverage_file_makes_every_source_no_data(
    root: Path, folder: Path
) -> None:
    a = root / "src" / "a.ts"
    b = root / "src" / "b.ts"
    data = results.uncovered(root, [a, b], folder)
    assert dict(data.uncovered) == {}
    assert set(data.no_data) == {a, b}


def test_readers_uncovered_passes_through(root: Path, folder: Path) -> None:
    src = root / "src" / "a.ts"
    _write_coverage(folder, {str(src): _entry(src, [(_stmt(9), 0)])})
    assert dict(readers.uncovered(root, [src], folder).uncovered) == {src: (9,)}


# --- damaged input never raises ------------------------------------------------------------


@pytest.mark.parametrize("text", ["<testsuites><testcase", "not xml at all", ""])
def test_malformed_junit_gives_none(folder: Path, text: str) -> None:
    (folder / "junit.xml").write_text(text)
    assert results.test_results(folder) is None


def test_unreadable_junit_gives_none(folder: Path) -> None:
    (folder / "junit.xml").mkdir()
    assert results.test_results(folder) is None


@pytest.mark.parametrize("payload", [[], [1, 2], "text", 7, None])
def test_coverage_json_that_is_not_an_object_makes_every_source_no_data(
    root: Path, folder: Path, payload: object
) -> None:
    a = root / "src" / "a.ts"
    b = root / "src" / "b.ts"
    _write_coverage(folder, payload)  # type: ignore[arg-type]
    data = results.uncovered(root, [a, b], folder)
    assert dict(data.uncovered) == {}
    assert set(data.no_data) == {a, b}


@pytest.mark.parametrize(
    "bad",
    [
        {"end": {"line": 3, "column": 1}},
        {"start": None, "end": {"line": 3}},
        {"start": "oops", "end": {"line": 3}},
        {"start": [1], "end": {"line": 3}},
        {"start": {"column": 0}, "end": {"line": 3}},
    ],
)
def test_statement_without_a_start_line_or_with_a_bad_position_is_skipped(
    root: Path, folder: Path, bad: dict[str, Any]
) -> None:
    src = root / "src" / "a.ts"
    entry = _entry(src, [(_stmt(1), 0), (_stmt(9), 0)])
    entry["statementMap"]["0"] = bad
    _write_coverage(folder, {str(src): entry})
    data = results.uncovered(root, [src], folder)
    assert dict(data.uncovered) == {src: (9,)}
    assert data.no_data == ()
