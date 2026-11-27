"""python_service run steps: `{python} {stack_dir}/serve.py <start|ready|stop> <port>`.

bull runs each step with its `BULL_*` environment; this file reads `BULL_PART_ROOT`,
`BULL_RESULTS` and `BULL_SETTINGS` (the part's resolved settings as JSON). Stdlib only: it runs
on bull's interpreter, not the app's venv. Nothing binds or connects anywhere but 127.0.0.1.

Steps:
- `start <port>`: `uv run uvicorn <asgi_app> --host 127.0.0.1 --port <port>` from the part root,
  detached in its own process group (session), its pid in `<results>/service.pid` and its output
  in `<results>/service.log`. Returns at once (exit 0) once the pid file is written; bull polls
  `ready` for readiness, which also catches a server that died at once.
- `ready <port>`: one `GET http://127.0.0.1:<port>/openapi.json`; exit 0 on 200, else 1, so bull
  retries until the stack's `ready_timeout`.
- `stop <port>`: SIGTERM to the process group in the pid file, SIGKILL if it outlives a grace
  period, then the pid file is removed. No pid file → exit 0. A server ended by `stop` is a normal
  stop, not a failure. Before signalling, `ps -A -o pgid= -o args=` must show a `uvicorn` process
  in that group; otherwise the pid file is stale (its pid may have been reused), so nothing is
  signalled and the file is removed (exit 0). `ps` that fails → nothing signalled, file kept,
  exit 1.

Exit codes: 0 success, 1 the step failed, 2 bad arguments or environment.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path

_HOST = "127.0.0.1"
_DEFAULT_ASGI_APP = "myapp.main:app"
_PID_FILE = "service.pid"
_LOG_FILE = "service.log"
_USAGE = "usage: serve.py <start|ready|stop> <port>"
_READY_TIMEOUT = 2.0
_STOP_GRACE = 5.0
_POLL = 0.1
_PS_TIMEOUT = 10.0
_PS_ARGV = ["ps", "-A", "-o", "pgid=", "-o", "args="]


class _UsageError(Exception):
    """Wrong arguments or a missing `BULL_*` variable."""


class _PsError(Exception):
    """`ps` couldn't be run, failed, or printed something that isn't text."""


def main(argv: Sequence[str]) -> int:
    """Run one step; `argv` is `[step, port]` (without the program name). Returns the exit code."""
    try:
        if len(argv) != 2:
            raise _UsageError(_USAGE)
        step, port = argv[0], _port(argv[1])
        if step == "start":
            return _start(port)
        if step == "ready":
            return _ready(port)
        if step == "stop":
            return _stop()
        raise _UsageError(f"unknown step {step!r}\n{_USAGE}")
    except _UsageError as exc:
        print(f"serve.py: {exc}", file=sys.stderr)
        return 2


def _port(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        raise _UsageError(f"port must be a number, got {text!r}") from None
    if not 0 < port < 65536:
        raise _UsageError(f"port must be between 1 and 65535, got {port}")
    return port


def _env_path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        raise _UsageError(f"{name} is not set (serve.py runs under bull)")
    return Path(value)


def _asgi_app() -> str:
    raw = os.environ.get("BULL_SETTINGS", "")
    try:
        settings = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        raise _UsageError("BULL_SETTINGS is not valid JSON") from None
    value = settings.get("asgi_app") if isinstance(settings, dict) else None
    return value if isinstance(value, str) and value else _DEFAULT_ASGI_APP


# --- start -----------------------------------------------------------------------------------


def _start(port: int) -> int:
    part_root = _env_path("BULL_PART_ROOT")
    results = _env_path("BULL_RESULTS")
    argv = ["uv", "run", "uvicorn", _asgi_app(), "--host", _HOST, "--port", str(port)]
    results.mkdir(parents=True, exist_ok=True)
    log_path = results / _LOG_FILE
    pid_path = results / _PID_FILE
    try:
        # The child keeps its own copy of the log descriptor; ours closes with the block.
        with log_path.open("w") as log:
            proc = subprocess.Popen(
                argv,
                cwd=part_root,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        print(
            f"serve.py: can't run `uv` ({exc.strerror or exc}); install uv: "
            "https://docs.astral.sh/uv/getting-started/installation/",
            file=sys.stderr,
        )
        return 1
    pid_path.write_text(f"{proc.pid}\n")
    return 0  # bull polls `ready` from here


# --- ready -----------------------------------------------------------------------------------


def _ready(port: int) -> int:
    url = f"http://{_HOST}:{port}/openapi.json"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=_READY_TIMEOUT) as response:
            status: int = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
    except (urllib.error.URLError, OSError):
        return 1  # not listening yet
    return 0 if status == 200 else 1


# --- stop ------------------------------------------------------------------------------------


def _stop() -> int:
    pid_path = _env_path("BULL_RESULTS") / _PID_FILE
    try:
        text = pid_path.read_text().strip()
    except FileNotFoundError:
        return 0  # nothing running
    except OSError as exc:
        print(f"serve.py: can't read {pid_path}: {exc}", file=sys.stderr)
        return 1
    try:
        pgid = int(text)
    except ValueError:
        pid_path.unlink(missing_ok=True)
        print(
            f"serve.py: {pid_path} held {text!r}, not a pid; removed it. "
            "Stop any leftover uvicorn by hand.",
            file=sys.stderr,
        )
        return 1
    if pgid <= 1:
        pid_path.unlink(missing_ok=True)
        print(f"serve.py: {pid_path} held pid {pgid}; removed it.", file=sys.stderr)
        return 1
    try:
        running = _group_runs_uvicorn(pgid)
    except _PsError as exc:
        print(
            f"serve.py: can't tell whether process group {pgid} is still the server ({exc}); "
            f"signalled nothing and kept {pid_path}.",
            file=sys.stderr,
        )
        return 1
    if not running:
        pid_path.unlink(missing_ok=True)
        print(
            f"serve.py: {pid_path} was stale (no uvicorn runs in process group {pgid}); "
            "signalled nothing and removed it.",
            file=sys.stderr,
        )
        return 0
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pid_path.unlink(missing_ok=True)
        return 0  # already gone
    except PermissionError:
        pid_path.unlink(missing_ok=True)
        print(
            f"serve.py: not allowed to stop process group {pgid}; it isn't this server. "
            "Removed the pid file.",
            file=sys.stderr,
        )
        return 1
    if not _wait_gone(pgid, _STOP_GRACE):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass  # exited between the check and the kill
    pid_path.unlink(missing_ok=True)
    return 0


def _group_runs_uvicorn(pgid: int) -> bool:
    """Whether some process in group `pgid` has `uvicorn` in its command line.

    Raises `_PsError` when `ps` can't be launched, exits non-zero, times out, or prints bytes
    that aren't UTF-8.
    """
    try:
        with subprocess.Popen(
            _PS_ARGV,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                out, _ = proc.communicate(timeout=_PS_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise _PsError("`ps` timed out") from None
    except OSError as exc:
        raise _PsError(f"can't run `ps`: {exc.strerror or exc}") from None
    if proc.returncode != 0:
        raise _PsError(f"`ps` exited with {proc.returncode}")
    try:
        text = out.decode("utf-8")
    except UnicodeDecodeError:
        raise _PsError("`ps` output isn't text") from None
    for line in text.splitlines():
        group, _, args = line.strip().partition(" ")
        if group == str(pgid) and "uvicorn" in args:
            return True
    return False


def _wait_gone(pgid: int, seconds: float) -> bool:
    """Whether the group has no live process within `seconds`.

    A group left with only zombies counts as gone: macOS answers EPERM for it.
    """
    deadline = time.monotonic() + seconds
    while True:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL)


# coverage-exempt-begin: __main__ guard, runs only as a script
if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
# coverage-exempt-end
