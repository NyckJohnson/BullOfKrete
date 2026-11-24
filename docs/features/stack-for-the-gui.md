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

## Agreed scope
