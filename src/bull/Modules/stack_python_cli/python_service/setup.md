# Python service stack: setup

Do these steps by hand once per app (or part), before `/bull:skeleton`. Replace `<package>` with
the package name from the memo. When you are done, `bull stack check` must pass every item.

1. **Install `uv`** (https://docs.astral.sh/uv/getting-started/installation/). `uv` fetches a
   matching Python itself.
2. **Write `pyproject.toml`** at the part root. `bull stack select` creates the folders and merges
   the `.gitignore` lines, but it doesn't write this file. Use this template:
   ```toml
   [project]
   name = "<package>"
   version = "0.1.0"
   requires-python = ">=3.11"
   dependencies = ["fastapi>=0.110", "uvicorn>=0.29"]

   [build-system]
   requires = ["hatchling"]
   build-backend = "hatchling.build"

   [tool.hatch.build.targets.wheel]
   packages = ["src/<package>"]

   [tool.pytest.ini_options]
   pythonpath = ["src"]
   testpaths = ["tests"]

   [tool.mypy]
   python_version = "3.11"
   strict = true
   mypy_path = "src"

   [dependency-groups]
   dev = [
       "pytest>=8",
       "pytest-cov>=5",
       "coverage[toml]>=7",
       "mypy>=1.11",
       "ruff>=0.6",
       "httpx>=0.27",
   ]
   ```
   `pytest-cov` is there because the build gate runs `pytest --cov`. `httpx` is for tests only:
   FastAPI's `TestClient` and the journeys use it.
3. **Write the app shell.** Create `src/<package>/__init__.py` (empty) and `src/<package>/main.py`,
   which holds the FastAPI app. It is the composition root: the skeleton adds each module's
   router and wiring to it.
   ```python
   """The app shell: the FastAPI app and the composition root."""

   from __future__ import annotations

   from fastapi import FastAPI

   app = FastAPI(title="<package>")
   """The ASGI app uvicorn serves; the `asgi_app` setting points here."""

   # The skeleton wires each module here, for example:
   # from <package>.Modules.counter.counter import LiveCounter
   # from <package>.Modules.counter.routes import get_counter, router as counter_router
   # _counter = LiveCounter()
   # app.dependency_overrides[get_counter] = lambda: _counter
   # app.include_router(counter_router)
   ```
4. **Write the journey fixture.** Create `tests/journey/conftest.py`. Its `base_url` fixture
   starts the real app with uvicorn on a free port on 127.0.0.1, waits until it answers, yields
   its base URL and stops it after the journeys. Replace `<package>` in `_APP`.
   ```python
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
   _APP = "<package>.main:app"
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
   ```
5. **Set the settings.** Run `bull config set package <package>` and
   `bull config set asgi_app <package>.main:app`. Also set `source_dir` (`src/<package>`) and
   `test_dir` (`tests`) with `bull config set` if they differ from what `bull stack select` wrote.
6. **Sync once.** Run `uv sync` at the part root; it creates `.venv/` and `uv.lock`. Commit
   `pyproject.toml`, `uv.lock`, `main.py` and `conftest.py`.
7. **Check.** Run `bull stack check`. It confirms `uv` is found, `pyproject.toml` is present, the
   package imports, Python is 3.11 or newer, `fastapi` and `uvicorn` are installed, and the
   `asgi_app` setting imports.

`Modules/<module>/` and `tests/<module>/` are created as modules are built; there is nothing to
do by hand. bull starts and stops the service itself (`uv run uvicorn <asgi_app>` on 127.0.0.1)
when another part's journeys need it.

## For a feature

If the feature adds a third-party dependency, run `uv add <dependency>` at the part root (or
`uv add --dev <dependency>` for one only tests use) and commit `pyproject.toml` and `uv.lock`.
Nothing else: a new module's router is wired into `main.py` by the skeleton.
