"""Tests for `bull.Modules.night.record`, feature night-run.

record.py names no public functions, so the record format (Data models) is checked through
`NightReports.latest`: the record JSON is written by hand, the disk is real (a temporary folder).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import FileFormatError, Files
from bull.Modules.foundation.mocks import MockLayouts
from bull.Modules.mergequeue.Contracts import PushOutcome, PushResult
from bull.Modules.night.Contracts import (
    AfterMerge,
    Merged,
    NightOutcome,
    NightRecord,
    Question,
    SessionOutcome,
    SessionRun,
    Waiting,
)
from bull.Modules.night.record import (
    read_record,
    record_name,
)
from bull.Modules.night.record import (
    write_record as write_night,
)
from bull.Modules.night.report import LiveNightReports, render_report
from bull.Modules.status.Contracts import ActiveFeature, Track


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise FileFormatError(f"{path}: invalid JSON: {e.msg}") from e

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")


def night_dir(app: Path) -> Path:
    return app / ".bull" / "run" / "night"


def base_json(name: str = "2026-12-08", **over: object) -> dict[str, object]:
    data: dict[str, object] = {
        "format": 1,
        "name": name,
        "started": "2026-12-08T09:00:04Z",
        "finished": None,
        "outcome": "nothing-queued",
        "reason": "",
        "night_branch": None,
        "main_moved": False,
        "main_reason": "",
        "merged": [],
        "fixed": [],
        "fixes_used": 0,
        "waiting": [],
        "questions": [],
        "session": None,
        "worktree_kept": None,
        "after_merge": None,
        "set_aside": None,
    }
    data.update(over)
    return data


def write_record(app: Path, data: dict[str, object]) -> Path:
    path = night_dir(app) / f"{data['name']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def app(tmp_path: Path) -> Path:
    root = tmp_path / "pomodoro"
    root.mkdir()
    return root


@pytest.fixture
def reports(tmp_path: Path) -> LiveNightReports:
    return LiveNightReports(MockLayouts(tmp_path), DiskFiles())


def test_reads_a_full_record_with_every_field(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(
        app,
        base_json(
            finished="2026-12-08T11:42:37Z",
            outcome="ran",
            reason="all good",
            night_branch="night/2026-12-08",
            main_moved=True,
            main_reason="",
            merged=[{"slug": "a", "sha": "abc123", "tag": "feature/a/accepted"}],
            fixed=["a"],
            fixes_used=2,
            waiting=[{"slug": "b", "outcome": "asks", "detail": ["x", "y"]}],
            questions=[{"slug": "b", "text": "Where we are: ..."}],
            session={"outcome": "usage-limit", "detail": "stopped"},
            worktree_kept="/tmp/wt",
            after_merge={"argv": ["make", "x"], "exit_code": 3, "output": "boom"},
        ),
    )
    rec = reports.latest(app)
    assert rec is not None
    assert rec.name == "2026-12-08"
    assert rec.started == datetime(2026, 12, 8, 9, 0, 4, tzinfo=UTC)
    assert rec.finished == datetime(2026, 12, 8, 11, 42, 37, tzinfo=UTC)
    assert rec.outcome is NightOutcome.RAN
    assert rec.reason == "all good"
    assert rec.night_branch == "night/2026-12-08"
    assert rec.main_moved is True
    assert rec.merged == (Merged("a", "abc123", "feature/a/accepted"),)
    assert rec.fixed == ("a",)
    assert rec.fixes_used == 2
    assert rec.waiting == (Waiting("b", "asks", ("x", "y")),)
    assert rec.questions == (Question("b", "Where we are: ..."),)
    assert rec.session == SessionRun(SessionOutcome.USAGE_LIMIT, "stopped")
    assert rec.worktree_kept == Path("/tmp/wt")
    assert rec.after_merge == AfterMerge(("make", "x"), 3, "boom")
    assert rec.set_aside is None


def test_reads_null_fields_as_none(app: Path, reports: LiveNightReports) -> None:
    write_record(app, base_json())
    rec = reports.latest(app)
    assert isinstance(rec, NightRecord)
    assert rec.finished is None
    assert rec.night_branch is None
    assert rec.session is None
    assert rec.worktree_kept is None
    assert rec.after_merge is None
    assert rec.set_aside is None
    assert rec.merged == ()
    assert rec.app == app


def test_reads_the_set_aside_feature(app: Path, reports: LiveNightReports) -> None:
    write_record(
        app,
        base_json(
            set_aside={
                "slug": "other",
                "stage": 5,
                "checkpoints": ["outline-approved"],
                "applied_contracts": ["night"],
                "standalone_tweak": True,
            }
        ),
    )
    rec = reports.latest(app)
    assert rec is not None and rec.set_aside is not None
    assert rec.set_aside.slug == "other"
    assert rec.set_aside.track.stage == 5
    assert rec.set_aside.track.checkpoints == ("outline-approved",)
    assert rec.set_aside.applied_contracts == ("night",)
    assert rec.set_aside.standalone_tweak is True


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("ran", NightOutcome.RAN),
        ("nothing-queued", NightOutcome.NOTHING),
        ("missed", NightOutcome.MISSED),
        ("skipped", NightOutcome.SKIPPED),
    ],
)
def test_reads_each_outcome(
    app: Path, reports: LiveNightReports, text: str, outcome: NightOutcome
) -> None:
    write_record(app, base_json(outcome=text))
    rec = reports.latest(app)
    assert rec is not None and rec.outcome is outcome


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("finished", SessionOutcome.FINISHED),
        ("usage-limit", SessionOutcome.USAGE_LIMIT),
        ("cut-off", SessionOutcome.CUT_OFF),
        ("failed", SessionOutcome.FAILED),
    ],
)
def test_reads_each_session_outcome(
    app: Path, reports: LiveNightReports, text: str, outcome: SessionOutcome
) -> None:
    write_record(app, base_json(session={"outcome": text, "detail": "d"}))
    rec = reports.latest(app)
    assert rec is not None and rec.session is not None
    assert rec.session.outcome is outcome


def test_a_record_that_is_not_json_raises_naming_the_file(
    app: Path, reports: LiveNightReports
) -> None:
    path = night_dir(app) / "2026-12-08.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    with pytest.raises(FileFormatError) as e:
        reports.latest(app)
    assert "2026-12-08.json" in str(e.value)


def test_a_record_missing_a_field_raises_naming_the_file(
    app: Path, reports: LiveNightReports
) -> None:
    data = base_json()
    del data["outcome"]
    path = write_record(app, data)
    with pytest.raises(FileFormatError) as e:
        reports.latest(app)
    assert path.name in str(e.value)


def test_a_record_with_an_unknown_outcome_raises(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json(outcome="exploded"))
    with pytest.raises(FileFormatError):
        reports.latest(app)


def test_a_record_that_is_not_an_object_raises(
    app: Path, reports: LiveNightReports
) -> None:
    path = night_dir(app) / "2026-12-08.json"
    path.parent.mkdir(parents=True)
    path.write_text("[1, 2]")
    with pytest.raises(FileFormatError):
        reports.latest(app)


# read_record / write_record / record_name


def full_record(app: Path) -> NightRecord:
    return NightRecord(
        name="2026-12-08",
        app=app,
        started=datetime(2026, 12, 8, 9, 0, 4, tzinfo=UTC),
        finished=datetime(2026, 12, 8, 11, 42, 37, tzinfo=UTC),
        outcome=NightOutcome.RAN,
        reason="r",
        night_branch="night/2026-12-08",
        main_moved=False,
        main_reason="main moved",
        merged=(Merged("a", "abc123def456", "feature/a/accepted"),),
        fixed=("a",),
        fixes_used=2,
        waiting=(Waiting("b", "conflict", ("one", "two")),),
        questions=(Question("b", "Where we are: x\nOptions: 1"),),
        session=SessionRun(SessionOutcome.CUT_OFF, "late"),
        worktree_kept=Path("/tmp/wt"),
        after_merge=AfterMerge(("make", "t"), 1, "out"),
        set_aside=ActiveFeature("other", Track(4, ("setup",)), ("night",), True),
    )


def test_write_then_read_gives_an_equal_record(tmp_path: Path) -> None:
    rec = full_record(tmp_path)
    path = write_night(DiskFiles(), tmp_path / "night", rec)
    assert path == tmp_path / "night" / "2026-12-08.json"
    assert read_record(DiskFiles(), path) == rec


def test_round_trip_with_nulls_and_empty_lists(tmp_path: Path) -> None:
    rec = NightRecord(
        "2026-12-09",
        tmp_path,
        datetime(2026, 12, 9, 1, 0, tzinfo=UTC),
        None,
        NightOutcome.NOTHING,
        "",
        None,
        False,
        "",
        (),
        (),
        0,
        (),
        (),
        None,
        None,
        None,
        None,
    )
    path = write_night(DiskFiles(), tmp_path / "night", rec)
    assert read_record(DiskFiles(), path) == rec


def test_write_record_writes_the_markdown_beside_the_json(tmp_path: Path) -> None:
    rec = full_record(tmp_path)
    folder = tmp_path / "night"
    write_night(DiskFiles(), folder, rec)
    md = folder / "2026-12-08.md"
    assert md.exists()
    assert md.read_text() == render_report(rec)


def test_write_record_overwrites_the_same_name(tmp_path: Path) -> None:
    rec = full_record(tmp_path)
    folder = tmp_path / "night"
    write_night(DiskFiles(), folder, rec)
    path = write_night(DiskFiles(), folder, replace(rec, fixes_used=5))
    assert read_record(DiskFiles(), path).fixes_used == 5


def test_read_record_raises_naming_a_malformed_file(tmp_path: Path) -> None:
    path = tmp_path / "2026-12-08.json"
    path.write_text("{oops")
    with pytest.raises(FileFormatError) as e:
        read_record(DiskFiles(), path)
    assert "2026-12-08.json" in str(e.value)


def test_record_name_is_the_date_when_free(tmp_path: Path) -> None:
    assert record_name(tmp_path / "night", date(2026, 12, 8)) == "2026-12-08"


def test_record_name_adds_2_then_3_when_taken(tmp_path: Path) -> None:
    folder = tmp_path / "night"
    folder.mkdir()
    (folder / "2026-12-08.json").write_text("{}")
    assert record_name(folder, date(2026, 12, 8)) == "2026-12-08-2"
    (folder / "2026-12-08-2.json").write_text("{}")
    assert record_name(folder, date(2026, 12, 8)) == "2026-12-08-3"


def test_record_name_ignores_other_days(tmp_path: Path) -> None:
    folder = tmp_path / "night"
    folder.mkdir()
    (folder / "2026-12-07.json").write_text("{}")
    assert record_name(folder, date(2026, 12, 8)) == "2026-12-08"


# coverage triage


def test_a_missing_record_file_is_a_format_error_naming_it(tmp_path: Path) -> None:
    path = tmp_path / "2026-12-08.json"
    with pytest.raises(FileFormatError) as e:
        read_record(DiskFiles(), path)
    assert "2026-12-08.json" in str(e.value)


def test_read_record_keeps_the_app_a_record_names(app: Path, tmp_path: Path) -> None:
    other = tmp_path / "somewhere-else"
    path = write_record(app, base_json(app=str(other)))
    assert read_record(DiskFiles(), path).app == other


def test_a_record_without_app_takes_the_app_it_sits_in(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json())
    rec = reports.latest(app)
    assert rec is not None
    assert rec.app == app


def test_a_record_outside_the_night_folder_without_app_takes_the_folder_above(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "scratch" / "records"
    folder.mkdir(parents=True)
    path = folder / "2026-12-08.json"
    path.write_text(json.dumps(base_json()))
    assert read_record(DiskFiles(), path).app == folder.parent


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", 5),
        ("reason", 3),
        ("main_moved", "yes"),
        ("main_reason", None),
        ("fixes_used", "two"),
        ("fixed", "a"),
        ("fixed", [1]),
        ("merged", {"slug": "a"}),
        ("merged", ["a"]),
        ("merged", [{"slug": "a", "sha": 1, "tag": "t"}]),
        ("waiting", "x"),
        ("waiting", [{"slug": "a", "outcome": "failed", "detail": "no"}]),
        ("questions", [{"slug": "a"}]),
        ("night_branch", 4),
        ("worktree_kept", 4),
        ("session", "finished"),
        ("session", {"outcome": "finished", "detail": 3}),
        ("after_merge", {"argv": "make", "exit_code": 0, "output": ""}),
        ("after_merge", {"argv": ["make"], "exit_code": "0", "output": ""}),
        ("outcome", 7),
    ],
)
def test_a_record_field_of_the_wrong_type_is_a_format_error_naming_the_file(
    app: Path, reports: LiveNightReports, field: str, value: object
) -> None:
    path = write_record(app, base_json(**{field: value}))
    with pytest.raises(FileFormatError) as e:
        reports.latest(app)
    assert path.name in str(e.value)


@pytest.mark.parametrize("field", ["started", "finished"])
@pytest.mark.parametrize("bad", ["yesterday", "2026-13-40T99:00:00Z", 12, ""])
def test_a_record_time_that_is_not_iso_is_a_format_error(
    app: Path, reports: LiveNightReports, field: str, bad: object
) -> None:
    path = write_record(app, base_json(**{field: bad}))
    with pytest.raises(FileFormatError) as e:
        reports.latest(app)
    assert path.name in str(e.value)


def test_a_record_with_an_unknown_session_outcome_is_a_format_error(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json(session={"outcome": "exploded", "detail": ""}))
    with pytest.raises(FileFormatError):
        reports.latest(app)


def test_a_set_aside_feature_of_the_wrong_shape_is_a_format_error(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json(set_aside="beta"))
    with pytest.raises(FileFormatError):
        reports.latest(app)


# feature push-after-merge: the record's `push`

PUSH_JSON = {
    "outcome": "pushed",
    "remote": "origin",
    "refs": ["main", "feature/a/accepted"],
    "detail": [],
}


def test_a_record_without_push_reads_as_push_none(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json())
    rec = reports.latest(app)
    assert rec is not None and rec.push is None


def test_a_record_with_push_null_reads_as_push_none(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json(push=None))
    rec = reports.latest(app)
    assert rec is not None and rec.push is None


def test_reads_a_push_from_the_record_json(
    app: Path, reports: LiveNightReports
) -> None:
    write_record(app, base_json(push=PUSH_JSON))
    rec = reports.latest(app)
    assert rec is not None
    assert rec.push == PushResult(
        PushOutcome.PUSHED, "origin", ("main", "feature/a/accepted"), ()
    )


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("pushed", PushOutcome.PUSHED),
        ("up-to-date", PushOutcome.UP_TO_DATE),
        ("no-remote", PushOutcome.NO_REMOTE),
        ("failed", PushOutcome.FAILED),
    ],
)
def test_reads_each_push_outcome(
    app: Path, reports: LiveNightReports, text: str, outcome: PushOutcome
) -> None:
    push = {"outcome": text, "remote": None, "refs": [], "detail": ["x"]}
    write_record(app, base_json(push=push))
    rec = reports.latest(app)
    assert rec is not None
    assert rec.push == PushResult(outcome, None, (), ("x",))


@pytest.mark.parametrize(
    "push",
    [
        PushResult(PushOutcome.PUSHED, "origin", ("main", "feature/a/accepted"), ()),
        PushResult(PushOutcome.UP_TO_DATE, "origin", (), ()),
        PushResult(PushOutcome.NO_REMOTE, None, (), ()),
        PushResult(
            PushOutcome.FAILED,
            "origin",
            ("feature/a/accepted",),
            ("main (rejected: non-fast-forward)", "second"),
        ),
        PushResult(PushOutcome.FAILED, None, (), ("boom",)),
    ],
)
def test_a_record_with_push_round_trips(tmp_path: Path, push: PushResult) -> None:
    rec = replace(full_record(tmp_path), push=push)
    path = write_night(DiskFiles(), tmp_path / "night", rec)
    assert read_record(DiskFiles(), path) == rec


def test_a_written_record_without_push_stays_format_1_and_reads_back_none(
    tmp_path: Path,
) -> None:
    rec = full_record(tmp_path)
    path = write_night(DiskFiles(), tmp_path / "night", rec)
    assert json.loads(path.read_text())["format"] == 1
    assert read_record(DiskFiles(), path).push is None


@pytest.mark.parametrize(
    "push",
    [
        {**PUSH_JSON, "outcome": "exploded"},
        {**PUSH_JSON, "outcome": 3},
        {**PUSH_JSON, "remote": 5},
        {**PUSH_JSON, "refs": "main"},
        {**PUSH_JSON, "refs": ["main", 2]},
        {**PUSH_JSON, "detail": "x"},
        {**PUSH_JSON, "detail": [1]},
        "pushed",
        ["pushed"],
    ],
)
def test_a_push_of_the_wrong_shape_is_a_format_error_naming_the_file(
    app: Path, reports: LiveNightReports, push: object
) -> None:
    path = write_record(app, base_json(push=push))
    with pytest.raises(FileFormatError) as e:
        reports.latest(app)
    assert path.name in str(e.value)
