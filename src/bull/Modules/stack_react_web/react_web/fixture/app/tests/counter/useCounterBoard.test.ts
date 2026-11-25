import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MockCounterStore } from "../../src/Modules/counter/mocks";
import { useCounterBoard } from "../../src/Modules/counter/useCounterBoard";

describe("useCounterBoard", () => {
  it("shows the store's count", () => {
    const { result } = renderHook(() => useCounterBoard(new MockCounterStore(7)));
    expect(result.current.count).toBe(7);
  });

  it("adds one through the store", () => {
    const store = new MockCounterStore(7);
    const { result } = renderHook(() => useCounterBoard(store));
    act(() => {
      result.current.add();
    });
    expect(result.current.count).toBe(8);
    expect(store.calls).toEqual(["value", "increment"]);
  });
});
