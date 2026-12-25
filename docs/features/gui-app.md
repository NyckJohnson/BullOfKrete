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
- 2026-12-24 (from gui-packaging's discussion; not decided): the 2026-11-28 parts-inside-bull
  decision is open again, for context size: bull's memo is 529 KB (~130k tokens) and every GUI
  feature inside bull would run in it. Options: (a) the GUI as its own bull app in its own repo,
  published as `bullofkrete-gui` with a range of bull versions, reading bull only through
  `bull apps --json` / `bull status --json` (it already does); bull itself only gains add-on
  discovery (`bull addons`, `bull gui` handing over to the add-on). Leaning this way. Cost: a
  change across both sides is two features in two repos, and the GUI's journeys run against an
  installed bull. (b) keep parts inside bull, relying on leaner-context. (c) a bull feature for
  several apps in one repo, each with its own memo, built first. Publishing is its own feature,
  `publish-bull-on-pypi`; the built frontend files ship in the published wheel, so users need no
  Node.

## Agreed scope
