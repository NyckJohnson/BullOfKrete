import { useCallback, useState } from "react";
import type { CounterStore } from "./Contracts";

/** What the counter board shows and what the user can do there. */
export interface CounterBoard {
  readonly count: number;
  readonly add: () => void;
}

/** The counter board's view model: the store's count, and an action adding one to it. */
export function useCounterBoard(counter: CounterStore): CounterBoard {
  const [count, setCount] = useState(() => counter.value());
  const add = useCallback(() => {
    setCount(counter.increment());
  }, [counter]);
  return { count, add };
}
