import { render, screen } from "@testing-library/react";

import { INITIAL_RUN_FILTERS, RunFilterBar } from "./RunFilterBar";

beforeAll(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: false,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
});

describe("Backtests filters (#553)", () => {
  it("names filters by what they do and keeps Strategy outside the folded filters", () => {
    render(
      <RunFilterBar
        filters={INITIAL_RUN_FILTERS}
        onChange={() => undefined}
        runs={[{ run_id: "r-1", ir_id: "ir-1", spec_title: "Breakout v2" }]}
        filteredCount={1}
      />,
    );
    expect(screen.getByText("Only runs that placed orders")).toBeInTheDocument();
    expect(screen.getByText("Sharpe at least")).toBeInTheDocument();
    expect(screen.getByText("Worst drawdown at most")).toBeInTheDocument();
    expect(screen.queryByText(/Min Sharpe|Active trades only/)).toBeNull();

    const strategy = screen.getByText("Strategy");
    expect(strategy.closest("details")).toBeNull();
    expect(screen.getByText("Sharpe at least").closest("details")).not.toBeNull();
  });
});
