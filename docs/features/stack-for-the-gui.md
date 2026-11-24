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

## Agreed scope
