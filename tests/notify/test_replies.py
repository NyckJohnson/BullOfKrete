"""Tests for `bull.Modules.notify.replies` (feature phone-notifications).

The memo leaves the API open, so this file fixes it (the code-writer follows it):

- `Replies(store, api, directory, runner, clock)`: the reply handler the relay builds.
  `api` has `send(chat, thread, text)`; answers go out through it.
- `handle(update: dict) -> None`: one raw Telegram update. Answers (or ignores) it, and types or
  holds the reply. Reads notify.json from the store on every call.
- `type_held() -> None`: one pass over the held replies: types the oldest held reply of each app
  that is idle now (at most one reply per idle period, see the memo).
- `held_apps() -> list[str]`: the app names of the held replies, in the order they were held
  (one entry per held reply).
"""

from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import RunResult, ToolMissing
from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockClock, MockLayouts, MockRunner
from bull.Modules.notify import store as store_module
from bull.Modules.notify.Contracts import NotifyUnreachable
from bull.Modules.notify.mocks import SAMPLE_APP, SAMPLE_OTHER_APP, MockAppDirectory
from bull.Modules.notify.store import NotifyStore
from bull.Modules.status.Contracts import Activity, SessionState

replies_module: Any = importlib.import_module("bull.Modules.notify.replies")

CHAT = -1001234
OWNER = 777
BOT = "@bull_bot"
POMODORO_THREAD = 11
TALLY_THREAD = 12
NOW = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
EARLIER = NOW - timedelta(hours=1)
LATER = NOW + timedelta(minutes=5)

BUSY = "queued: pomodoro is busy; it goes in when pomodoro is idle"


class TmpLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__()
        self.base = base

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


class FakeApi:
    def __init__(self) -> None:
        self.sent: list[tuple[int, int | None, str]] = []

    def send(self, chat: int, thread: int | None, text: str) -> None:
        self.sent.append((chat, thread, text))


def update(
    text: str | None = "hello",
    *,
    thread: int | None = POMODORO_THREAD,
    chat: int = CHAT,
    sender: int = OWNER,
    key: str = "message",
    update_id: int = 1,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": 5,
        "from": {"id": sender, "first_name": "Sam"},
        "chat": {"id": chat, "type": "supergroup", "is_forum": True},
    }
    if text is not None:
        message["text"] = text
    else:
        message["photo"] = [{"file_id": "x"}]
    if thread is not None:
        message["message_thread_id"] = thread
    return {"update_id": update_id, key: message}


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.store = NotifyStore(TmpLayouts(tmp_path), LiveFiles())
        self.store.write_config(
            store_module.NotifyConfig(  # type: ignore[attr-defined]
                bot=BOT,
                chat=CHAT,
                owner=OWNER,
                topics=[
                    store_module.Topic(str(SAMPLE_APP), POMODORO_THREAD),  # type: ignore[attr-defined]
                    store_module.Topic(str(SAMPLE_OTHER_APP), TALLY_THREAD),  # type: ignore[attr-defined]
                    store_module.Topic("/gone/app", 13),  # type: ignore[attr-defined]
                ],
            )
        )
        self.api = FakeApi()
        self.directory = MockAppDirectory()
        self.runner = MockRunner()
        self.clock = MockClock(NOW)
        self.replies: Any = replies_module.Replies(
            self.store, self.api, self.directory, self.runner, self.clock
        )
        self.set_session(Activity.IDLE, EARLIER)

    def set_session(
        self, activity: Activity | None, since: datetime | None, path: Path = SAMPLE_APP
    ) -> None:
        self.directory.sessions[path] = SessionState(None, activity, since)

    def tmux(self) -> list[tuple[str, ...]]:
        return [
            c[1][0]  # type: ignore[misc]
            for c in self.runner.calls
            if c[0] == "run" and c[1][0][0] == "tmux"  # type: ignore[index]
        ]

    def answers(self) -> list[str]:
        return [t for _, _, t in self.api.sent]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def typed_argvs(text: str, session: str = "bull-pomodoro") -> list[tuple[str, ...]]:
    return [
        ("tmux", "send-keys", "-t", f"={session}:", "-l", "--", text),
        ("tmux", "send-keys", "-t", f"={session}:", "Enter"),
    ]


# --- which updates count ---


@pytest.mark.parametrize(
    "bad",
    [
        update("hi", chat=-999),
        update("hi", sender=1),
        update(None),
        update("hi", key="edited_message"),
        {"update_id": 3},
        {"update_id": 4, "message": {"chat": {"id": CHAT}}},
    ],
    ids=["other chat", "other sender", "photo", "edited", "no message", "no sender"],
)
def test_ignores_updates_that_do_not_count_without_an_answer(
    env: Env, bad: dict[str, Any]
) -> None:
    env.replies.handle(bad)
    assert env.api.sent == []
    assert env.tmux() == []
    assert env.replies.held_apps() == []


def test_ignores_an_update_from_another_chat_even_with_a_command(env: Env) -> None:
    env.replies.handle(update("/status", thread=None, chat=-5))
    assert env.api.sent == []


# --- main thread ---


@pytest.mark.parametrize("text", ["/status", f"/status{BOT}"])
def test_status_in_the_main_thread_lists_one_line_per_app(env: Env, text: str) -> None:
    env.replies.handle(update(text, thread=None))
    assert len(env.api.sent) == 1
    chat, thread, answer = env.api.sent[0]
    assert (chat, thread) == (CHAT, None)
    assert answer.splitlines() == [
        env.directory.summaries[SAMPLE_APP],
        env.directory.summaries[SAMPLE_OTHER_APP],
    ]


def test_status_with_no_apps_says_no_apps_registered(env: Env) -> None:
    env.directory.app_list = []
    env.replies.handle(update("/status", thread=None))
    assert env.answers() == ["no apps registered"]


@pytest.mark.parametrize("text", ["hello", "/clear", "/status now", "/bull:status"])
def test_anything_else_in_the_main_thread_is_told_to_use_a_topic(
    env: Env, text: str
) -> None:
    env.replies.handle(update(text, thread=None))
    assert env.api.sent == [(CHAT, None, "type in an app's topic; here only /status")]
    assert env.tmux() == []


# --- topics: which app, which text ---


def test_a_topic_that_notify_json_does_not_know_says_the_app_is_not_registered(
    env: Env,
) -> None:
    env.replies.handle(update("hi", thread=999))
    assert env.api.sent == [(CHAT, 999, "this topic's app isn't registered any more")]
    assert env.tmux() == []


def test_a_topic_whose_app_is_no_longer_registered_says_so(env: Env) -> None:
    env.replies.handle(update("hi", thread=13))
    assert env.api.sent == [(CHAT, 13, "this topic's app isn't registered any more")]


def test_text_starting_with_a_bang_is_refused_as_a_shell_command(env: Env) -> None:
    env.replies.handle(update("!rm -rf /"))
    assert env.api.sent == [
        (CHAT, POMODORO_THREAD, "text starting with ! is a shell command: not allowed")
    ]
    assert env.tmux() == []
    assert env.replies.held_apps() == []


@pytest.mark.parametrize("text", ["/help", "/status", "/bull:build", "/clearx"])
def test_other_slash_commands_are_refused(env: Env, text: str) -> None:
    env.replies.handle(update(text))
    assert env.api.sent == [
        (
            CHAT,
            POMODORO_THREAD,
            "only plain text, /clear, /bull:resume and /bull:status",
        )
    ]
    assert env.tmux() == []


@pytest.mark.parametrize(
    ("text", "typed"),
    [
        ("approve the memo", "approve the memo"),
        ("/clear", "/clear"),
        ("/bull:resume", "/bull:resume"),
        ("/bull:status", "/bull:status"),
        (f"/clear{BOT}", "/clear"),
        (f"/bull:resume{BOT}", "/bull:resume"),
        (f"/bull:status{BOT}", "/bull:status"),
        ("one\ntwo\nthree", "one two three"),
    ],
)
def test_allowed_text_is_typed_with_newlines_as_spaces(
    env: Env, text: str, typed: str
) -> None:
    env.replies.handle(update(text))
    assert env.tmux() == typed_argvs(typed)
    assert env.answers() == ["sent to pomodoro"]


# --- delivery ---


def test_an_idle_session_gets_the_reply_typed_and_the_answer_goes_to_the_topic(
    env: Env,
) -> None:
    env.replies.handle(update("yes, go on"))
    assert env.tmux() == typed_argvs("yes, go on")
    assert env.api.sent == [(CHAT, POMODORO_THREAD, "sent to pomodoro")]
    assert env.replies.held_apps() == []


def test_an_app_not_running_in_tmux_says_how_to_open_it(env: Env) -> None:
    env.replies.handle(update("hi", thread=TALLY_THREAD))
    assert env.api.sent == [
        (
            CHAT,
            TALLY_THREAD,
            "tally isn't running in tmux: open it with `bull open --tmux`",
        )
    ]
    assert env.tmux() == []
    assert env.replies.held_apps() == []


def test_a_working_session_holds_the_reply_and_says_queued(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("later please"))
    assert env.api.sent == [(CHAT, POMODORO_THREAD, BUSY)]
    assert env.tmux() == []
    assert env.replies.held_apps() == ["pomodoro"]


def test_a_session_with_unknown_activity_holds_the_reply(env: Env) -> None:
    env.set_session(None, None)
    env.replies.handle(update("hello?"))
    assert env.answers() == [BUSY]
    assert env.tmux() == []
    assert env.replies.held_apps() == ["pomodoro"]


def test_a_permission_prompt_leaves_the_session_working_so_the_reply_is_held(
    env: Env,
) -> None:
    env.directory.sessions[SAMPLE_APP] = SessionState(
        asking=None, activity=Activity.WORKING, activity_since=EARLIER
    )
    env.replies.handle(update("1"))
    assert env.tmux() == []
    assert env.answers() == [BUSY]


def test_a_second_reply_in_the_same_idle_period_is_held(env: Env) -> None:
    env.replies.handle(update("first"))
    env.replies.handle(update("second", update_id=2))
    assert env.tmux() == typed_argvs("first")
    assert env.answers() == ["sent to pomodoro", BUSY]
    assert env.replies.held_apps() == ["pomodoro"]


def test_after_typing_the_app_is_busy_until_its_activity_is_later_than_the_typing(
    env: Env,
) -> None:
    env.replies.handle(update("first"))
    env.set_session(Activity.IDLE, NOW)  # not later than the typing time
    env.replies.handle(update("second", update_id=2))
    assert env.answers() == ["sent to pomodoro", BUSY]
    assert env.tmux() == typed_argvs("first")
    env.replies.type_held()
    assert env.tmux() == typed_argvs("first")  # still busy: nothing typed
    env.set_session(Activity.IDLE, LATER)
    env.replies.type_held()
    assert env.tmux() == typed_argvs("first") + typed_argvs("second")


def test_a_new_reply_to_an_idle_app_goes_behind_the_replies_already_held(
    env: Env,
) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("held", update_id=1))
    env.set_session(Activity.IDLE, LATER)  # idle now, the held reply not typed yet
    env.replies.handle(update("newer", update_id=2))
    assert env.answers() == [BUSY, BUSY]
    assert env.tmux() == []
    assert env.replies.held_apps() == ["pomodoro", "pomodoro"]
    env.replies.type_held()
    env.replies.type_held()
    assert env.tmux() == typed_argvs("held")  # one per idle period, oldest first
    assert env.replies.held_apps() == ["pomodoro"]
    env.set_session(Activity.IDLE, LATER + timedelta(minutes=10))
    env.replies.type_held()
    assert env.tmux() == typed_argvs("held") + typed_argvs("newer")
    assert env.replies.held_apps() == []


def test_a_failing_tmux_command_reports_tmuxs_message(env: Env) -> None:
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=1, stdout="", stderr="no server running", seconds=0.1
    )
    env.replies.handle(update("hi"))
    assert env.api.sent == [
        (CHAT, POMODORO_THREAD, "couldn't type into pomodoro: no server running")
    ]


@pytest.mark.parametrize(
    "text",
    ["-1 apples", "-t", "--", "-"],
)
def test_text_starting_with_a_dash_is_passed_after_double_dash_unchanged(
    env: Env, text: str
) -> None:
    env.replies.handle(update(text))
    assert env.tmux() == typed_argvs(text)
    assert env.answers() == ["sent to pomodoro"]


@pytest.mark.parametrize(
    ("text", "typed"),
    [
        ("done;", "done\\;"),
        (";", "\\;"),
        ("hi;;", "hi;\\;"),
        ("a;b", "a;b"),
        ("a;b;", "a;b\\;"),
        ("-x;", "-x\\;"),
    ],
)
def test_a_final_semicolon_is_passed_as_an_escaped_semicolon(
    env: Env, text: str, typed: str
) -> None:
    env.replies.handle(update(text))
    assert env.tmux() == typed_argvs(typed)
    assert env.answers() == ["sent to pomodoro"]


def test_a_held_reply_typed_later_is_answered_sent_in_its_own_thread(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("when you can"))
    env.api.sent.clear()
    env.set_session(Activity.IDLE, LATER)
    env.replies.type_held()
    assert env.tmux() == typed_argvs("when you can")
    assert env.api.sent == [(CHAT, POMODORO_THREAD, "sent to pomodoro")]


def test_held_replies_of_several_apps_are_answered_each_in_its_own_thread(
    env: Env,
) -> None:
    env.directory.app_list[1] = type(env.directory.app_list[1])(
        "tally", SAMPLE_OTHER_APP, "bull-tally", True
    )
    env.set_session(Activity.WORKING, EARLIER)
    env.set_session(Activity.WORKING, EARLIER, SAMPLE_OTHER_APP)
    env.replies.handle(update("for pomodoro", thread=POMODORO_THREAD, update_id=1))
    env.replies.handle(update("for tally", thread=TALLY_THREAD, update_id=2))
    env.api.sent.clear()
    env.set_session(Activity.IDLE, LATER)
    env.set_session(Activity.IDLE, LATER, SAMPLE_OTHER_APP)
    env.replies.type_held()
    assert sorted(env.api.sent) == [
        (CHAT, POMODORO_THREAD, "sent to pomodoro"),
        (CHAT, TALLY_THREAD, "sent to tally"),
    ]
    assert env.replies.held_apps() == []


# --- held replies ---


def test_a_held_reply_is_typed_on_a_later_pass_once_idle(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("when you can"))
    env.replies.type_held()
    assert env.tmux() == []
    assert env.replies.held_apps() == ["pomodoro"]
    env.set_session(Activity.IDLE, LATER)
    env.replies.type_held()
    assert env.tmux() == typed_argvs("when you can")
    assert env.replies.held_apps() == []


def test_held_replies_go_in_order_one_per_idle_period(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("first", update_id=1))
    env.replies.handle(update("second", update_id=2))
    assert env.replies.held_apps() == ["pomodoro", "pomodoro"]
    env.set_session(Activity.IDLE, EARLIER + timedelta(minutes=1))
    env.replies.type_held()
    env.replies.type_held()
    assert env.tmux() == typed_argvs("first")
    assert env.replies.held_apps() == ["pomodoro"]
    env.set_session(Activity.WORKING, LATER)
    env.set_session(Activity.IDLE, LATER + timedelta(minutes=1))
    env.replies.type_held()
    assert env.tmux() == typed_argvs("first") + typed_argvs("second")
    assert env.replies.held_apps() == []


def test_type_held_with_nothing_held_does_nothing(env: Env) -> None:
    env.replies.type_held()
    assert env.tmux() == []
    assert env.api.sent == []


# --- coverage triage ---


def test_a_failing_tmux_command_while_typing_a_held_reply_answers_in_its_topic(
    env: Env,
) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("later", thread=POMODORO_THREAD))
    env.api.sent.clear()
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=1, stdout="", stderr="no server running", seconds=0.1
    )
    env.set_session(Activity.IDLE, LATER)
    env.replies.type_held()
    assert env.api.sent == [
        (CHAT, POMODORO_THREAD, "couldn't type into pomodoro: no server running")
    ]


def test_a_failing_tmux_command_with_no_message_still_names_the_app(env: Env) -> None:
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=3, stdout="", stderr="", seconds=0.1
    )
    env.replies.handle(update("hi"))
    ((_, thread, text),) = env.api.sent
    assert thread == POMODORO_THREAD
    assert text.startswith("couldn't type into pomodoro: ")


def test_a_runner_that_raises_a_bull_error_is_reported_as_a_typing_failure(
    env: Env,
) -> None:
    def run(argv: Any, cwd: Path, env_: Any = None, timeout: Any = None) -> Any:
        raise ToolMissing("tmux isn't installed", "install tmux")

    env.runner.run = run  # type: ignore[method-assign]
    env.replies.handle(update("hi"))
    assert env.api.sent == [
        (CHAT, POMODORO_THREAD, "couldn't type into pomodoro: tmux isn't installed")
    ]


def test_an_answer_raising_notify_unreachable_propagates(env: Env) -> None:
    def send(chat: int, thread: int | None, text: str) -> None:
        raise NotifyUnreachable("Telegram unreachable (sendMessage): timed out")

    env.api.send = send  # type: ignore[method-assign]
    with pytest.raises(NotifyUnreachable):
        env.replies.handle(update("hi"))


def test_an_unreachable_answer_to_a_held_reply_failure_propagates(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("later"))
    env.runner.results["tmux"] = RunResult(
        argv=("tmux",), returncode=1, stdout="", stderr="boom", seconds=0.1
    )

    def send(chat: int, thread: int | None, text: str) -> None:
        raise NotifyUnreachable("Telegram unreachable (sendMessage): timed out")

    env.api.send = send  # type: ignore[method-assign]
    env.set_session(Activity.IDLE, LATER)
    with pytest.raises(NotifyUnreachable):
        env.replies.type_held()


def test_updates_are_ignored_when_notify_json_is_gone(env: Env) -> None:
    env.store.config_path.unlink()
    env.replies.handle(update("hi"))
    env.replies.handle(update("/status", thread=None))
    assert env.api.sent == []
    assert env.tmux() == []


def test_nothing_is_typed_when_notify_json_is_gone(env: Env) -> None:
    env.set_session(Activity.WORKING, EARLIER)
    env.replies.handle(update("later"))
    env.api.sent.clear()
    env.store.config_path.unlink()
    env.set_session(Activity.IDLE, LATER)
    env.replies.type_held()
    assert env.tmux() == []
    assert env.api.sent == []
