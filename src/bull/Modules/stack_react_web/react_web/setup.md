# React web stack: setup

Do these steps by hand once per app (or part), before `/bull:skeleton`. Run every command in the
part's folder (the part root). When you are done, `bull stack check` must pass every item.

1. **Install Node.js 20 or later** from https://nodejs.org. It comes with `npm` and `npx`. Check
   with `node --version` and `npm --version`.
2. **Create the app.** Either run `npm create vite@latest . -- --template react-ts` in the part
   folder, or write the template's files yourself: `package.json` (`"type": "module"`,
   `react` and `react-dom` in `dependencies`; `@types/react`, `@types/react-dom` and
   `@vitejs/plugin-react` in `devDependencies`), `index.html` loading `/src/main.tsx`,
   `src/main.tsx`, `src/App.tsx` and `src/vite-env.d.ts`
   (`/// <reference types="vite/client" />`).
   If you used the template, then also:
   - delete its `eslint.config.js` (the stack's stricter fallback config is used when the part
     has none; keep your own only if it is at least as strict), and its `tsconfig.app.json` and
     `tsconfig.node.json`;
   - replace its `tsconfig.json` (step 4);
   - change its `build` script in `package.json` from `tsc -b && vite build` to `vite build`
     (`tsc -b` expects the references-only `tsconfig.json`, which step 4 replaces; the build
     gate type-checks with `tsc --noEmit -p .` itself).
3. **Install the dev dependencies** the gates require, in one command:
   ```sh
   npm install --save-dev typescript@5 vite vitest @vitest/coverage-v8 @testing-library/react jsdom eslint typescript-eslint eslint-plugin-react-hooks @playwright/test openapi-typescript openapi-fetch
   ```
   The command installs TypeScript, Vite, Vitest with V8 coverage, React Testing Library
   (`@testing-library/react`) on jsdom, ESLint with typescript-eslint and the React hooks plugin,
   Playwright (`@playwright/test`), and `openapi-typescript` with `openapi-fetch` for calling a
   service part. `typescript@5` is pinned on purpose: `typescript-eslint` and
   `openapi-typescript` declare TypeScript 5 as their peer, and npm refuses the install with a
   newer major. Move `openapi-fetch` to `dependencies` (`npm install openapi-fetch`) if you
   prefer; the gates accept either section.
4. **Write `tsconfig.json`** at the part root: a plain project (not Vite's references-only file)
   with `strict: true`, covering the source and test folders. The gate runs
   `tsc --noEmit -p .` on it.
   ```json
   {
     "compilerOptions": {
       "target": "ES2022",
       "lib": ["ES2022", "DOM", "DOM.Iterable"],
       "module": "ESNext",
       "moduleResolution": "bundler",
       "jsx": "react-jsx",
       "strict": true,
       "noUncheckedIndexedAccess": true,
       "noFallthroughCasesInSwitch": true,
       "isolatedModules": true,
       "noEmit": true,
       "skipLibCheck": true
     },
     "include": ["src", "tests"]
   }
   ```
5. **Add the `gen:api` script** to `package.json`'s `scripts`. It turns each `openapi` interface
   this part consumes into TypeScript types with `openapi-typescript`, into the consuming
   module's `Contracts/<interface stem>.openapi.ts`. Use no other options: the `interface` gate
   regenerates the file the same way and compares. For example, with the interface file
   `interfaces/counts.json` at the app root, a part folder `web/` and the consumer module
   `counter`:
   ```json
   "scripts": {
     "gen:api": "openapi-typescript ../interfaces/counts.json -o src/Modules/counter/Contracts/counts.openapi.ts"
   }
   ```
   Chain several interfaces with `&&`. If the part consumes none yet, write
   `"gen:api": "echo no interfaces"`; the skeleton fills it in.
6. **Install Playwright's browser:** `npx playwright install chromium`. The journeys run in
   Chromium only.
7. **Commit** `package.json`, `package-lock.json`, `tsconfig.json`, `index.html` and `src/`.
   `node_modules/`, `dist/`, `test-results/` and `playwright-report/` are already in
   `.gitignore` (`bull stack select` added them).
8. **Check.** Run `bull stack check`. It confirms `node` and `npm` are found, Node is 20 or later,
   `package.json` is present and `node_modules` installed, `tsconfig.json` is strict, and
   Playwright's Chromium is installed.

The skeleton writes `vite.config.ts` (the `/api` proxy and Vitest's jsdom setup),
`playwright.config.ts`, `tests/setup.ts` and `src/wiring.ts`; `bull stack rules skeleton-builder`
shows their shape. `Modules/<module>/` and `tests/<module>/` are created as modules are built.
To click through the screens on mocks, run `bull stack run dev`.

## For a feature

If the feature adds a package, run `npm install <package>` in the part folder (or
`npm install --save-dev <package>` for one only tests or tools use) and commit `package.json` and
`package-lock.json`. If it consumes a new or changed `openapi` interface, add it to the `gen:api`
script, run `npm run gen:api` and commit the generated file. If Playwright was upgraded, run
`npx playwright install chromium` again.
