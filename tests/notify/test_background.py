"""Tests for `bull.Modules.notify.background` (feature bull-open-starts-the-telegram-relay).

A fake `bull_argv` (the python interpreter plus a small helper script) stands in for
`bull`: the helper plays `notify relay`. Real files in `tmp_path`, real processes; the
helper's behaviour is chosen with the `FAKE_RELAY_MODE` environment variable (inherited by
the started process, as the spec says the environment is).
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockClock, MockLayouts
from bull.Modules.notify.background import LiveRelayControl
from bull.Modules.notify.Contracts import NotifyError

T0 = datetime(2026, 12, 24, 9, 30, 15, tzinfo=UTC)

HELPER = """\
import os, signal, sys, time
from pathlib import Path

data = Path(os.environ["FAKE_RELAY_DATA"])
data.mkdir(parents=True, exist_ok=True)
mode = os.environ.get("FAKE_RELAY_MODE", "run")
(data / "own.pid").write_text(str(os.getpid()))
(data / "args.txt").write_text(" ".join(sys.argv[1:]))
(data / "ppid.txt").write_text(str(os.getppid()))
(data / "stdin.txt").write_text(repr(sys.stdin.read()))
(data / "sid.txt").write_text(str(os.getsid(0) == os.getpid()))
print("fake relay out", flush=True)
print("fake relay err", file=sys.stderr, flush=True)
if mode == "fail":
    print("boom: no network", flush=True)
    sys.exit(1)
if mode == "fail-fix":
    print("bull: the bot token was refused", flush=True)
    print("  fix: run `bull notify setup` again", flush=True)
    sys.exit(1)
if mode == "silent-exit":
    sys.exit(0)
if mode == "no-pid":
    time.sleep(30)
    sys.exit(0)
(data / "relay.pid").write_text(str(os.getpid()))
if mode == "exit-soon":
    time.sleep(0.5)
    sys.exit(0)
if mode == "ignore-term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
else:
    def term(*_):
        (data / "relay.pid").unlink(missing_ok=True)
        sys.exit(0)
    signal.signal(signal.SIGTERM, term)
time.sleep(60)
"""


class TmpLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__()
        self.base = base

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


class Rig:
    def __init__(self, base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.base = base
        self.monkeypatch = monkeypatch
        self.config = base / "config"
        self.data = base / "data" / "notify"
        self.log = self.data / "relay.log"
        self.pid_file = self.data / "relay.pid"
        self.script = base / "fake_relay.py"
        self.script.write_text(HELPER)
        self.argv = [sys.executable, str(self.script)]
        self.control = LiveRelayControl(
            TmpLayouts(base), LiveFiles(), MockClock(T0), self.argv
        )

    def set_mode(self, mode: str) -> None:
        self.monkeypatch.setenv("FAKE_RELAY_MODE", mode)

    def set_up(self) -> None:
        self.config.mkdir(parents=True, exist_ok=True)
        (self.config / "notify.json").write_text(
            '{"format": 1, "bot": "@b", "chat": 1, "owner": 2, "topics": []}'
        )
        (self.config / "notify-token").write_text("123:abc\n")
        (self.config / "notify-token").chmod(0o600)
        self.data.mkdir(parents=True, exist_ok=True)

    def spawn_detached(self, mode: str = "run") -> int:
        """Starts the fake relay by hand, detached so it is nobody's child; returns its pid."""
        launcher = (
            "import subprocess, sys;"
            "subprocess.Popen(sys.argv[1:], start_new_session=True,"
            " stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,"
            " stderr=subprocess.DEVNULL)"
        )
        self.set_mode(mode)
        env = dict(os.environ)
        subprocess.run(
            [sys.executable, "-c", launcher, *self.argv], check=True, env=env
        )
        return self.wait_pid()

    def wait_pid(self) -> int:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.pid_file.exists() and self.pid_file.read_text().strip():
                return int(self.pid_file.read_text())
            time.sleep(0.05)
        raise AssertionError("fake relay never wrote relay.pid")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_gone(pid: int, seconds: float = 5) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return not alive(pid)


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    r = Rig(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_RELAY_DATA", str(r.data))
    monkeypatch.delenv("FAKE_RELAY_MODE", raising=False)
    r.data.mkdir(parents=True, exist_ok=True)
    yield r
    for name in ("relay.pid", "own.pid"):
        pid_path = r.data / name
        if pid_path.exists():
            text = pid_path.read_text().strip()
            if text.isdigit():
                try:
                    os.kill(int(text), signal.SIGKILL)
                except ProcessLookupError:
                    pass


# start_background: nothing to start


def test_start_returns_none_without_notify_json(rig: Rig) -> None:
    rig.set_up()
    (rig.config / "notify.json").unlink()
    assert rig.control.start_background() is None
    assert not (rig.data / "args.txt").exists()
    assert not rig.log.exists()


def test_start_returns_none_without_token_file(rig: Rig) -> None:
    rig.set_up()
    (rig.config / "notify-token").unlink()
    assert rig.control.start_background() is None
    assert not (rig.data / "args.txt").exists()
    assert not rig.log.exists()


def test_start_returns_none_when_relay_already_runs(rig: Rig) -> None:
    rig.set_up()
    pid = rig.spawn_detached()
    (rig.data / "args.txt").unlink()
    assert rig.control.start_background() is None
    assert not (rig.data / "args.txt").exists()
    assert alive(pid)


# start_background: a normal start


def test_start_returns_the_live_relay_pid(rig: Rig) -> None:
    rig.set_up()
    pid = rig.control.start_background()
    assert pid is not None
    assert pid == int(rig.pid_file.read_text())
    assert alive(pid)


def test_start_runs_notify_relay_after_the_bull_argv(rig: Rig) -> None:
    rig.set_up()
    assert rig.control.start_background() is not None
    assert (rig.data / "args.txt").read_text() == "notify relay"


def test_start_gives_the_relay_no_stdin_and_a_new_session(rig: Rig) -> None:
    rig.set_up()
    assert rig.control.start_background() is not None
    assert (rig.data / "stdin.txt").read_text() == "''"
    assert (rig.data / "sid.txt").read_text() == "True"


def test_start_leaves_the_relay_not_a_child_of_the_caller(rig: Rig) -> None:
    rig.set_up()
    assert rig.control.start_background() is not None
    assert int((rig.data / "ppid.txt").read_text()) != os.getpid()


def test_a_relay_that_dies_stops_counting_as_running(rig: Rig) -> None:
    rig.set_up()
    rig.set_mode("exit-soon")
    pid = rig.control.start_background()
    assert pid is not None
    assert wait_gone(pid), "a dead relay lingered (zombie child of the caller?)"


def test_start_appends_relay_output_to_relay_log(rig: Rig) -> None:
    rig.set_up()
    rig.log.write_text("earlier line\n")
    assert rig.control.start_background() is not None
    text = rig.log.read_text()
    assert text.startswith("earlier line\n")
    assert "fake relay out" in text
    assert "fake relay err" in text


def test_start_writes_the_starting_line_with_an_iso_time_first(rig: Rig) -> None:
    rig.set_up()
    assert rig.control.start_background() is not None
    lines = rig.log.read_text().splitlines()
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\S*) starting the relay", lines[0]
    ), lines[0]
    assert "fake relay out" in lines[1:] or "fake relay err" in lines[1:]


def test_start_creates_the_notify_folder_when_missing(rig: Rig) -> None:
    rig.set_up()
    shutil.rmtree(rig.data)
    assert not rig.data.exists()
    assert rig.control.start_background() is not None
    assert rig.log.exists()


def test_start_rolls_a_log_over_one_megabyte_to_log_1(rig: Rig) -> None:
    rig.set_up()
    rig.log.write_text("x" * (1024 * 1024 + 10))
    (rig.data / "relay.log.1").write_text("older")
    assert rig.control.start_background() is not None
    rolled = rig.data / "relay.log.1"
    assert rolled.read_text() == "x" * (1024 * 1024 + 10)
    assert "x" * 100 not in rig.log.read_text()
    assert "starting the relay" in rig.log.read_text()


def test_start_keeps_a_log_of_one_megabyte_or_less(rig: Rig) -> None:
    rig.set_up()
    rig.log.write_text("y" * 1024 * 1024)
    assert rig.control.start_background() is not None
    assert not (rig.data / "relay.log.1").exists()
    assert rig.log.read_text().startswith("y" * 1024)


# start_background: failures


def test_start_fails_naming_the_last_log_line_when_the_relay_never_runs(
    rig: Rig,
) -> None:
    rig.set_up()
    rig.set_mode("fail")
    with pytest.raises(NotifyError) as err:
        rig.control.start_background()
    assert err.value.message == "the Telegram relay didn't start: boom: no network"
    assert err.value.fix == f"see {rig.log}"


def test_start_failure_names_the_error_line_not_the_fix_line_after_it(
    rig: Rig,
) -> None:
    rig.set_up()
    rig.set_mode("fail-fix")
    with pytest.raises(NotifyError) as err:
        rig.control.start_background()
    assert (
        err.value.message
        == "the Telegram relay didn't start: bull: the bot token was refused"
    )
    assert err.value.fix == f"see {rig.log}"


def test_start_fails_when_the_relay_never_writes_its_pid_in_5_seconds(
    rig: Rig,
) -> None:
    rig.set_up()
    rig.set_mode("no-pid")
    began = time.monotonic()
    with pytest.raises(NotifyError) as err:
        rig.control.start_background()
    assert time.monotonic() - began >= 4.5
    assert err.value.message.startswith("the Telegram relay didn't start")
    assert err.value.fix == f"see {rig.log}"


def test_start_reports_a_spawn_failure_with_the_os_reason(rig: Rig) -> None:
    rig.set_up()
    control = LiveRelayControl(
        TmpLayouts(rig.base),
        LiveFiles(),
        MockClock(T0),
        [str(rig.base / "no-such-program")],
    )
    with pytest.raises(NotifyError) as err:
        control.start_background()
    assert err.value.message.startswith("the Telegram relay didn't start")
    assert "No such file or directory" in err.value.message or (
        "no-such-program" in err.value.message
    )
    assert err.value.fix == f"see {rig.log}"


# stop


def test_stop_returns_none_when_no_relay_runs(rig: Rig) -> None:
    rig.set_up()
    assert rig.control.stop() is None


def test_stop_returns_none_for_a_dead_pid(rig: Rig) -> None:
    rig.set_up()
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    rig.pid_file.write_text(str(proc.pid))
    assert rig.control.stop() is None


def test_stop_ends_a_live_relay_and_returns_its_pid(rig: Rig) -> None:
    rig.set_up()
    pid = rig.spawn_detached()
    assert rig.control.stop() == pid
    assert not alive(pid)


def test_stop_ends_a_relay_started_in_the_background(rig: Rig) -> None:
    rig.set_up()
    pid = rig.control.start_background()
    assert pid is not None
    assert rig.control.stop() == pid
    assert not alive(pid)


def test_stop_fails_when_the_relay_ignores_sigterm_for_5_seconds(rig: Rig) -> None:
    rig.set_up()
    pid = rig.spawn_detached("ignore-term")
    began = time.monotonic()
    with pytest.raises(NotifyError) as err:
        rig.control.stop()
    assert time.monotonic() - began >= 4.5
    assert err.value.message == f"the relay (pid {pid}) didn't stop in 5 s"
    assert err.value.fix == f"kill {pid}"


# last_log_line


def test_last_log_line_is_none_without_a_log(rig: Rig) -> None:
    assert rig.control.last_log_line() is None


def test_last_log_line_is_none_for_a_blank_log(rig: Rig) -> None:
    rig.log.write_text("\n   \n\t\n")
    assert rig.control.last_log_line() is None


def test_last_log_line_is_none_for_an_empty_log(rig: Rig) -> None:
    rig.log.write_text("")
    assert rig.control.last_log_line() is None


def test_last_log_line_is_the_last_non_empty_line_stripped(rig: Rig) -> None:
    rig.log.write_text("first\n  second line  \n\n   \n")
    assert rig.control.last_log_line() == "second line"


def test_last_log_line_of_a_single_line_without_newline(rig: Rig) -> None:
    rig.log.write_text("only")
    assert rig.control.last_log_line() == "only"


def test_last_log_line_skips_a_trailing_fix_line(rig: Rig) -> None:
    rig.log.write_text(
        "bull: the bot token was refused\n  fix: run `bull notify setup` again\n"
    )
    assert rig.control.last_log_line() == "bull: the bot token was refused"


def test_last_log_line_is_none_when_only_fix_lines_remain(rig: Rig) -> None:
    rig.log.write_text("  fix: one\n\nfix: two\n")
    assert rig.control.last_log_line() is None


def test_last_log_line_keeps_a_line_that_only_contains_fix(rig: Rig) -> None:
    rig.log.write_text("first\napplied fix: x\n")
    assert rig.control.last_log_line() == "applied fix: x"


# defensive cases (auto-approved, coverage triage)

_BG = "bull.Modules.notify.background"


def _pretend_relay_runs(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    pid_text: str,
) -> None:
    """Makes the outbox say a relay runs, with relay.pid holding `pid_text`."""
    monkeypatch.setattr(f"{_BG}.LiveOutbox.relay_running", lambda self: True)
    rig.data.mkdir(parents=True, exist_ok=True)
    rig.pid_file.write_text(pid_text)
    # the fixture's teardown kills whatever relay.pid names: a made-up pid must not stay there
    request.addfinalizer(lambda: rig.pid_file.unlink(missing_ok=True))


class _FakeTime:
    """A clock that jumps forward on sleep, so a 5 s wait takes no real time."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_start_reports_a_failing_spawn_call_with_the_os_reason(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.set_up()

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk on fire")

    monkeypatch.setattr(f"{_BG}.subprocess.run", boom)
    with pytest.raises(NotifyError) as err:
        rig.control.start_background()
    assert err.value.message == "the Telegram relay didn't start: disk on fire"
    assert err.value.fix == f"see {rig.log}"


def test_stop_returns_the_pid_when_the_relay_is_gone_at_sigterm(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    rig.set_up()
    _pretend_relay_runs(rig, monkeypatch, request, "424242")
    sent: list[tuple[int, int]] = []

    def kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        raise ProcessLookupError

    monkeypatch.setattr(f"{_BG}.os.kill", kill)
    assert rig.control.stop() == 424242
    assert sent == [(424242, signal.SIGTERM)]


def test_stop_reports_a_refused_sigterm_with_the_reason(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    rig.set_up()
    _pretend_relay_runs(rig, monkeypatch, request, "424242")

    def kill(pid: int, sig: int) -> None:
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(f"{_BG}.os.kill", kill)
    with pytest.raises(NotifyError) as err:
        rig.control.stop()
    assert err.value.message == (
        "the relay (pid 424242) can't be stopped: Operation not permitted"
    )
    assert err.value.fix == "kill 424242"


def test_stop_says_no_relay_when_relay_pid_is_unreadable_after_the_check(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.set_up()
    monkeypatch.setattr(f"{_BG}.LiveOutbox.relay_running", lambda self: True)
    assert not rig.pid_file.exists()
    assert rig.control.stop() is None


@pytest.mark.parametrize("text", ["abc", "12x", "-5", "1.5", "\u0663\u0664", ""])
def test_stop_says_no_relay_when_relay_pid_is_not_plain_ascii_digits(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    text: str,
) -> None:
    rig.set_up()
    _pretend_relay_runs(rig, monkeypatch, request, text)

    def kill(pid: int, sig: int) -> None:
        raise AssertionError("nothing should be signalled")

    monkeypatch.setattr(f"{_BG}.os.kill", kill)
    assert rig.control.stop() is None


def test_a_liveness_probe_refused_for_permission_counts_as_alive(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    rig.set_up()
    _pretend_relay_runs(rig, monkeypatch, request, "424242")

    def kill(pid: int, sig: int) -> None:
        if sig == 0:
            raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(f"{_BG}.os.kill", kill)
    monkeypatch.setattr(f"{_BG}.time", _FakeTime())
    with pytest.raises(NotifyError) as err:
        rig.control.stop()
    assert err.value.message == "the relay (pid 424242) didn't stop in 5 s"
    assert err.value.fix == "kill 424242"
