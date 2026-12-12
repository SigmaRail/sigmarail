import { fireEvent, render, screen } from "@testing-library/react";

import { RunIdDetails } from "./RunIdDetails";

describe("RunIdDetails (issue #516)", () => {
  it("keeps the ids behind a plain Details, with no internal names or SQL", () => {
    render(<RunIdDetails runId="run-123" strategyId="strategy-abc" />);
    const details = screen.getByTestId("run-details");
    expect(details.tagName).toBe("DETAILS");
    expect(details.hasAttribute("open")).toBe(false);
    fireEvent.click(screen.getByText("Details"));
    // The one id badge (#1004): the page's word for each thing, the first 8 characters, the full id on hover.
    expect(screen.getByTestId("id-badge-backtest")).toHaveAttribute("title", "Backtest id: run-123");
    expect(screen.getByTestId("id-badge-strategy")).toHaveAttribute("title", "Strategy id: strategy-abc");
    expect(screen.getByTestId("id-badge-strategy")).toHaveTextContent(/^Strategystrategy-abcCopy$/); // a slug shows whole (designer, #1004)
    expect(details.textContent).not.toMatch(/IR Spec|\bSQL\b/i);
    expect(screen.queryByRole("button", { name: /SQL/ })).toBeNull();
  });

  it("shows only the run id when the run names no strategy", () => {
    render(<RunIdDetails runId="run-123" />);
    expect(screen.queryByTestId("id-badge-strategy")).toBeNull();
    expect(screen.getByTestId("id-badge-backtest")).toBeInTheDocument();
  });
});
