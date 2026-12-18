"""The restarts: handoff, pause and resume hooks, and the restart itself.

Feature auto-resume-after-usage-pause.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from bull.Modules.foundation.Contracts import BullError, Clock, Files, Runner
from bull.Modules.notify.Contracts import Notice, NoticeKind, Outbox
from bull.Modules.restart.Contracts import (
    Handoff,
    PendingRestart,
    RestartError,
    RestartKind,
    Restarts,
    SessionDriver,
)
from bull.Modules.restart.handoff import record_handoff, start_boundary_restart
from bull.Modules.restart.store import RestartStore
from bull.Modules.restart.timer import RestartTimer
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import Activity, SessionStore, StatusStore
from bull.Modules.usage.Contracts import Usage, UsageVerdict

_BY_HAND = "resume by hand with `/bull:resume`"
_NO_RESET = f"no reset time known: {_BY_HAND}"
_POLL_SECONDS = 2.0
_BUSY_LIMIT = timedelta(minutes=10)
_CLEAR_LIMIT = timedelta(seconds=30)
_STAYED_BUSY = "the session stayed busy for 10 minutes"


class LiveRestarts(Restarts):
    """Records handoffs, schedules usage restarts and restarts the app's session."""

    def __init__(
        self,
        root: Path,
        files: Files,
        clock: Clock,
        settings: Settings,
        usage: Usage,
        store: StatusStore,
        session: SessionStore,
        driver: SessionDriver,
        outbox: Outbox,
        runner: Runner,
        env: Mapping[str, str],
        bull_argv: Sequence[str],
        name_for: Callable[[Path], str],
        sleep: Callable[[float], None],
    ) -> None:
        self._root = root
        self._files = files
        self._clock = clock
        self._settings = settings
        self._usage = usage
        self._store = store
        self._session = session
        self._driver = driver
        self._outbox = outbox
        self._runner = runner
        self._env = env
        self._bull_argv = tuple(bull_argv)
        self._name_for = name_for
        self._sleep = sleep
        self._bull_script = Path(os.path.abspath(self._bull_argv[0]))
        self._restarts = RestartStore(files, root)
        self._timer = RestartTimer(runner, files, env, self._bull_script)

    def pending(self) -> PendingRestart | None:
        """The one pending restart, or None."""
        return self._restarts.read()

    def handoff(self, reason: str) -> Handoff:
        """Record a BOUNDARY restart (RESTART), or say why it can't (STOP, nothing written)."""
        return record_handoff(
            reason,
            self._root,
            self._settings,
            self._driver,
            self._env,
            self._restarts,
            self._clock,
        )

    def after_pause(self) -> str:
        """Schedule the restart at the reset time plus the delay; the line the pause prints."""
        if self._settings.get("usage.auto_resume") is not True:
            return "automatic resume is off"
        check = self._usage.check()
        if check.verdict is not UsageVerdict.PAUSE or check.resets_at is None:
            return _NO_RESET
        if not self._driver.available():
            return f"tmux is not installed: {_BY_HAND}"
        if self._runner.which("launchctl") is None:
            return f"automatic resume needs launchd (macOS): {_BY_HAND}"
        at = self._resume_time(check.resets_at)
        failure = self._schedule(check.reason, at)
        if failure is not None:
            return failure
        return f"restarts by itself at {self._when(at)}"

    def after_resume(self) -> None:
        """A pending USAGE restart: remove its job and the restart. A BOUNDARY one stays."""
        pending = self._restarts.read()
        if pending is None or pending.kind is not RestartKind.USAGE:
            return
        self._remove_job()
        self._restarts.clear()

    def on_stop(self) -> bool:
        """The stop hook: start a pending BOUNDARY restart detached; True when it did."""
        return start_boundary_restart(
            self._root,
            self._restarts,
            self._runner,
            self._driver,
            self._env,
            self._bull_script,
        )

    def run(self) -> str:
        """The restart itself; one line. `RestartError` when it fails."""
        pending = self._restarts.read()
        if pending is None:
            self._remove_job()
            return "nothing to restart"
        if pending.kind is RestartKind.USAGE:
            stop = self._recheck_pause(pending)
            if stop is not None:
                return stop
        try:
            self._restart_session()
        except _DriverFailure as failure:
            raise self._failed(pending, failure.error) from failure.error
        except _StayedBusy as busy:
            raise self._stayed_busy(pending) from busy
        self._finish(pending)
        self._notify(f"restarted: {pending.reason}")
        return f"restarted {self._root.name}: {pending.reason}"

    # ------------------------------------------------------------------ helpers

    def _recheck_pause(self, pending: PendingRestart) -> str | None:
        """Step 2 of run() for a USAGE restart: a line to stop with, or None to go on."""
        if self._store.load().pause is None:
            self._finish(pending)
            return "the pause was already cleared"
        check = self._usage.check()
        if check.verdict is not UsageVerdict.PAUSE:
            return None
        if check.resets_at is None:
            self._finish(pending)
            return _NO_RESET
        at = self._resume_time(check.resets_at)
        failure = self._schedule(pending.reason, at)
        if failure is not None:
            return failure
        return f"still over a limit: restarts at {self._when(at)}"

    def _schedule(self, reason: str, at: datetime) -> str | None:
        """Install the job and write the USAGE restart; the failure line, or None."""
        try:
            self._timer.install(self._root, self._name_for(self._root), at)
        except RestartError as error:
            self._restarts.clear()
            return f"couldn't schedule the restart: {error.message}: {_BY_HAND}"
        self._restarts.write(
            PendingRestart(RestartKind.USAGE, reason, self._clock.now(), at)
        )
        return None

    def _restart_session(self) -> None:
        """Step 3 of run(): type into the idle session, or start it.

        A driver's `BullError` comes out wrapped in `_DriverFailure`; a session that stays busy
        raises `_StayedBusy`, with nothing cleared yet.
        """
        if not self._driver.running(self._root):
            self._drive(lambda: self._driver.start(self._root, "/bull:resume"))
            return
        self._wait_until_idle()
        typed_at = self._clock.now()
        self._drive(lambda: self._driver.type_line(self._root, "/clear"))
        self._wait_for_session_start(typed_at)
        self._drive(lambda: self._driver.type_line(self._root, "/bull:resume"))

    def _drive(self, action: Callable[[], None]) -> None:
        try:
            action()
        except BullError as error:
            raise _DriverFailure(error) from error

    def _wait_until_idle(self) -> None:
        deadline = self._clock.now() + _BUSY_LIMIT
        while True:
            state = self._session.load()
            if state.activity is Activity.IDLE:
                return
            if self._clock.now() >= deadline:
                raise _StayedBusy(_STAYED_BUSY)
            self._sleep(_POLL_SECONDS)

    def _wait_for_session_start(self, typed_at: datetime) -> None:
        # The session-start hook records activity after `/clear`; type on after 30 s anyway.
        deadline = typed_at + _CLEAR_LIMIT
        while True:
            since = self._session.load().activity_since
            if since is not None and since > typed_at:
                return
            if self._clock.now() >= deadline:
                return
            self._sleep(_POLL_SECONDS)

    def _failed(self, pending: PendingRestart, error: BullError) -> RestartError:
        """A driver failure: clear the restart and its job, add a notice, the error to raise."""
        self._finish(pending)
        self._notify(f"restart failed: {error.message}")
        return RestartError(error.message, error.fix)

    def _stayed_busy(self, pending: PendingRestart) -> RestartError:
        """The session stayed busy: the error to raise.

        A BOUNDARY restart clears nothing (the next stop retries it). A USAGE restart removes
        its job and the restart, adds a notice and says to resume by hand.
        """
        if pending.kind is not RestartKind.USAGE:
            return RestartError(_STAYED_BUSY)
        message = f"restart failed: {_STAYED_BUSY}; {_BY_HAND}"
        self._finish(pending)
        self._notify(message)
        return RestartError(message)

    def _finish(self, pending: PendingRestart) -> None:
        """Remove the job (USAGE) and the pending restart."""
        if pending.kind is RestartKind.USAGE:
            self._remove_job()
        self._restarts.clear()

    def _remove_job(self) -> None:
        """Remove the launchd job; a failure is one line on stderr, never an error."""
        try:
            self._timer.remove(self._name_for(self._root))
        except RestartError as error:
            print(
                f"bull: couldn't remove the restart job: {error.message}",
                file=sys.stderr,
            )

    def _notify(self, reason: str) -> None:
        """Add one `restarted` notice; best effort (a failure is one line on stderr)."""
        notice = Notice(self._root, NoticeKind.RESTARTED, reason, "", self._clock.now())
        try:
            self._outbox.add(notice)
        except (BullError, OSError) as error:
            print(f"bull: couldn't add the restart notice: {error}", file=sys.stderr)

    def _resume_time(self, resets_at: datetime) -> datetime:
        delay = self._settings.get("usage.resume_delay_minutes")
        minutes = delay if isinstance(delay, int) and not isinstance(delay, bool) else 0
        return resets_at + timedelta(minutes=minutes)

    def _when(self, at: datetime) -> str:
        """Local HH:MM, with the date in front when `at` isn't today."""
        local = at.astimezone()
        if local.date() == self._clock.now().astimezone().date():
            return local.strftime("%H:%M")
        return local.strftime("%Y-%m-%d %H:%M")


class _DriverFailure(BullError):
    """A `BullError` from the `SessionDriver`, wrapped so run() can tell it from the busy wait."""

    def __init__(self, error: BullError) -> None:
        super().__init__(error.message, error.fix)
        self.error = error


class _StayedBusy(RestartError):
    """The session never went idle within `_BUSY_LIMIT`; run() decides what to clear."""
