# The Bull

The Bull lets [Claude Code](https://claude.com/claude-code) build and extend apps through a
disciplined, test-first, staged process. It is a Python command (`bull`) plus a Claude Code plugin
(`/bull:*` commands, specialized subagents and hooks).

Claude Code works as the **orchestrator**: it talks with you, keeps the spec, and hands each piece of
work to a subagent with a narrow brief. Automated **gates** (build, tests, coverage, lint, contract
checks) decide when a piece is done, and you approve each **checkpoint**.

```
discuss → outline → setup → skeleton → prototype → modules → verify
```

1. **Discuss**: what the app is for, its user journeys, and its stack.
2. **Outline**: a memo (`docs/outline.md`) with the spec, modules, contracts and build order. You approve it.
3. **Setup**: the manual project steps for the stack, checked by `bull stack check`.
4. **Skeleton**: module folders, contracts, stubs and mocks that compile.
5. **Prototype**: the UI on mocks, for you to try and approve.
6. **Modules**: one module at a time. Tests are written from the spec first, then the code, then
   gates, review and coverage triage, then a merge.
7. **Verify**: one end-to-end test per user journey, a whole-app review, your own hands-on test, and
   acceptance. A problem found here goes back to the unit that owns it on its own fix branch, and
   runs through the same test-first loop before verify continues.

After acceptance, `/bull:feature` adds features through the same stages on their own branch (see
[Adding features](#adding-features)). `/bull:adopt` brings an existing app under bull, one module at
a time.


## Install

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), git and Claude Code. bull runs on macOS and
Linux.

```
uv tool install git+https://github.com/NyckJohnson/BullOfKrete
bull doctor
```

`bull doctor` checks the tools and reports which stacks' toolchains are missing. [tmux](https://github.com/tmux/tmux)
is optional; with it, `bull open --tmux` runs each app's session in its own tmux session.

## Quick start

```
bull init ~/apps/example      # new app folder, git repo and bull files
bull open ~/apps/example      # launches Claude Code with the bull plugin
```

In Claude Code, run `/bull:discuss`. bull tells you the next step at every point:
`bull status next` in the terminal, or the Claude Code status line, which also shows plan usage and
the session's context use (`ctx N%`). After a break, `/bull:resume` picks up where you left off.

`bull apps` lists the apps on this machine and whether each one's session is running.
`bull config show` lists an app's settings, and `bull config set <key> <value>` changes one.
`bull help` lists every command; each one takes `--help`.

## Adding features

Once an app is accepted, `/bull:feature` grows it. Ideas go into a backlog first, one at a time
(`bull feature add "<Title>: <description>"`) or from a Markdown file of ideas
(`bull feature import <file>`). `bull feature list` shows the backlog in order.

One feature is active at a time. It runs the same stages, scoped to what it changes, on its own
branch. When you accept it, its branch joins the **merge queue** rather than merging straight away,
so the next feature can start. `bull queue` lists the waiting branches, and `bull queue run` merges
each one onto the trunk, running the full test suite first. A branch that fails stays queued, the
trunk is left untouched, and `bull queue fix <slug>` reopens it.

To step away from a feature without losing your place, `bull feature park` stashes its work and
returns to the trunk, so you can run the merge queue or start something else.
`bull feature unpark` brings it back where you left it. A feature you abandoned can be picked up
again with `bull feature resume <slug>`.

### Night run

On macOS, `bull queue schedule on` opts an app into a nightly run of the merge queue (the
`night.hour` setting picks the hour; it uses launchd). The night works in its own worktree and
never touches your app folder. When a branch fails, a headless Claude Code session tries to fix it
the usual way, within `night.max_fixes`. Anything that needs a decision is left for you as a
question. In the morning, the session start summarizes what merged, what was fixed and what waits
for you; `bull night report` shows it, and `bull night seen` clears it.

## Tweaking the look

`/bull:tweak` makes quick, look-only changes in rounds: you ask for a change, a subagent edits only
the stack's view and style files, and you try it, with no gates in between. `bull tweak undo` and
`restart` roll rounds back. When you're happy, `bull tweak accept` sends the touched units back
through the tested loop. Tweaks run at the prototype stage, at verify, or, once the app is
accepted, as a short feature of their own (`bull tweak start "<Title>"`). Stacks with no views
(`python_cli`, `python_service`) have no tweaks.

## Development

```
git clone https://github.com/NyckJohnson/BullOfKrete && cd BullOfKrete
uv sync
uv run pytest
```

The spec is `docs/outline.md`. Every module under `src/bull/Modules/` has its tests in `tests/`, and
`tests/journey/` runs the installed `bull` end to end.

## Stacks

Everything language- or platform-specific lives in a **stack**: a folder with a TOML manifest,
Python readers, rules for each agent, a setup guide and a self-test. Built-in stacks:

| Stack | Kind | Status |
| --- | --- | --- |
| `python_cli` | tool | experimental |
| `python_service` | service | experimental (FastAPI) |
| `react_web` | app | experimental (React, TypeScript, Vite; needs Node and npm) |
| `ios` | app | experimental (needs macOS and Xcode) |

`bull stacks --all` lists them all, including the test stacks. You can build new stacks with bull
itself (`bull init --stack`).

An app can have several **parts**, each in its own folder on its own stack (`bull part add`). Parts
never import each other's code; they talk through interface files that bull treats as contracts.
For example, a `react_web` frontend and a `python_service` backend share an OpenAPI interface, and
the end-to-end tests run across both parts.

### Example: adding the Go language as a stack
```
mkdir -p ~/bullstacks                    # any parent folder you like
bull init --stack ~/bullstacks/go_cli    # creates go_cli/ as a stack repo
bull open ~/bullstacks/go_cli            # launches Claude Code in it

# in Claude Code:
/bull:stack                              # The Bull walks you through building the stack

# after /bull:stack finishes, back in a terminal:
bull stack install ~/bullstacks/go_cli   # runs the static self-test, then installs it for you
bull stacks                              # go_cli is now listed as experimental

# use it in a new app:
bull init ~/apps/example-go
bull open ~/apps/example-go              # then /bull:discuss; pick go_cli at setup
```

## License

MIT. See [LICENSE](LICENSE).
