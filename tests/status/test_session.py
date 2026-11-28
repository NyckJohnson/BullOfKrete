"""Tests for `bull.Modules.status.session`: the session's question and activity."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.mocks import MockClock, MockFiles, sample_layout
from bull.Modules.status.Contracts import (
    Activity,
    Asking,
    SessionState,
    StatusError,
)
from bull.Modules.status.session import LiveSessionStore

LAYOUT = sample_layout()
FILE: Path = LAYOUT.run_dir / "session.json"
T0 = datetime(2026, 11, 7, 12, 0, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 7, 13, 30, 5, tzinfo=UTC)
EMPTY = SessionState(None, None, None)


class RaisingFiles(MockFiles):
    def read_text(self, path: Path) -> str | None:
        raise PermissionError(13, "permission denied", str(path))

    def read_json(self, path: Path) -> object | None:
        raise PermissionError(13, "permission denied", str(path))


class Env:
    def __init__(self, now: datetime = T1, files: MockFiles | None = None) -> None:
        self.files = files if files is not None else MockFiles()
        self.clock = MockClock(now)
        self.store = LiveSessionStore(LAYOUT, self.files, self.clock)

    def seed(self, data: object) -> None:
        self.files.texts[FILE] = json.dumps(data)

    def disk(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.files.texts[FILE])
        return data

    def writes(self) -> list[Any]:
        return [c for c in self.files.calls if c[0] in ("write_json", "write_atomic")]


def valid(**over: object) -> dict[str, object]:
    data: dict[str, object] = {
        "format": 1,
        "asking": {"what": "approve the memo", "since": "2026-11-07T12:00:00Z"},
        "activity": "working",
        "activity_since": "2026-11-07T11:00:00Z",
    }
    data.update(over)
    return data


# --- load ---


def test_load_missing_file_is_empty_state() -> None:
    assert Env().store.load() == EMPTY


def test_load_valid_file_reads_every_field_with_utc_times() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.load()
    assert state.asking == Asking("approve the memo", T0)
    assert state.activity is Activity.WORKING
    assert state.activity_since == T0 - timedelta(hours=1)
    assert state.asking is not None
    assert state.asking.since.utcoffset() == timedelta(0)
    assert state.activity_since is not None
    assert state.activity_since.utcoffset() == timedelta(0)


def test_load_reads_idle_and_null_asking() -> None:
    env = Env()
    env.seed(valid(asking=None, activity="idle"))
    state = env.store.load()
    assert state.asking is None
    assert state.activity is Activity.IDLE


def test_load_converts_offset_times_to_utc() -> None:
    env = Env()
    env.seed(valid(activity_since="2026-11-07T14:00:00+02:00"))
    state = env.store.load()
    assert state.activity_since == T0
    assert state.activity_since is not None
    assert state.activity_since.utcoffset() == timedelta(0)


def test_load_null_activity_fields_read_as_none() -> None:
    env = Env()
    env.seed(valid(asking=None, activity=None, activity_since=None))
    assert env.store.load() == EMPTY


@pytest.mark.parametrize(
    "text",
    ["", "{not json", "[1, 2]", "42", "null", '"text"'],
    ids=["empty", "invalid", "list", "number", "null", "string"],
)
def test_load_unreadable_content_is_empty_state(text: str) -> None:
    env = Env()
    env.files.texts[FILE] = text
    assert env.store.load() == EMPTY


def test_load_unreadable_file_is_empty_state_and_does_not_raise() -> None:
    env = Env(files=RaisingFiles())
    assert env.store.load() == EMPTY


@pytest.mark.parametrize("fmt", [2, 0, "1", None, True])
def test_load_other_format_is_empty_state(fmt: object) -> None:
    env = Env()
    env.seed(valid(format=fmt))
    assert env.store.load() == EMPTY


def test_load_missing_format_is_empty_state() -> None:
    env = Env()
    data = valid()
    del data["format"]
    env.seed(data)
    assert env.store.load() == EMPTY


@pytest.mark.parametrize(
    "over",
    [
        {"asking": "approve"},
        {"asking": {"what": "x"}},
        {"asking": {"since": "2026-11-07T12:00:00Z"}},
        {"asking": {"what": 5, "since": "2026-11-07T12:00:00Z"}},
        {"asking": {"what": "x", "since": "yesterday"}},
        {"asking": {"what": "x", "since": 5}},
        {"asking": {"what": "x", "since": "2026-11-07T12:00:00"}},
        {"asking": []},
        {"activity": "sleeping"},
        {"activity_since": "2026-11-07T12:00:00"},
        {"activity": 3},
        {"activity_since": "noon"},
        {"activity_since": 12},
    ],
)
def test_load_malformed_field_is_empty_state(over: dict[str, object]) -> None:
    env = Env()
    env.seed(valid(**over))
    assert env.store.load() == EMPTY


def test_load_never_writes() -> None:
    env = Env()
    env.seed(valid())
    env.store.load()
    assert env.writes() == []


# --- ask ---


def test_ask_sets_question_with_clock_time() -> None:
    env = Env()
    state = env.store.ask("approve the memo")
    assert state.asking == Asking("approve the memo", T1)


def test_ask_trims_the_question() -> None:
    env = Env()
    state = env.store.ask("  approve the memo \n")
    assert state.asking is not None
    assert state.asking.what == "approve the memo"
    assert env.disk()["asking"]["what"] == "approve the memo"


@pytest.mark.parametrize("what", ["", " ", "  \t\n "])
def test_ask_rejects_empty_question_and_writes_nothing(what: str) -> None:
    env = Env()
    with pytest.raises(StatusError, match="say what you are asking"):
        env.store.ask(what)
    assert env.writes() == []
    assert FILE not in env.files.texts


def test_ask_replaces_an_earlier_question() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.ask("pick a stack")
    assert state.asking == Asking("pick a stack", T1)
    assert env.store.load().asking == Asking("pick a stack", T1)


def test_ask_keeps_activity() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.ask("pick a stack")
    assert state.activity is Activity.WORKING
    assert state.activity_since == T0 - timedelta(hours=1)
    disk = env.disk()
    assert disk["activity"] == "working"
    assert disk["activity_since"] == "2026-11-07T11:00:00Z"


def test_ask_returns_what_load_returns() -> None:
    env = Env()
    state = env.store.ask("pick a stack")
    assert state == env.store.load()


def test_ask_writes_format_1_file_in_data_model_shape() -> None:
    env = Env()
    env.store.ask("approve the memo")
    assert env.disk() == {
        "format": 1,
        "asking": {"what": "approve the memo", "since": "2026-11-07T13:30:05Z"},
        "activity": None,
        "activity_since": None,
    }


def test_ask_writes_through_write_json_to_run_dir() -> None:
    env = Env()
    env.store.ask("approve the memo")
    writes = env.writes()
    assert len(writes) == 1
    assert writes[0][0] == "write_json"
    assert writes[0][1][0] == FILE
    assert FILE == LAYOUT.run_dir / "session.json"


def test_ask_over_a_malformed_file_starts_from_the_empty_state() -> None:
    env = Env()
    env.files.texts[FILE] = "{broken"
    state = env.store.ask("pick a stack")
    assert state == SessionState(Asking("pick a stack", T1), None, None)
    assert env.disk()["format"] == 1


# --- clear_asking ---


def test_clear_asking_removes_the_question() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.clear_asking()
    assert state.asking is None
    assert env.store.load().asking is None


def test_clear_asking_keeps_activity_in_state_and_file() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.clear_asking()
    assert state.activity is Activity.WORKING
    assert state.activity_since == T0 - timedelta(hours=1)
    assert env.disk() == {
        "format": 1,
        "asking": None,
        "activity": "working",
        "activity_since": "2026-11-07T11:00:00Z",
    }


def test_clear_asking_when_none_writes_nothing() -> None:
    env = Env()
    env.seed(valid(asking=None))
    state = env.store.clear_asking()
    assert state.asking is None
    assert state.activity is Activity.WORKING
    assert env.writes() == []


def test_clear_asking_with_no_file_writes_nothing() -> None:
    env = Env()
    assert env.store.clear_asking() == EMPTY
    assert env.writes() == []
    assert FILE not in env.files.texts


# --- set_activity ---


@pytest.mark.parametrize("activity", [Activity.IDLE, Activity.WORKING])
def test_set_activity_sets_activity_with_clock_time(activity: Activity) -> None:
    env = Env()
    state = env.store.set_activity(activity)
    assert state.activity is activity
    assert state.activity_since == T1
    disk = env.disk()
    assert disk["activity"] == activity.value
    assert disk["activity_since"] == "2026-11-07T13:30:05Z"


def test_set_activity_keeps_the_question_by_default() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.set_activity(Activity.IDLE)
    assert state.asking == Asking("approve the memo", T0)
    assert env.disk()["asking"] == {
        "what": "approve the memo",
        "since": "2026-11-07T12:00:00Z",
    }


def test_set_activity_clears_the_question_when_asked() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.set_activity(Activity.WORKING, clear_asking=True)
    assert state.asking is None
    assert state.activity is Activity.WORKING
    assert state.activity_since == T1
    assert env.disk()["asking"] is None
    assert env.store.load() == state


def test_set_activity_clear_asking_false_keeps_the_question() -> None:
    env = Env()
    env.seed(valid())
    state = env.store.set_activity(Activity.IDLE, clear_asking=False)
    assert state.asking is not None


def test_set_activity_replaces_the_earlier_activity() -> None:
    env = Env()
    env.seed(valid(activity="idle"))
    state = env.store.set_activity(Activity.WORKING)
    assert state.activity is Activity.WORKING
    assert state.activity_since == T1


def test_set_activity_writes_format_1_through_write_json() -> None:
    env = Env()
    env.store.set_activity(Activity.IDLE)
    writes = env.writes()
    assert len(writes) == 1
    assert writes[0][0] == "write_json"
    assert writes[0][1][0] == FILE
    assert env.disk() == {
        "format": 1,
        "asking": None,
        "activity": "idle",
        "activity_since": "2026-11-07T13:30:05Z",
    }


# --- naive clock ---


def test_naive_clock_time_gives_utc_aware_times_and_z_suffix() -> None:
    naive = datetime(2026, 11, 7, 13, 30, 5)
    env = Env(now=naive)
    asked = env.store.ask("pick a stack")
    assert asked.asking is not None
    assert asked.asking.since.utcoffset() == timedelta(0)
    assert env.disk()["asking"]["since"].endswith("Z")
    state = env.store.set_activity(Activity.WORKING)
    assert state.activity_since is not None
    assert state.activity_since.utcoffset() == timedelta(0)
    assert env.disk()["activity_since"].endswith("Z")


# --- isolation ---


def test_writes_touch_only_session_file() -> None:
    env = Env()
    env.store.ask("pick a stack")
    env.store.set_activity(Activity.WORKING, clear_asking=True)
    env.store.clear_asking()
    assert set(env.files.texts) == {FILE}
    assert LAYOUT.status_file not in env.files.texts
