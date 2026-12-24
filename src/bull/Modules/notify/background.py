"""The relay started in the background, and stopped (feature bull-open-starts-the-telegram-relay)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files, Layouts
from bull.Modules.notify.Contracts import NotifyError, RelayControl
from bull.Modules.notify.outbox import LiveOutbox
from bull.Modules.notify.store import NotifyStore

_WAIT_SECONDS = 5.0
_POLL_SECONDS = 0.05
_ROLL_BYTES = 1024 * 1024

# The intermediate process: starts the relay in a new session, with stdin from /dev/null and
# stdout and stderr appended to relay.log, then exits at once. The relay is thus never a child
# of the caller (it is re-parented to init/launchd, which reaps it). A spawn failure is printed
# on stderr and the launcher exits 1. argv: <relay.log> <relay argv...>.
_LAUNCHER = """\
import subprocess, sys
log = sys.argv[1]
try:
    with open(log, "ab") as out:
        subprocess.Popen(
            sys.argv[2:],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
except OSError as exc:
    print(exc, file=sys.stderr)
    sys.exit(1)
"""


class LiveRelayControl(RelayControl):
    """Starts `<bull argv> notify relay` detached, logging to relay.log; stops it with SIGTERM."""

    def __init__(
        self, layouts: Layouts, files: Files, clock: Clock, bull_argv: Sequence[str]
    ) -> None:
        self._layouts = layouts
        self._files = files
        self._clock = clock
        self._bull_argv = list(bull_argv)
        self._store = NotifyStore(layouts, files)
        self._outbox = LiveOutbox(layouts, files, clock)

    @property
    def _notify_dir(self) -> Path:
        return self._layouts.user_data_dir() / "notify"

    @property
    def _log_path(self) -> Path:
        return self._notify_dir / "relay.log"

    @property
    def _pid_path(self) -> Path:
        return self._notify_dir / "relay.pid"

    def start_background(self) -> int | None:
        """Starts the relay detached and returns its pid; None when not set up or one runs.

        Raises `NotifyError` (fix "see <relay.log>") when the spawn fails or no live relay
        names itself in relay.pid within 5 s.
        """
        if not (self._store.config_path.exists() and self._store.token_path.exists()):
            return None
        if self._live_pid() is not None:
            return None
        log = self._log_path
        self._prepare_log(log)
        argv = [
            sys.executable,
            "-c",
            _LAUNCHER,
            str(log),
            *self._bull_argv,
            "notify",
            "relay",
        ]
        try:
            launched = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise self._start_error(str(exc)) from exc
        if launched.returncode != 0:
            reason = launched.stderr.strip().splitlines()
            raise self._start_error(reason[-1] if reason else "")
        deadline = time.monotonic() + _WAIT_SECONDS
        while True:
            pid = self._live_pid()
            if pid is not None:
                return pid
            if time.monotonic() >= deadline:
                break
            time.sleep(_POLL_SECONDS)
        raise self._start_error(self._last_line(skip_fix=False) or "")

    def stop(self) -> int | None:
        """Sends SIGTERM to the running relay and returns its pid once gone; None: none ran.

        Raises `NotifyError` (fix "kill <pid>") when it is still alive after 5 s.
        """
        pid = self._live_pid()
        if pid is None:
            return None
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return pid  # it ended on its own meanwhile
        except PermissionError as exc:
            raise NotifyError(
                f"the relay (pid {pid}) can't be stopped: {exc.strerror}",
                f"kill {pid}",
            ) from exc
        deadline = time.monotonic() + _WAIT_SECONDS
        while _alive(pid):
            if time.monotonic() >= deadline:
                raise NotifyError(
                    f"the relay (pid {pid}) didn't stop in 5 s", f"kill {pid}"
                )
            time.sleep(_POLL_SECONDS)
        return pid

    def last_log_line(self) -> str | None:
        """relay.log's last non-empty line that isn't a fix line, stripped.

        A fix line is one that starts with `fix:` once stripped (the hint printed under an
        error). No file, or no such line → None.
        """
        return self._last_line(skip_fix=True)

    def _last_line(self, *, skip_fix: bool) -> str | None:
        """relay.log's last non-empty stripped line, skipping fix lines when `skip_fix`."""
        try:
            data = self._log_path.read_bytes()
        except FileNotFoundError:
            return None
        for line in reversed(data.decode("utf-8", errors="replace").splitlines()):
            stripped = line.strip()
            if not stripped or (skip_fix and stripped.startswith("fix:")):
                continue
            return stripped
        return None

    def _prepare_log(self, log: Path) -> None:
        """Rolls a log over 1 MB to relay.log.1, then appends the "starting the relay" line."""
        try:
            if log.stat().st_size > _ROLL_BYTES:
                os.replace(log, log.with_name(log.name + ".1"))
        except FileNotFoundError:
            pass
        stamp = self._clock.now().astimezone().isoformat(timespec="seconds")
        self._files.append_line(log, f"{stamp} starting the relay")

    def _start_error(self, reason: str) -> NotifyError:
        message = "the Telegram relay didn't start"
        if reason:
            message = f"{message}: {reason}"
        return NotifyError(message, f"see {self._log_path}")

    def _live_pid(self) -> int | None:
        """relay.pid's pid when it names a live process (the outbox's rule), else None."""
        if not self._outbox.relay_running():
            return None
        text = self._files.read_text(self._pid_path)
        if text is None:
            return None
        raw = text.strip()
        if not (raw.isascii() and raw.isdigit()):
            return None
        return int(raw)


def _alive(pid: int) -> bool:
    """True while a process with this pid exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
