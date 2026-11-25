import type { CounterStore } from "../Contracts";

/** A `CounterStore` for tests and the prototype: starts at a sample count and records calls. */
export class MockCounterStore implements CounterStore {
  /** Every method called, in order. */
  readonly calls: string[] = [];
  private count: number;

  constructor(start = 3) {
    this.count = start;
  }

  value(): number {
    this.calls.push("value");
    return this.count;
  }

  increment(): number {
    this.calls.push("increment");
    this.count += 1;
    return this.count;
  }
}
