"""Tests for `bull.Modules.appinit.registry` (spec: appinit Behavior spec, "Registry (feature gui)").

Construction: `LiveAppRegistry(layouts, files, clock, tmux)`; the file is
`layouts.user_config_dir() / "apps.json"`.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.appinit.Contracts import AppKind
from bull.Modules.appinit.mocks import MockTmux
from bull.Modules.appinit.registry import LiveAppRegistry
from bull.Modules.foundation.Contracts import BullError, FileFormatError, Files
from bull.Modules.foundation.mocks import MockClock, MockLayouts
from bull.Modules.night.mocks import SAMPLE_LINE, MockNightReports

NOW = datetime(2026, 11, 20, 9, 30, 0, tzinfo=UTC)


class DiskFiles(Files):
    """`Files` over the real disk, counting writes."""

    def __init__(self) -> None:
        self.writes = 0

    def read_text(self, path: Path) -> str | None:
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write_atomic(self, path: Path, text: str) -> None:
        self.writes += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def read_json(self, path: Path) -> object | None:
        text = self.read_text(path)
        if text is None:
            return None
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError as e:
            raise FileFormatError(f"{path}: invalid JSON: {e.msg}") from e
        return data

    def write_json(self, path: Path, data: object) -> None:
        self.write_atomic(path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    def append_line(self, path: Path, line: str) -> None:
        self.write_atomic(path, (self.read_text(path) or "") + line + "\n")


class Layouts(MockLayouts):
    def __init__(self, config: Path) -> None:
        super().__init__()
        self.config = config

    def user_config_dir(self) -> Path:
        return self.config


class Setup:
    def __init__(self, base: Path) -> None:
        self.base = base.resolve()
        self.config = self.base / "config"
        self.file = self.config / "apps.json"
        self.files = DiskFiles()
        self.tmux = MockTmux()
        self.tmux.running_names = set()
        self.clock = MockClock(NOW)
        self.registry = LiveAppRegistry(
            Layouts(self.config), self.files, self.clock, self.tmux
        )

    def folder(self, name: str) -> Path:
        path = self.base / "code" / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def stored(self) -> dict[str, object]:
        data: dict[str, object] = json.loads(self.file.read_text(encoding="utf-8"))
        return data


@pytest.fixture
def s(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def apps_of(s: Setup) -> list[dict[str, object]]:
    apps = s.stored()["apps"]
    assert isinstance(apps, list)
    return apps


# record


def test_record_a_new_app_returns_true_and_stores_path_kind_and_time(s: Setup) -> None:
    root = s.folder("tally")
    assert s.registry.record(root, AppKind.APP) is True
    data = s.stored()
    assert data["format"] == 1
    apps = apps_of(s)
    assert len(apps) == 1
    assert apps[0]["path"] == str(root)
    assert apps[0]["kind"] == "app"
    added = apps[0]["added"]
    assert isinstance(added, str)
    assert datetime.fromisoformat(added) == NOW


def test_record_stores_a_stack_kind(s: Setup) -> None:
    root = s.folder("stacks")
    assert s.registry.record(root, AppKind.STACK) is True
    assert apps_of(s)[0]["kind"] == "stack"


def test_record_the_same_path_and_kind_writes_nothing(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    writes = s.files.writes
    before = s.file.read_text(encoding="utf-8")
    s.clock.time = datetime(2027, 1, 1, tzinfo=UTC)
    assert s.registry.record(root, AppKind.APP) is False
    assert s.files.writes == writes
    assert s.file.read_text(encoding="utf-8") == before
    assert len(apps_of(s)) == 1


def test_record_another_kind_updates_the_kind_and_returns_true(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    assert s.registry.record(root, AppKind.STACK) is True
    apps = apps_of(s)
    assert len(apps) == 1
    assert apps[0]["kind"] == "stack"


def test_record_stores_the_absolute_resolved_path(s: Setup) -> None:
    root = s.folder("tally")
    link = s.base / "link"
    link.symlink_to(root, target_is_directory=True)
    s.registry.record(link, AppKind.APP)
    assert apps_of(s)[0]["path"] == str(root)
    assert s.registry.record(root, AppKind.APP) is False


def test_record_makes_a_relative_path_absolute(
    s: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = s.folder("tally")
    monkeypatch.chdir(root.parent)
    s.registry.record(Path("tally"), AppKind.APP)
    assert apps_of(s)[0]["path"] == str(root)


def test_record_keeps_other_entries(s: Setup) -> None:
    a, b = s.folder("a"), s.folder("b")
    s.registry.record(a, AppKind.APP)
    s.registry.record(b, AppKind.APP)
    assert sorted(str(e["path"]) for e in apps_of(s)) == sorted([str(a), str(b)])


def test_record_creates_the_config_folder(s: Setup) -> None:
    assert not s.config.exists()
    s.registry.record(s.folder("tally"), AppKind.APP)
    assert s.file.is_file()


# entries


def test_entries_is_empty_without_a_registry_file(s: Setup) -> None:
    assert s.registry.entries() == []
    assert not s.file.exists()


def test_entries_describe_each_registered_folder(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    [entry] = s.registry.entries()
    assert entry.name == "tally"
    assert entry.path == root
    assert entry.kind is AppKind.APP
    assert entry.exists is True
    assert entry.tmux_session == s.tmux.session_name(root)
    assert entry.running is False


def night_registry(s: Setup, night: MockNightReports) -> LiveAppRegistry:
    return LiveAppRegistry(Layouts(s.config), s.files, s.clock, s.tmux, night)


def test_entries_carry_the_unseen_night_line_of_an_existing_app(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    night = MockNightReports()
    [entry] = night_registry(s, night).entries()
    assert entry.night == SAMPLE_LINE
    assert ("unseen_line", (root,)) in night.calls


def test_entries_night_is_none_when_nothing_is_unseen(s: Setup) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    night = MockNightReports()
    night.line = None
    [entry] = night_registry(s, night).entries()
    assert entry.night is None


def test_entries_night_is_none_for_a_stack_repo(s: Setup) -> None:
    s.registry.record(s.folder("stacks"), AppKind.STACK)
    [entry] = night_registry(s, MockNightReports()).entries()
    assert entry.night is None


def test_entries_night_is_none_for_a_missing_folder(s: Setup) -> None:
    root = s.folder("gone")
    s.registry.record(root, AppKind.APP)
    shutil.rmtree(root)
    [entry] = night_registry(s, MockNightReports()).entries()
    assert entry.exists is False
    assert entry.night is None


@pytest.mark.parametrize("error", [BullError("cannot read"), OSError("disk")])
def test_entries_night_is_none_when_reading_the_line_fails(
    s: Setup, error: Exception
) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    night = MockNightReports()
    night.errors["unseen_line"] = error
    [entry] = night_registry(s, night).entries()
    assert entry.night is None
    assert entry.name == "tally"


_WARNING = "bull: night record unreadable, skipped: "


class _FailingFor(MockNightReports):
    """Raises `error` for the apps named in `failing`; reads normally for the rest."""

    def __init__(self, error: Exception, failing: set[str]) -> None:
        super().__init__()
        self._error = error
        self._failing = failing

    def unseen_line(self, app: Path) -> str | None:
        if app.name in self._failing:
            raise self._error
        return super().unseen_line(app)


_NIGHT_ERRORS = [
    (BullError("bad record"), "bad record"),
    (BullError("bad record", "run it again"), "bad record (run it again)"),
    (OSError("unreadable"), "OSError: unreadable"),
]


@pytest.mark.parametrize(("error", "text"), _NIGHT_ERRORS)
def test_an_unreadable_night_record_warns_on_stderr_and_skips_only_that_app(
    s: Setup,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    text: str,
) -> None:
    for name in ("alpha", "broken", "omega"):
        s.registry.record(s.folder(name), AppKind.APP)
    entries = night_registry(s, _FailingFor(error, {"broken"})).entries()
    by_name = {e.name: e for e in entries}
    assert by_name["broken"].night is None
    assert by_name["alpha"].night == SAMPLE_LINE
    assert by_name["omega"].night == SAMPLE_LINE
    captured = capsys.readouterr()
    assert captured.err == f"{_WARNING}{text}\n"
    assert captured.out == ""


def test_each_failing_app_gets_its_own_warning_line(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("one", "two", "fine"):
        s.registry.record(s.folder(name), AppKind.APP)
    night = _FailingFor(BullError("bad record"), {"one", "two"})
    entries = night_registry(s, night).entries()
    assert {e.name: e.night for e in entries}["fine"] == SAMPLE_LINE
    err_lines = capsys.readouterr().err.splitlines()
    assert err_lines == [f"{_WARNING}bad record"] * 2


def test_a_readable_night_record_writes_nothing_to_stderr(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    night_registry(s, MockNightReports()).entries()
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == ""


def test_no_night_line_and_no_failure_writes_nothing_to_stderr(
    s: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    s.registry.record(s.folder("stacks"), AppKind.STACK)
    night = MockNightReports()
    night.line = None
    night_registry(s, night).entries()
    assert capsys.readouterr().err == ""


def test_entries_night_is_none_without_a_night_argument(s: Setup) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    [entry] = s.registry.entries()
    assert entry.night is None


def test_entries_report_a_running_session(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    s.tmux.running_names = {s.tmux.session_name(root)}
    [entry] = s.registry.entries()
    assert entry.running is True


def test_entries_report_not_running_when_tmux_is_unavailable(s: Setup) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    s.tmux.running_names = {s.tmux.session_name(root)}
    s.tmux.is_available = False
    [entry] = s.registry.entries()
    assert entry.running is False


def test_entries_report_a_gone_folder_as_missing(s: Setup) -> None:
    root = s.folder("recipes")
    s.registry.record(root, AppKind.APP)
    shutil.rmtree(root)
    [entry] = s.registry.entries()
    assert entry.exists is False
    assert entry.name == "recipes"


def test_entries_are_sorted_by_name_then_path(s: Setup) -> None:
    paths = [
        s.base / "z" / "alpha",
        s.base / "a" / "beta",
        s.base / "b" / "alpha",
        s.base / "a" / "alpha",
    ]
    for p in paths:
        p.mkdir(parents=True)
        s.registry.record(p, AppKind.APP)
    got = [(e.name, e.path) for e in s.registry.entries()]
    assert got == [
        ("alpha", s.base / "a" / "alpha"),
        ("alpha", s.base / "b" / "alpha"),
        ("alpha", s.base / "z" / "alpha"),
        ("beta", s.base / "a" / "beta"),
    ]


def test_entries_read_an_existing_file(s: Setup) -> None:
    root = s.folder("tally")
    s.config.mkdir()
    s.file.write_text(
        json.dumps(
            {
                "format": 1,
                "apps": [
                    {
                        "path": str(root),
                        "kind": "stack",
                        "added": "2026-01-01T00:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    [entry] = s.registry.entries()
    assert entry.kind is AppKind.STACK
    assert entry.path == root


# forget


def test_forget_removes_only_the_entry_and_never_the_folder(s: Setup) -> None:
    a, b = s.folder("a"), s.folder("b")
    s.registry.record(a, AppKind.APP)
    s.registry.record(b, AppKind.APP)
    (a / "keep.txt").write_text("x", encoding="utf-8")
    s.registry.forget(a)
    assert [e.path for e in s.registry.entries()] == [b]
    assert (a / "keep.txt").read_text(encoding="utf-8") == "x"
    assert s.stored()["format"] == 1


def test_forget_works_when_the_folder_is_gone(s: Setup) -> None:
    root = s.folder("gone")
    s.registry.record(root, AppKind.APP)
    shutil.rmtree(root)
    s.registry.forget(root)
    assert s.registry.entries() == []


def test_forget_normalizes_the_path(s: Setup) -> None:
    root = s.folder("tally")
    s.folder("other")
    s.registry.record(root, AppKind.APP)
    s.registry.forget(root.parent / "other" / ".." / "tally")
    assert s.registry.entries() == []


def test_forget_makes_a_relative_path_absolute(
    s: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = s.folder("tally")
    s.registry.record(root, AppKind.APP)
    monkeypatch.chdir(root.parent)
    s.registry.forget(Path("tally"))
    assert s.registry.entries() == []


def test_forget_expands_the_home_folder(
    s: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = s.base / "home"
    root = home / "tally"
    root.mkdir(parents=True)
    s.registry.record(root, AppKind.APP)
    monkeypatch.setenv("HOME", str(home))
    s.registry.forget(Path("~/tally"))
    assert s.registry.entries() == []


def test_forget_an_unregistered_path_is_an_error_with_a_fix(s: Setup) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    other = s.base / "code" / "nope"
    with pytest.raises(BullError) as caught:
        s.registry.forget(other)
    assert caught.value.message == f"{other} is not registered"
    assert caught.value.fix == "see `bull apps`"
    assert len(s.registry.entries()) == 1


def _linked(s: Setup) -> tuple[Path, Path]:
    """A real folder `real/app` and the same folder reached through `link/app`."""
    real = s.base / "real"
    (real / "app").mkdir(parents=True)
    link = s.base / "link"
    link.symlink_to(real, target_is_directory=True)
    return real / "app", link / "app"


def test_forget_by_a_symlinked_path_finds_the_resolved_entry(s: Setup) -> None:
    real_app, linked_app = _linked(s)
    s.registry.record(linked_app, AppKind.APP)
    assert [e.path for e in s.registry.entries()] == [real_app]
    s.registry.forget(linked_app)
    assert s.registry.entries() == []
    assert real_app.is_dir()


def test_forget_by_a_symlinked_path_works_when_the_folder_is_gone(s: Setup) -> None:
    real_app, linked_app = _linked(s)
    s.registry.record(linked_app, AppKind.APP)
    shutil.rmtree(real_app)
    s.registry.forget(linked_app)
    assert s.registry.entries() == []


def test_forget_matches_a_path_listed_as_given_before_resolving(s: Setup) -> None:
    _, linked_app = _linked(s)
    s.config.mkdir()
    s.file.write_text(
        json.dumps(
            {
                "format": 1,
                "apps": [
                    {
                        "path": str(linked_app),
                        "kind": "app",
                        "added": "2026-01-01T00:00:00Z",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    s.registry.forget(linked_app)
    assert s.registry.entries() == []


def test_forget_unlisted_symlinked_path_names_the_path_as_given(s: Setup) -> None:
    _, linked_app = _linked(s)
    s.registry.record(s.folder("tally"), AppKind.APP)
    with pytest.raises(BullError) as caught:
        s.registry.forget(linked_app)
    assert caught.value.message == f"{linked_app} is not registered"
    assert caught.value.fix == "see `bull apps`"
    assert len(s.registry.entries()) == 1


@pytest.mark.parametrize("failure", [OSError("loop"), RuntimeError("loop")])
def test_forget_an_unresolvable_unlisted_path_counts_as_not_listed(
    s: Setup, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    s.registry.record(s.folder("tally"), AppKind.APP)
    before = s.file.read_text(encoding="utf-8")
    writes = s.files.writes
    bad = s.base / "code" / "loopy"
    real_resolve = Path.resolve

    def resolve(self: Path, strict: bool = False) -> Path:
        if self.name == "loopy":
            raise failure
        return real_resolve(self, strict)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(BullError) as caught:
        s.registry.forget(bad)
    assert caught.value.message == f"{bad} is not registered"
    assert caught.value.fix == "see `bull apps`"
    assert s.file.read_text(encoding="utf-8") == before
    assert s.files.writes == writes
    assert len(apps_of(s)) == 1


def test_forget_with_no_registry_file_is_not_registered(s: Setup) -> None:
    other = s.base / "nope"
    with pytest.raises(BullError) as caught:
        s.registry.forget(other)
    assert caught.value.message == f"{other} is not registered"


# the file


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[]",
        '"apps"',
        '{"format": 1}',
        '{"format": 1, "apps": {}}',
        '{"format": 1, "apps": [{"kind": "app", "added": "2026-01-01T00:00:00Z"}]}',
        '{"format": 1, "apps": ["x"]}',
        '{"apps": []}',
        '{"format": 1, "apps": [{"path": "/x", "kind": "widget", "added": "2026-01-01T00:00:00Z"}]}',
        '{"format": 1, "apps": [{"path": "/x", "added": "2026-01-01T00:00:00Z"}]}',
        '{"format": 1, "apps": [{"path": "/x", "kind": null, "added": "2026-01-01T00:00:00Z"}]}',
    ],
)
def test_an_invalid_file_raises_a_file_format_error_naming_it(
    s: Setup, text: str
) -> None:
    s.config.mkdir()
    s.file.write_text(text, encoding="utf-8")
    with pytest.raises(FileFormatError) as caught:
        s.registry.entries()
    assert "apps.json" in caught.value.message


def test_an_invalid_file_is_never_overwritten_by_record(s: Setup) -> None:
    s.config.mkdir()
    s.file.write_text("{not json", encoding="utf-8")
    with pytest.raises(FileFormatError):
        s.registry.record(s.folder("tally"), AppKind.APP)
    assert s.file.read_text(encoding="utf-8") == "{not json"


@pytest.mark.parametrize("call", ["entries", "record", "forget"])
def test_a_newer_format_is_refused_with_an_upgrade_fix(s: Setup, call: str) -> None:
    root = s.folder("tally")
    s.config.mkdir()
    text = json.dumps({"format": 2, "apps": []})
    s.file.write_text(text, encoding="utf-8")
    with pytest.raises(BullError) as caught:
        if call == "entries":
            s.registry.entries()
        elif call == "record":
            s.registry.record(root, AppKind.APP)
        else:
            s.registry.forget(root)
    assert "apps.json" in caught.value.message
    assert caught.value.fix == "upgrade bull"
    assert s.file.read_text(encoding="utf-8") == text
