# GUI packaging

## Idea

ship the GUI with bull — an optional extra (bullofkrete[gui]) that adds the backend's dependencies (FastAPI, uvicorn), and a build step that runs the react_web frontend's build and copies its static files into the wheel; settles how parts outside src/bull are packaged and released before gui-app depends on it

## Discussion notes

- 2026-12-24: widened: the human sees add-ons beyond the GUI, so this feature settles how any
  add-on to bull is packaged, found and released, with the GUI as the first one.
- Facts: bull's wheel ships only `src/bull`, with no runtime dependencies; users install from git
  (`uv tool install git+https://github.com/NyckJohnson/BullOfKrete`), so the wheel is built on the
  user's machine. Stacks are already a kind of add-on: built-in, or copied in by
  `bull stack install <path>`; "install a stack from a package name" is an anticipated operation.
  The GUI reads bull only through `bull apps --json`, `bull status --json` and `bull` commands.
- Open questions: (1) one distribution with extras, or one distribution per add-on found through
  Python entry points; (2) what an add-on may contribute (a `bull <name>` command, stacks, plugin
  text, hooks); (3) built frontend files: committed, built at install, or published as release
  files; (4) versions in lockstep with bull, or a compatibility range; (5) PyPI or git installs.
- 2026-12-24: PyPI explained; bull is not on PyPI yet (both names free when checked). Publishing
  is split off as its own feature, `publish-bull-on-pypi`, queued right after this one. Leaning:
  first-party add-ons live in this repo, each its own package (`bullofkrete-gui`), released in
  lockstep with bull; not yet decided.
- 2026-12-24: the human asks whether bull's packages can be separated enough that the
  orchestrator works on one at a time, since bull is pushing the context window. Facts: memo
  529 KB (~130k tokens; 453 KB on 2026-12-10), orchestrator.md 29 KB; subagents already see only
  their module and its dependencies' contracts, so the pressure is the orchestrator's. A bull app
  must be a git repo root (init inside an app is refused), so a separate memo means a separate
  repo, unless bull learns to hold several apps in one repo. Options put: (a) the GUI as its own
  app and repo (reverses the 2026-11-28 parts-inside-bull decision; its boundary to bull is
  already CLI JSON only); (b) keep parts inside bull and rely on leaner-context; (c) a new
  feature for several bull apps in one repo. Splitting the GUI off does not shrink core bull's
  memo: that is leaner-context's job.
- 2026-12-24: paused for now, with these options recorded (also in gui-app's brief). If the GUI
  becomes its own app (option a), this feature shrinks to add-on discovery in bull: an entry-point
  group, `bull addons [--json]`, `bull doctor` listing them, and `bull <name>` handing over to an
  installed add-on's command; add-ons use bull only through its commands and JSON. If it stays
  parts inside bull, this feature also adds the uv workspace, the `[gui]` extra and the frontend
  build into the wheel. Contributions beyond a command (stacks by package name, slash commands,
  hooks) stay later.

## Agreed scope
