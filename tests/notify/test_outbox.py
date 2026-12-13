"""Tests for `bull.Modules.notify.outbox` (feature phone-notifications).

Real files in `tmp_path` (the outbox lists and moves files, which the in-memory
`MockFiles` cannot do): `LiveFiles`, a layouts double whose user dirs live under
`tmp_path`, and a `MockClock` the tests advance.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockClock, MockLayouts
from bull.Modules.notify.Contracts import Notice, NoticeKind
from bull.Modules.notify.outbox import LiveOutbox

T0 = datetime(2026, 12, 11, 21, 4, 12, tzinfo=UTC)


class TmpLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__()
        self.base = base

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


def notice(
    app: str = "/apps/pomodoro", reason: str = "asks: approve", **kw: object
) -> Notice:
    fields: dict[str, object] = {
        "app": Path(app),
        "kind": NoticeKind.STOPPED,
        "reason": reason,
        "detail": "last message",
        "time": T0,
    }
    fields.update(kw)
    return Notice(**fields)  # type: ignore[arg-type]


class Rig:
    def __init__(self, base: Path) -> None:
        self.data = base / "data" / "notify"
        self.outbox_dir = self.data / "outbox"
        self.pid_file = self.data / "relay.pid"
        self.clock = MockClock(T0)
        self.outbox = LiveOutbox(TmpLayouts(base), LiveFiles(), self.clock)

    def relay(self, pid: object) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        self.pid_file.write_text(str(pid))

    def files(self) -> list[Path]:
        if not self.outbox_dir.exists():
            return []
        return sorted(p for p in self.outbox_dir.iterdir() if p.is_file())


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_no_relay_when_pid_file_is_missing(rig: Rig) -> None:
    assert rig.outbox.relay_running() is False


def test_relay_running_when_pid_names_a_live_process(rig: Rig) -> None:
    rig.relay(os.getpid())
    assert rig.outbox.relay_running() is True


def test_relay_running_tolerates_a_trailing_newline(rig: Rig) -> None:
    rig.relay(f"{os.getpid()}\n")
    assert rig.outbox.relay_running() is True


def test_no_relay_when_pid_is_dead(rig: Rig) -> None:
    rig.relay(dead_pid())
    assert rig.outbox.relay_running() is False


@pytest.mark.parametrize("content", ["", "\n", "abc", "12x", "not a pid"])
def test_no_relay_when_pid_file_is_empty_or_not_numeric(rig: Rig, content: str) -> None:
    rig.relay(content)
    assert rig.outbox.relay_running() is False


def test_add_without_a_relay_returns_false_and_writes_nothing(rig: Rig) -> None:
    assert rig.outbox.add(notice()) is False
    assert rig.files() == []


def test_add_with_a_dead_relay_returns_false_and_writes_nothing(rig: Rig) -> None:
    rig.relay(dead_pid())
    assert rig.outbox.add(notice()) is False
    assert rig.files() == []


def test_add_with_a_relay_writes_exactly_one_file_and_returns_true(rig: Rig) -> None:
    rig.relay(os.getpid())
    assert rig.outbox.add(notice()) is True
    files = rig.files()
    assert len(files) == 1
    assert files[0].suffix == ".json"
    assert files[0].parent == rig.outbox_dir
    assert not [p for p in rig.outbox_dir.iterdir() if p.name.endswith(".tmp")]


def test_add_writes_the_data_model_format(rig: Rig) -> None:
    rig.relay(os.getpid())
    n = notice(kind=NoticeKind.AT_THE_MAC, reason="needs approval", detail="Run rm?")
    rig.outbox.add(n)
    data = json.loads(rig.files()[0].read_text())
    assert set(data) == {"format", "app", "kind", "reason", "detail", "time"}
    assert data["format"] == 1
    assert data["app"] == "/apps/pomodoro"
    assert data["kind"] == "at-the-mac"
    assert data["reason"] == "needs approval"
    assert data["detail"] == "Run rm?"
    assert datetime.fromisoformat(data["time"]) == T0


def test_add_names_two_notices_differently(rig: Rig) -> None:
    rig.relay(os.getpid())
    rig.outbox.add(notice())
    rig.outbox.add(notice())
    assert len(rig.files()) == 2


def test_pending_is_empty_when_there_is_no_outbox_folder(rig: Rig) -> None:
    assert rig.outbox.pending() == []


def test_pending_returns_added_notices_oldest_first(rig: Rig) -> None:
    rig.relay(os.getpid())
    first = notice(reason="first", time=T0)
    second = notice(reason="second", time=T0 + timedelta(seconds=5))
    third = notice(reason="third", time=T0 + timedelta(minutes=2))
    for n in (first, second, third):
        rig.clock.time = n.time
        rig.outbox.add(n)
    pending = rig.outbox.pending()
    assert [n for _, n in pending] == [first, second, third]
    assert len({i for i, _ in pending}) == 3


def test_pending_roundtrips_every_kind(rig: Rig) -> None:
    rig.relay(os.getpid())
    for i, kind in enumerate(NoticeKind):
        rig.clock.time = T0 + timedelta(seconds=i)
        rig.outbox.add(notice(kind=kind, time=rig.clock.time))
    assert [n.kind for _, n in rig.outbox.pending()] == list(NoticeKind)


def test_pending_follows_file_name_order(rig: Rig) -> None:
    rig.outbox_dir.mkdir(parents=True)
    body = {"format": 1, "kind": "stopped", "detail": "", "time": T0.isoformat()}
    for name, reason in (("2-b.json", "later"), ("1-a.json", "earlier")):
        data = {**body, "app": "/apps/x", "reason": reason}
        (rig.outbox_dir / name).write_text(json.dumps(data))
    assert [n.reason for _, n in rig.outbox.pending()] == ["earlier", "later"]


def test_pending_moves_an_unparseable_file_aside_and_skips_it(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.relay(os.getpid())
    rig.outbox.add(notice(reason="good"))
    bad = rig.outbox_dir / "0-bad.json"
    bad.write_text("{ not json")
    pending = rig.outbox.pending()
    assert [n.reason for _, n in pending] == ["good"]
    assert not bad.exists()
    assert (rig.outbox_dir / "0-bad.json.bad").read_text() == "{ not json"
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "0-bad.json" in err


def test_pending_treats_a_json_file_missing_fields_as_bad(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.outbox_dir.mkdir(parents=True)
    (rig.outbox_dir / "1-short.json").write_text('{"format": 1, "app": "/a"}')
    assert rig.outbox.pending() == []
    assert (rig.outbox_dir / "1-short.json.bad").exists()
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_a_moved_aside_file_is_not_pending_again(
    rig: Rig, capsys: pytest.CaptureFixture[str]
) -> None:
    rig.outbox_dir.mkdir(parents=True)
    (rig.outbox_dir / "1-bad.json").write_text("nope")
    rig.outbox.pending()
    capsys.readouterr()
    assert rig.outbox.pending() == []
    assert capsys.readouterr().err == ""


def test_remove_deletes_the_notice(rig: Rig) -> None:
    rig.relay(os.getpid())
    rig.outbox.add(notice())
    ((notice_id, _),) = rig.outbox.pending()
    rig.outbox.remove(notice_id)
    assert rig.files() == []
    assert rig.outbox.pending() == []


def test_remove_deletes_only_the_named_notice(rig: Rig) -> None:
    rig.relay(os.getpid())
    rig.outbox.add(notice(reason="a", time=T0))
    rig.clock.time = T0 + timedelta(seconds=1)
    rig.outbox.add(notice(reason="b", time=rig.clock.time))
    first_id = rig.outbox.pending()[0][0]
    rig.outbox.remove(first_id)
    assert [n.reason for _, n in rig.outbox.pending()] == ["b"]


def test_remove_of_an_id_already_gone_does_nothing(rig: Rig) -> None:
    rig.relay(os.getpid())
    rig.outbox.add(notice())
    ((notice_id, _),) = rig.outbox.pending()
    rig.outbox.remove(notice_id)
    rig.outbox.remove(notice_id)
    rig.outbox.remove("never-existed")
    assert rig.files() == []
