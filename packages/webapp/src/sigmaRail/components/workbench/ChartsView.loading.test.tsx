import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchStockIntrospection } from "../../api/screens";
import { ChartsView } from "./ChartsView";
import { StockOverviewPanel } from "./StockOverviewPanel";

jest.mock("../../api/screens", () => ({ fetchStockIntrospection: jest.fn() }));
jest.mock("./StockChartEngine", () => ({ StockChartEngine: () => null }));
jest.mock("./QuoteHeader", () => ({ QuoteHeader: () => null }));
jest.mock("./StockOverviewPanel", () => ({ StockOverviewPanel: jest.fn(() => null) }));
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

describe("ChartsView calls (#546)", () => {
  it("starts the details call alongside the chart call, not after it", async () => {
    jest.mocked(fetchStockIntrospection).mockReset().mockReturnValue(new Promise(() => undefined));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ChartsView initialTicker="AAPL" initialAsOfDate="2026-12-04" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByTestId("chart-pending");
    // The chart call never resolves here, yet both calls have been made.
    expect(jest.mocked(fetchStockIntrospection).mock.calls).toEqual(
      expect.arrayContaining([
        ["AAPL", "2026-12-04", 2500, 10000, false],
        ["AAPL", "2026-12-04", 10, 10, true],
      ]),
    );
  });

  it("merges the details over the chart whichever arrives first", async () => {
    let resolveChart: (value: unknown) => void = () => undefined;
    const chart = { ticker: "AAPL", chart_series: [{ date: "2026-12-04" }], as_of_kpis: { close: 1 }, industry_peers: [] };
    const details = { as_of_kpis: { pe: 30 }, industry_peers: [{ ticker: "MSFT" }] };
    jest.mocked(fetchStockIntrospection).mockReset().mockImplementation((_t, _d, _h, _f, includeDossier) =>
      includeDossier ? Promise.resolve(details as never) : (new Promise((r) => { resolveChart = r; }) as never),
    );
    const panel = jest.mocked(StockOverviewPanel);
    panel.mockClear();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ChartsView initialTicker="AAPL" initialAsOfDate="2026-12-04" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByTestId("chart-pending");
    await act(async () => resolveChart(chart));
    await waitFor(() => {
      const data = panel.mock.calls.at(-1)?.[0]?.data as Record<string, unknown> | undefined;
      expect(data?.industry_peers).toEqual([{ ticker: "MSFT" }]);
      expect(data?.as_of_kpis).toEqual({ close: 1, pe: 30 });
    });
  });
});
