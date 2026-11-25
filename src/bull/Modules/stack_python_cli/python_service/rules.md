# Python service stack: rules

`bull stack rules <agent>` prints `## common` plus that agent's section; `bull stack rules outline`
prints `## outline` only.

## common
- You write Python 3.11+. Put `from __future__ import annotations` at the top of every source
  file. File names are `snake_case.py`.
- The part is one installable package, `<source_dir>` (default `src/<package>`), serving one
  FastAPI app over HTTP. Modules are subpackages at `<source_dir>/Modules/<module>/`. `Modules` is
  capitalized because that is bull's module convention, the same for every stack. Module names
  are lowercase.
- A module's contract is `Modules/<module>/Contracts/__init__.py` (`Contracts` is capitalized for
  the same reason). It holds `typing.Protocol` classes, `@dataclass`es, `Enum`s, pydantic models,
  public functions and type aliases. Only public names (no leading `_`) count. `bull api` lists
  them with Python's `ast`, so reformatting doesn't change the contract, while a changed signature,
  a changed field type or an added or removed public member does.
- Request and response bodies are pydantic models (`class X(BaseModel)`) declared in the module's
  `Contracts/`. They are part of the contract, and FastAPI builds the app's OpenAPI from them, which
  is what the `interface` gate compares with an openapi interface file.
- Each module with endpoints has one `APIRouter` in `Modules/<module>/routes.py`, tagged with the
  module's name: `router = APIRouter(prefix="/<path>", tags=["<module>"])`. The tag is how bull
  finds the module's operations in the app's OpenAPI, so every route of the module goes on that
  router and no other module uses the tag.
- Handlers are thin: take the request body, call the module's protocol, return a response model.
  Logic lives in the module's implementation files, behind its protocol.
- Handlers get the protocol through FastAPI `Depends`, written as
  `Annotated[<Protocol>, Depends(get_<name>)]` (never a `Depends(...)` default argument; ruff's
  `B008` flags it when the `B` rules are selected, as in the stack's fallback config). `routes.py`
  declares the `get_<name>()` provider, whose body is
  `raise NotImplementedError("wired in main.py")`.
- `<source_dir>/main.py` is the app shell and the composition root: it builds
  `app = FastAPI(...)`, creates each module's implementation, sets
  `app.dependency_overrides[get_<name>] = lambda: <instance>`, and calls
  `app.include_router(...)` for each module's router. The `asgi_app` setting
  (`<package>.main:app`) points at it. It is not a module.
- Keep FastAPI's OpenAPI at its default `/openapi.json` and don't set `openapi_url`: bull's ready
  step and the journey fixture poll `/openapi.json`.
- Names used in a route signature or a pydantic model must be imported at runtime, never under
  `if TYPE_CHECKING:`: FastAPI and pydantic resolve the annotations when the app starts.
- Never bind or call anything but `127.0.0.1`: not `0.0.0.0`, not `localhost`.
- Mocks live in `Modules/<module>/mocks/__init__.py` (lowercase): `Mock<Protocol>` classes that
  other modules' tests and this module's route tests use. Mocks are left out of coverage (the
  `coverage.exclude` setting defaults to `*/mocks/*`).
- A file imports another module's `Contracts` or `mocks` only, and only from modules its memo
  entry lists under `Depends on`. Python doesn't enforce this; review does. `main.py` is the one
  place that imports implementations, to wire them.
- Tests use pytest and live in `<test_dir>/<module>/test_<file>.py`. Journey tests live in
  `<test_dir>/journey/test_<journey>.py` (by default `tests/journey/`), with the server fixture in
  `tests/journey/conftest.py`.
- `mypy --strict` runs in the build gate on the whole source folder, `main.py` included: a type
  error fails the build, not lint.
- Lint is `ruff check` plus `ruff format --check`. It uses the app's own ruff config if it has
  one, else python_cli's `lint/ruff.toml`. The `N` (naming) rules are off so the capitalized
  `Modules` and `Contracts` folders pass.
- No bare `except:`; catch specific exceptions. No mutable default arguments.
- Interfaces: this stack provides `openapi` interfaces and provides or consumes `json-schema`
  ones; it never consumes `openapi`.
  - openapi (provider): the routes tagged with the module and their pydantic models must match
    the interface file exactly: the same methods and paths, the same request body, and for each
    status code the file declares, the same JSON response body (`type`, `properties`, `required`,
    `items`, `enum`, `format`, nullability). Titles, descriptions and FastAPI's automatic `422`
    don't count.
  - json-schema: the module's `Contracts/__init__.py` declares the interface type, named after
    the schema's `title`: either a `@dataclass` or a plain pydantic `BaseModel`
    (`class X(BaseModel)`, no decorator; use it when the type is also a request or response
    body). It has one field per schema property and the matching type: `string` → `str`,
    `integer` → `int`, `number` → `float`, `boolean` → `bool`, `array` → `list[...]`. A property
    not in `required` is `X | None`. Never put `@dataclass` on a `BaseModel`: the hybrid skips
    pydantic's validation. A mock standing in for a consumed interface returns instances of that
    type, with sample values for every field.
  - `bull gates` checks each side against the interface file. Changing the file is a contract
    change.

## outline
- Protocols in the memo are Python, fenced ```` ```python ````, as `typing.Protocol` subclasses.
- Request and response bodies are pydantic `BaseModel`s, listed in the module's protocol block.
  Other data models are `@dataclass(frozen=True)` unless the memo entry says why one must be
  mutable.
- A module with endpoints lists them in its memo block as `METHOD /path → <Response model>`
  (with the request model and any non-200 status codes), and includes `routes.py` in `Files:`.
- `Files:` lines use `.py` paths relative to the module folder, e.g.
  `Contracts/__init__.py, mocks/__init__.py | counter.py, routes.py`.
- `<source_dir>/main.py` (the FastAPI app and composition root) is app shell, not a module file.
- Each user journey under `## User journeys` names the HTTP calls it makes; journey tests make
  them against the running server.
- An interface this part provides to another part is an `openapi` file (paths, methods, bodies,
  status codes) named under `## Interfaces`, with this part's module as provider. Data shared
  without HTTP endpoints can be a `json-schema` file (a `@dataclass` or a plain pydantic
  `BaseModel` in `Contracts`, see `## common`).

## skeleton-builder
- `Contracts/__init__.py` holds the Protocols, pydantic models, dataclasses and enums exactly as
  the memo gives them.
- Stub method bodies are `raise NotImplementedError(f"{type(self).__name__}.<method>")`. In
  feature mode, use `NotImplementedError(f"{type(self).__name__}.<method> (feature <slug>)")`.
- `routes.py` holds the module's `APIRouter`, its `get_<name>()` provider and every route from
  the memo, each with its response model and status code, calling the protocol. That way the
  app's OpenAPI is complete from the start.
- `main.py` creates each module's implementation, overrides each provider and includes each
  router (see `## common`).
- Mocks are `Mock<Protocol>` classes in `mocks/__init__.py`. They return realistic sample data and
  record calls (a `calls: list[...]` attribute or per-method counters).
- Write one placeholder test per implementation file, `tests/<module>/test_<file>.py`, holding
  `def test_placeholder() -> None: ...`, so every module runs at least one test from the start.
- A Contracts or mocks file with only declarations (bodies `...` or `raise NotImplementedError`)
  has nothing for coverage to find and needs no marker.
- If `uv` is missing or `uv sync` fails (the preflight gate says so), don't repair the
  environment. List the `bull stack setup` steps under `MANUAL STEPS FOR HUMAN`.

## test-writer
- Write one `test_<file>.py` per implementation file, in `tests/<module>/`. Name tests by behavior
  (`test_increment_adds_one`, not `test_1`).
- Test `routes.py` with FastAPI's `TestClient` on a small app built in the test: a fresh
  `FastAPI()`, the module's router included, and its provider overridden with the module's mock
  (`app.dependency_overrides[get_<name>] = lambda: mock`). Assert on the status code, the JSON
  body and the calls the mock recorded. Never import `main.py` in a unit test.
- Test the implementation files directly through their protocol, with other modules' mocks.
- Use `@pytest.mark.parametrize` for input tables.
- Use `tmp_path` for anything touching the filesystem; never a fixed path or the repo's own
  folders.
- `bull gates <module> --fast` runs `pytest tests/<module>` alone. Keep each module's tests
  runnable on their own: no fixtures that only exist when every module's tests run.
- Run `uv run ruff format` and `uv run ruff check --fix` on every test file you write before you
  return.

## code-writer
- Depend only on the Protocols, models and dataclasses other modules expose in `Contracts/`.
  Never import another module's implementation files or its `mocks/`.
- Keep handlers thin (see `## common`): validation is the pydantic model's, logic is the
  protocol's. Turn a documented error of the protocol into `HTTPException` with the status code
  the memo gives; never return a bare dict for an error the interface declares.
- Give every route its response model (the return annotation or `response_model=`) and its
  `status_code=` when it isn't 200, so the OpenAPI matches the interface file.
- Raise specific, documented exception types. No bare `except:`, no `except Exception: pass`.
- Secrets come from environment variables or a config file outside the repo. Never hardcode or
  log them. Never log request bodies that hold personal data.
- Use `with` for files, sockets, subprocesses and HTTP clients.
- Prefix implementation details with `_` unless another file in the module needs them. Nothing
  outside `Contracts/` is public, except each module's `router` and providers in `routes.py`.
- Write docstrings on every public declaration in `Contracts/__init__.py`, and on tricky logic.
- Iterate with `bull gates --failed` (it reruns the tests that just failed), then confirm with
  `bull gates <module> --fast`.

## reviewer
- Error handling: no bare `except:`; nothing swallowed unless the spec says so. Errors reach the
  client as `HTTPException` with the status code the memo gives.
- Security: no secrets in source, logs or committed files. Nothing binds anything but
  `127.0.0.1`. Subprocess calls use argument lists, never a shell string built from untrusted
  input.
- Thin handlers: logic in `routes.py` beyond calling the protocol and mapping its errors is a
  finding.
- Routes: every route of a module is on its own router, tagged with the module; the response
  model and status code are declared.
- Typing: passing `mypy --strict` is not enough. Flag an `Any` hiding a real type, and a
  `# type: ignore` without a comment saying why.
- API design: a Protocol method that only makes sense for one implementation is a blocker.
- Style nits ruff would catch are not findings.
- A dataclass or Protocol whose methods have real bodies (beyond `...` or
  `raise NotImplementedError`) has logic that needs tests; it is not declaration-only.
- Imports across modules go through the `Contracts` or `mocks` of declared dependencies only (see
  `## common`); only `main.py` imports implementations.

## coverage-analyst
- Markers are Python comments: `# coverage-exempt: <reason>` at the end of a line, or
  `# coverage-exempt-begin: <reason>` … `# coverage-exempt-end` around a block.
- A file under "Files without coverage data" never ran under test, or has no executable code.
  Classify it `missed` unless it is declaration-only; then add `# coverage-exempt-file: <reason>`
  in its first 10 lines.
- Journeys run the server in a subprocess, so they are not measured. A route not reached by a
  `TestClient` test is `missed`; say which test would reach it.
- `main.py` is app shell: it runs only when the server starts. Exempt it as wiring if a test
  doesn't import it.
- Typically exempt: a provider's `raise NotImplementedError("wired in main.py")` body (it never
  runs once `main.py` overrides it),
  `if __name__ == "__main__":` guards, branches for another OS, and truly unreachable defensive
  branches.

## journey-test-writer
- Write one test function per journey step in `tests/journey/test_<journey>.py`, named after what
  the user does (`test_increment_returns_the_new_count`).
- Use the `base_url` fixture from `tests/journey/conftest.py` (from `bull stack setup`): it starts
  the real app with uvicorn on a free port on `127.0.0.1` and yields its base URL. Never call the
  app in-process (no `TestClient` here): that would miss startup and wiring mistakes in `main.py`.
- Call it over HTTP with `httpx` (`with httpx.Client(base_url=base_url) as client: ...`).
- Assert on the status code and the JSON body, not on the wording of incidental messages.
- The server keeps its state for the whole test session; write each step so it doesn't depend on
  another test's leftovers, or start from a state the step sets up itself.
- Set up any environment variable or config file the app needs inside the fixture, in a
  `tmp_path_factory` folder; journeys never touch the repo.
- A journey that calls another service part reads its address from `BULL_URL_<PART>` (bull starts
  that service and sets it). Don't skip when it is missing: fail with a message naming the
  variable.
