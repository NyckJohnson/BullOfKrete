"""Tests for `bull.Modules.mergequeue.lock` (`LiveQueueLock`), feature night-run.

The lock file is real (in a temporary folder standing for the git common dir), because the spec
needs an exclusive create, a removal and the file's modification time, which `Files` cannot give.
`DiskFiles` is a small `Files` over the real disk, so the code may read and write through it.
Seeded lock files are written in the Data models shape; `since` is an ISO 8601 string.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import Files
from bull.Modules.foundation.mocks import MockClock
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.mergequeue.Contracts import LockInfo, QueueLockedError
from bull.Modules.mergequeue.lock import LiveQueueLock

HOST = "sams-macbook.local"
NOW = datetime(2026, 12, 8, 2, 30, tzinfo=UTC)
SINCE = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        return json.loads(path.read_text()) if path.exists() else None

    def write_json(self, path: Path, data: object) -> None:
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        with path.open("a") as f:
            f.write(line + "\n")


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "app"
        self.root.mkdir()
        self.common = tmp_path / "gitdir"
        self.common.mkdir()
        self.git = MockGit()
        self.git.git_dir = self.common
        self.env: dict[str, str] = {}
        self.alive: set[int] = set()
        self.host = HOST
        self.lock = self.make()

    def make(self) -> LiveQueueLock:
        return LiveQueueLock(
            self.git,
            DiskFiles(),
            MockClock(NOW),
            self.env,
            lambda pid: pid in self.alive,
            self.host,
        )

    @property
    def path(self) -> Path:
        return self.common / "bull-queue.lock"

    def seed(
        self,
        *,
        token: str = "old-token",
        holder: str = "night",
        pid: int = 4242,
        host: str = HOST,
    ) -> None:
        self.path.write_text(
            json.dumps(
                {
                    "format": 1,
                    "token": token,
                    "holder": holder,
                    "pid": pid,
                    "host": host,
                    "since": SINCE.isoformat(),
                }
            )
        )

    def data(self) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(self.path.read_text())
        return loaded


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_acquire_creates_the_lock_file_in_the_common_dir(rig: Rig) -> None:
    token = rig.lock.acquire(rig.root, "queue run")
    data = rig.data()
    assert data["format"] == 1
    assert data["token"] == token
    assert data["holder"] == "queue run"
    assert data["pid"] == os.getpid()
    assert data["host"] == HOST
    assert isinstance(data["since"], str)
    assert datetime.fromisoformat(data["since"]) == NOW
    assert ("common_dir", (rig.root,)) in rig.git.calls


def test_acquire_returns_a_non_empty_token(rig: Rig) -> None:
    assert rig.lock.acquire(rig.root, "night")


def test_acquire_records_the_night_holder(rig: Rig) -> None:
    rig.lock.acquire(rig.root, "night")
    assert rig.data()["holder"] == "night"


def test_acquires_after_a_release_give_different_tokens(rig: Rig) -> None:
    first = rig.lock.acquire(rig.root, "queue run")
    rig.lock.release(rig.root, first)
    second = rig.lock.acquire(rig.root, "queue run")
    assert first != second


def test_acquire_refuses_when_a_night_run_holds_a_live_lock(rig: Rig) -> None:
    rig.seed(holder="night", pid=4242)
    rig.alive.add(4242)
    with pytest.raises(QueueLockedError) as e:
        rig.lock.acquire(rig.root, "queue run")
    assert "a night run is merging (since " in e.value.message
    assert "pid 4242)" in e.value.message
    assert "wait for it to finish" in e.value.fix


def test_acquire_refuses_when_a_queue_run_holds_a_live_lock(rig: Rig) -> None:
    rig.seed(holder="queue run", pid=777)
    rig.alive.add(777)
    with pytest.raises(QueueLockedError) as e:
        rig.lock.acquire(rig.root, "night")
    assert "a queue run is in progress (since " in e.value.message
    assert "pid 777)" in e.value.message
    assert "wait for it to finish" in e.value.fix


def test_a_refused_acquire_leaves_the_lock_file_alone(rig: Rig) -> None:
    rig.seed(pid=4242)
    rig.alive.add(4242)
    before = rig.path.read_text()
    with pytest.raises(QueueLockedError):
        rig.lock.acquire(rig.root, "queue run")
    assert rig.path.read_text() == before


def test_a_lock_of_a_dead_process_on_this_host_is_taken_over(rig: Rig) -> None:
    rig.seed(token="dead", holder="night", pid=4242)
    token = rig.lock.acquire(rig.root, "queue run")
    assert token != "dead"
    data = rig.data()
    assert data["token"] == token
    assert data["holder"] == "queue run"
    assert data["pid"] == os.getpid()


def test_a_lock_from_another_host_is_never_stale(rig: Rig) -> None:
    rig.seed(host="other-machine", pid=4242)
    # pid 4242 is not alive here, but the lock belongs to another host
    with pytest.raises(QueueLockedError):
        rig.lock.acquire(rig.root, "queue run")
    assert rig.data()["token"] == "old-token"


def test_holder_of_a_lock_from_another_host_is_reported(rig: Rig) -> None:
    rig.seed(host="other-machine", pid=4242)
    info = rig.lock.holder(rig.root)
    assert info is not None
    assert info.host == "other-machine"


def test_acquire_reenters_when_the_environment_holds_the_token(rig: Rig) -> None:
    rig.seed(token="night-token", holder="night", pid=4242)
    rig.alive.add(4242)
    rig.env["BULL_QUEUE_LOCK"] = "night-token"
    before = rig.path.read_text()
    assert rig.lock.acquire(rig.root, "queue run") == "night-token"
    assert rig.path.read_text() == before


def test_release_with_the_reentered_token_leaves_the_file(rig: Rig) -> None:
    rig.seed(token="night-token", pid=4242)
    rig.alive.add(4242)
    rig.env["BULL_QUEUE_LOCK"] = "night-token"
    token = rig.lock.acquire(rig.root, "queue run")
    rig.lock.release(rig.root, token)
    assert rig.path.exists()
    assert rig.data()["token"] == "night-token"


def test_a_wrong_environment_token_does_not_reenter(rig: Rig) -> None:
    rig.seed(token="night-token", pid=4242)
    rig.alive.add(4242)
    rig.env["BULL_QUEUE_LOCK"] = "something-else"
    with pytest.raises(QueueLockedError):
        rig.lock.acquire(rig.root, "queue run")


def test_release_removes_the_file_for_its_own_token(rig: Rig) -> None:
    token = rig.lock.acquire(rig.root, "queue run")
    rig.lock.release(rig.root, token)
    assert not rig.path.exists()


def test_release_with_another_token_keeps_the_file(rig: Rig) -> None:
    rig.lock.acquire(rig.root, "queue run")
    before = rig.path.read_text()
    rig.lock.release(rig.root, "not-the-token")
    assert rig.path.read_text() == before


def test_release_with_no_file_does_nothing(rig: Rig) -> None:
    rig.lock.release(rig.root, "any")
    assert not rig.path.exists()


def test_holder_is_none_without_a_file(rig: Rig) -> None:
    assert rig.lock.holder(rig.root) is None


def test_holder_reports_a_live_lock(rig: Rig) -> None:
    rig.seed(holder="night", pid=4242)
    rig.alive.add(4242)
    assert rig.lock.holder(rig.root) == LockInfo("night", 4242, HOST, SINCE)


def test_holder_is_none_for_a_stale_lock(rig: Rig) -> None:
    rig.seed(pid=4242)
    assert rig.lock.holder(rig.root) is None


def test_holder_after_acquire_names_this_process(rig: Rig) -> None:
    rig.alive.add(os.getpid())
    rig.lock.acquire(rig.root, "queue run")
    assert rig.lock.holder(rig.root) == LockInfo("queue run", os.getpid(), HOST, NOW)


def test_an_unparseable_lock_file_counts_as_held(rig: Rig) -> None:
    rig.path.write_text("not json {{")
    mtime = datetime(2026, 12, 7, 23, 0, tzinfo=UTC)
    os.utime(rig.path, (mtime.timestamp(), mtime.timestamp()))
    info = rig.lock.holder(rig.root)
    assert info is not None
    assert info.holder == "unknown"
    assert abs(info.since - mtime) < timedelta(seconds=2)
    assert rig.path.read_text() == "not json {{"


def test_acquire_refuses_on_an_unparseable_lock_and_names_the_file(rig: Rig) -> None:
    rig.path.write_text("garbage")
    with pytest.raises(QueueLockedError) as e:
        rig.lock.acquire(rig.root, "queue run")
    assert "bull-queue.lock" in e.value.fix
    assert str(rig.path) in e.value.fix
    assert rig.path.read_text() == "garbage"
