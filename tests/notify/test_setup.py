"""Tests for `bull.Modules.notify.setup` (feature phone-notifications).

The memo names only the constructor, so this file fixes the rest:

- `NotifySetup(store, api_for, outbox, directory, out, err, stdin, *, sleep=..., monotonic=...)`:
  `sleep(seconds)` and `monotonic()` are optional time sources (defaults: the real ones) used
  for the 5-minute wait for the group message.
- `run() -> None`: `bull notify setup`. Raises `NotifyError` on every failure.
- `test(path: Path) -> None`: `bull notify test [path]`. The app is the registered app of
  `AppDirectory.apps()` whose folder is `path` or contains it; none -> `NotifyError`
  "not inside a bull app".
- `api_for(token)` returns the chat API (a fake here: get_me, updates, send, create_topic,
  chat_member).
"""

from __future__ import annotations

import io
import json
import stat
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.files import LiveFiles
from bull.Modules.foundation.mocks import MockLayouts
from bull.Modules.notify import setup as notify_setup
from bull.Modules.notify import store as store_module
from bull.Modules.notify.Contracts import NotifyApp, NotifyError
from bull.Modules.notify.mocks import MockAppDirectory, MockOutbox
from bull.Modules.notify.store import NotifyStore

TOKEN = "123456:SECRET-abcDEF_ghi"
CHAT = -1001234
OWNER = 777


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


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeApi:
    """Scripted chat API; every call is recorded. Waiting (a long poll) moves the fake clock."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.pages: list[list[dict[str, Any]]] = []
        self.refuse = False
        self.member: tuple[str, bool] = ("administrator", True)
        self.bot = "@bull_bot"
        self.offsets: list[int | None] = []
        self.sent: list[tuple[int, int | None, str]] = []
        self.created: list[tuple[int, str]] = []
        self.next_thread = 42
        self.member_calls: list[tuple[int, int]] = []
        self.polls = 0

    def get_me(self) -> str:
        if self.refuse:
            raise NotifyError(
                "the bot token was refused", "run `bull notify setup` again"
            )
        return self.bot

    def updates(self, offset: int | None) -> list[dict[str, Any]]:
        self.offsets.append(offset)
        self.polls += 1
        assert self.polls < 1000, "setup keeps polling"
        if self.pages:
            return self.pages.pop(0)
        self.clock.now += 25
        return []

    def send(self, chat: int, thread: int | None, text: str) -> None:
        self.sent.append((chat, thread, text))

    def create_topic(self, chat: int, name: str) -> int:
        self.created.append((chat, name))
        return self.next_thread

    def chat_member(self, chat: int, user: int) -> tuple[str, bool]:
        self.member_calls.append((chat, user))
        return self.member


def group_message(
    update_id: int = 10,
    *,
    chat_type: str = "supergroup",
    forum: bool = True,
    sender: int = OWNER,
    name: str = "Sam",
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": 1,
            "from": {"id": sender, "first_name": name, "is_bot": False},
            "chat": {
                "id": CHAT,
                "type": chat_type,
                "title": "Bull Group",
                "is_forum": forum,
            },
            "text": "hello",
        },
    }


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.clock = FakeClock()
        self.store = NotifyStore(TmpLayouts(tmp_path), LiveFiles())
        self.api = FakeApi(self.clock)
        self.tokens: list[str] = []
        self.outbox = MockOutbox(running=False)
        self.directory = MockAppDirectory()
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.tmp = tmp_path

    def setup(self, stdin_text: str = TOKEN + "\ny\n") -> Any:
        def api_for(token: str) -> FakeApi:
            self.tokens.append(token)
            return self.api

        kwargs: dict[str, Any] = {
            "sleep": self.clock.sleep,
            "monotonic": self.clock.monotonic,
        }
        return notify_setup.NotifySetup(
            self.store,
            api_for,
            self.outbox,
            self.directory,
            self.out,
            self.err,
            io.StringIO(stdin_text),
            **kwargs,
        )

    def nothing_written(self) -> bool:
        return (
            not self.store.config_path.exists() and not self.store.token_path.exists()
        )

    def shown(self) -> str:
        return self.out.getvalue() + self.err.getvalue()


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def message_of(exc: NotifyError) -> str:
    return f"{exc.message} {exc.fix}"


# --- bull notify setup ---


def test_setup_with_an_empty_token_line_says_no_token_given(env: Env) -> None:
    with pytest.raises(NotifyError) as caught:
        env.setup("\n").run()
    assert "no token given" in caught.value.message
    assert env.nothing_written()


def test_setup_with_empty_stdin_says_no_token_given(env: Env) -> None:
    with pytest.raises(NotifyError) as caught:
        env.setup("").run()
    assert "no token given" in caught.value.message
    assert env.nothing_written()


def test_setup_with_a_refused_token_writes_nothing(env: Env) -> None:
    env.api.refuse = True
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "the bot token was refused" in caught.value.message
    assert env.nothing_written()


def test_setup_checks_the_token_it_was_given_without_its_newline(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup(f"{TOKEN}\ny\n").run()
    assert env.tokens[0] == TOKEN


def test_setup_prints_the_steps_with_the_bots_name(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup().run()
    shown = env.out.getvalue()
    assert "@bull_bot" in shown
    assert "Topics" in shown


def test_setup_gives_up_after_five_minutes_without_a_group_message(env: Env) -> None:
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "no message reached the bot in 5 minutes" in caught.value.message
    assert env.nothing_written()
    assert env.clock.now >= 300


def test_setup_does_not_wait_far_beyond_five_minutes(env: Env) -> None:
    with pytest.raises(NotifyError):
        env.setup().run()
    assert env.clock.now < 400


def test_setup_ignores_messages_outside_a_supergroup(env: Env) -> None:
    env.api.pages = [
        [group_message(10, chat_type="private")],
        [group_message(11, chat_type="group")],
        [group_message(12)],
    ]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert config.chat == CHAT


def test_setup_with_a_group_that_is_not_a_forum_writes_nothing(env: Env) -> None:
    env.api.pages = [[group_message(forum=False)]]
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "turn on Topics in the group" in message_of(caught.value)
    assert "bull notify setup" in message_of(caught.value)
    assert env.nothing_written()
    assert env.api.sent == []


def test_setup_with_a_bot_that_is_not_an_admin_writes_nothing(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.api.member = ("member", False)
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "make `@bull_bot` an admin allowed to manage topics" in message_of(
        caught.value
    )
    assert env.nothing_written()
    assert env.api.sent == []


def test_setup_with_an_admin_who_cannot_manage_topics_writes_nothing(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.api.member = ("administrator", False)
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "an admin allowed to manage topics" in message_of(caught.value)
    assert env.nothing_written()


def test_setup_asks_about_the_bot_itself_in_the_group(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert len(env.api.member_calls) == 1
    chat, user = env.api.member_calls[0]
    assert chat == CHAT
    assert isinstance(user, int)


def test_setup_success_writes_the_token_file_with_mode_0600(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert env.store.read_token() == TOKEN
    assert stat.S_IMODE(env.store.token_path.stat().st_mode) == 0o600


def test_setup_success_writes_notify_json_with_the_sender_as_owner(env: Env) -> None:
    env.api.pages = [[group_message(sender=555)]]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert config.bot == "@bull_bot"
    assert config.chat == CHAT
    assert config.owner == 555
    assert config.topics == []


def test_setup_keeps_the_topics_when_the_chat_is_the_same(env: Env) -> None:
    topics = [Topic(app="/apps/pomodoro", thread=5)]
    env.store.write_config(
        NotifyConfig(bot="@old_bot", chat=CHAT, owner=1, topics=topics)
    )
    env.api.pages = [[group_message()]]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert config.topics == topics
    assert config.owner == OWNER
    assert config.bot == "@bull_bot"


def test_setup_drops_the_topics_when_the_chat_changed(env: Env) -> None:
    env.store.write_config(
        NotifyConfig(
            bot="@old_bot",
            chat=-999,
            owner=1,
            topics=[Topic(app="/apps/pomodoro", thread=5)],
        )
    )
    env.api.pages = [[group_message()]]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert config.chat == CHAT
    assert config.topics == []


def test_setup_sends_bull_is_connected_to_the_main_thread(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert env.api.sent == [(CHAT, None, "bull is connected")]


def test_setup_prints_the_bot_the_group_title_and_the_owner_name(env: Env) -> None:
    env.api.pages = [[group_message(name="Sam")]]
    env.setup().run()
    shown = env.out.getvalue()
    assert "@bull_bot" in shown
    assert "Bull Group" in shown
    assert "Sam" in shown


def test_setup_never_prints_the_token(env: Env) -> None:
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert TOKEN not in env.shown()
    assert "SECRET" not in env.shown()


def test_setup_never_shows_the_token_in_a_failure(env: Env) -> None:
    env.api.pages = [[group_message(forum=False)]]
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert TOKEN not in message_of(caught.value)
    assert TOKEN not in env.shown()


def test_setup_confirms_the_updates_it_read(env: Env) -> None:
    env.api.pages = [[group_message(10), group_message(14)]]
    env.setup().run()
    assert env.api.offsets[-1] == 15


def test_setup_confirms_updates_that_were_skipped_too(env: Env) -> None:
    env.api.pages = [[group_message(20, chat_type="private")], [group_message(21)]]
    env.setup().run()
    assert 22 in env.api.offsets


# --- owner confirmation (step 3) ---


def test_setup_shows_the_proposed_owner_and_group_and_asks_to_confirm(
    env: Env,
) -> None:
    env.api.pages = [[group_message(sender=555, name="Sam")]]
    env.setup().run()
    shown = env.out.getvalue()
    assert "owner: Sam (id 555), group: Bull Group" in shown
    assert "use these? [y/N]" in shown


@pytest.mark.parametrize("answer", ["y", "yes", "Y", "YES", "Yes"])
def test_setup_accepts_y_or_yes_in_any_case(env: Env, answer: str) -> None:
    env.api.pages = [[group_message(sender=555)]]
    env.setup(f"{TOKEN}\n{answer}\n").run()
    config = env.store.read_config()
    assert config is not None
    assert config.owner == 555
    assert env.store.read_token() == TOKEN
    assert env.api.sent == [(CHAT, None, "bull is connected")]


@pytest.mark.parametrize("answer", ["n", "N", "", "no", "maybe", "ye", "yy"])
def test_setup_cancels_on_any_other_answer(env: Env, answer: str) -> None:
    env.api.pages = [[group_message()]]
    with pytest.raises(NotifyError) as caught:
        env.setup(f"{TOKEN}\n{answer}\n").run()
    assert "setup cancelled; nothing written" in caught.value.message
    assert env.nothing_written()
    assert env.api.sent == []


def test_setup_cancels_when_there_is_no_answer(env: Env) -> None:
    env.api.pages = [[group_message()]]
    with pytest.raises(NotifyError) as caught:
        env.setup(f"{TOKEN}\n").run()
    assert "setup cancelled; nothing written" in caught.value.message
    assert env.nothing_written()
    assert env.api.sent == []


def test_setup_cancel_leaves_an_existing_configuration_untouched(env: Env) -> None:
    before = NotifyConfig(bot="@old_bot", chat=CHAT, owner=1, topics=[])
    env.store.write_token("999:OLD")
    env.store.write_config(before)
    env.api.pages = [[group_message()]]
    with pytest.raises(NotifyError):
        env.setup(f"{TOKEN}\nn\n").run()
    assert env.store.read_token() == "999:OLD"
    config = env.store.read_config()
    assert config is not None
    assert (config.bot, config.owner) == ("@old_bot", 1)


def test_setup_cancel_still_confirms_the_updates_it_read(env: Env) -> None:
    env.api.pages = [[group_message(10), group_message(14)]]
    with pytest.raises(NotifyError):
        env.setup(f"{TOKEN}\nn\n").run()
    assert env.api.offsets[-1] == 15


def test_setup_on_a_terminal_reads_the_answer_from_the_terminal(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        notify_setup.getpass, "getpass", lambda prompt="", stream=None: TOKEN + "\n"
    )
    monkeypatch.setattr("builtins.input", lambda *args: "n")
    env.api.pages = [[group_message()]]
    setup = notify_setup.NotifySetup(
        env.store,
        lambda token: env.api,
        env.outbox,
        env.directory,
        env.out,
        env.err,
        TtyStdin("n\n"),
        sleep=env.clock.sleep,
        monotonic=env.clock.monotonic,
    )
    with pytest.raises(NotifyError) as caught:
        setup.run()
    assert "setup cancelled; nothing written" in caught.value.message
    assert env.nothing_written()


def test_setup_on_a_terminal_cancels_on_end_of_input_at_the_confirmation(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def end_of_input(*args: object) -> str:
        raise EOFError

    monkeypatch.setattr(
        notify_setup.getpass, "getpass", lambda prompt="", stream=None: TOKEN + "\n"
    )
    monkeypatch.setattr("builtins.input", end_of_input)
    env.api.pages = [[group_message(10), group_message(14)]]
    setup = notify_setup.NotifySetup(
        env.store,
        lambda token: env.api,
        env.outbox,
        env.directory,
        env.out,
        env.err,
        TtyStdin(""),
        sleep=env.clock.sleep,
        monotonic=env.clock.monotonic,
    )
    with pytest.raises(NotifyError) as caught:
        setup.run()
    assert "setup cancelled; nothing written" in caught.value.message
    assert env.nothing_written()
    assert env.api.sent == []
    assert env.api.offsets[-1] == 15


# --- bull notify test ---


def configure(env: Env, topics: list[Any] | None = None) -> None:
    env.store.write_token(TOKEN)
    env.store.write_config(
        NotifyConfig(bot="@bull_bot", chat=CHAT, owner=OWNER, topics=topics or [])
    )


def register_app(env: Env, name: str = "pomodoro") -> Path:
    app = env.tmp / "apps" / name
    (app / "src").mkdir(parents=True)
    env.directory.app_list = [NotifyApp(name, app, f"bull-{name}", False)]
    return app


def test_test_message_goes_to_the_apps_existing_topic(env: Env) -> None:
    app = register_app(env)
    configure(env, [Topic(app=str(app), thread=5)])
    env.setup().test(app)
    assert env.api.sent == [(CHAT, 5, "pomodoro — test message from bull")]
    assert env.api.created == []
    assert env.tokens == [TOKEN]


def test_test_message_creates_and_records_the_topic_when_there_is_none(
    env: Env,
) -> None:
    app = register_app(env)
    configure(env)
    env.api.next_thread = 77
    env.setup().test(app)
    assert env.api.created == [(CHAT, "pomodoro")]
    assert env.api.sent == [(CHAT, 77, "pomodoro — test message from bull")]
    config = env.store.read_config()
    assert config is not None
    assert [(t.app, t.thread) for t in config.topics] == [(str(app), 77)]


def test_test_message_keeps_other_apps_topics_when_it_records_a_new_one(
    env: Env,
) -> None:
    app = register_app(env)
    configure(env, [Topic(app="/apps/tally", thread=9)])
    env.setup().test(app)
    config = env.store.read_config()
    assert config is not None
    assert {(t.app, t.thread) for t in config.topics} == {
        ("/apps/tally", 9),
        (str(app), 42),
    }


def test_test_message_finds_the_app_from_a_folder_inside_it(env: Env) -> None:
    app = register_app(env)
    configure(env, [Topic(app=str(app), thread=5)])
    env.setup().test(app / "src")
    assert env.api.sent == [(CHAT, 5, "pomodoro — test message from bull")]


def test_test_message_works_without_a_relay(env: Env) -> None:
    app = register_app(env)
    configure(env, [Topic(app=str(app), thread=5)])
    env.outbox.running = False
    env.setup().test(app)
    assert len(env.api.sent) == 1
    assert env.outbox.notices == []


def test_test_message_outside_an_app_says_not_inside_a_bull_app(env: Env) -> None:
    register_app(env)
    configure(env)
    elsewhere = env.tmp / "elsewhere"
    elsewhere.mkdir()
    with pytest.raises(NotifyError) as caught:
        env.setup().test(elsewhere)
    assert "not inside a bull app" in caught.value.message
    assert env.api.sent == []
    assert env.api.created == []


def test_test_message_does_not_confuse_a_sibling_folder_with_the_app(env: Env) -> None:
    app = register_app(env)
    configure(env)
    sibling = app.parent / "pomodoro-two"
    sibling.mkdir()
    with pytest.raises(NotifyError) as caught:
        env.setup().test(sibling)
    assert "not inside a bull app" in caught.value.message


def test_setup_with_a_token_containing_a_space_fails_and_writes_nothing(
    env: Env,
) -> None:
    bad = "123456:SECRET abc"
    env.api.pages = [[group_message()]]
    with pytest.raises(NotifyError) as caught:
        env.setup(bad + "\n").run()
    assert bad not in message_of(caught.value)
    assert "SECRET" not in message_of(caught.value)
    assert bad not in env.shown()
    assert "SECRET" not in env.shown()
    assert env.nothing_written()


def test_test_message_when_notify_json_is_missing_says_not_set_up(env: Env) -> None:
    app = register_app(env)
    env.store.write_token(TOKEN)
    with pytest.raises(NotifyError) as caught:
        env.setup().test(app)
    assert "phone notifications aren't set up" in caught.value.message
    assert env.api.sent == []
    assert env.api.created == []


def test_test_message_when_the_token_file_is_missing_says_not_set_up(env: Env) -> None:
    app = register_app(env)
    env.store.write_config(
        NotifyConfig(bot="@bull_bot", chat=CHAT, owner=OWNER, topics=[])
    )
    with pytest.raises(NotifyError) as caught:
        env.setup().test(app)
    assert "phone notifications aren't set up" in caught.value.message
    assert env.api.sent == []
    assert env.api.created == []


def test_test_message_to_a_deleted_topic_creates_a_new_one_once_and_sends_there(
    env: Env,
) -> None:
    app = register_app(env)
    configure(env, [Topic(app=str(app), thread=5)])
    env.api.next_thread = 88
    attempts: list[int | None] = []
    real_send = env.api.send

    def send(chat: int, thread: int | None, text: str) -> None:
        attempts.append(thread)
        if thread == 5:
            raise NotifyError("Bad Request: message thread not found (400)")
        real_send(chat, thread, text)

    env.api.send = send  # type: ignore[method-assign]
    env.setup().test(app)
    assert env.api.created == [(CHAT, "pomodoro")]
    assert attempts == [5, 88]
    assert env.api.sent == [(CHAT, 88, "pomodoro — test message from bull")]
    config = env.store.read_config()
    assert config is not None
    assert [(t.app, t.thread) for t in config.topics] == [(str(app), 88)]


# --- coverage triage ---


class TtyStdin(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_setup_on_a_terminal_reads_the_token_with_getpass(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def fake_getpass(prompt: str = "", stream: Any = None) -> str:
        asked.append(prompt)
        return TOKEN + "\n"

    monkeypatch.setattr(notify_setup.getpass, "getpass", fake_getpass)
    monkeypatch.setattr("builtins.input", lambda *args: "y")
    env.api.pages = [[group_message()]]

    def api_for(token: str) -> FakeApi:
        env.tokens.append(token)
        return env.api

    notify_setup.NotifySetup(
        env.store,
        api_for,
        env.outbox,
        env.directory,
        env.out,
        env.err,
        TtyStdin("y\n"),
        sleep=env.clock.sleep,
        monotonic=env.clock.monotonic,
    ).run()
    assert len(asked) == 1
    assert env.tokens == [TOKEN]
    assert env.store.read_token() == TOKEN
    assert TOKEN not in env.shown()


def test_setup_confirms_what_it_read_before_giving_up_after_five_minutes(
    env: Env,
) -> None:
    env.api.pages = [[group_message(30, chat_type="private")]]
    with pytest.raises(NotifyError) as caught:
        env.setup().run()
    assert "no message reached the bot in 5 minutes" in caught.value.message
    assert env.api.offsets[-1] == 31
    assert env.nothing_written()


def test_setup_ignores_an_update_without_a_message_while_waiting(env: Env) -> None:
    env.api.pages = [[{"update_id": 5}], [group_message(6)]]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert config.chat == CHAT
    assert 7 in env.api.offsets


def malformed_updates() -> list[dict[str, Any]]:
    def with_message(**changes: Any) -> dict[str, Any]:
        update = group_message(1)
        update["message"].update(changes)
        return update

    def with_chat(**changes: Any) -> dict[str, Any]:
        update = group_message(1)
        update["message"]["chat"].update(changes)
        return update

    def with_sender(**changes: Any) -> dict[str, Any]:
        update = group_message(1)
        update["message"]["from"].update(changes)
        return update

    return [
        {"update_id": 1, "message": "text"},
        with_message(chat="supergroup"),
        with_message(chat=None),
        with_message(**{"from": "sam"}),
        with_message(**{"from": None}),
        with_chat(id="-1001234"),
        with_chat(id=True),
        with_chat(id=None),
        with_sender(id="777"),
        with_sender(id=True),
        with_sender(id=None),
        with_sender(is_bot=True),
    ]


@pytest.mark.parametrize("bad", malformed_updates(), ids=lambda u: repr(u)[:60])
def test_setup_skips_a_malformed_update_and_goes_on_waiting(
    env: Env, bad: dict[str, Any]
) -> None:
    env.api.pages = [[bad], [group_message(2)]]
    env.setup().run()
    config = env.store.read_config()
    assert config is not None
    assert (config.chat, config.owner) == (CHAT, OWNER)


def test_setup_replaces_an_unreadable_notify_json_with_one_stderr_line(
    env: Env,
) -> None:
    env.store.config_path.parent.mkdir(parents=True)
    env.store.config_path.write_text("{ this is not json")
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert len(env.err.getvalue().strip().splitlines()) == 1
    config = env.store.read_config()
    assert config is not None
    assert config.topics == []
    assert (config.chat, config.owner) == (CHAT, OWNER)
    assert env.store.read_token() == TOKEN


def test_setup_replaces_a_notify_json_of_the_wrong_shape_and_keeps_no_topics(
    env: Env,
) -> None:
    env.store.config_path.parent.mkdir(parents=True)
    env.store.config_path.write_text(
        json.dumps(
            {
                "format": 2,
                "bot": "@x",
                "chat": CHAT,
                "owner": 1,
                "topics": [{"app": "/apps/a", "thread": 4}],
            }
        )
    )
    env.api.pages = [[group_message()]]
    env.setup().run()
    assert len(env.err.getvalue().strip().splitlines()) == 1
    config = env.store.read_config()
    assert config is not None
    assert config.topics == []


def test_setup_with_a_token_without_a_numeric_bot_id_is_refused_and_writes_nothing(
    env: Env,
) -> None:
    env.api.pages = [[group_message()]]
    with pytest.raises(NotifyError) as caught:
        env.setup("abcdef:SECRET-xyz\n").run()
    assert "the bot token was refused" in caught.value.message
    assert env.nothing_written()
    assert env.api.sent == []
    assert "SECRET" not in message_of(caught.value)
    assert "SECRET" not in env.shown()


def test_test_message_to_an_existing_topic_with_another_send_error_propagates(
    env: Env,
) -> None:
    app = register_app(env)
    configure(env, [Topic(app=str(app), thread=5)])

    def send(chat: int, thread: int | None, text: str) -> None:
        raise NotifyError("Forbidden: bot was kicked from the group (403)")

    env.api.send = send  # type: ignore[method-assign]
    with pytest.raises(NotifyError) as caught:
        env.setup().test(app)
    assert "bot was kicked" in caught.value.message
    assert env.api.created == []
    config = env.store.read_config()
    assert config is not None
    assert [(t.app, t.thread) for t in config.topics] == [(str(app), 5)]
