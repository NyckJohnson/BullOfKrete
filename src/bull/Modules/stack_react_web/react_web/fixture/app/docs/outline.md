# Counter board outline

## Purpose
A one-screen counter board for the `react_web` stack's self-test: the page shows a count and an
Add button that adds one to it. Its only job is to give the react_web gates something real to pass
and fail on.

## User journeys
1. **Count up** — the user opens the app and sees the "Counter board" heading with the count at 0; clicking "Add" shows 1, and clicking it again shows 2.

## Constraints
- Stack `react_web`: React, strict TypeScript, Vite, Vitest with React Testing Library, ESLint, Playwright (Chromium).
- Offline; no accounts; no service: the count lives in the page.

## Build order
1. counter (depends on: none)

## Modules

### counter
- Part: app
- Purpose: keeps a count in memory and shows it on the counter board, with a button adding one.
- Depends on: none
- Files: Contracts/index.ts, mocks/index.ts | memoryCounter.ts | Views/CounterBoardView.tsx, useCounterBoard.ts
- Protocol (lives in `Contracts/`):
  ```ts
  export interface CounterStore {
    value(): number;
    increment(): number;
  }
  ```
- Screens:
  - Counter board (`Views/CounterBoardView.tsx`, hook `useCounterBoard`): the heading "Counter board", the count (a status labelled "Count") and an "Add" button that adds one.
- Behavior spec:
  - A new counter's value is its start value (default 0).
  - increment returns the count plus one, which value then returns.
  - The board shows the store's count; clicking "Add" increments the store and shows the new count.
- Reference tests: none

## Interfaces
None: the app is one part.

## Decisions log
