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

## Agreed scope
