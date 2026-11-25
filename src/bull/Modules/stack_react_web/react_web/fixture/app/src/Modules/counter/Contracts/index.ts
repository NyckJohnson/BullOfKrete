// The counter module's contract: a count the board shows and bumps by one.

/** A count kept for as long as the page is open; it only goes up, one at a time. */
export interface CounterStore {
  /** The current count. */
  value(): number;
  /** Adds one to the count and returns the new count. */
  increment(): number;
}
