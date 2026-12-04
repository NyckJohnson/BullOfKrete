"""Journey 13: a React web frontend and a Python service, built with the real stacks.

Ana builds ``tally-web``: part ``api`` (stack ``python_service``) and part ``web`` (stack
``react_web``), joined by ``interfaces/tally-api.json`` (openapi), provider ``api / counts``,
consumer ``web / board``. Files stand in for the agents' work: a FastAPI ``GET /counts`` returning
``{"total": 3}`` and a React board that shows it. Everything else is a ``bull`` command run as a
real subprocess.

The app is built once for the module (``uv sync`` and ``npm ci`` need the network and take a few
minutes); the failure paths edit a file, run the gate and restore it with ``git``.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

import bull.Modules.stack_react_web as react_pkg
from tests.journey.conftest import (
    bull_executable,
    commit_all,
    git,
    make_fake_claude,
    run_cmd,
    write_files,
)

_REACT_FIXTURE = Path(react_pkg.__file__).parent / "react_web" / "fixture" / "app"
_API_PACKAGE = "tally_api"
_API = f"src/{_API_PACKAGE}"
_PORT_MARKER = f"{_API_PACKAGE}.main:app"


def _chromium_installed() -> bool:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if configured == "0":
        return False
    if configured:
        folder = Path(configured).expanduser()
    elif sys.platform == "darwin":
        folder = Path.home() / "Library" / "Caches" / "ms-playwright"
    else:
        folder = Path.home() / ".cache" / "ms-playwright"
    try:
        return any(p.is_dir() for p in folder.glob("chromium-*"))
    except OSError:
        return False


def _playwright_folder() -> str | None:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if configured:
        return configured
    if sys.platform == "darwin":
        return str(Path.home() / "Library" / "Caches" / "ms-playwright")
    return None


needs_tools = pytest.mark.skipif(
    shutil.which("uv") is None
    or shutil.which("node") is None
    or shutil.which("npm") is None
    or not _chromium_installed(),
    reason="uv, node, npm and Playwright's Chromium are needed (and the network, for "
    "`uv sync` and `npm ci`)",
)
pytestmark = [needs_tools]


# --------------------------------------------------------------------------------------------
# What the agents would write
# --------------------------------------------------------------------------------------------

MEMO = """# Tally web

## Purpose
A board that shows the total a tally service counts.

## User journeys
1. **See the total** — Ana opens the board and sees the total the service returned.
   - Part: web

## Constraints
- Parts: api (python_service), web (react_web)

## Build order
1. counts (depends on: none)
2. board (depends on: none)

## Modules

### counts
- Part: api
- Purpose: serves the total over HTTP.
- Depends on: none
- Files: Contracts/__init__.py, mocks/__init__.py | counts.py, routes.py
- Endpoints:
  - `GET /counts` -> `Counts`
- Behavior spec:
  - `GET /counts` returns `{"total": <total>}`; the total is 3.
- Reference tests: none
- Contract: pending

### board
- Part: web
- Purpose: shows the total the service returns.
- Depends on: none
- Files: Contracts/index.ts, Contracts/tally-api.openapi.ts, mocks/index.ts | countsClient.ts | Views/BoardView.tsx, useBoard.ts
- Screens:
  - Board (`Views/BoardView.tsx`, hook `useBoard`): the heading "Tally board" and the total (a status labelled "Total").
- Behavior spec:
  - The board shows the total the service returns for `GET /counts`.
- Reference tests: none
- Contract: pending

## Interfaces

### TallyApi
- File: interfaces/tally-api.json (openapi)
- Provider: api / counts
- Consumers: web / board

## Decisions log
"""

INTERFACE = {
    "openapi": "3.1.0",
    "info": {"title": "tally-api", "version": "1.0.0"},
    "paths": {
        "/counts": {
            "get": {
                "operationId": "readCounts",
                "responses": {
                    "200": {
                        "description": "The counts",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Counts"}
                            }
                        },
                    }
                },
            }
        }
    },
    "components": {
        "schemas": {
            "Counts": {
                "type": "object",
                "required": ["total"],
                "properties": {"total": {"type": "integer"}},
            }
        }
    },
}

API_PYPROJECT = f"""[project]
name = "{_API_PACKAGE}"
version = "0.1.0"
requires-python = ">=3.11"
# Temporary pin: FastAPI 0.165.1 + opentelemetry-api 1.46.0 raise a get_logger
# TypeError (backlog item unpin-opentelemetry).
dependencies = [
    "fastapi>=0.110",
    "opentelemetry-api<1.46",
    "pydantic>=2",
    "uvicorn>=0.29",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{_API_PACKAGE}"]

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
"""

API_CONFTEST = '''"""Journey fixtures: the real app, served by uvicorn on a free 127.0.0.1 port."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest

_HOST = "127.0.0.1"
_APP = "tally_api.main:app"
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
'''

API_FILES: dict[str, str] = {
    "api/pyproject.toml": API_PYPROJECT,
    f"api/{_API}/__init__.py": "",
    f"api/{_API}/main.py": '''"""The app shell: the FastAPI app and the composition root."""

from __future__ import annotations

from fastapi import FastAPI

from tally_api.Modules.counts.counts import FixedCounts
from tally_api.Modules.counts.routes import get_counts
from tally_api.Modules.counts.routes import router as counts_router

app = FastAPI(title="tally_api")
"""The ASGI app uvicorn serves; the `asgi_app` setting points here."""

_counts = FixedCounts()
app.dependency_overrides[get_counts] = lambda: _counts
app.include_router(counts_router)
''',
    f"api/{_API}/Modules/__init__.py": "",
    f"api/{_API}/Modules/counts/__init__.py": "",
    f"api/{_API}/Modules/counts/Contracts/__init__.py": '''"""The counts module's contract: the total the service reports."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel


class Counts(BaseModel):
    """The body of `GET /counts`."""

    total: int


class CountsStore(Protocol):
    """Holds the total."""

    def total(self) -> int:
        """The current total."""
''',
    f"api/{_API}/Modules/counts/mocks/__init__.py": '''"""Mocks of the counts module's protocols."""

from __future__ import annotations

from tally_api.Modules.counts.Contracts import CountsStore


class MockCountsStore(CountsStore):
    """A `CountsStore` with a sample total that records its calls."""

    def __init__(self, total: int = 3) -> None:
        self._total = total
        self.calls: list[str] = []

    def total(self) -> int:
        self.calls.append("total")
        return self._total
''',
    f"api/{_API}/Modules/counts/counts.py": '''"""The counts: a total that stays the same."""

from __future__ import annotations

from tally_api.Modules.counts.Contracts import CountsStore


class FixedCounts(CountsStore):
    """A `CountsStore` whose total is fixed when it is made."""

    def __init__(self, total: int = 3) -> None:
        self._total = total

    def total(self) -> int:
        return self._total
''',
    f"api/{_API}/Modules/counts/routes.py": '''"""The counts' HTTP route: `GET /counts`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from tally_api.Modules.counts.Contracts import Counts, CountsStore

router = APIRouter(tags=["counts"])
"""The counts module's routes; `main.py` includes it."""


def get_counts() -> CountsStore:
    """The store the routes use; `main.py` overrides this provider."""
    raise NotImplementedError("wired in main.py")


@router.get("/counts", operation_id="readCounts")
def read_counts(store: Annotated[CountsStore, Depends(get_counts)]) -> Counts:
    """The current total."""
    return Counts(total=store.total())
''',
    "api/tests/counts/test_counts.py": '''"""Tests for the fixed counts."""

from __future__ import annotations

from tally_api.Modules.counts.counts import FixedCounts


def test_the_total_is_three_by_default() -> None:
    assert FixedCounts().total() == 3


def test_the_total_is_the_one_given() -> None:
    assert FixedCounts(8).total() == 8
''',
    "api/tests/counts/test_routes.py": '''"""Tests for the counts' route, through FastAPI's TestClient with a mock store."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tally_api.Modules.counts.mocks import MockCountsStore
from tally_api.Modules.counts.routes import get_counts, router


def test_get_counts_returns_the_total() -> None:
    mock = MockCountsStore(3)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_counts] = lambda: mock
    response = TestClient(app).get("/counts")
    assert response.status_code == 200
    assert response.json() == {"total": 3}
    assert mock.calls == ["total"]


def test_the_provider_must_be_wired_in_main() -> None:
    with pytest.raises(NotImplementedError):
        get_counts()
''',
    "api/tests/journey/conftest.py": API_CONFTEST,
    "api/tests/journey/test_counts.py": '''"""Journey: the running service answers `GET /counts`."""

from __future__ import annotations

import httpx


def test_get_counts_returns_the_total(base_url: str) -> None:
    response = httpx.get(f"{base_url}/counts")
    assert response.status_code == 200
    assert response.json() == {"total": 3}
''',
}

WEB_FILES: dict[str, str] = {
    "web/src/Modules/board/Contracts/index.ts": """// The board module's contract: the total the board shows.

/** Reads the total the tally service reports. */
export interface CountBoard {
  /** The current total. */
  total(): Promise<number>;
}
""",
    "web/src/Modules/board/mocks/index.ts": """import type { CountBoard } from "../Contracts";

/** A `CountBoard` for tests and the prototype: a sample total, recording calls. */
export class MockCountBoard implements CountBoard {
  /** Every method called, in order. */
  readonly calls: string[] = [];
  private readonly sample: number;

  constructor(sample = 3) {
    this.sample = sample;
  }

  total(): Promise<number> {
    this.calls.push("total");
    return Promise.resolve(this.sample);
  }
}
""",
    "web/src/Modules/board/countsClient.ts": """import createClient, { type Client } from "openapi-fetch";
import type { CountBoard } from "./Contracts";
import type { paths } from "./Contracts/tally-api.openapi";

/** The service did not return the counts. */
export class CountsUnavailableError extends Error {}

/** A `CountBoard` that reads `GET /counts` through the typed client. */
export class ApiCountBoard implements CountBoard {
  private readonly client: Client<paths>;

  constructor(baseUrl = "/api", fetchImpl?: (request: Request) => Promise<Response>) {
    this.client = createClient<paths>({ baseUrl, fetch: fetchImpl });
  }

  async total(): Promise<number> {
    const { data, response } = await this.client.GET("/counts");
    if (data === undefined) {
      throw new CountsUnavailableError(`GET /counts answered ${String(response.status)}`);
    }
    return data.total;
  }
}
""",
    "web/src/Modules/board/useBoard.ts": """import { useEffect, useState } from "react";
import type { CountBoard } from "./Contracts";

/** What the board shows while it reads the total. */
export type BoardState =
  | { readonly status: "loading" }
  | { readonly status: "ready"; readonly total: number }
  | { readonly status: "error"; readonly message: string };

/** The board's view model: reads the total once and reports loading, ready or error. */
export function useBoard(board: CountBoard): BoardState {
  const [state, setState] = useState<BoardState>({ status: "loading" });
  useEffect(() => {
    let cancelled = false;
    void board.total().then(
      (total) => {
        if (!cancelled) {
          setState({ status: "ready", total });
        }
      },
      (error: unknown) => {
        if (!cancelled) {
          const message = error instanceof Error ? error.message : "unknown error";
          setState({ status: "error", message });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [board]);
  return state;
}
""",
    "web/src/Modules/board/Views/BoardView.tsx": """import type { CountBoard } from "../Contracts";
import { useBoard } from "../useBoard";

/** The board: the heading and the total the service returned. */
export function BoardView({ board }: { readonly board: CountBoard }) {
  const state = useBoard(board);
  let shown = "...";
  if (state.status === "ready") {
    shown = String(state.total);
  } else if (state.status === "error") {
    shown = `Error: ${state.message}`;
  }
  return (
    <main>
      <h1>Tally board</h1>
      <output aria-label="Total">{shown}</output>
    </main>
  );
}
""",
    "web/src/wiring.ts": """// The composition root: the only file that imports implementations. Under
// `VITE_BULL_MOCKS=1` (the prototype, `bull stack run dev`) every module's mocks are used.
import type { CountBoard } from "./Modules/board/Contracts";
import { ApiCountBoard } from "./Modules/board/countsClient";
import { MockCountBoard } from "./Modules/board/mocks";

/** Every module's protocol instances, typed with the contracts. */
export interface Services {
  readonly board: CountBoard;
}

function live(): Services {
  return { board: new ApiCountBoard() };
}

function mocked(): Services {
  return { board: new MockCountBoard() };
}

/** The app's services: the implementations, or the mocks for the prototype. */
export const services: Services = import.meta.env.VITE_BULL_MOCKS === "1" ? mocked() : live();
""",
    "web/src/App.tsx": """import { BoardView } from "./Modules/board/Views/BoardView";
import type { Services } from "./wiring";

/** The app shell: hands each screen its protocols. */
export function App({ services }: { readonly services: Services }) {
  return <BoardView board={services.board} />;
}
""",
    "web/tests/board/countsClient.test.ts": """import { describe, expect, it, vi } from "vitest";
import { ApiCountBoard, CountsUnavailableError } from "../../src/Modules/board/countsClient";

function answering(body: unknown, status: number) {
  return vi.fn((_request: Request) =>
    Promise.resolve(
      new Response(JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json" },
      }),
    ),
  );
}

describe("ApiCountBoard", () => {
  it("reads the total from GET /counts", async () => {
    const answer = answering({ total: 3 }, 200);
    const board = new ApiCountBoard("http://localhost/api", answer);
    expect(await board.total()).toBe(3);
    const request = answer.mock.calls[0]?.[0];
    expect(request?.method).toBe("GET");
    expect(request?.url).toBe("http://localhost/api/counts");
  });

  it("fails with CountsUnavailableError when the service answers an error", async () => {
    const board = new ApiCountBoard("http://localhost/api", answering({ detail: "no" }, 500));
    await expect(board.total()).rejects.toBeInstanceOf(CountsUnavailableError);
  });
});
""",
    "web/tests/board/useBoard.test.ts": """import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CountBoard } from "../../src/Modules/board/Contracts";
import { MockCountBoard } from "../../src/Modules/board/mocks";
import { useBoard } from "../../src/Modules/board/useBoard";

function rejecting(reason: unknown): CountBoard {
  // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- a non-Error reason is the case under test
  return { total: () => Promise.reject(reason) };
}

describe("useBoard", () => {
  it("starts loading, then shows the total", async () => {
    const { result } = renderHook(() => useBoard(new MockCountBoard(7)));
    expect(result.current).toEqual({ status: "loading" });
    await waitFor(() => {
      expect(result.current).toEqual({ status: "ready", total: 7 });
    });
  });

  it("shows the error message when reading fails", async () => {
    const board = rejecting(new Error("down"));
    const { result } = renderHook(() => useBoard(board));
    await waitFor(() => {
      expect(result.current).toEqual({ status: "error", message: "down" });
    });
  });

  it("shows an unknown error when something other than an Error is thrown", async () => {
    const board = rejecting("boom");
    const { result } = renderHook(() => useBoard(board));
    await waitFor(() => {
      expect(result.current).toEqual({ status: "error", message: "unknown error" });
    });
  });

  it("ignores a late answer after the screen is gone", async () => {
    const mock = new MockCountBoard(7);
    const { result, unmount } = renderHook(() => useBoard(mock));
    unmount();
    await Promise.resolve();
    expect(result.current).toEqual({ status: "loading" });
  });

  it("ignores a late failure after the screen is gone", async () => {
    const board = rejecting(new Error("down"));
    const { result, unmount } = renderHook(() => useBoard(board));
    unmount();
    await Promise.resolve();
    expect(result.current).toEqual({ status: "loading" });
  });
});
""",
    "web/tests/board/BoardView.test.tsx": """import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { CountBoard } from "../../src/Modules/board/Contracts";
import { MockCountBoard } from "../../src/Modules/board/mocks";
import { BoardView } from "../../src/Modules/board/Views/BoardView";

describe("BoardView", () => {
  it("shows the total under the board's heading", async () => {
    render(<BoardView board={new MockCountBoard(3)} />);
    screen.getByRole("heading", { name: "Tally board" });
    const total = screen.getByRole("status", { name: "Total" });
    expect(total.textContent).toBe("...");
    expect((await screen.findByText("3")).textContent).toBe("3");
  });

  it("shows the error when the total can't be read", async () => {
    const failing: CountBoard = { total: () => Promise.reject(new Error("down")) };
    render(<BoardView board={failing} />);
    expect((await screen.findByText("Error: down")).textContent).toBe("Error: down");
  });
});
""",
    "web/tests/journey/board.spec.ts": """import { expect, test } from "@playwright/test";

test("the board shows the total the service returned", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Tally board" })).toBeVisible();
  await expect(page.getByRole("status", { name: "Total" })).toHaveText("3");
});
""",
}

#: Files the skeleton-builder would copy from the react_web shape; read from the shipped fixture.
WEB_SHELL_FROM_FIXTURE = (
    "index.html",
    "tsconfig.json",
    "vite.config.ts",
    "playwright.config.ts",
    "tests/setup.ts",
    "src/main.tsx",
    "src/vite-env.d.ts",
    "package-lock.json",
)

GEN_API = (
    "openapi-typescript ../interfaces/tally-api.json "
    "-o src/Modules/board/Contracts/tally-api.openapi.ts"
)
TYPES_FILE = "web/src/Modules/board/Contracts/tally-api.openapi.ts"


# --------------------------------------------------------------------------------------------
# The app
# --------------------------------------------------------------------------------------------


class Tally:
    """The built ``tally-web`` app and the tools to drive it."""

    def __init__(self, root: Path, env: dict[str, str]) -> None:
        self.root = root
        self.env = env
        self.exe = _bull()

    def bull(self, *args: str) -> subprocess.CompletedProcess[str]:
        return run_cmd([self.exe, *args], self.root, self.env)

    def bull_ok(self, *args: str) -> subprocess.CompletedProcess[str]:
        done = self.bull(*args)
        assert done.returncode == 0, (
            f"bull {' '.join(args)} -> {done.returncode}\n{done.stdout}{done.stderr}"
        )
        return done

    def run(self, cwd: str, *argv: str) -> None:
        done = run_cmd(list(argv), self.root / cwd, self.env)
        assert done.returncode == 0, (
            f"{' '.join(argv)} in {cwd}\n{done.stdout}{done.stderr}"
        )

    def edit(self, rel: str, old: str, new: str) -> None:
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, f"{old!r} not in {rel}"
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def restore(self) -> None:
        git(self.root, self.env, "checkout", "--", ".")
        git(self.root, self.env, "clean", "-fdq", "-e", "node_modules", "-e", ".venv")


def _bull() -> str:
    """The ``bull`` of the interpreter running the tests (the global one may predate the stacks)."""
    beside = Path(sys.executable).parent / "bull"
    return str(beside) if beside.exists() else bull_executable()


def _tool_dirs() -> list[str]:
    dirs: list[str] = []
    for tool in ("uv", "node", "npm", "npx", "git"):
        found = shutil.which(tool)
        assert found, f"{tool} is needed"
        folder = str(Path(found).parent)
        if folder not in dirs:
            dirs.append(folder)
    return dirs


def _out(argv: list[str]) -> str | None:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def _env(base: Path) -> dict[str, str]:
    """A hermetic environment (temp HOME, git identity) that still finds the tools and caches."""
    home = base / "home"
    home.mkdir()
    fake_bin = base / "fake-claude-bin"
    make_fake_claude(fake_bin)
    empty = base / "empty-gitconfig"
    empty.write_text("", encoding="utf-8")
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "GIT_CONFIG_GLOBAL": str(empty),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Ana Journey",
        "GIT_AUTHOR_EMAIL": "ana@example.invalid",
        "GIT_COMMITTER_NAME": "Ana Journey",
        "GIT_COMMITTER_EMAIL": "ana@example.invalid",
        "PATH": os.pathsep.join([*_tool_dirs(), str(fake_bin), "/usr/bin", "/bin"]),
        "LANG": "C.UTF-8",
        "NO_COLOR": "1",
    }
    # Reuse the developer's download caches so the temporary HOME doesn't refetch everything.
    cache = _out(["uv", "cache", "dir"])
    if cache:
        env["UV_CACHE_DIR"] = cache
    pythons = _out(["uv", "python", "dir"])
    if pythons:
        env["UV_PYTHON_INSTALL_DIR"] = pythons
    env["npm_config_cache"] = os.environ.get(
        "npm_config_cache", str(Path.home() / ".npm")
    )
    browsers = _playwright_folder()
    if browsers:
        env["PLAYWRIGHT_BROWSERS_PATH"] = browsers
    return env


def _build_app(root: Path, env: Mapping[str, str], bull: str) -> Tally:
    """Do what Ana and the agents do, up to a committed skeleton with both modules built."""
    base = root.parent
    app = Tally(root, dict(env))
    done = run_cmd([bull, "init", str(root)], base, env)
    assert done.returncode == 0, done.stdout + done.stderr
    app.bull_ok("part", "add", "api", "python_service", "--dir", "api")
    app.bull_ok("part", "add", "web", "react_web", "--dir", "web")
    app.bull_ok("status", "stage", "1")
    app.bull_ok("status", "stage", "2")
    write_files(
        root,
        {
            "docs/outline.md": MEMO,
            "interfaces/tally-api.json": json.dumps(INTERFACE, indent=2) + "\n",
        },
    )
    commit_all(root, app.env, "docs: outline memo")
    app.bull_ok("status", "checkpoint", "outline-approved")
    app.bull_ok("status", "init-modules")

    # Setup, by hand, as setup.md says: settings, pyproject and shell, package.json and tools.
    app.bull_ok("config", "set", "package", _API_PACKAGE, "--part", "api")
    app.bull_ok("config", "set", "source_dir", _API, "--part", "api")
    app.bull_ok(
        "config", "set", "asgi_app", f"{_API_PACKAGE}.main:app", "--part", "api"
    )
    # The service: pyproject, app shell and the counts module (skeleton and module work).
    write_files(root, API_FILES)
    app.run("api", "uv", "sync")
    for rel in WEB_SHELL_FROM_FIXTURE:
        target = root / "web" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REACT_FIXTURE / rel, target)
    package = json.loads((_REACT_FIXTURE / "package.json").read_text(encoding="utf-8"))
    package["scripts"]["gen:api"] = GEN_API
    (root / "web" / "package.json").write_text(
        json.dumps(package, indent=2) + "\n", encoding="utf-8"
    )
    app.run("web", "npm", "ci")
    write_files(root, WEB_FILES)
    app.run("web", "npm", "run", "gen:api")
    commit_all(root, app.env, "chore: setup, skeleton and module work")

    app.bull_ok("stack", "check", "--part", "api")
    app.bull_ok("stack", "check", "--part", "web")
    app.bull_ok("status", "checkpoint", "setup")
    app.bull_ok("status", "stage", "3")
    for module in ("counts", "board"):
        app.bull_ok("api", module, "--write")
    app.bull_ok("api", "--interface", "TallyApi", "--write")
    commit_all(root, app.env, "chore: setup checkpoint and snapshots")
    return app


@pytest.fixture(scope="module")
def tally(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Tally]:
    base = tmp_path_factory.mktemp("tally-web-journey")
    env = _env(base)
    app = _build_app(base / "tally-web", env, _bull())
    try:
        yield app
    finally:
        # Never leave a service behind, even when a test failed half-way.
        subprocess.run(["pkill", "-f", _PORT_MARKER], check=False)


def _processes_running_the_service() -> list[str]:
    listing = subprocess.run(
        ["ps", "-Ao", "command"], capture_output=True, text=True, check=True
    ).stdout
    return [line for line in listing.splitlines() if _PORT_MARKER in line]


def _anything_listening_from(app: Path) -> list[int]:
    """Ports named in the run logs of the api part that still answer."""
    results = app / ".bull" / "results" / "api"
    ports: list[int] = []
    for log in results.glob("*.log") if results.is_dir() else []:
        for token in log.read_text(errors="replace").replace(":", " ").split():
            if token.isdigit() and 1024 < int(token) < 65536:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.5)
                    if probe.connect_ex(("127.0.0.1", int(token))) == 0:
                        ports.append(int(token))
    return ports


# --------------------------------------------------------------------------------------------
# The journey
# --------------------------------------------------------------------------------------------


def test_a_web_board_shows_the_total_a_python_service_returns(tally: Tally) -> None:
    api_check = tally.bull_ok("stack", "check", "--part", "api")
    assert "✗" not in api_check.stdout
    web_check = tally.bull_ok("stack", "check", "--part", "web")
    assert "✗" not in web_check.stdout

    counts = tally.bull_ok("gates", "counts")
    assert "interface" in counts.stdout.lower()
    board = tally.bull_ok("gates", "board")
    assert "interface" in board.stdout.lower()

    everything = tally.bull_ok("gates", "--all")
    assert "journeys" in everything.stdout.lower()
    results = tally.root / ".bull" / "results"
    # Playwright opened the board in Chromium, with the api part started behind it, and saw
    # the service's "3" (the spec waits for that text), so its run passed.
    web_journeys = (results / "web" / "journeys.log").read_text(errors="replace")
    assert "board.spec.ts" in web_journeys
    assert "1 passed" in web_journeys
    assert (results / "api" / "run.log").is_file(), "bull never started the api part"

    # bull stopped the service it started: no process, no pid file, no open port.
    assert _processes_running_the_service() == []
    assert list((tally.root / ".bull" / "results" / "api").glob("*.pid")) == []
    assert _anything_listening_from(tally.root) == []


def test_a_board_calling_an_undeclared_endpoint_fails_the_interface_gate(
    tally: Tally,
) -> None:
    try:
        # The board calls DELETE /counts, and the generated types are edited so it compiles.
        tally.edit(
            "web/src/Modules/board/countsClient.ts",
            "/** The service did not return the counts. */",
            "export async function purge(client: Client<paths>): Promise<void> {\n"
            '  await client.DELETE("/counts");\n}\n\n'
            "/** The service did not return the counts. */",
        )
        tally.edit(
            TYPES_FILE,
            "delete?: never;",
            "delete: { parameters: { query?: never; header?: never; path?: never; "
            "cookie?: never }; requestBody?: never; responses: { 204: { headers: "
            "{ [name: string]: unknown }; content?: never } } };",
        )
        failed = tally.bull("gates", "board")
        output = failed.stdout + failed.stderr
        assert failed.returncode != 0, output
        assert "interface" in output.lower()
        assert "tally-api.openapi.ts" in output
        assert "DELETE /counts" in output
    finally:
        tally.restore()


def test_a_service_answering_with_another_field_fails_the_interface_gate(
    tally: Tally,
) -> None:
    try:
        # The route's response field becomes `count` (model, route and its tests agree).
        tally.edit(
            f"api/{_API}/Modules/counts/Contracts/__init__.py",
            "total: int",
            "count: int",
        )
        tally.edit(
            f"api/{_API}/Modules/counts/routes.py", "Counts(total=", "Counts(count="
        )
        tally.edit("api/tests/counts/test_routes.py", '{"total": 3}', '{"count": 3}')
        tally.edit("api/tests/journey/test_counts.py", '{"total": 3}', '{"count": 3}')
        failed = tally.bull("gates", "counts")
        output = failed.stdout + failed.stderr
        assert failed.returncode != 0, output
        assert "interface" in output.lower()
        assert "GET /counts" in output
        assert "count" in output
        assert "total" in output
    finally:
        tally.restore()
