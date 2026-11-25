"""Journey fixtures: the real app, served by uvicorn on a free 127.0.0.1 port."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest

_HOST = "127.0.0.1"
_APP = "fixture_service.main:app"
_START_TIMEOUT = 30.0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((_HOST, 0))
        port: int = sock.getsockname()[1]
    return port


def _wait_ready(url: str, server: subprocess.Popen[bytes], log: str) -> None:
    deadline = time.monotonic() + _START_TIMEOUT
    while time.monotonic() < deadline:
        if server.poll() is not None:
            pytest.fail(f"the server exited with code {server.returncode}; see {log}")
        try:
            if httpx.get(f"{url}/openapi.json", timeout=1.0).status_code == 200:
                return
        except httpx.TransportError:
            pass  # not listening yet
        time.sleep(0.1)
    pytest.fail(f"the server did not answer within {_START_TIMEOUT}s; see {log}")


@pytest.fixture(scope="session")
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The running app's base URL, e.g. `http://127.0.0.1:54321`."""
    port = _free_port()
    url = f"http://{_HOST}:{port}"
    log = tmp_path_factory.mktemp("server") / "server.log"
    argv = [sys.executable, "-m", "uvicorn", _APP, "--host", _HOST, "--port", str(port)]
    with (
        log.open("wb") as out,
        subprocess.Popen(argv, stdout=out, stderr=out) as server,
    ):
        try:
            _wait_ready(url, server, str(log))
            yield url
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
