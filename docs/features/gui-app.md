# GUI app

## Idea

local web GUI across registered apps (server, tmux-backed console in xterm.js, progress panel, alerts) reading bull apps/status --json; first decide whether it is its own app or parts inside bull (see gui brief)

## Discussion notes

- 2026-11-28: decided: the GUI lives inside bull as parts (a `python_service` backend and a
  `react_web` frontend, in folders such as `gui/server` and `gui/web`, beside the root part `app`),
  not as its own app. Why: the GUI is expected to become the main way the human uses bull and to
  change together with bull often, so one memo, one feature and one acceptance per change, journey
  tests against the real `bull`, and no version drift outweigh the cost. The CLI stays as the
  agents' interface (orchestrator, hooks, subagents); the GUI is another client of it. Costs
  accepted: the backend reaches bull only through interfaces (`bull apps --json`,
  `bull status --json`, `bull` commands), so a change across both sides is still a contract
  change; `bull gates --all` runs three stacks; bull's first `part add` moves its stack settings
  into `.bull/parts/app.toml`. Bull's wheel today ships only `src/bull` with no dependencies, so
  packaging comes first (feature `gui-packaging`), and faster gates before that
  (`faster-gates-for-low-risk-changes`). Order agreed: faster gates → gui-packaging → gui-app.

## Agreed scope
