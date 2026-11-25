# Counter service outline

## Purpose
A tiny HTTP counter service for the `python_service` stack's self-test: `GET /count` reads a count
the service holds and `POST /count/increment` bumps it. Its only job is to give the python_service
gates something real to pass and fail on.

## User journeys
1. **Count** — with the service running, `GET /count` returns the count, `POST /count/increment` returns it plus one, and a second `GET /count` returns the new count.

## Constraints
- Stack `python_service`: Python 3.11+, uv, FastAPI, uvicorn on 127.0.0.1.
- Offline; no accounts; no third-party services.

## Build order
1. counter (depends on: none)

## Modules

### counter
- Part: app
- Purpose: holds a count in memory and bumps it by one; serves it over HTTP.
- Depends on: none
- Files: Contracts/__init__.py, mocks/__init__.py | counter.py, routes.py
- Endpoints:
  - `GET /count` → `Count`
  - `POST /count/increment` → `Count`
- Protocol (lives in `Contracts/`):
  ```python
  @dataclass(frozen=True)
  class Count(BaseModel):
      value: int


  class CounterStore(Protocol):
      def value(self) -> int: ...
      def increment(self) -> int: ...
  ```
- Behavior spec:
  - A new counter's value is its start value (default 0).
  - increment returns the count plus one, which value then returns.
  - `GET /count` returns `{"value": <count>}`; `POST /count/increment` increments and returns the new count.
- Reference tests: none

## Interfaces

### Count
- File: interfaces/count.json (json-schema)
- Provider: app / counter

## Decisions log
