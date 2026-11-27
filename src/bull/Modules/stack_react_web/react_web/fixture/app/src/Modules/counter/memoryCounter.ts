import type { CounterStore } from "./Contracts";

/** A `CounterStore` held in memory for as long as the page is open. */
export class MemoryCounter implements CounterStore {
  private count: number;

  constructor(start = 0) {
    this.count = start;
  }

  value(): number {
    return this.count;
  }

  increment(): number {
    this.count += 1;
    return this.count;
  }
}
