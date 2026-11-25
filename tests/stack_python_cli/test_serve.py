"""Tests for `python_service/serve.py` (`main(argv) -> int`: start, ready, stop).

Choices where the spec is open: the part root is `BULL_PART_ROOT`, the results folder
`BULL_RESULTS`, and `asgi_app` comes from the JSON in `BULL_SETTINGS` (default
`myapp.main:app`). `start` launches through `subprocess.Popen(argv, ...)` looked up on the
`subprocess` module at call time (faked here; its object only needs `pid`, `poll()` returning
None and `wait(timeout)` raising `subprocess.TimeoutExpired`), with `cwd` the part root and a
new session/process group. `ready` is one probe of `GET http://127.0.0.1:<port>/openapi.json`
per call (real local sockets on 127.0.0.1 only). `stop` is tested with a real throwaway
process group.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.stack_python_cli.python_service import serve


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    results = tmp_path / "results"
    part = tmp_path / "part"
    part.mkdir()
    monkeypatch.setenv("BULL_RESULTS", str(results))
    monkeypatch.setenv("BULL_PART_ROOT", str(part))
    monkeypatch.setenv("BULL_SETTINGS", json.dumps({"asgi_app": "svc.web:app"}))
    return results


class _FakeProc:
    pid = 424242
    returncode: int | None = None

    def poll(self) -> None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        raise subprocess.TimeoutExpired("uvicorn", timeout or 0)


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict[str, Any]]]:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake(argv: list[str], *a: Any, **kw: Any) -> _FakeProc:
        calls.append((list(argv), kw))
        return _FakeProc()

    monkeypatch.setattr(subprocess, "Popen", fake)
    return calls


# --- start -----------------------------------------------------------------------------


def test_start_runs_uvicorn_on_localhost_from_the_part_root(
    popen: list[tuple[list[str], dict[str, Any]]], tmp_path: Path
) -> None:
    assert serve.main(["start", "8123"]) == 0
    argv, kw = popen[0]
    assert argv == [
        "uv",
        "run",
        "uvicorn",
        "svc.web:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8123",
    ]
    assert Path(kw["cwd"]) == tmp_path / "part"


def test_start_uses_myapp_main_app_when_no_asgi_app_setting(
    popen: list[tuple[list[str], dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BULL_SETTINGS", "{}")
    assert serve.main(["start", "8123"]) == 0
    assert "myapp.main:app" in popen[0][0]


def test_start_detaches_into_its_own_process_group(
    popen: list[tuple[list[str], dict[str, Any]]],
) -> None:
    serve.main(["start", "8123"])
    kw = popen[0][1]
    assert kw.get("start_new_session") is True or kw.get("process_group") == 0


def test_start_writes_the_pid_file_and_the_log_file(
    popen: list[tuple[list[str], dict[str, Any]]], env: Path
) -> None:
    serve.main(["start", "8123"])
    assert (env / "service.pid").read_text().strip() == "424242"
    assert (env / "service.log").is_file()


def test_start_does_not_wait_for_readiness(
    popen: list[tuple[list[str], dict[str, Any]]],
) -> None:
    started = time.monotonic()
    assert serve.main(["start", "8123"]) == 0
    assert time.monotonic() - started < 5


# --- ready -----------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self) -> None:  # name fixed by http.server
        code = self.status if self.path == "/openapi.json" else 404
        body = b"{}"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _serve_with(status: int) -> tuple[HTTPServer, threading.Thread]:
    handler = type("H", (_Handler,), {"status": status})
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture
def openapi_server() -> Iterator[int]:
    server, thread = _serve_with(200)
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_ready_exits_0_when_openapi_json_answers_200(openapi_server: int) -> None:
    assert serve.main(["ready", str(openapi_server)]) == 0


def test_ready_exits_1_when_the_connection_is_refused() -> None:
    assert serve.main(["ready", str(_free_port())]) == 1


def test_ready_exits_1_when_openapi_json_does_not_answer_200() -> None:
    server, thread = _serve_with(503)
    try:
        assert serve.main(["ready", str(server.server_address[1])]) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# --- stop ------------------------------------------------------------------------------


def test_stop_without_a_pid_file_exits_0(env: Path) -> None:
    assert not (env / "service.pid").exists()
    assert serve.main(["stop", "8123"]) == 0


def _group_gone(pgid: int) -> bool:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def test_stop_terminates_the_process_group_and_removes_the_pid_file(env: Path) -> None:
    # a shell and its background child, in their own session (as start launches the server)
    proc = subprocess.Popen(
        ["sh", "-c", f"{sys.executable} -c 'import time; time.sleep(60)' & wait"],
        start_new_session=True,
    )
    try:
        env.mkdir(parents=True, exist_ok=True)
        (env / "service.pid").write_text(f"{proc.pid}\n")
        assert serve.main(["stop", "8123"]) == 0
        proc.wait(timeout=10)
        assert _group_gone(proc.pid)
        assert not (env / "service.pid").exists()
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def test_stop_twice_is_harmless(env: Path) -> None:
    assert serve.main(["stop", "8123"]) == 0
    assert serve.main(["stop", "8123"]) == 0


# --- bad arguments and environment -----------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["start"],
        ["start", "8123", "extra"],
        ["bogus", "8123"],
        ["start", "abc"],
        ["start", ""],
        ["start", "0"],
        ["start", "-5"],
        ["start", "65536"],
        ["ready", "99999"],
    ],
)
def test_bad_arguments_exit_2(argv: list[str]) -> None:
    assert serve.main(argv) == 2


@pytest.mark.parametrize("name", ["BULL_PART_ROOT", "BULL_RESULTS"])
def test_start_exits_2_when_a_bull_variable_is_unset(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(name)
    assert serve.main(["start", "8123"]) == 2


def test_stop_exits_2_when_bull_results_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BULL_RESULTS")
    assert serve.main(["stop", "8123"]) == 2


def test_start_exits_2_when_settings_are_not_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BULL_SETTINGS", "{not json")
    assert serve.main(["start", "8123"]) == 2


def test_start_exits_1_when_uv_cannot_launch(
    monkeypatch: pytest.MonkeyPatch, env: Path
) -> None:
    def boom(*a: Any, **kw: Any) -> None:
        raise FileNotFoundError(2, "No such file or directory", "uv")

    monkeypatch.setattr(subprocess, "Popen", boom)
    assert serve.main(["start", "8123"]) == 1
    assert not (env / "service.pid").exists()


# --- stop edge cases -------------------------------------------------------------------


def _write_pid(env: Path, text: str) -> Path:
    env.mkdir(parents=True, exist_ok=True)
    pid_file = env / "service.pid"
    pid_file.write_text(text)
    return pid_file


def test_stop_with_an_unreadable_pid_file_exits_1_and_keeps_it(env: Path) -> None:
    pid_file = _write_pid(env, "123\n")
    pid_file.chmod(0)
    try:
        if os.access(pid_file, os.R_OK):
            pytest.skip("running with privileges that ignore file modes")
        assert serve.main(["stop", "8123"]) == 1
        assert pid_file.exists()
    finally:
        pid_file.chmod(0o600)


def test_stop_with_a_pid_file_that_is_a_directory_exits_1_and_keeps_it(
    env: Path,
) -> None:
    env.mkdir(parents=True, exist_ok=True)
    (env / "service.pid").mkdir()
    assert serve.main(["stop", "8123"]) == 1
    assert (env / "service.pid").exists()


@pytest.mark.parametrize("text", ["abc\n", "", "12x\n"])
def test_stop_with_a_non_numeric_pid_removes_the_file_and_exits_1(
    env: Path, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    pid_file = _write_pid(env, text)
    assert serve.main(["stop", "8123"]) == 1
    assert not pid_file.exists()
    assert capsys.readouterr().err.strip() != ""


@pytest.mark.parametrize("text", ["1\n", "0\n", "-7\n"])
def test_stop_with_a_pid_of_1_or_less_never_signals_and_removes_the_file(
    env: Path, text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_signal(*a: Any) -> None:
        raise AssertionError("must not signal")

    monkeypatch.setattr(os, "killpg", no_signal)
    pid_file = _write_pid(env, text)
    assert serve.main(["stop", "8123"]) == 1
    assert not pid_file.exists()


def test_stop_with_a_stale_pid_file_removes_it_and_exits_0(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gone(pgid: int, sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", gone)
    pid_file = _write_pid(env, "424242\n")
    assert serve.main(["stop", "8123"]) == 0
    assert not pid_file.exists()


def test_stop_not_allowed_to_signal_removes_the_file_and_exits_1(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def denied(pgid: int, sig: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "killpg", denied)
    pid_file = _write_pid(env, "424242\n")
    assert serve.main(["stop", "8123"]) == 1
    assert not pid_file.exists()
    assert capsys.readouterr().err.strip() != ""


def test_stop_kills_a_server_that_ignores_sigterm_after_the_grace_period(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(serve, "_STOP_GRACE", 0.3)
    monkeypatch.setattr(serve, "_POLL", 0.05)
    code = "import signal,time;signal.signal(signal.SIGTERM, signal.SIG_IGN);print('up',flush=True);time.sleep(60)"
    proc = subprocess.Popen(
        [sys.executable, "-c", code], start_new_session=True, stdout=subprocess.PIPE
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == b"up"  # handler installed
        pid_file = _write_pid(env, f"{proc.pid}\n")
        assert serve.main(["stop", "8123"]) == 0
        assert proc.wait(timeout=10) == -signal.SIGKILL
        assert not pid_file.exists()
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


def test_stop_ignores_a_group_that_vanishes_between_grace_and_sigkill(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(serve, "_STOP_GRACE", 0.0)
    monkeypatch.setattr(serve, "_POLL", 0.01)
    sent: list[int] = []

    def fake(pgid: int, sig: int) -> None:
        sent.append(sig)
        if sig == signal.SIGKILL:
            raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", fake)
    pid_file = _write_pid(env, "424242\n")
    assert serve.main(["stop", "8123"]) == 0
    assert signal.SIGKILL in sent
    assert not pid_file.exists()


def test_stop_counts_a_zombie_only_group_as_gone(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(serve, "_STOP_GRACE", 5.0)
    sent: list[int] = []

    def fake(pgid: int, sig: int) -> None:
        sent.append(sig)
        if sig == 0:
            raise PermissionError  # macOS answer for a group of zombies

    monkeypatch.setattr(os, "killpg", fake)
    pid_file = _write_pid(env, "424242\n")
    assert serve.main(["stop", "8123"]) == 0
    assert signal.SIGKILL not in sent
    assert not pid_file.exists()
