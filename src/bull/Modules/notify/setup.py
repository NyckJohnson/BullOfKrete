"""`bull notify setup` and `bull notify test` (feature phone-notifications)."""

from __future__ import annotations

import getpass
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TextIO

from bull.Modules.foundation.Contracts import FileFormatError
from bull.Modules.notify.Contracts import AppDirectory, NotifyApp, NotifyError, Outbox
from bull.Modules.notify.store import NotifyConfig, NotifyStore, Topic
from bull.Modules.notify.telegram import (
    LiveChatApi,
    compose_message,
    token_is_well_formed,
)

_WAIT = 300.0  # seconds setup waits for the group message
_IDLE_PAUSE = 1.0  # seconds between polls that came back empty
_SETUP_FIX = "run `bull notify setup` again"
_THREAD_NOT_FOUND = "message thread not found"

_STEPS = """\
Phone notifications send bull's messages to a Telegram group, one topic per app.

1. In Telegram, open @BotFather, send /newbot and follow its steps.
2. Paste the bot token it gives you below.
"""


@dataclass(frozen=True)
class _GroupMessage:
    """The first supergroup message setup saw: its chat and its sender."""

    chat: int
    title: str
    is_forum: bool
    sender: int
    sender_name: str


class NotifySetup:
    """The guided setup (`run`) and the test message (`test`).

    `sleep` and `monotonic` are the time sources for the 5-minute wait (the real ones by
    default). Every failure raises `NotifyError`; Telegram being unreachable raises
    `NotifyUnreachable`. The token is never printed.
    """

    def __init__(
        self,
        store: NotifyStore,
        api_for: Callable[[str], LiveChatApi],
        outbox: Outbox,
        directory: AppDirectory,
        out: TextIO,
        err: TextIO,
        stdin: TextIO,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._api_for = api_for
        self._outbox = outbox
        self._directory = directory
        self._out = out
        self._err = err
        self._stdin = stdin
        self._sleep = sleep
        self._monotonic = monotonic

    # --- bull notify setup ---

    def run(self) -> None:
        """Guides the human through setup; writes the token file and notify.json on success.

        Nothing is written on any failure.
        """
        self._out.write(_STEPS)
        self._out.flush()
        token = self._read_token()
        api = self._api_for(token)
        bot = api.get_me()

        self._out.write(
            f"\nThe bot is {bot}. Now:\n"
            "3. Make a Telegram group and turn on Topics in its settings.\n"
            f"4. Add {bot} to the group as an admin allowed to manage topics.\n"
            "5. Send any message in the group.\n"
            "Waiting up to 5 minutes for that message…\n"
        )
        self._out.flush()
        message = self._wait_for_group_message(api)

        if not message.is_forum:
            raise NotifyError(
                f"the group {message.title} doesn't have Topics turned on",
                f"turn on Topics in the group, then {_SETUP_FIX}",
            )
        status, can_manage = api.chat_member(message.chat, _bot_id(token))
        if status != "administrator" or not can_manage:
            raise NotifyError(
                f"{bot} can't manage topics in {message.title}",
                f"make `{bot}` an admin allowed to manage topics, then {_SETUP_FIX}",
            )
        self._confirm_owner(message)

        previous = self._previous_config()
        topics = (
            list(previous.topics)
            if previous is not None and previous.chat == message.chat
            else []
        )
        # notify.json first: if it can't be written, the old token stays with its own config.
        self._store.write_config(
            NotifyConfig(
                bot=bot, chat=message.chat, owner=message.sender, topics=topics
            )
        )
        self._store.write_token(token)
        api.send(message.chat, None, "bull is connected")
        self._out.write(
            f"Connected: bot {bot}, group {message.title}, owner {message.sender_name}.\n"
            "Start the relay with `bull notify relay` when you leave the Mac.\n"
        )
        self._out.flush()

    def _read_token(self) -> str:
        """The token: hidden input on a terminal, else one line from stdin."""
        if self._stdin.isatty():
            line = getpass.getpass("Bot token: ", stream=self._err)
        else:
            self._out.write("Bot token: ")
            self._out.flush()
            line = self._stdin.readline()
            self._out.write("\n")
        token = line.strip()
        if not token:
            raise NotifyError("no token given", _SETUP_FIX)
        if not token_is_well_formed(token):
            raise NotifyError("the bot token was refused", _SETUP_FIX)
        return token

    def _confirm_owner(self, message: _GroupMessage) -> None:
        """Asks the human to confirm the proposed owner and group; anything but yes cancels.

        The answer comes from the terminal when stdin is one, else the next line of stdin.
        No answer (end of input) counts as no.
        """
        self._out.write(
            f"owner: {message.sender_name} (id {message.sender}), group: {message.title}\n"
            "use these? [y/N] "
        )
        self._out.flush()
        if self._stdin.isatty():
            try:
                answer = input()
            except EOFError:
                answer = ""
        else:
            answer = self._stdin.readline()
            self._out.write("\n")
        if answer.strip().lower() not in ("y", "yes"):
            raise NotifyError("setup cancelled; nothing written", _SETUP_FIX)

    def _wait_for_group_message(self, api: LiveChatApi) -> _GroupMessage:
        """Polls for up to 5 minutes for a supergroup message; confirms what it read."""
        deadline = self._monotonic() + _WAIT
        offset: int | None = None
        while self._monotonic() < deadline:
            batch = api.updates(offset)
            found: _GroupMessage | None = None
            for update in batch:
                update_id = update.get("update_id")
                if isinstance(update_id, int) and not isinstance(update_id, bool):
                    offset = max(offset or 0, update_id + 1)
                if found is None:
                    found = _group_message(update)
            if found is not None:
                # Confirms every update read so far, so neither the relay nor a later setup
                # replays them (a replayed message would carry the chat's old settings).
                api.updates(offset)
                return found
            if not batch:
                self._sleep(_IDLE_PAUSE)
        if offset is not None:
            api.updates(offset)
        raise NotifyError(
            "no message reached the bot in 5 minutes",
            f"send a message in the group, then {_SETUP_FIX}",
        )

    def _previous_config(self) -> NotifyConfig | None:
        """The notify.json setup replaces; an unreadable one counts as none (setup rewrites it)."""
        try:
            return self._store.read_config()
        except FileFormatError as exc:
            self._err.write(f"replacing an unreadable notify.json: {exc.message}\n")
            return None

    # --- bull notify test ---

    def test(self, path: Path) -> None:
        """Sends `<app> — test message from bull` to the topic of the app at or above `path`.

        Creates and records the topic when the app has none (or it was deleted). Works without
        a relay. Raises `NotifyError` outside a registered app or when not set up.
        """
        app = self._app_at(path)
        config = self._store.read_config()
        token = self._store.read_token()
        if config is None or token is None:
            raise NotifyError(
                "phone notifications aren't set up", "run `bull notify setup`"
            )
        api = self._api_for(token)
        text = compose_message(app.name, "test message from bull", "")
        key = str(app.path)
        thread = next((t.thread for t in config.topics if t.app == key), None)
        if thread is None:
            thread = self._new_topic(api, config, app)
            api.send(config.chat, thread, text)
        else:
            try:
                api.send(config.chat, thread, text)
            except NotifyError as exc:
                if _THREAD_NOT_FOUND not in exc.message:
                    raise
                thread = self._new_topic(api, config, app)
                api.send(config.chat, thread, text)
        self._out.write(f"test message sent to {app.name}'s topic\n")
        self._out.flush()

    def _app_at(self, path: Path) -> NotifyApp:
        """The registered app whose folder is `path` or contains it (the innermost one)."""
        target = path.resolve()
        best: NotifyApp | None = None
        best_depth = -1
        for app in self._directory.apps():
            root = app.path.resolve()
            if (target == root or root in target.parents) and len(
                root.parts
            ) > best_depth:
                best, best_depth = app, len(root.parts)
        if best is None:
            raise NotifyError(
                f"not inside a bull app: {path}",
                "run it inside a registered app's folder, or pass its path",
            )
        return best

    def _new_topic(self, api: LiveChatApi, config: NotifyConfig, app: NotifyApp) -> int:
        """Creates the app's topic, records it in notify.json and returns its thread."""
        thread = api.create_topic(config.chat, app.name)
        key = str(app.path)
        topics = [t for t in config.topics if t.app != key]
        topics.append(Topic(app=key, thread=thread))
        latest = self._store.read_config() or config
        self._store.write_config(replace(latest, topics=topics))
        return thread


def _group_message(update: dict[str, object]) -> _GroupMessage | None:
    """The update's message when it was sent in a supergroup by a person, else None."""
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    chat = message.get("chat")
    sender = message.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return None
    if chat.get("type") != "supergroup" or sender.get("is_bot") is True:
        return None
    chat_id = chat.get("id")
    sender_id = sender.get("id")
    if not isinstance(chat_id, int) or isinstance(chat_id, bool):
        return None
    if not isinstance(sender_id, int) or isinstance(sender_id, bool):
        return None
    first = sender.get("first_name")
    last = sender.get("last_name")
    name = " ".join(str(n) for n in (first, last) if isinstance(n, str) and n)
    return _GroupMessage(
        chat=chat_id,
        title=str(chat.get("title") or chat_id),
        is_forum=chat.get("is_forum") is True,
        sender=sender_id,
        sender_name=name or str(sender.get("username") or sender_id),
    )


def _bot_id(token: str) -> int:
    """The bot's account id: the number before the token's colon."""
    head = token.split(":", 1)[0]
    if not head.isdigit():
        raise NotifyError("the bot token was refused", _SETUP_FIX)
    return int(head)
