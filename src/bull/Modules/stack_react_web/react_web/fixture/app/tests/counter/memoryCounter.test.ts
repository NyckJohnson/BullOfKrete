import { describe, expect, it } from "vitest";
import { MemoryCounter } from "../../src/Modules/counter/memoryCounter";

describe("MemoryCounter", () => {
  it("starts at zero", () => {
    expect(new MemoryCounter().value()).toBe(0);
  });

  it.each([0, 5, -2])("starts at its start value %i", (start) => {
    expect(new MemoryCounter(start).value()).toBe(start);
  });

  it("adds one on increment", () => {
    const counter = new MemoryCounter(3);
    expect(counter.increment()).toBe(4);
    expect(counter.value()).toBe(4);
  });
});
