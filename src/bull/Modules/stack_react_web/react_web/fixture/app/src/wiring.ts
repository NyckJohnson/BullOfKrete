// The composition root: the only file that imports implementations. Under
// `VITE_BULL_MOCKS=1` (the prototype, `bull stack run dev`) every module's mocks are used.
import type { CounterStore } from "./Modules/counter/Contracts";
import { MemoryCounter } from "./Modules/counter/memoryCounter";
import { MockCounterStore } from "./Modules/counter/mocks";

/** Every module's protocol instances, typed with the contracts. */
export interface Services {
  readonly counter: CounterStore;
}

function live(): Services {
  return { counter: new MemoryCounter() };
}

function mocked(): Services {
  return { counter: new MockCounterStore() };
}

/** The app's services: the implementations, or the mocks for the prototype. */
export const services: Services = import.meta.env.VITE_BULL_MOCKS === "1" ? mocked() : live();
