# Stack for the GUI

## Idea

New stacks needed to build the GUI through bull itself: a web/service stack (Python HTTP backend,
HTML/JS frontend). Absorbs the memo's "Service stack" idea: a stack whose part runs as a service,
giving OpenAPI interfaces and running parts together their first real stack. If the GUI is built
through bull, this comes before the GUI.

## Discussion notes

- 2026-11-24: confirmed needed: the GUI will be a web app built through bull, so this feature comes
  before `gui`. Open: which stacks (one web stack, or a Python service stack plus a web frontend
  stack joined by an interface); built-in modules of bull or stack repos through the stack workflow
  (`bull init --stack`, as decided for bash_shell); the frontend's test and lint toolchain; where
  the GUI lives (new parts of this app, or its own app).
- 2026-11-24: decided: the frontend is React with TypeScript, built with Vite (reverses gui.md's
  "plain HTML/JS"): the GUI holds a lot of live state, components fit the prototype stage's screens
  on mocks, and agents know it well. Node is needed to develop the GUI, not to run it: the built
  static files ship with the app. Working names: `react_web` (TypeScript, Vite, Vitest with React
  Testing Library, ESLint, Playwright) and `python_service`.
- 2026-11-24: `python_cli` covers the Python toolchain and gates but not a service. Plan: a thin
  `python_service` stack reusing python_cli's gate script (as `fixture_service` reuses `fixture`),
  adding `[run]` start/ready/stop, HTTP journeys, server coding rules, and possibly an OpenAPI
  interface format.
- 2026-11-24: decided: (1) both stacks are built into bull as modules (like python_cli and ios),
  not stack repos; (3) react_web tools: npm, strict TypeScript, Vite, Vitest with React Testing
  Library and v8 coverage, ESLint, Playwright for journeys; (4) react_web supports the prototype
  stage: screen-builder builds screens on mocks of each module's TypeScript contracts, and
  `bull stack run dev` starts Vite to try them; (5) a new journey: a two-part app (react_web
  frontend, python_service backend) joined by an interface; bull starts the backend and a
  Playwright journey runs across both; failure path: a frontend that breaks the interface is
  refused by the `interface` gate.
- 2026-11-24: decided: interfaces between the two stacks are OpenAPI in JSON form (`openapi`
  format), so the interface gate checks endpoints and methods as well as bodies, and react_web can
  generate its TypeScript types from the file. Each stack's checker covers the subset the stacks
  use (paths, methods, request and response bodies, status codes), stdlib only on the Python side.
  The GUI's terminal websocket is outside OpenAPI: one documented endpoint, covered by journeys.
- 2026-11-24: checked: bull finds built-in stacks by folder (`Modules/stack_*/<name>/`) and
  interface formats are names each stack declares, so bull's core modules need no change.
- 2026-11-24: decided: (A) python_service uses FastAPI (websockets built in; its generated OpenAPI is
  compared with the interface file). Whether bull itself takes FastAPI as an optional extra
  (`bullofkrete[gui]`) is the GUI feature's call. (B) react_web calls APIs through
  `openapi-typescript` types and an `openapi-fetch` client, so an undeclared endpoint fails to
  compile. (C) python_service is a second stack folder in module `stack_python_cli`, sharing its
  `gates.py` (as `fixture_service` sits beside `fixture`).

## Agreed scope

- **New module `stack_react_web`**: the `react_web` stack (kind `app`, maturity `experimental`):
  npm, strict TypeScript, Vite, Vitest with React Testing Library and v8 coverage, ESLint,
  Playwright journeys. Supports screen-builder and the prototype stage (screens on mocks of each
  module's TypeScript contracts; `bull stack run dev` starts Vite). Consumes the `openapi`
  interface format: types generated with `openapi-typescript` must match the interface file, and
  calls go through an `openapi-fetch` client. Ships its fixture app, `cases.json`, `rules.md`,
  `setup.md` and `DESIGN.md`.
- **Changed module `stack_python_cli`**: gains the `python_service` stack (kind `service`,
  maturity `experimental`): FastAPI, sharing python_cli's `gates.py`; `[run]` start/ready/stop;
  HTTP journeys; server coding rules; provides the `openapi` interface format (the app's generated
  OpenAPI compared with the interface file). Its own fixture, cases, rules, setup and design notes.
- **New journey**: a two-part app (`react_web` frontend, `python_service` backend) joined by an
  OpenAPI interface; bull starts the backend and a Playwright journey runs across both. Failure
  path: a frontend calling an endpoint the interface doesn't declare is refused by the `interface`
  gate. Skips, like the python_cli stack tests, when uv, node, npm or Playwright's browsers are
  missing.
- **No change** to bull's core modules or their contracts; no screens (bull has none).
- **Cost accepted**: the react_web self-test and the new journey run `npm install` (network, a few
  minutes).
- **Out of scope**: the GUI itself; adoption support (`detect`) for either stack; describing
  websockets in interface files (AsyncAPI); maturity beyond `experimental`.
