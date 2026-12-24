"""`bull notify relay`: sends the outbox and types replies (feature phone-notifications)."""

from __future__ import annotations

import contextlib
import os
import signal
import time
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import TextIO

from bull.Modules.foundation.Contracts import Clock, Runner
from bull.Modules.notify.Contracts import (
    AppDirectory,
    Notice,
    NotifyError,
    NotifyRateLimited,
    NotifyUnreachable,
    Outbox,
)
from bull.Modules.notify.replies import AnswerFailed, Replies
from bull.Modules.notify.store import NotifyConfig, NotifyStore, Topic
from bull.Modules.notify.telegram import LiveChatApi, compose_message

_BACKOFF = (5, 10, 20, 40, 60)  # seconds; the last one repeats
# The longest wait for Telegram's `retry_after`, in seconds; a longer ask is cut to this.
_RATE_LIMIT_CAP = 300
_THREAD_GONE = "message thread not found"
# The exact message telegram.py raises for a 401; the only chat error that stops the relay.
_TOKEN_REFUSED = "the bot token was refused"
_SIGNALS = (signal.SIGINT, signal.SIGTERM)


class _Interrupted(BaseException):
    """Raised by the signal handler to leave the current pass at once.

    A `BaseException`, so no `except` for the chat API's errors swallows it.
    """


class Relay:
    """The foreground relay loop: sends pending notices and handles the owner's replies.

    `pid_file` (required) is relay.pid (`<user data dir>/notify/relay.pid`, which the caller
    passes: the relay has no `Layouts`); `sleep(seconds)` is the wait
    before a retry (default `time.sleep`).
    """

    def __init__(
        self,
        store: NotifyStore,
        api: LiveChatApi,
        outbox: Outbox,
        directory: AppDirectory,
        runner: Runner,
        clock: Clock,
        out: TextIO,
        err: TextIO,
        *,
        pid_file: Path,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._store = store
        self._api = api
        self._outbox = outbox
        self._directory = directory
        self._runner = runner
        self._clock = clock
        self._out = out
        self._err = err
        self._pid_file = pid_file
        self._sleep = sleep or time.sleep
        self._replies = Replies(store, api, directory, runner, clock)
        self._offset: int | None = None
        self._failures = 0
        self._stopped = False

    def start(self) -> None:
        """Checks the setup and that no other relay runs, then writes relay.pid.

        Raises `NotifyError` when phone notifications aren't set up or another relay runs.
        """
        if self._store.read_config() is None:
            raise NotifyError(
                "phone notifications aren't set up", "run `bull notify setup`"
            )
        if self._outbox.relay_running():
            other = self._read_pid()
            raise NotifyError(f"a relay is already running (pid {other})")
        self._pid_file.parent.mkdir(parents=True, exist_ok=True)
        self._pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        self._stopped = False
        print("relay running; Ctrl-C stops", file=self._out, flush=True)

    def step(self) -> None:
        """One pass: send the outbox, poll updates once and handle them, type held replies.

        `NotifyRateLimited` (from a send, the poll or an answer) is caught: one line "Telegram
        asks to wait <n> s (too many requests)", then a wait of <n> s, its `retry_after` capped
        at 300; the notice stays in the outbox, a reply already held stays held, and the
        unreachable backoff count neither grows nor resets. Any other `NotifyUnreachable` is
        caught: one retry line, then a wait of 5, 10, 20, 40, then 60 s (reset by a pass that
        works). "the bot token was refused" propagates. Any other `NotifyError` prints one line
        on `err` naming the app and Telegram's reason: the notice is removed from the outbox, or
        the answer to a reply dropped, and the pass goes on.
        """
        try:
            self._send_pending()
            self._poll()
            try:
                self._replies.type_held()
            except AnswerFailed as exc:
                self._answer_failed(exc)
        except NotifyRateLimited as exc:
            # Telegram's own wait; it says nothing about reachability, so the count is kept.
            wait = min(exc.retry_after, _RATE_LIMIT_CAP)
            print(
                f"Telegram asks to wait {wait} s (too many requests)",
                file=self._err,
                flush=True,
            )
            self._sleep(wait)
            return
        except NotifyUnreachable:
            wait = _BACKOFF[min(self._failures, len(_BACKOFF) - 1)]
            self._failures += 1
            print(
                f"Telegram unreachable, retrying in {wait} s",
                file=self._err,
                flush=True,
            )
            self._sleep(wait)
            return
        self._failures = 0

    def stop(self) -> None:
        """Removes relay.pid and says how many held replies are dropped, naming their apps.

        Makes `run()` return after the current pass. Calling it again does nothing.
        """
        if self._stopped:
            return
        self._stopped = True
        self._remove_pid_file()
        dropped = self._replies.held_apps()
        if dropped:
            names = ", ".join(dict.fromkeys(dropped))
            noun = "reply" if len(dropped) == 1 else "replies"
            print(
                f"relay stopped; dropped {len(dropped)} held {noun} ({names})",
                file=self._out,
                flush=True,
            )
        else:
            print("relay stopped", file=self._out, flush=True)

    def run(self) -> int:
        """Starts, then runs passes until stopped (SIGINT, SIGTERM or `stop()`).

        Returns 0 when stopped, 1 when "the bot token was refused" (printed to `err`).
        Raises `NotifyError` from `start()`. The signal handlers are restored on return, and
        relay.pid is removed on every way out.
        """
        self.start()
        saved = {sig: signal.getsignal(sig) for sig in _SIGNALS}

        def on_signal(signum: int, frame: FrameType | None) -> None:
            self.stop()
            raise _Interrupted

        try:
            for sig in _SIGNALS:
                signal.signal(sig, on_signal)
            try:
                while not self._stopped:
                    self.step()
            except _Interrupted:
                pass
            except NotifyError as exc:
                text = (
                    exc.message if not exc.fix else f"{exc.message}\n  fix: {exc.fix}"
                )
                print(text, file=self._err, flush=True)
                return 1
            return 0
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)
            self._remove_pid_file()

    def _send_pending(self) -> None:
        """Sends each pending notice, oldest first, and removes it once sent."""
        for notice_id, notice in self._outbox.pending():
            try:
                self._send_notice(notice)
            except NotifyUnreachable:
                raise
            except NotifyError as exc:
                if _refused(exc):
                    raise
                self._report(f"couldn't send {notice.app.name}'s notice: {exc.message}")
            # A signal between the send and this removal sends the notice again on the next
            # start (at-least-once delivery).
            self._outbox.remove(notice_id)

    def _send_notice(self, notice: Notice) -> None:
        config = self._config()
        text = compose_message(notice.app.name, notice.reason, notice.detail)
        if not notice.app.is_dir():
            self._api.send(config.chat, None, text)
            return
        app = str(notice.app)
        thread = next((t.thread for t in config.topics if t.app == app), None)
        if thread is None:
            thread = self._new_topic(config, notice.app)
            self._api.send(config.chat, thread, text)
            return
        try:
            self._api.send(config.chat, thread, text)
        except NotifyUnreachable:
            raise
        except NotifyError as exc:
            if _refused(exc) or _THREAD_GONE not in exc.message:
                raise
            thread = self._new_topic(self._config(), notice.app)
            self._api.send(config.chat, thread, text)

    def _new_topic(self, config: NotifyConfig, app: Path) -> int:
        """Creates a topic named after the app's folder and records it, replacing any old one."""
        thread = self._api.create_topic(config.chat, app.name)
        topics = [t for t in config.topics if t.app != str(app)]
        topics.append(Topic(app=str(app), thread=thread))
        self._store.write_config(
            NotifyConfig(
                bot=config.bot, chat=config.chat, owner=config.owner, topics=topics
            )
        )
        return thread

    def _poll(self) -> None:
        """Polls `updates` once from the last offset and hands each update to the replies."""
        for update in self._api.updates(self._offset):
            update_id = update.get("update_id")
            if isinstance(update_id, int) and not isinstance(update_id, bool):
                # Advance first, so an update is never handled (or typed) twice.
                self._offset = max(self._offset or 0, update_id + 1)
            try:
                self._replies.handle(update)
            except AnswerFailed as exc:
                self._answer_failed(exc)

    def _answer_failed(self, exc: AnswerFailed) -> None:
        """A refused token stops the relay; any other failed answer is dropped with one line."""
        if _refused(exc.error):
            raise exc.error
        self._report(f"couldn't answer a reply in {exc.where}: {exc.message}")

    def _report(self, line: str) -> None:
        print(line, file=self._err, flush=True)

    def _config(self) -> NotifyConfig:
        config = self._store.read_config()
        if config is None:
            raise NotifyError(
                "phone notifications aren't set up", "run `bull notify setup`"
            )
        return config

    def _read_pid(self) -> str:
        with contextlib.suppress(OSError):
            return self._pid_file.read_text(encoding="utf-8").strip()
        return "?"

    def _remove_pid_file(self) -> None:
        """Removes relay.pid when it names this process (never another relay's file)."""
        try:
            text = self._pid_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return
        if text == str(os.getpid()):
            with contextlib.suppress(FileNotFoundError):
                self._pid_file.unlink()


def _refused(exc: NotifyError) -> bool:
    """True for the chat API's "the bot token was refused" (the error that stops the relay)."""
    return exc.message == _TOKEN_REFUSED
