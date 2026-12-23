import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { ApiError } from "../api/httpErrors";
import { ClosedTradesTable } from "./ClosedTradesTable";
import { MonthlyReturnsHeatmap } from "./MonthlyReturnsHeatmap";
import { TradeAnalyticsPanel } from "./TradeAnalyticsPanel";

const TIMEOUT = new ApiError("Gateway Timeout", 504, null);

describe("the run report's panels in the shared states (#1000 step 5)", () => {
  it("a failed monthly returns load says so with Try again, not that the data is unavailable", () => {
    const onRetry = jest.fn();
    render(<MonthlyReturnsHeatmap data={undefined} status={{ kind: "failed", what: "the monthly returns", error: TIMEOUT, onRetry }} />);
    const failed = screen.getByTestId("monthly-returns-state");
    expect(failed).toHaveTextContent(/^Couldn't load the monthly returns\. The server took too long to answer\.Try again$/);
    expect(screen.queryByText(/unavailable/)).toBeNull();
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("says it is loading the trade analytics", () => {
    render(<TradeAnalyticsPanel data={undefined} status={{ kind: "loading", what: "the trade analytics" }} />);
    expect(screen.getByTestId("trade-analytics-state")).toHaveTextContent(/^Loading the trade analytics…$/);
  });

  it("a failed trade log says so with Try again, never an empty space", () => {
    render(
      <MemoryRouter>
        <ClosedTradesTable trades={[]} status={{ kind: "failed", what: "the trade log", error: TIMEOUT, onRetry: jest.fn() }} />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("trade-log-state")).toHaveTextContent(
      /^Couldn't load the trade log\. The server took too long to answer\.Try again$/,
    );
  });
});
