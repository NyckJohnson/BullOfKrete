"""Tests for `bull.Modules.notify.cli` (`bull notify ...`), feature phone-notifications.

Shapes chosen here (the code-writer follows them):

`register(commands, layouts, files, clock, directory, runner, *, api_factory=LiveChatApi,
environ=None)`:

- `layouts`, `files`, `clock`, `directory`, `runner` are zero-argument providers returning a
  foundation `Layouts`, `Files`, `Clock`, notify's `AppDirectory` and a foundation `Runner`.
  Each is called only when a command runs.
- `api_factory(base_url, token)` builds the chat API (default `LiveChatApi`), called only when a
  command needs the network. The base URL is `https://api.telegram.org`, or
  `environ["BULL_TELEGRAM_API"]` when set (`environ` is a mapping read when a command runs;
  default `os.environ`).
- The wiring builds `NotifyStore(layouts, files)`, `LiveOutbox(layouts, files, clock)`,
  `NotifySetup(...)` (err = `sys.stderr`, stdin = `sys.stdin`) and
  `Relay(..., pid_file=<user data dir>/notify/relay.pid)`.
- Every leaf sets `run(args, out) -> int`; refusals are raised (`NotifyError`), never printed.
- `status` prints four lines in text form, or the JSON object with `--json`.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import signal
import subprocess
import sys
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockClock, MockLayouts, MockRunner
from bull.Modules.notify import store as store_module
from bull.Modules.notify.Contracts import (
    Notice,
    NoticeKind,
    NotifyApp,
    NotifyError,
)
from bull.Modules.notify.mocks import MockAppDirectory
from bull.Modules.notify.outbox import LiveOutbox
from bull.Modules.notify.store import NotifyStore

TOKEN = "123456:SECRET-abcDEF_ghi"
CHAT = -1001234
OWNER = 777
BOT = "@bull_bot"
DEFAULT_BASE = "https://api.telegram.org"
NOW = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)


def NotifyConfig(*args: Any, **kwargs: Any) -> Any:
    return store_module.NotifyConfig(*args, **kwargs)  # type: ignore[attr-defined]


def Topic(*args: Any, **kwargs: Any) -> Any:
    return store_module.Topic(*args, **kwargs)  # type: ignore[attr-defined]


class TmpLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__()
        self.base = base

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


class FakeApi:
    """Scripted chat API; every call is recorded."""

    def __init__(self) -> None:
        self.pages: list[list[dict[str, Any]]] = []
        self.sent: list[tuple[int, int | None, str]] = []
        self.created: list[tuple[int, str]] = []
        self.on_updates: Any = None
        self.member = ("administrator", True)

    def get_me(self) -> str:
        return BOT

    def updates(self, offset: int | None) -> list[dict[str, Any]]:
        if self.on_updates is not None:
            self.on_updates()
        return self.pages.pop(0) if self.pages else []

    def send(self, chat: int, thread: int | None, text: str) -> None:
        self.sent.append((chat, thread, text))

    def create_topic(self, chat: int, name: str) -> int:
        self.created.append((chat, name))
        return 50

    def chat_member(self, chat: int, user: int) -> tuple[str, bool]:
        return self.member


def group_update() -> dict[str, Any]:
    return {
        "update_id": 1,
        "message": {
            "chat": {
                "id": CHAT,
                "type": "supergroup",
                "title": "Bull",
                "is_forum": True,
            },
            "from": {"id": OWNER, "first_name": "Sam", "is_bot": False},
            "text": "hi",
        },
    }


class Rig:
    def __init__(self, base: Path, environ: Mapping[str, str] | None = None) -> None:
        self.base = base
        self.layouts = TmpLayouts(base)
        self.files = LiveFiles()
        self.clock = MockClock(NOW)
        self.directory = MockAppDirectory()
        self.runner = MockRunner()
        self.api = FakeApi()
        self.factory_calls: list[tuple[str, str]] = []
        self.provided: list[str] = []
        self.store = NotifyStore(self.layouts, self.files)
        self.outbox = LiveOutbox(self.layouts, self.files, self.clock)
        from bull.Modules.notify.cli import register

        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        extra: dict[str, Any] = {} if environ is None else {"environ": environ}
        register(
            commands,
            lambda: self._get("layouts", self.layouts),
            lambda: self._get("files", self.files),
            lambda: self._get("clock", self.clock),
            lambda: self._get("directory", self.directory),
            lambda: self._get("runner", self.runner),
            api_factory=self._factory,
            bull_argv=lambda: ["bull"],
            **extra,
        )

    def _get(self, name: str, value: Any) -> Any:
        self.provided.append(name)
        return value

    def _factory(self, base_url: str, token: str) -> FakeApi:
        self.factory_calls.append((base_url, token))
        return self.api

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["notify", *argv])
        out = io.StringIO()
        code: Any = args.run(args, out)
        return code, out.getvalue()

    def set_up(self, topics: list[Any] | None = None) -> None:
        self.store.write_config(
            NotifyConfig(bot=BOT, chat=CHAT, owner=OWNER, topics=topics or [])
        )
        self.store.write_token(TOKEN)

    @property
    def pid_file(self) -> Path:
        return self.base / "data" / "notify" / "relay.pid"

    @property
    def log_file(self) -> Path:
        return self.base / "data" / "notify" / "relay.log"

    def write_log(self, text: str) -> None:
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self.log_file.write_text(text)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def make_app(rig: Rig, tmp_path: Path) -> Path:
    app = tmp_path / "myapp"
    app.mkdir()
    rig.directory.app_list = [NotifyApp("myapp", app, "bull-myapp", False)]
    return app


def add_notice(rig: Rig, app: Path) -> None:
    rig.pid_file.parent.mkdir(parents=True, exist_ok=True)
    rig.pid_file.write_text(f"{os.getpid()}\n")
    notice = Notice(app, NoticeKind.STOPPED, "asks: ok", "", NOW)
    assert rig.outbox.add(notice)


# --- register ---


def test_register_calls_no_provider_until_a_command_runs(rig: Rig) -> None:
    assert rig.provided == []
    assert rig.factory_calls == []


@pytest.mark.parametrize("leaf", ["setup", "relay", "test", "status", "stop"])
def test_every_notify_leaf_sets_a_run_function(rig: Rig, leaf: str) -> None:
    args = rig.parser.parse_args(["notify", leaf])
    assert callable(args.run)


# --- notify setup ---


def test_setup_runs_the_guided_setup_and_returns_zero(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOKEN + "\ny\n"))
    rig.api.pages = [[group_update()]]
    code, out = rig.run("setup")
    assert code == 0
    config = rig.store.read_config()
    assert config.bot == BOT and config.chat == CHAT and config.owner == OWNER
    assert rig.store.read_token() == TOKEN
    assert (CHAT, None, "bull is connected") in rig.api.sent
    assert TOKEN not in out


def test_setup_builds_the_api_with_the_default_base_and_the_token(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BULL_TELEGRAM_API", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(TOKEN + "\ny\n"))
    rig.api.pages = [[group_update()]]
    rig.run("setup")
    assert rig.factory_calls == [(DEFAULT_BASE, TOKEN)]


def test_setup_without_a_token_raises_the_refusal(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    with pytest.raises(NotifyError, match="no token given"):
        rig.run("setup")
    assert rig.store.read_config() is None


# --- BULL_TELEGRAM_API ---


def test_setup_honours_bull_telegram_api_from_environ(tmp_path: Path) -> None:
    rig = Rig(tmp_path, environ={"BULL_TELEGRAM_API": "http://127.0.0.1:9999"})
    rig.set_up()
    app = make_app(rig, tmp_path)
    rig.run("test", str(app))
    assert rig.factory_calls == [("http://127.0.0.1:9999", TOKEN)]


def test_environ_without_the_variable_uses_the_default_base(tmp_path: Path) -> None:
    rig = Rig(tmp_path, environ={})
    rig.set_up()
    app = make_app(rig, tmp_path)
    rig.run("test", str(app))
    assert rig.factory_calls == [(DEFAULT_BASE, TOKEN)]


def test_default_environ_is_the_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BULL_TELEGRAM_API", "http://localhost:1234")
    rig = Rig(tmp_path)
    rig.set_up()
    app = make_app(rig, tmp_path)
    rig.run("test", str(app))
    assert rig.factory_calls == [("http://localhost:1234", TOKEN)]


def test_relay_honours_bull_telegram_api_from_environ(tmp_path: Path) -> None:
    rig = Rig(tmp_path, environ={"BULL_TELEGRAM_API": "http://127.0.0.1:9999"})
    rig.set_up()
    rig.api.on_updates = lambda: os.kill(os.getpid(), signal.SIGINT)
    rig.run("relay")
    assert rig.factory_calls == [("http://127.0.0.1:9999", TOKEN)]


# --- notify test ---


def test_test_sends_the_test_message_for_the_given_path(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    code, _ = rig.run("test", str(app))
    assert code == 0
    assert rig.api.created == [(CHAT, "myapp")]
    assert rig.api.sent == [(CHAT, 50, "myapp — test message from bull")]


def test_test_defaults_to_the_current_folder(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    monkeypatch.chdir(app)
    code, _ = rig.run("test")
    assert code == 0
    assert rig.api.sent == [(CHAT, 50, "myapp — test message from bull")]


def test_test_outside_an_app_raises_not_inside_a_bull_app(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up()
    make_app(rig, tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with pytest.raises(NotifyError, match="not inside a bull app"):
        rig.run("test", str(elsewhere))
    assert rig.api.sent == []


def test_test_before_setup_raises_not_set_up(rig: Rig, tmp_path: Path) -> None:
    app = make_app(rig, tmp_path)
    with pytest.raises(NotifyError, match="phone notifications aren't set up"):
        rig.run("test", str(app))


# --- notify relay ---


def test_relay_runs_until_stopped_and_returns_zero(rig: Rig) -> None:
    rig.set_up()
    rig.api.on_updates = lambda: os.kill(os.getpid(), signal.SIGINT)
    code, out = rig.run("relay")
    assert code == 0
    assert "relay running; Ctrl-C stops" in out


def test_relay_writes_its_pid_to_the_user_data_dir_and_removes_it_on_stop(
    rig: Rig,
) -> None:
    rig.set_up()
    seen: list[str] = []

    def stop() -> None:
        seen.append(rig.pid_file.read_text().strip())
        os.kill(os.getpid(), signal.SIGINT)

    rig.api.on_updates = stop
    rig.run("relay")
    assert seen == [str(os.getpid())]
    assert not rig.pid_file.exists()


def test_relay_sends_pending_notices_through_the_api(rig: Rig, tmp_path: Path) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    rig.pid_file.unlink()
    rig.api.on_updates = lambda: os.kill(os.getpid(), signal.SIGINT)
    rig.run("relay")
    assert len(rig.api.sent) == 1
    assert rig.api.sent[0][2].startswith("myapp — asks: ok")


def test_relay_returns_one_when_the_token_is_refused(rig: Rig) -> None:
    rig.set_up()

    def refuse() -> None:
        raise NotifyError("the bot token was refused", "run `bull notify setup` again")

    rig.api.on_updates = refuse
    code, _ = rig.run("relay")
    assert code == 1


def test_relay_without_setup_raises_the_not_set_up_error(rig: Rig) -> None:
    with pytest.raises(NotifyError, match="phone notifications aren't set up") as info:
        rig.run("relay")
    assert info.value.fix == "run `bull notify setup`"
    assert not rig.pid_file.exists()


def test_relay_refuses_a_second_relay(rig: Rig) -> None:
    rig.set_up()
    rig.pid_file.parent.mkdir(parents=True)
    rig.pid_file.write_text(f"{os.getppid()}\n")
    with pytest.raises(NotifyError, match="a relay is already running"):
        rig.run("relay")


# --- notify status ---


def test_status_text_before_setup_has_four_lines(rig: Rig) -> None:
    code, out = rig.run("status")
    assert code == 0
    assert len(out.strip().splitlines()) == 4


def test_status_text_when_configured_shows_the_state_in_four_lines(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up(topics=[Topic(app="/a", thread=5), Topic(app="/b", thread=6)])
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    code, out = rig.run("status")
    assert code == 0
    lines = out.strip().splitlines()
    assert len(lines) == 4
    assert BOT in lines[0] or BOT in lines[1]
    assert str(CHAT) in out
    assert str(os.getpid()) in out
    assert TOKEN not in out


def test_status_text_says_no_relay_when_none_runs(rig: Rig) -> None:
    rig.set_up()
    _, out = rig.run("status")
    assert str(os.getpid()) not in out
    assert "none" in out.lower()


def test_status_json_before_setup(rig: Rig) -> None:
    code, out = rig.run("status", "--json")
    assert code == 0
    assert json.loads(out) == {
        "configured": False,
        "bot": None,
        "chat": None,
        "relay": None,
        "outbox": 0,
        "topics": 0,
        "last_log": None,
    }


def test_status_json_when_configured_without_a_relay(rig: Rig) -> None:
    rig.set_up(topics=[Topic(app="/a", thread=5)])
    _, out = rig.run("status", "--json")
    assert json.loads(out) == {
        "configured": True,
        "bot": BOT,
        "chat": CHAT,
        "relay": None,
        "outbox": 0,
        "topics": 1,
        "last_log": None,
    }


def test_status_json_with_a_relay_and_notices(rig: Rig, tmp_path: Path) -> None:
    rig.set_up(topics=[Topic(app="/a", thread=5), Topic(app="/b", thread=6)])
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    notice = Notice(app, NoticeKind.NIGHT, "night: done", "", NOW)
    rig.clock.time = datetime(2026, 12, 12, 11, 0, 0, tzinfo=UTC)
    assert rig.outbox.add(notice)
    _, out = rig.run("status", "--json")
    data = json.loads(out)
    assert data == {
        "configured": True,
        "bot": BOT,
        "chat": CHAT,
        "relay": {"pid": os.getpid()},
        "outbox": 2,
        "topics": 2,
        "last_log": None,
    }
    assert isinstance(data["relay"]["pid"], int)
    assert isinstance(data["outbox"], int)


def test_status_json_with_a_dead_relay_pid_is_null(rig: Rig) -> None:
    rig.set_up()
    rig.pid_file.parent.mkdir(parents=True)
    rig.pid_file.write_text("999999999\n")
    _, out = rig.run("status", "--json")
    assert json.loads(out)["relay"] is None


# --- coverage triage (review minors) ---


def test_status_counts_only_valid_notices_and_leaves_the_bad_file(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    outbox_dir = rig.base / "data" / "notify" / "outbox"
    bad = outbox_dir / "0000-unreadable.json"
    bad.write_text("{ this is not a notice")
    _, out = rig.run("status", "--json")
    assert json.loads(out)["outbox"] == 1
    assert not bad.exists()
    assert (outbox_dir / "0000-unreadable.json.bad").read_text() == (
        "{ this is not a notice"
    )


def test_relay_with_notify_json_but_no_token_file_says_not_set_up(rig: Rig) -> None:
    rig.store.write_config(NotifyConfig(bot=BOT, chat=CHAT, owner=OWNER, topics=[]))
    with pytest.raises(NotifyError, match="phone notifications aren't set up") as info:
        rig.run("relay")
    assert info.value.fix == "run `bull notify setup`"
    assert not rig.pid_file.exists()
    assert rig.factory_calls == []


# --- notify stop and the last log line (feature bull-open-starts-the-telegram-relay) ---


@pytest.fixture
def detached_sleeper() -> Iterator[int]:
    """A `sleep` that is not our child (so it is reaped when it ends); killed at teardown."""
    done = subprocess.run(
        ["sh", "-c", "sleep 60 >/dev/null 2>&1 & echo $!"],
        capture_output=True,
        text=True,
        check=True,
    )
    pid = int(done.stdout.strip())
    yield pid
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_stop_ends_a_running_relay_and_reports_its_pid(
    rig: Rig, detached_sleeper: int
) -> None:
    rig.pid_file.parent.mkdir(parents=True, exist_ok=True)
    rig.pid_file.write_text(f"{detached_sleeper}\n")
    code, out = rig.run("stop")
    assert code == 0
    assert f"relay stopped (pid {detached_sleeper})" in out
    assert not alive(detached_sleeper)


def test_stop_with_no_relay_says_so_and_returns_zero(rig: Rig) -> None:
    code, out = rig.run("stop")
    assert code == 0
    assert "no relay is running" in out


def test_stop_with_a_dead_relay_pid_says_no_relay_is_running(rig: Rig) -> None:
    rig.pid_file.parent.mkdir(parents=True)
    rig.pid_file.write_text("999999999\n")
    code, out = rig.run("stop")
    assert code == 0
    assert "no relay is running" in out


def test_status_json_last_log_is_the_last_non_empty_line_when_no_relay_runs(
    rig: Rig,
) -> None:
    rig.set_up()
    rig.write_log("starting the relay\nthe bot token was refused\n\n  \n")
    _, out = rig.run("status", "--json")
    data = json.loads(out)
    assert data["last_log"] == "the bot token was refused"
    assert data["relay"] is None
    assert list(data)[-1] == "last_log"


def test_status_json_last_log_is_null_without_a_log(rig: Rig) -> None:
    rig.set_up()
    _, out = rig.run("status", "--json")
    assert json.loads(out)["last_log"] is None


def test_status_json_last_log_is_null_when_a_relay_runs(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    rig.write_log("relay running; Ctrl-C stops\n")
    _, out = rig.run("status", "--json")
    data = json.loads(out)
    assert data["relay"] == {"pid": os.getpid()}
    assert data["last_log"] is None


def test_status_text_shows_the_last_log_line_when_no_relay_runs(rig: Rig) -> None:
    rig.set_up()
    rig.write_log("starting the relay\nthe bot token was refused\n")
    _, out = rig.run("status")
    assert "relay: none (last log: the bot token was refused)" in out
    assert len(out.strip().splitlines()) == 4


def test_status_text_without_a_log_says_plain_relay_none(rig: Rig) -> None:
    rig.set_up()
    _, out = rig.run("status")
    assert "relay: none" in out
    assert "last log" not in out


def test_status_text_with_a_running_relay_does_not_show_the_log(
    rig: Rig, tmp_path: Path
) -> None:
    rig.set_up()
    app = make_app(rig, tmp_path)
    add_notice(rig, app)
    rig.write_log("some old line\n")
    _, out = rig.run("status")
    assert f"relay: running (pid {os.getpid()})" in out
    assert "last log" not in out
