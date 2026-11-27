# React web stack: design

How the `react_web` stack builds, tests, lints and checks a browser frontend. `bull stack rules
<agent>` prints the agents' rules (`rules.md`); `bull stack setup` prints the manual steps
(`setup.md`).

## Why React, TypeScript and Vite

Decided in the feature stack-for-the-gui, so that bull's own GUI (and any app with a web front
end) can be built through the pipeline, including the prototype stage:

- **React** keeps a screen a function of its state. A screen splits cleanly into a component
  that only renders and a view-model hook that holds the logic and depends only on contract
  interfaces, which is what screen-builder and test-writer need. It has the widest tooling and the
  most examples agents have seen.
- **TypeScript in strict mode** gives the contracts teeth: `Contracts/index.ts` holds interfaces
  and types that `tsc` enforces across modules, and that `bull api` can snapshot. Without types a
  contract would be a comment.
- **Vite** is the build, the dev server and the preview server in one tool, with nearly no
  configuration. Its dev server starts the prototype on mocks (`VITE_BULL_MOCKS=1`), its proxy
  joins the frontend to a service part (`/api` → `BULL_API_URL`), and Vitest shares its config.

## Toolchain

Everything comes from the app's own `node_modules`, pinned by `package-lock.json`; the gates run
each tool as `npx --no-install <tool>` from the part root, so nothing is downloaded behind the
user's back. The only call that installs is `npm ci`, in preflight, when `node_modules` is
missing or older than the lock file.

| Job | Tool |
| --- | --- |
| Type check (build gate) | `tsc --noEmit -p .`, `strict: true` |
| Unit tests | Vitest in jsdom, React Testing Library, JUnit into `{results}/junit.xml` |
| Coverage | Vitest's V8 provider, `coverage-final.json` (istanbul format) into `{results}/coverage/` |
| Lint | ESLint 9 with typescript-eslint (type-aware, strict) and the React hooks rules, `--max-warnings 0` |
| Journeys | `npm ci` when `node_modules` is missing or stale, then `vite build`, then Playwright in Chromium against `vite preview` |
| Interface types | `openapi-typescript`; calls through `openapi-fetch` |

Every gate step is `{python} {stack_dir}/gates.py <step>`, a stdlib-only Python script, since it
runs on bull's interpreter:

- `preflight`: `node` and `npm` present, Node 20 or later, `npm ci` when needed; any failure stops
  the run with the fix.
- `setup`: `package.json` with the twelve dev dependencies `setup.md` installs, `tsconfig.json`
  with `strict: true`, `vite.config.ts`.
- `build-test` and `build-test-fast <module>`: `tsc`, then Vitest (over the test folder minus
  `tests/journey`, or one module's tests). Vitest runs even after type errors, since it doesn't
  type-check and its results are still worth reporting.
- `lint <module>`: ESLint on the module's source and tests, with the app's `eslint.config.*`
  when it has one, else `lint/eslint.config.js` beside `gates.py`. The fallback loads its plugins
  with `createRequire` anchored at the part root, so they come from the app's `node_modules`, not
  from the stack folder.
- `rerun <ids…>`: Vitest on the failed tests' files, `-t` matching their names.
- `journeys`: first `npm ci` when `node_modules` is missing or stale (bull runs no preflight
  before journeys; a failed install exits 2 with the fix), then `vite build`, then
  `playwright test tests/journey --project=chromium`, traces kept only for failures in
  `{results}/playwright/`. The consumed service part's `BULL_URL_<PART>` is
  handed to both as `BULL_API_URL`.
- `bull stack run dev`: `vite` with `VITE_BULL_MOCKS=1`.

The readers (`readers.py`) list contract declarations with `ts_scan.py` (a token scanner, not a
TypeScript parser: exported interfaces, types, enums, functions, typed consts and classes, so
formatting and comments never change a snapshot), read JUnit and V8 coverage with `results.py`,
and check the environment (Node, npm, `node_modules`, a strict `tsconfig.json`, Playwright's
Chromium).

## Modules

```
<part root>/
  package.json, package-lock.json, tsconfig.json, vite.config.ts, playwright.config.ts
  index.html
  src/
    main.tsx, App.tsx          app shell
    wiring.ts                  the composition root: implementations, or mocks in the prototype
    vite-env.d.ts
    Modules/<module>/
      Contracts/index.ts       interfaces and types, no implementation
      Contracts/<stem>.openapi.ts   generated types of a consumed openapi interface
      mocks/index.ts           Mock<Interface> classes
      Views/<Screen>View.tsx   screens
      use<Screen>.ts           their view-model hooks
      <file>.ts                the implementation
  tests/
    setup.ts                   Vitest setup (cleanup after each test)
    <module>/<file>.test.ts(x) unit tests
    journey/<journey>.spec.ts  Playwright journeys
```

Settings: `source_dir` (`src`), `test_dir` (`tests`), `coverage.exclude` (`*/mocks/*`). Views
count for coverage, since React Testing Library tests them.

## Interfaces: the openapi consumer check

`[interfaces] formats = ["openapi"]`, consumer only: a service part (for example on
`python_service`) provides the interface file, and this stack consumes it. Asked to provide one,
the check fails with one item saying react_web doesn't.

`openapi_check.py` (stdlib only) checks the consumer module in two ways:

1. **Generated types.** The module keeps the types `openapi-typescript` generates from the
   interface file in `Contracts/<interface stem>.openapi.ts` (`npm run gen:api`). The check runs
   `openapi-typescript` again into a temporary file and compares; a missing or different file is
   one failing item ("regenerate them with `npm run gen:api`"). So the types the code compiles
   against are always the interface's.
2. **Client calls.** Every non-test source file of the module is scanned for `openapi-fetch`
   calls with a literal path (`.GET("/counts"`, `.POST(`, `.PUT(`, `.PATCH(`, `.DELETE(`). Each
   method and path the interface file doesn't declare is one failing item. The types already stop
   most of these at compile time; the scan also catches a call cast past the types, and states the
   failure in the interface's terms.

An interface file that isn't readable JSON or has no `paths` is one item: fix the interface file.
Changing an interface file is a contract change for both parts.

## Node is needed to develop, not to run

Node and npm are needed on the developer's machine (and by bull) to install, build, test and
lint. The app itself doesn't run on Node: `vite build` produces static built files (HTML,
JavaScript, CSS in `dist/`) that ship to any static web server or are served by the service
part. Nothing from `node_modules` runs in the user's browser except what the build bundles.

## Decisions log

- 2026-11-24: `react_web` added (feature stack-for-the-gui): React, strict TypeScript, Vite,
  Vitest with React Testing Library and V8 coverage, ESLint with typescript-eslint and the React
  hooks plugin, Playwright journeys in Chromium; prototype on mocks through `bull stack run dev`;
  consumes `openapi` interfaces through `openapi-typescript` types and an `openapi-fetch` client.
  Maturity `experimental`.
- 2026-11-25: the consumed service's URL reaches the app as `BULL_API_URL`, which
  `vite.config.ts` reads for its `/api` proxy; ESLint runs with `--format json`; setup checks the
  twelve dev dependencies `setup.md` installs.
