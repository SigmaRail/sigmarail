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
  it("shows no count, not 0 / 0 runs, before the list answers; the list says it is loading (#874, #1000)", () => {
    render(<RunFilterBar filters={INITIAL_RUN_FILTERS} onChange={() => undefined} runs={[]} filteredCount={0} loading />);
    expect(screen.queryByText(/Loading/)).toBeNull();
    expect(screen.queryByText(/\d+ \/ \d+ runs/)).toBeNull();
    expect(screen.queryByText(/0 \/ 0 runs/)).toBeNull();
  });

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

  it("keeps every strategy seen as a choice when the list narrows", () => {
    const props = { filters: INITIAL_RUN_FILTERS, onChange: () => undefined, filteredCount: 1 };
    const { rerender } = render(
      <RunFilterBar
        {...props}
        runs={[
          { run_id: "r-1", ir_id: "ir-1", spec_title: "Breakout v2" },
          { run_id: "r-2", ir_id: "ir-2", spec_title: "Pullback" },
        ]}
      />,
    );
    expect(screen.getByText("All strategies (2)")).toBeInTheDocument();
    rerender(<RunFilterBar {...props} runs={[{ run_id: "r-1", ir_id: "ir-1", spec_title: "Breakout v2" }]} />);
    expect(screen.getByText("All strategies (2)")).toBeInTheDocument();
  });
});
