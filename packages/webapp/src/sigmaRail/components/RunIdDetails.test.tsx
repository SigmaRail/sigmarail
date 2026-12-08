import { fireEvent, render, screen } from "@testing-library/react";

import { RunIdDetails } from "./RunIdDetails";

describe("RunIdDetails (issue #516)", () => {
  it("keeps the ids behind a plain Details, with no internal names or SQL", () => {
    render(<RunIdDetails runId="run-123" strategyId="strategy-abc" />);
    const details = screen.getByTestId("run-details");
    expect(details.tagName).toBe("DETAILS");
    expect(details.hasAttribute("open")).toBe(false);
    fireEvent.click(screen.getByText("Details"));
    expect(details).toHaveTextContent("Run ID:");
    expect(details).toHaveTextContent("Strategy ID:");
    expect(details.textContent).not.toMatch(/IR Spec|\bSQL\b/i);
    expect(screen.queryByRole("button", { name: /SQL/ })).toBeNull();
  });

  it("shows only the run id when the run names no strategy", () => {
    render(<RunIdDetails runId="run-123" />);
    expect(screen.getByTestId("run-details").textContent).not.toMatch(/Strategy ID/);
  });
});
