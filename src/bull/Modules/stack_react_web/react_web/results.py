"""Vitest's JUnit file and v8 (istanbul-format) coverage for the react_web stack.

`test_results` reads `{results}/junit.xml` as Vitest's `junit` reporter writes it: one
`<testcase classname=<test file> name=<full test name>>` per test, a `<failure>` or `<error>`
child marking a failed one. `uncovered` reads `{results}/coverage/coverage-final.json`, Vitest's
v8 coverage in istanbul's `json` format (keys are absolute source paths; `statementMap` gives
each statement's start and end lines, `s` its hit count). Stdlib only.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path

from bull.Modules.stacks.Contracts import CoverageData, TestRun

_JUNIT = "junit.xml"
_COVERAGE = Path("coverage") / "coverage-final.json"


def test_results(results: Path) -> TestRun | None:
    """Test count and failed ids (`<file>::<test name>`, in file order) from `{results}/junit.xml`.

    None when the file is missing or isn't readable XML (bull then reports the run as broken).
    """
    path = results / _JUNIT
    if not path.is_file():
        return None
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    count = 0
    failed: list[str] = []
    for case in root.iter("testcase"):
        count += 1
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(f"{case.get('classname', '')}::{case.get('name', '')}")
    return TestRun(count=count, failed=tuple(failed))


def uncovered(part_root: Path, sources: Sequence[Path], results: Path) -> CoverageData:
    """Uncovered lines per source from `{results}/coverage/coverage-final.json`.

    A statement hit 0 times marks its start line through its end line. Keys are the given
    source paths; a fully covered source is omitted; a source the data doesn't mention (every
    source, when the file is missing or unreadable) is listed under `no_data`. Relative source
    paths are taken from `part_root`.
    """
    data = _load(results / _COVERAGE)
    missing: dict[Path, tuple[int, ...]] = {}
    no_data: list[Path] = []
    for source in sources:
        absolute = source if source.is_absolute() else part_root / source
        lines = data.get(absolute.resolve())
        if lines is None:
            no_data.append(source)
        elif lines:
            missing[source] = lines
    return CoverageData(uncovered=missing, no_data=tuple(no_data))


def _load(path: Path) -> dict[Path, tuple[int, ...]]:
    """Resolved source path → its uncovered lines; empty when the file can't be read.

    An entry that isn't a mapping, or lacks a usable statement table, is left out, so its
    source lands in `no_data`.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    found: dict[Path, tuple[int, ...]] = {}
    for key, entry in raw.items():
        lines = _unhit_lines(entry) if isinstance(entry, Mapping) else None
        if lines is not None:
            found[Path(key).resolve()] = lines
    return found


def _unhit_lines(entry: Mapping[str, object]) -> tuple[int, ...] | None:
    """Ascending, unique lines of every statement with a hit count of 0.

    None when `statementMap` or `s` is missing or not a mapping (the entry has no usable data).
    A statement with a malformed location or count is skipped rather than failing the file.
    """
    statements = entry.get("statementMap")
    counts = entry.get("s")
    if not isinstance(statements, Mapping) or not isinstance(counts, Mapping):
        return None
    lines: set[int] = set()
    for key, location in statements.items():
        if counts.get(key) != 0 or not isinstance(location, Mapping):
            continue
        start = _line(location.get("start"))
        end = _line(location.get("end"))
        if start is None:
            continue
        lines.update(range(start, max(start, end or start) + 1))
    return tuple(sorted(lines))


def _line(position: object) -> int | None:
    if not isinstance(position, Mapping):
        return None
    line = position.get("line")
    return line if isinstance(line, int) and not isinstance(line, bool) else None
