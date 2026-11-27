# Python service stack: design

How the `python_service` stack builds, tests, runs and checks a Python HTTP service. `bull stack
rules <agent>` prints the agents' rules (`rules.md`); `bull stack setup` prints the manual steps
(`setup.md`).

## Why a second stack over python_cli

A service part has the same toolchain as a command-line part: Python 3.11+, `uv`, pytest with
coverage.py, ruff, `mypy --strict`. What differs is how it runs, how its journeys reach it, how
agents structure it, and what it offers other parts. So `python_service` is a second folder in the
`stack_python_cli` module, beside `python_cli`, rather than a copy:

- Every gate step runs python_cli's `gates.py` (`{stack_dir}/../python_cli/gates.py`), so the
  build, test, coverage, lint and rerun behavior is identical and fixed in one place. `gates.py`
  reads its fallback ruff config from beside itself, so both stacks lint with the same rules.
- `readers.py` re-exports python_cli's `contract_declarations`, `test_results` and `uncovered`.
  Its `check` adds three items to python_cli's: `fastapi` and `uvicorn` importable in the app's
  `.venv`, and the `asgi_app` setting importable.
- What is new: `kind = "service"` with a `[run]` section, HTTP journeys, the service coding
  rules, and the `openapi` interface format.

## Why FastAPI

- It generates the app's OpenAPI from the routes and their pydantic models, so the interface
  check compares what the code really serves, with no hand-kept schema to drift.
- Request and response bodies are pydantic models in `Contracts/`: typed, validated, part of the
  contract `bull api` snapshots, and checked by `mypy --strict`.
- `APIRouter(tags=["<module>"])` gives each module its own router, and the tag tells bull which
  operations belong to which module.
- `Depends` with `app.dependency_overrides` lets `main.py` (the composition root) wire real
  implementations, and unit tests wire mocks behind FastAPI's `TestClient`, with the same route
  code.
- It serves websockets too, which the planned GUI needs; those stay outside OpenAPI and are
  covered by journeys.

## Modules

```
src/<package>/
  main.py                     the FastAPI app and composition root (app shell, not a module)
  Modules/<module>/
    Contracts/__init__.py     protocols, pydantic models, dataclasses
    mocks/__init__.py         Mock<Protocol> classes for tests
    routes.py                 the module's APIRouter, tagged with the module
    <file>.py                 the implementation
tests/
  <module>/test_<file>.py     unit tests (routes through TestClient)
  journey/conftest.py         the base_url fixture: the app under uvicorn on a free port
  journey/test_<journey>.py   journey tests over HTTP with httpx
```

Settings are python_cli's (`source_dir`, `test_dir`, `package`, `coverage.exclude`) plus
`asgi_app` (default `myapp.main:app`), the import path of the FastAPI object.

## Running

`[run]` steps are `{python} {stack_dir}/serve.py <start|ready|stop> {port}`. `serve.py` is stdlib
only, since it runs on bull's interpreter.

- `start` runs `uv run uvicorn <asgi_app> --host 127.0.0.1 --port <port>` from the part root, as a
  detached process group; its pid goes in `{results}/service.pid` and its output in
  `{results}/service.log`.
- `ready` asks `GET /openapi.json` once: 200 is ready, anything else exits 1 and bull retries
  until `ready_timeout = 30` seconds.
- `stop` terminates the process group from the pid file (then kills it after a grace period) and
  removes the file; no pid file is a clean exit. A server ended by `stop` is a normal stop.

bull uses these when another part's journeys need this service (`BULL_URL_<PART>`). The part's
own journeys start the app themselves, through the `tests/journey/conftest.py` fixture from
`setup.md`, so `pytest tests/journey` runs on its own. Nothing binds anything but 127.0.0.1.

## Interfaces: the openapi subset

`[interfaces] formats = ["json-schema", "openapi"]`.

- `json-schema` is python_cli's check, unchanged (a dataclass named after the schema's `title`).
- `openapi` is provider only; as consumer, the check fails with one item saying this stack
  doesn't consume openapi. Consuming is `react_web`'s side.
- `openapi_check.py` (stdlib only) exports the app's OpenAPI by running `uv run python -c` with
  the `asgi_app` setting in the part root, keeps the operations tagged with the provider module,
  and compares them with the interface file (OpenAPI 3.x JSON):
  - the set of `(method, path)` both ways;
  - per common operation, the JSON request body schema, and the JSON body schema of each response
    status code the interface declares;
  - schemas after resolving `$ref`s within their own document, on `type`, `properties`,
    `required`, `items`, `enum`, `format` and nullability (`anyOf` with `null`, a `"null"` type,
    or 3.0's `nullable`).
- Ignored: titles, descriptions, examples, `operationId`, and FastAPI's automatic `422` response
  with its validation schemas. Those vary with FastAPI's version and naming, not with the
  contract.
- Each difference is one failing item naming the operation and the field path. An interface file
  that isn't readable JSON or has no `paths` is one item: fix the interface file.

The subset is what the two GUI stacks use (paths, methods, bodies, status codes). Headers, query
parameters, security schemes and websockets are not compared.

## Decisions log

- 2026-11-24: `python_service` added (feature stack-for-the-gui): a second folder in
  `stack_python_cli`, reusing python_cli's `gates.py` and readers; FastAPI, uvicorn, `httpx` for
  tests; `[run]` through `serve.py`; provides `openapi` interfaces, compared on the subset above.
  Maturity `experimental`.
