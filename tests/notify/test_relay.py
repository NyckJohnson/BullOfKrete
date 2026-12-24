"""Tests for `bull.Modules.notify.relay` (feature phone-notifications).

The memo names only the constructor, so this file fixes the rest (the code-writer follows it):

- `Relay(store, api, outbox, directory, runner, clock, out, err, *, pid_file, sleep=None)`:
  `pid_file` (required) is the path of relay.pid; `sleep(seconds)` is the backoff wait (default: the real
  one). The relay builds its reply handler itself:
  `replies.Replies(store, api, directory, runner, clock)` (see test_replies.py).
- `start() -> None`: the checks, then writes the pid file (this process's pid) and prints
  "relay running; Ctrl-C stops" to `out`. Raises `NotifyError` when not set up or when another
  relay runs.
- `step() -> None`: one pass: send the pending notices, poll `updates` once and hand each update
  to the reply handler, then `type_held()`. A `NotifyUnreachable` anywhere in the pass is caught:
  it prints "Telegram unreachable, retrying in <n> s" (5, 10, 20, 40, then 60 s; reset by a
  pass that works) and calls `sleep(n)`. Only "the bot token was refused" propagates; any
  other `NotifyError` prints one stderr line naming the app and Telegram's reason, removes the
  notice (or drops the answer), and the relay carries on.
- `stop() -> None`: removes the pid file and prints how many held replies are dropped, naming
  their apps (to `out`). Makes `run()` return.
- `run() -> int`: `start()`, installs SIGINT/SIGTERM handlers that call `stop()` (restored on
  return), calls `step()` until stopped, returns 0. When a step raises the token-refused
  `NotifyError`: prints it to `err`, removes the pid file and returns 1.
- The first `updates` call gets offset None; later ones get the last update_id + 1.
"""

from __future__ import annotations

import importlib
import io
import os
import signal
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockClock, MockLayouts, MockRunner
from bull.Modules.notify import store as store_module
from bull.Modules.notify.Contracts import (
    Notice,
    NoticeKind,
    NotifyError,
    NotifyRateLimited,
    NotifyUnreachable,
)
from bull.Modules.notify.mocks import SAMPLE_OTHER_APP, MockAppDirectory, MockOutbox
from bull.Modules.notify.store import NotifyStore
from bull.Modules.notify.telegram import compose_message
from bull.Modules.status.Contracts import Activity, SessionState

relay_module: Any = importlib.import_module("bull.Modules.notify.relay")

CHAT = -1001234
OWNER = 777
BOT = "@bull_bot"
NOW = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
EARLIER = NOW - timedelta(hours=1)
LATER = NOW + timedelta(minutes=5)
GONE = "message thread not found"


def Topic(*args: Any, **kwargs: Any) -> Any:
    return store_module.Topic(*args, **kwargs)  # type: ignore[attr-defined]


def NotifyConfig(*args: Any, **kwargs: Any) -> Any:
    return store_module.NotifyConfig(*args, **kwargs)  # type: ignore[attr-defined]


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
        self.offsets: list[int | None] = []
        self.sent: list[tuple[int, int | None, str]] = []
        self.created: list[tuple[int, str]] = []
        self.next_thread = 50
        self.dead_threads: set[int] = set()
        self.send_error: Exception | None = None
        self.updates_error: Exception | None = None
        self.on_updates: Callable[[], None] | None = None

    def get_me(self) -> str:
        return BOT

    def updates(self, offset: int | None) -> list[dict[str, Any]]:
        self.offsets.append(offset)
        if self.on_updates is not None:
            self.on_updates()
        if self.updates_error is not None:
            raise self.updates_error
        return self.pages.pop(0) if self.pages else []

    def send(self, chat: int, thread: int | None, text: str) -> None:
        if self.send_error is not None:
            raise self.send_error
        if thread in self.dead_threads:
            raise NotifyError(
                f"Telegram refused sendMessage: Bad Request: {GONE} (error 400)"
            )
        self.sent.append((chat, thread, text))

    def create_topic(self, chat: int, name: str) -> int:
        self.created.append((chat, name))
        thread = self.next_thread
        self.next_thread += 1
        return thread

    def chat_member(self, chat: int, user: int) -> tuple[str, bool]:
        return ("administrator", True)


def notice(
    app: Path, reason: str = "asks: approve", detail: str = "", minute: int = 0
) -> Notice:
    return Notice(
        app=app,
        kind=NoticeKind.STOPPED,
        reason=reason,
        detail=detail,
        time=NOW + timedelta(minutes=minute),
    )


def reply_update(text: str, thread: int, update_id: int) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "from": {"id": OWNER},
            "chat": {"id": CHAT},
            "message_thread_id": thread,
            "text": text,
        },
    }


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.store = NotifyStore(TmpLayouts(tmp_path), LiveFiles())
        self.api = FakeApi()
        self.outbox = MockOutbox(running=False)
        self.directory = MockAppDirectory()
        self.runner = MockRunner()
        self.clock = MockClock(NOW)
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.pid_file = tmp_path / "data" / "notify" / "relay.pid"
        self.sleeps: list[float] = []
        self.app_dir = tmp_path / "apps" / "pomodoro"
        self.app_dir.mkdir(parents=True)
        self.other_dir = tmp_path / "apps" / "tally"
        self.other_dir.mkdir(parents=True)

    def configure(self, topics: list[Any] | None = None) -> None:
        self.store.write_config(
            NotifyConfig(bot=BOT, chat=CHAT, owner=OWNER, topics=topics or [])
        )

    def relay(self) -> Any:
        kwargs: dict[str, Any] = {
            "pid_file": self.pid_file,
            "sleep": self.sleeps.append,
        }
        return relay_module.Relay(
            self.store,
            self.api,
            self.outbox,
            self.directory,
            self.runner,
            self.clock,
            self.out,
            self.err,
            **kwargs,
        )

    def add(self, *notices: Notice) -> None:
        for i, n in enumerate(notices):
            self.outbox.notices.append((f"n{len(self.outbox.notices) + i:03d}", n))

    def topics(self) -> dict[str, int]:
        config = self.store.read_config()
        assert config is not None
        return {t.app: t.thread for t in config.topics}

    def shown(self) -> str:
        return self.out.getvalue() + self.err.getvalue()

    def outbox_ids(self) -> list[str]:
        return [i for i, _ in self.outbox.notices]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    e = Env(tmp_path)
    e.configure()
    return e


# --- start ---


def test_start_when_not_set_up_raises_with_the_fix(tmp_path: Path) -> None:
    e = Env(tmp_path)  # no notify.json
    with pytest.raises(NotifyError) as caught:
        e.relay().start()
    assert caught.value.message == "phone notifications aren't set up"
    assert caught.value.fix == "run `bull notify setup`"
    assert not e.pid_file.exists()


def test_start_refuses_when_another_relay_runs(env: Env) -> None:
    env.pid_file.parent.mkdir(parents=True)
    env.pid_file.write_text("4321\n")
    env.outbox.running = True
    with pytest.raises(NotifyError) as caught:
        env.relay().start()
    assert caught.value.message == "a relay is already running (pid 4321)"
    assert env.pid_file.read_text().strip() == "4321"


def test_start_writes_the_pid_file_and_says_it_runs(env: Env) -> None:
    env.relay().start()
    assert env.pid_file.read_text().strip() == str(os.getpid())
    assert "relay running; Ctrl-C stops" in env.out.getvalue()


def test_start_replaces_a_stale_pid_file(env: Env) -> None:
    env.pid_file.parent.mkdir(parents=True)
    env.pid_file.write_text("999999\n")
    env.outbox.running = False  # that process is gone
    env.relay().start()
    assert env.pid_file.read_text().strip() == str(os.getpid())


# --- sending ---


def test_a_pass_sends_pending_notices_oldest_first_and_removes_them(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7), Topic(str(env.other_dir), 8)])
    first = notice(env.app_dir, "asks: approve", "Approve it?", 0)
    second = notice(env.other_dir, "needs you", "", 1)
    env.add(first, second)
    env.relay().step()
    assert env.api.sent == [
        (CHAT, 7, compose_message("pomodoro", "asks: approve", "Approve it?")),
        (CHAT, 8, compose_message("tally", "needs you", "")),
    ]
    assert env.outbox.notices == []
    assert env.api.created == []


def test_a_notice_for_an_app_without_a_topic_creates_one_named_after_its_folder(
    env: Env,
) -> None:
    env.add(notice(env.app_dir))
    env.relay().step()
    assert env.api.created == [(CHAT, "pomodoro")]
    assert env.api.sent == [
        (CHAT, 50, compose_message("pomodoro", "asks: approve", ""))
    ]
    assert env.topics() == {str(env.app_dir): 50}
    assert env.outbox.notices == []


def test_the_created_topic_is_reused_for_the_next_notice(env: Env) -> None:
    env.add(notice(env.app_dir, "one"), notice(env.app_dir, "two", minute=1))
    env.relay().step()
    assert env.api.created == [(CHAT, "pomodoro")]
    assert [thread for _, thread, _ in env.api.sent] == [50, 50]


def test_a_deleted_topic_is_replaced_and_the_notice_goes_to_the_new_one(
    env: Env,
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.api.dead_threads = {7}
    env.add(notice(env.app_dir))
    env.relay().step()
    assert env.api.created == [(CHAT, "pomodoro")]
    assert env.api.sent == [
        (CHAT, 50, compose_message("pomodoro", "asks: approve", ""))
    ]
    assert env.topics() == {str(env.app_dir): 50}
    assert env.outbox.notices == []


def test_a_notice_for_an_app_with_no_folder_goes_to_the_main_thread(env: Env) -> None:
    missing = env.tmp / "apps" / "deleted"
    env.add(notice(missing, "night: done"))
    env.relay().step()
    assert env.api.sent == [(CHAT, None, compose_message("deleted", "night: done", ""))]
    assert env.api.created == []
    assert env.outbox.notices == []


def test_a_long_detail_is_cut_by_the_message_rule(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir, "r", "x" * 4000))
    env.relay().step()
    assert env.api.sent[0][2] == compose_message("pomodoro", "r", "x" * 4000)


def test_a_pass_with_nothing_pending_still_polls_updates(env: Env) -> None:
    env.relay().step()
    assert env.api.offsets == [None]
    assert env.api.sent == []


# --- polling and replies ---


def test_each_poll_continues_from_the_last_update(env: Env) -> None:
    env.api.pages = [
        [reply_update("a", 7, 100), reply_update("b", 7, 101)],
        [],
    ]
    relay = env.relay()
    relay.step()
    relay.step()
    assert env.api.offsets == [None, 102]


def test_a_reply_from_the_owner_is_typed_into_an_idle_session(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.directory.app_list[0] = type(env.directory.app_list[0])(
        "pomodoro", env.app_dir, "bull-pomodoro", True
    )
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.IDLE, EARLIER)
    env.api.pages = [[reply_update("go on", 7, 100)]]
    env.relay().step()
    argvs = [
        c[1][0]  # type: ignore[index]
        for c in env.runner.calls
        if c[0] == "run" and c[1][0][0] == "tmux"  # type: ignore[index]
    ]
    assert argvs == [
        ("tmux", "send-keys", "-t", "=bull-pomodoro:", "-l", "--", "go on"),
        ("tmux", "send-keys", "-t", "=bull-pomodoro:", "Enter"),
    ]
    assert (CHAT, 7, "sent to pomodoro") in env.api.sent


def test_a_held_reply_is_typed_on_a_later_pass_when_the_app_is_idle(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.directory.app_list[0] = type(env.directory.app_list[0])(
        "pomodoro", env.app_dir, "bull-pomodoro", True
    )
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.WORKING, EARLIER)
    env.api.pages = [[reply_update("wait for me", 7, 100)]]
    relay = env.relay()
    relay.step()
    tmux = [c for c in env.runner.calls if c[0] == "run" and c[1][0][0] == "tmux"]  # type: ignore[index]
    assert tmux == []
    assert any("queued: pomodoro is busy" in t for _, _, t in env.api.sent)
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.IDLE, LATER)
    relay.step()
    tmux = [c for c in env.runner.calls if c[0] == "run" and c[1][0][0] == "tmux"]  # type: ignore[index]
    assert [c[1][0][-1] for c in tmux] == ["wait for me", "Enter"]  # type: ignore[index]
    assert tmux[0][1][0][-3:-1] == ("-l", "--")  # type: ignore[index]
    assert (CHAT, 7, "sent to pomodoro") in env.api.sent


# --- an unreachable Telegram ---


def test_unreachable_telegram_prints_a_retry_line_and_leaves_the_outbox_alone(
    env: Env,
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir))
    env.api.send_error = NotifyUnreachable("Telegram unreachable (sendMessage): down")
    env.relay().step()
    assert "Telegram unreachable, retrying in 5 s" in env.shown()
    assert env.sleeps == [5]
    assert env.outbox_ids() == ["n000"]
    assert env.api.sent == []


def test_the_retry_wait_grows_to_a_minute(env: Env) -> None:
    env.api.updates_error = NotifyUnreachable("Telegram unreachable (getUpdates): down")
    relay = env.relay()
    for _ in range(7):
        relay.step()
    assert env.sleeps == [5, 10, 20, 40, 60, 60, 60]
    lines = [ln for ln in env.shown().splitlines() if "unreachable" in ln]
    assert lines == [
        f"Telegram unreachable, retrying in {n} s" for n in (5, 10, 20, 40, 60, 60, 60)
    ]


def test_a_working_pass_resets_the_retry_wait(env: Env) -> None:
    relay = env.relay()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    relay.step()
    env.api.updates_error = None
    relay.step()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    assert env.sleeps == [5, 10, 5]


def test_a_refused_token_stops_the_pass_with_the_error(env: Env) -> None:
    env.api.updates_error = NotifyError(
        "the bot token was refused", "run `bull notify setup` again"
    )
    with pytest.raises(NotifyError) as caught:
        env.relay().step()
    assert caught.value.message == "the bot token was refused"
    assert env.sleeps == []


# --- other Telegram errors keep the relay running ---

SECRET = "123456:SECRET-token-value"


def other_error(reason: str = "Bad Request: chat not found") -> NotifyError:
    return NotifyError(f"Telegram refused sendMessage: {reason} (error 400)")


def test_a_send_with_another_error_drops_the_notice_and_the_relay_goes_on(
    env: Env,
) -> None:
    env.store.write_token(SECRET)
    env.configure([Topic(str(env.app_dir), 7), Topic(str(env.other_dir), 8)])
    env.add(notice(env.app_dir, "bad one"), notice(env.other_dir, "good one", minute=1))
    original = env.api.send

    def send(chat: int, thread: int | None, text: str) -> None:
        if thread == 7:
            raise other_error()
        original(chat, thread, text)

    env.api.send = send  # type: ignore[method-assign]
    env.relay().step()  # does not raise
    assert env.outbox.notices == []
    assert env.api.sent == [(CHAT, 8, compose_message("tally", "good one", ""))]
    lines = [ln for ln in env.err.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 1
    assert "pomodoro" in lines[0]
    assert "chat not found" in lines[0]
    assert SECRET not in env.shown()


def test_a_second_thread_not_found_drops_the_notice_and_the_relay_goes_on(
    env: Env,
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.api.dead_threads = {7, 50}  # the recreated topic is gone too
    env.add(notice(env.app_dir, "lost"))
    env.relay().step()  # does not raise
    assert env.api.created == [(CHAT, "pomodoro")]  # recreated only once
    assert env.api.sent == []
    assert env.outbox.notices == []
    lines = [ln for ln in env.err.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 1
    assert "pomodoro" in lines[0]
    assert GONE in lines[0]


def test_run_keeps_going_after_another_error_and_sends_later_notices(
    env: Env, restore_signals: Any
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir, "bad"))
    env.api.send_error = other_error()
    relay = env.relay()
    passes: list[int] = []

    def on_updates() -> None:
        passes.append(1)
        if len(passes) == 1:
            env.api.send_error = None
            env.add(notice(env.app_dir, "later", minute=1))
        elif len(passes) == 3:
            relay.stop()

    env.api.on_updates = on_updates
    assert relay.run() == 0
    assert env.outbox.notices == []
    assert env.api.sent == [(CHAT, 7, compose_message("pomodoro", "later", ""))]
    assert "chat not found" in env.err.getvalue()


def test_a_failed_answer_to_a_reply_is_dropped_and_the_relay_goes_on(
    env: Env,
) -> None:
    env.store.write_token(SECRET)
    env.configure([Topic(str(env.app_dir), 7)])
    env.api.pages = [[reply_update("hello", 7, 100)], []]
    env.api.send_error = other_error("Bad Request: message is too long")
    relay = env.relay()
    relay.step()  # does not raise
    assert SECRET not in env.shown()
    env.api.send_error = None
    relay.step()
    assert env.api.offsets == [None, 101]  # the update was consumed, not replayed
    assert env.api.sent == []  # the dropped answer is not retried


# --- run and stop ---


@pytest.fixture
def restore_signals() -> Any:
    saved = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


def test_run_stops_when_stop_is_called_and_exits_zero(
    env: Env, restore_signals: Any
) -> None:
    relay = env.relay()
    env.api.on_updates = relay.stop
    assert relay.run() == 0
    assert not env.pid_file.exists()
    assert "relay running; Ctrl-C stops" in env.out.getvalue()


def test_run_stops_on_sigterm_and_removes_the_pid_file(
    env: Env, restore_signals: Any
) -> None:
    relay = env.relay()
    env.api.on_updates = lambda: signal.raise_signal(signal.SIGTERM)
    assert relay.run() == 0
    assert not env.pid_file.exists()


def test_run_stops_on_sigint(env: Env, restore_signals: Any) -> None:
    relay = env.relay()
    env.api.on_updates = lambda: signal.raise_signal(signal.SIGINT)
    assert relay.run() == 0
    assert not env.pid_file.exists()


def test_run_with_a_refused_token_prints_it_and_exits_one(
    env: Env, restore_signals: Any
) -> None:
    env.api.updates_error = NotifyError(
        "the bot token was refused", "run `bull notify setup` again"
    )
    assert env.relay().run() == 1
    assert "the bot token was refused" in env.err.getvalue()
    assert not env.pid_file.exists()


def test_run_when_not_set_up_raises(tmp_path: Path, restore_signals: Any) -> None:
    e = Env(tmp_path)
    with pytest.raises(NotifyError) as caught:
        e.relay().run()
    assert caught.value.message == "phone notifications aren't set up"


def test_stop_removes_the_pid_file(env: Env) -> None:
    relay = env.relay()
    relay.start()
    relay.stop()
    assert not env.pid_file.exists()


def test_stop_names_the_apps_of_the_replies_it_drops(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7), Topic(str(SAMPLE_OTHER_APP), 8)])
    env.directory.app_list = [
        type(env.directory.app_list[0])("pomodoro", env.app_dir, "bull-pomodoro", True),
        type(env.directory.app_list[0])("tally", SAMPLE_OTHER_APP, "bull-tally", True),
    ]
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.WORKING, EARLIER)
    env.directory.sessions[SAMPLE_OTHER_APP] = SessionState(
        None, Activity.WORKING, EARLIER
    )
    env.api.pages = [
        [
            reply_update("a", 7, 1),
            reply_update("b", 7, 2),
            reply_update("c", 8, 3),
        ]
    ]
    relay = env.relay()
    relay.start()
    relay.step()
    env.out.truncate(0)
    env.out.seek(0)
    relay.stop()
    shown = env.shown()
    assert "3" in shown
    assert "pomodoro" in shown
    assert "tally" in shown
    assert not env.pid_file.exists()


def test_stop_with_nothing_held_still_cleans_up_quietly(env: Env) -> None:
    relay = env.relay()
    relay.start()
    relay.stop()
    assert not env.pid_file.exists()


# --- coverage triage ---


def running_pomodoro(env: Env) -> None:
    """Topic 7 is pomodoro's; its tmux session runs and is busy (working)."""
    env.configure([Topic(str(env.app_dir), 7)])
    env.directory.app_list = [
        type(env.directory.app_list[0])("pomodoro", env.app_dir, "bull-pomodoro", True)
    ]
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.WORKING, EARLIER)


def test_a_failed_answer_while_typing_held_replies_is_dropped_and_the_relay_goes_on(
    env: Env,
) -> None:
    from bull.Modules.foundation.Contracts import RunResult

    env.store.write_token(SECRET)
    running_pomodoro(env)
    env.api.pages = [[reply_update("hello", 7, 100)], []]
    relay = env.relay()
    relay.step()  # held: "queued" goes out fine
    assert env.err.getvalue() == ""
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=1, stdout="", stderr="no server running", seconds=0.1
    )
    env.api.send_error = other_error("Bad Request: chat not found")
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.IDLE, LATER)
    relay.step()  # types the held reply, fails, the failure answer fails too: no raise
    lines = [ln for ln in env.err.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 1
    assert "pomodoro" in lines[0]
    assert "chat not found" in lines[0]
    assert SECRET not in env.shown()
    env.api.send_error = None
    relay.step()  # the dropped answer is not retried, nothing is held any more
    assert env.api.sent[-1][2].startswith("queued:")
    assert len(env.api.sent) == 1
    assert len([ln for ln in env.err.getvalue().splitlines() if ln.strip()]) == 1


def test_stop_called_twice_does_nothing_the_second_time(env: Env) -> None:
    relay = env.relay()
    relay.start()
    relay.stop()
    first = env.out.getvalue()
    env.pid_file.write_text("1\n")  # a file that is not this relay's
    relay.stop()
    assert env.out.getvalue() == first
    assert env.pid_file.read_text() == "1\n"


def test_a_send_answered_the_bot_token_was_refused_stops_the_relay(
    env: Env, restore_signals: Any
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir))
    env.api.send_error = NotifyError(
        "the bot token was refused", "run `bull notify setup` again"
    )
    with pytest.raises(NotifyError) as caught:
        env.relay().step()
    assert caught.value.message == "the bot token was refused"
    assert env.sleeps == []
    env.pid_file.unlink(missing_ok=True)
    assert env.relay().run() == 1
    assert "the bot token was refused" in env.err.getvalue()
    assert not env.pid_file.exists()


def test_a_refused_token_while_answering_a_reply_stops_the_relay(
    env: Env, restore_signals: Any
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.api.pages = [[reply_update("hello", 7, 100)]]
    env.api.send_error = NotifyError(
        "the bot token was refused", "run `bull notify setup` again"
    )
    assert env.relay().run() == 1
    assert "the bot token was refused" in env.err.getvalue()
    assert not env.pid_file.exists()


def test_a_refused_token_while_answering_a_failed_typing_stops_the_relay(
    env: Env,
) -> None:
    from bull.Modules.foundation.Contracts import RunResult

    running_pomodoro(env)
    env.api.pages = [[reply_update("hello", 7, 100)], []]
    relay = env.relay()
    relay.step()
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=1, stdout="", stderr="boom", seconds=0.1
    )
    env.api.send_error = NotifyError(
        "the bot token was refused", "run `bull notify setup` again"
    )
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.IDLE, LATER)
    with pytest.raises(NotifyError) as caught:
        relay.step()
    assert caught.value.message == "the bot token was refused"


def test_notify_json_removed_mid_run_prints_one_line_removes_the_notice_and_goes_on(
    env: Env,
) -> None:
    env.add(notice(env.app_dir, "orphaned"))
    env.store.config_path.unlink()
    relay = env.relay()
    relay.step()  # does not raise
    lines = [ln for ln in env.err.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 1
    assert "pomodoro" in lines[0]
    assert "aren't set up" in lines[0]
    assert env.outbox.notices == []
    assert env.api.sent == []
    assert env.api.offsets == [None]  # the pass went on to poll
    relay.step()
    assert env.api.offsets == [None, None]


def test_start_when_the_other_relays_pid_cannot_be_read_says_pid_question_mark(
    env: Env,
) -> None:
    env.outbox.running = True  # a relay runs, but relay.pid is not there to read
    assert not env.pid_file.exists()
    with pytest.raises(NotifyError) as caught:
        env.relay().start()
    assert caught.value.message == "a relay is already running (pid ?)"


# --- a rate-limited Telegram (feature relay-waits-out-telegram-rate-limits) ---


def limited(seconds: int = 7) -> NotifyRateLimited:
    return NotifyRateLimited("Telegram asked to slow down (429)", seconds)


def wait_lines(env: Env) -> list[str]:
    return [ln for ln in env.shown().splitlines() if "asks to wait" in ln]


def test_a_rate_limited_send_prints_one_line_waits_and_keeps_the_notice(
    env: Env,
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir))
    env.api.send_error = limited(7)
    env.relay().step()  # does not raise
    assert wait_lines(env) == ["Telegram asks to wait 7 s (too many requests)"]
    assert "unreachable" not in env.shown()
    assert env.sleeps == [7]
    assert env.outbox_ids() == ["n000"]
    assert env.api.sent == []


@pytest.mark.parametrize(
    ("asked", "waited"), [(3600, 300), (301, 300), (300, 300), (7, 7)]
)
def test_a_rate_limited_send_waits_at_most_300_seconds(
    env: Env, asked: int, waited: int
) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir))
    env.api.send_error = limited(asked)
    env.relay().step()
    assert env.sleeps == [waited]
    assert wait_lines(env) == [f"Telegram asks to wait {waited} s (too many requests)"]


def test_a_rate_limited_poll_waits_at_most_300_seconds(env: Env) -> None:
    env.api.updates_error = limited(3600)
    env.relay().step()
    assert env.sleeps == [300]
    assert wait_lines(env) == ["Telegram asks to wait 300 s (too many requests)"]


def test_a_notice_kept_after_a_rate_limit_is_sent_on_the_next_pass(env: Env) -> None:
    env.configure([Topic(str(env.app_dir), 7)])
    env.add(notice(env.app_dir))
    env.api.send_error = limited(7)
    relay = env.relay()
    relay.step()
    env.api.send_error = None
    relay.step()
    assert env.api.sent == [(CHAT, 7, compose_message("pomodoro", "asks: approve", ""))]
    assert env.outbox.notices == []
    assert env.sleeps == [7]


def test_a_rate_limited_poll_waits_and_the_relay_keeps_running(
    env: Env, restore_signals: Any
) -> None:
    relay = env.relay()
    calls: list[int] = []

    def on_updates() -> None:
        calls.append(1)
        if len(calls) == 1:
            env.api.updates_error = limited(3)
        elif len(calls) == 2:
            env.api.updates_error = None
        else:
            relay.stop()

    env.api.on_updates = on_updates
    assert relay.run() == 0
    assert len(calls) == 3
    assert env.sleeps == [3]
    assert wait_lines(env) == ["Telegram asks to wait 3 s (too many requests)"]
    assert not env.pid_file.exists()


def test_a_rate_limited_poll_does_not_raise_from_a_single_pass(env: Env) -> None:
    env.api.updates_error = limited(12)
    env.relay().step()
    assert env.sleeps == [12]
    assert wait_lines(env) == ["Telegram asks to wait 12 s (too many requests)"]


def test_a_rate_limited_answer_waits_and_the_reply_is_not_dropped(env: Env) -> None:
    running_pomodoro(env)
    env.api.pages = [[reply_update("hello", 7, 100)], []]
    env.api.send_error = limited(4)
    relay = env.relay()
    relay.step()  # does not raise
    assert wait_lines(env) == ["Telegram asks to wait 4 s (too many requests)"]
    assert env.sleeps == [4]
    assert "dropped" not in env.shown()
    env.api.send_error = None
    env.directory.sessions[env.app_dir] = SessionState(None, Activity.IDLE, LATER)
    relay.step()
    tmux = [c for c in env.runner.calls if c[0] == "run" and c[1][0][0] == "tmux"]  # type: ignore[index]
    assert [c[1][0][-1] for c in tmux] == ["hello", "Enter"]  # type: ignore[index]
    assert (CHAT, 7, "sent to pomodoro") in env.api.sent


def test_a_rate_limit_does_not_reset_or_advance_the_unreachable_wait(env: Env) -> None:
    relay = env.relay()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    env.api.updates_error = limited(9)
    relay.step()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    assert env.sleeps == [5, 9, 10]


def test_a_rate_limit_after_a_working_pass_leaves_the_next_unreachable_wait_at_five(
    env: Env,
) -> None:
    relay = env.relay()
    relay.step()  # a good pass
    env.api.updates_error = limited(2)
    relay.step()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    assert env.sleeps == [2, 5]


def test_a_rate_limit_between_two_unreachable_passes_keeps_the_count(env: Env) -> None:
    relay = env.relay()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    relay.step()
    env.api.updates_error = limited(1)
    relay.step()
    relay.step()
    env.api.updates_error = NotifyUnreachable("down")
    relay.step()
    assert env.sleeps == [5, 10, 1, 1, 20]


def test_another_refused_poll_still_stops_the_relay(env: Env) -> None:
    env.api.updates_error = NotifyError(
        "Telegram refused getUpdates: Conflict (error 409)"
    )
    with pytest.raises(NotifyError):
        env.relay().step()
    assert env.sleeps == []
    assert wait_lines(env) == []


class SignalOnSleep(list[float]):
    """A sleep recorder that delivers a signal while the relay waits."""

    def __init__(self, sig: signal.Signals) -> None:
        super().__init__()
        self.sig = sig

    def append(self, seconds: float) -> None:
        super().append(seconds)
        signal.raise_signal(self.sig)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_a_stop_signal_during_a_rate_limit_wait_stops_the_relay_cleanly(
    env: Env, restore_signals: Any, sig: signal.Signals
) -> None:
    env.sleeps = SignalOnSleep(sig)
    env.api.updates_error = limited(30)
    assert env.relay().run() == 0
    assert not env.pid_file.exists()
    assert env.sleeps == [30]
    assert wait_lines(env) == ["Telegram asks to wait 30 s (too many requests)"]
