import type { CounterStore } from "../Contracts";
import { useCounterBoard } from "../useCounterBoard";

/** The counter board: the count, and an Add button that adds one to it. */
export function CounterBoardView({ counter }: { readonly counter: CounterStore }) {
  const board = useCounterBoard(counter);
  return (
    <main>
      <h1>Counter board</h1>
      <output aria-label="Count">{board.count}</output>
      <button type="button" onClick={board.add}>
        Add
      </button>
    </main>
  );
}
