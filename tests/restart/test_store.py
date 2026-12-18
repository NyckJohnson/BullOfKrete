"""Tests for `bull.Modules.restart.store` (`RestartStore`), feature auto-resume-after-usage-pause.

The memo names no construction for store.py, so the tests fix one:
`RestartStore(files: Files, root: Path, err: TextIO | None = None)` with `read() ->
PendingRestart | None`, `write(pending: PendingRestart) -> None` and `clear() -> None`. The file is
`<root>/.bull/run/restart.json`; `err` defaults to `sys.stderr`.
"""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import Files
from bull.Modules.restart.Contracts import PendingRestart, RestartKind
from bull.Modules.restart.store import RestartStore

SINCE = datetime(2026, 12, 1, 9, 30, 0, tzinfo=UTC)
AT = datetime(2026, 12, 1, 14, 5, 0, tzinfo=UTC)


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        return json.loads(path.read_text()) if path.exists() else None

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")


class AtomicSpy(DiskFiles):
    """Records which write method the store used."""

    def __init__(self) -> None:
        self.atomic: list[Path] = []
        self.plain: list[Path] = []

    def write_atomic(self, path: Path, text: str) -> None:
        self.atomic.append(path)
        super().write_atomic(path, text)

    def write_json(self, path: Path, data: object) -> None:
        self.plain.append(path)
        super().write_json(path, data)


def _file(root: Path) -> Path:
    return root / ".bull" / "run" / "restart.json"


def _doc(**changes: object) -> str:
    data: dict[str, object] = {
        "format": 1,
        "kind": "usage",
        "reason": "usage limit",
        "since": SINCE.isoformat(),
        "at": AT.isoformat(),
    }
    for key, value in changes.items():
        if value is None and key in ("reason", "since"):
            del data[key]
        else:
            data[key] = value
    return json.dumps(data)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path.resolve()


@pytest.fixture
def err() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def store(root: Path, err: io.StringIO) -> RestartStore:
    return RestartStore(DiskFiles(), root, err)


def test_a_missing_file_reads_as_nothing_pending(
    store: RestartStore, err: io.StringIO
) -> None:
    assert store.read() is None
    assert err.getvalue() == ""


def test_a_usage_restart_roundtrips(store: RestartStore) -> None:
    pending = PendingRestart(RestartKind.USAGE, "usage limit", SINCE, AT)
    store.write(pending)
    assert store.read() == pending


def test_a_boundary_restart_roundtrips_with_no_at(store: RestartStore) -> None:
    pending = PendingRestart(RestartKind.BOUNDARY, "context is large", SINCE, None)
    store.write(pending)
    assert store.read() == pending


def test_write_replaces_the_pending_restart(store: RestartStore) -> None:
    store.write(PendingRestart(RestartKind.USAGE, "first", SINCE, AT))
    second = PendingRestart(RestartKind.BOUNDARY, "second", SINCE, None)
    store.write(second)
    assert store.read() == second


def test_the_file_holds_format_kind_reason_since_and_at(
    store: RestartStore, root: Path
) -> None:
    store.write(PendingRestart(RestartKind.USAGE, "usage limit", SINCE, AT))
    data = json.loads(_file(root).read_text())
    assert set(data) == {"format", "kind", "reason", "since", "at"}
    assert data["format"] == 1
    assert data["kind"] == "usage"
    assert data["reason"] == "usage limit"
    assert datetime.fromisoformat(data["since"]) == SINCE
    assert datetime.fromisoformat(data["at"]) == AT


def test_the_file_holds_a_null_at_for_a_boundary_restart(
    store: RestartStore, root: Path
) -> None:
    store.write(PendingRestart(RestartKind.BOUNDARY, "handoff", SINCE, None))
    data = json.loads(_file(root).read_text())
    assert data["kind"] == "boundary"
    assert data["at"] is None


def test_the_file_is_written_atomically(root: Path) -> None:
    files = AtomicSpy()
    RestartStore(files, root, io.StringIO()).write(
        PendingRestart(RestartKind.BOUNDARY, "handoff", SINCE, None)
    )
    assert _file(root) in files.atomic + files.plain
    assert _file(root).is_file()
    assert [p.name for p in _file(root).parent.iterdir()] == ["restart.json"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json at all",
        "{",
        "[1, 2]",
        '{"format": 1}',
        _doc(format=2),
        _doc(format="1"),
        _doc(reason=None),
        _doc(reason=5),
        _doc(since=None),
        _doc(since=5),
        _doc(at=5),
        _doc(at=["x"]),
        _doc(since="not a time"),
        _doc(at="not a time"),
    ],
)
def test_an_unreadable_file_reads_as_nothing_with_one_stderr_line(
    store: RestartStore, root: Path, err: io.StringIO, text: str
) -> None:
    _file(root).parent.mkdir(parents=True)
    _file(root).write_text(text)
    assert store.read() is None
    lines = err.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("bull: restart.json unreadable, ignored: ")
    assert len(lines[0]) > len("bull: restart.json unreadable, ignored: ")


def test_reading_an_unreadable_file_does_not_delete_it(
    store: RestartStore, root: Path
) -> None:
    _file(root).parent.mkdir(parents=True)
    _file(root).write_text("garbage")
    store.read()
    assert _file(root).read_text() == "garbage"


def test_clear_removes_the_file(store: RestartStore, root: Path) -> None:
    store.write(PendingRestart(RestartKind.USAGE, "usage limit", SINCE, AT))
    store.clear()
    assert not _file(root).exists()
    assert store.read() is None


def test_clear_with_nothing_pending_does_nothing(store: RestartStore) -> None:
    store.clear()
    assert store.read() is None


def test_clear_that_cannot_remove_the_file_prints_one_stderr_line_and_returns(
    store: RestartStore, root: Path, err: io.StringIO
) -> None:
    blocker = _file(root)
    blocker.mkdir(parents=True)
    (blocker / "inner").write_text("x")
    store.clear()
    lines = err.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("bull: couldn't remove restart.json:")
