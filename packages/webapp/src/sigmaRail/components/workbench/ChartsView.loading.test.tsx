import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchStockIntrospection } from "../../api/screens";
import { ChartsView } from "./ChartsView";

jest.mock("../../api/screens", () => ({ fetchStockIntrospection: jest.fn() }));
jest.mock("./StockChartEngine", () => ({ StockChartEngine: () => null }));
jest.mock("./QuoteHeader", () => ({ QuoteHeader: () => null }));
jest.mock("./StockOverviewPanel", () => ({ StockOverviewPanel: () => null }));
jest.mock("./FundamentalsRail", () => ({ FundamentalsRail: () => null }));
jest.mock("./QuarterlyForecastAccuracyChart", () => ({ QuarterlyForecastAccuracyChart: () => null }));

describe("ChartsView loading (issue #516)", () => {
  it("says in plain words that the chart is loading", async () => {
    jest.mocked(fetchStockIntrospection).mockReturnValue(new Promise(() => undefined));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ChartsView initialTicker="AAPL" initialAsOfDate="2026-12-04" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const pending = await screen.findByTestId("chart-pending");
    expect(pending).toHaveTextContent("Loading the AAPL chart…");
    expect(document.body.textContent).not.toMatch(/ClickHouse|candlestick/);
  });
});
