"""The owner's replies: which count, their answers and their delivery (feature phone-notifications).

`Replies` reads one raw Telegram update at a time. An update counts only when it is a new text
message in notify.json's group from its owner; anything else is ignored without an answer. In the
main thread only `/status` is answered; in an app's topic the allowed text is typed into the app's
tmux session when it is idle, or held until it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import BullError, Clock, Runner
from bull.Modules.notify.Contracts import (
    AppDirectory,
    NotifyApp,
    NotifyError,
    NotifyUnreachable,
)
from bull.Modules.notify.store import NotifyConfig, NotifyStore
from bull.Modules.status.Contracts import Activity

_ALLOWED_COMMANDS = ("/clear", "/bull:resume", "/bull:status")
_MAIN_ONLY = "type in an app's topic; here only /status"
_NOT_REGISTERED = "this topic's app isn't registered any more"
_SHELL = "text starting with ! is a shell command: not allowed"
_ONLY = "only plain text, /clear, /bull:resume and /bull:status"
_NO_APPS = "no apps registered"
_MAIN = "the main thread"


class _Sender(Protocol):
    """The part of the chat API the replies need: sending an answer."""

    def send(self, chat: int, thread: int | None, text: str) -> None: ...


class AnswerFailed(NotifyError):
    """An answer to the owner couldn't be sent; `where` names the app (or "the main thread").

    Wraps the chat API's `NotifyError` (kept as `error`), so the relay can name the app in its
    one stderr line. `NotifyUnreachable` is never wrapped.
    """

    def __init__(self, where: str, error: NotifyError) -> None:
        super().__init__(error.message, error.fix)
        self.where = where
        self.error = error


@dataclass(frozen=True)
class _Held:
    """A reply waiting for its app to be idle."""

    app: Path
    name: str
    thread: int
    text: str


class Replies:
    """Answers the owner's messages and types allowed replies into idle tmux sessions.

    Answers go out through `api.send`: `NotifyUnreachable` propagates as is; any other
    `NotifyError` is raised as `AnswerFailed`, naming the app. A new reply goes behind the
    app's held ones. A reply is typed at most once per idle period: after typing, the app counts
    as busy until its session's `activity_since` is later than the typing time (or than the
    `activity_since` seen at typing, whichever is later).
    """

    def __init__(
        self,
        store: NotifyStore,
        api: _Sender,
        directory: AppDirectory,
        runner: Runner,
        clock: Clock,
    ) -> None:
        self._store = store
        self._api = api
        self._directory = directory
        self._runner = runner
        self._clock = clock
        self._held: list[_Held] = []
        self._typed_at: dict[Path, datetime] = {}

    def held_apps(self) -> list[str]:
        """The app names of the held replies, in the order they were held."""
        return [held.name for held in self._held]

    def handle(self, update: dict[str, object]) -> None:
        """Answers (or ignores) one raw update, and types or holds its reply."""
        config = self._store.read_config()
        if config is None:
            return
        parsed = _parse(update, config)
        if parsed is None:
            return
        thread, text = parsed
        if thread is None:
            self._main_thread(config, text)
        else:
            self._topic(config, thread, text)

    def type_held(self) -> None:
        """Types the oldest held reply of each app that is idle now (one per idle period)."""
        if not self._held:
            return
        config = self._store.read_config()
        if config is None:
            return
        apps = {app.path: app for app in self._directory.apps()}
        seen: set[Path] = set()
        for held in list(self._held):
            if held.app in seen:
                continue
            seen.add(held.app)
            app = apps.get(held.app)
            if app is None or not app.running or not self._idle(app.path):
                continue
            self._held.remove(held)
            failure = self._type(app, held.text)
            self._answer(
                config, held.thread, held.name, failure or f"sent to {app.name}"
            )

    def _main_thread(self, config: NotifyConfig, text: str) -> None:
        command = _drop_bot(text.strip(), config.bot)
        if command != "/status":
            self._answer(config, None, _MAIN, _MAIN_ONLY)
            return
        apps = self._directory.apps()
        if not apps:
            self._answer(config, None, _MAIN, _NO_APPS)
            return
        lines = [self._directory.summary(app.path) for app in apps]
        self._answer(config, None, _MAIN, "\n".join(lines))

    def _topic(self, config: NotifyConfig, thread: int, text: str) -> None:
        app = self._topic_app(config, thread)
        if app is None:
            self._answer(config, thread, f"topic {thread}", _NOT_REGISTERED)
            return
        text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        stripped = text.strip()
        if stripped.startswith("!"):
            self._answer(config, thread, app.name, _SHELL)
            return
        if stripped.startswith("/"):
            command = _drop_bot(stripped, config.bot)
            if command not in _ALLOWED_COMMANDS:
                self._answer(config, thread, app.name, _ONLY)
                return
            text = command
        if not app.running:
            self._answer(
                config,
                thread,
                app.name,
                f"{app.name} isn't running in tmux: open it with `bull open --tmux`",
            )
            return
        waiting = any(held.app == app.path for held in self._held)
        if waiting or not self._idle(app.path):
            self._held.append(_Held(app.path, app.name, thread, text))
            self._answer(
                config,
                thread,
                app.name,
                f"queued: {app.name} is busy; it goes in when {app.name} is idle",
            )
            return
        failure = self._type(app, text)
        self._answer(config, thread, app.name, failure or f"sent to {app.name}")

    def _answer(
        self, config: NotifyConfig, thread: int | None, where: str, text: str
    ) -> None:
        """Sends one answer; a chat error other than `NotifyUnreachable` → `AnswerFailed`."""
        try:
            self._api.send(config.chat, thread, text)
        except NotifyUnreachable:
            raise
        except NotifyError as exc:
            raise AnswerFailed(where, exc) from exc

    def _topic_app(self, config: NotifyConfig, thread: int) -> NotifyApp | None:
        """The registered app whose topic is `thread`, or None."""
        path = next((t.app for t in config.topics if t.thread == thread), None)
        if path is None:
            return None
        return next(
            (app for app in self._directory.apps() if str(app.path) == path), None
        )

    def _idle(self, path: Path) -> bool:
        """Idle, and no reply typed since the session's `activity_since`."""
        state = self._directory.session(path)
        if state.activity is not Activity.IDLE:
            return False
        typed = self._typed_at.get(path)
        if typed is None:
            return True
        return state.activity_since is not None and state.activity_since > typed

    def _type(self, app: NotifyApp, text: str) -> str | None:
        """Types `text` and Enter into the app's session; the failure answer, or None.

        `--` stops tmux reading text that starts with `-` as options. tmux reads a final `;`
        as a command separator and drops it, so only the last character, when it is `;`, is
        passed as `\\;`, which tmux types as `;`.
        """
        target = f"={app.tmux_session}:"
        literal = text[:-1] + "\\;" if text.endswith(";") else text
        for keys in (("-l", "--", literal), ("Enter",)):
            try:
                result = self._runner.run(
                    ("tmux", "send-keys", "-t", target, *keys), cwd=app.path
                )
            except BullError as exc:  # e.g. tmux isn't installed
                return f"couldn't type into {app.name}: {exc.message}"
            if result.returncode != 0:
                message = (result.stderr or result.stdout).strip() or (
                    f"exit {result.returncode}"
                )
                return f"couldn't type into {app.name}: {message}"
        # The session's clock may run ahead of ours: the idle period seen now must end too.
        typed = self._clock.now()
        since = self._directory.session(app.path).activity_since
        self._typed_at[app.path] = max(typed, since) if since is not None else typed
        return None


def _parse(
    update: dict[str, object], config: NotifyConfig
) -> tuple[int | None, str] | None:
    """(thread, text) of a new text message in the group from the owner, else None."""
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    chat = message.get("chat")
    sender = message.get("from")
    if not isinstance(chat, dict) or chat.get("id") != config.chat:
        return None
    if not isinstance(sender, dict) or sender.get("id") != config.owner:
        return None
    text = message.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    thread = message.get("message_thread_id")
    if isinstance(thread, bool) or not isinstance(thread, int):
        return None, text
    return thread, text


def _drop_bot(command: str, bot: str) -> str:
    """`command` without a trailing `@<bot>` (`bot` is stored with its `@`)."""
    suffix = bot if bot.startswith("@") else f"@{bot}"
    if command.endswith(suffix):
        return command[: -len(suffix)]
    return command
