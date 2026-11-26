import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CounterBoardView } from "../../src/Modules/counter/Views/CounterBoardView";
import { MockCounterStore } from "../../src/Modules/counter/mocks";

describe("CounterBoardView", () => {
  it("shows the count under the board's heading", () => {
    render(<CounterBoardView counter={new MockCounterStore(2)} />);
    screen.getByRole("heading", { name: "Counter board" });
    expect(screen.getByRole("status", { name: "Count" }).textContent).toBe("2");
  });

  it("adds one when Add is clicked", () => {
    render(<CounterBoardView counter={new MockCounterStore(2)} />);
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByRole("status", { name: "Count" }).textContent).toBe("3");
  });
});
