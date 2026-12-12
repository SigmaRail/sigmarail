import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";

import { authenticatedFetch } from "../../api/authenticatedFetch";
import { fetchChartPreferences } from "../../api/preferences";
import { DEFAULTS } from "../../lib/chartSettings";
import { setActiveTenantId } from "../../lib/tenantRequest";
import { MembershipPriceChart } from "./MembershipPriceChart";

type Series = { title?: string; data: Array<{ time: string; value: number }> };
const mockSeries: Series[] = [];

jest.mock("lightweight-charts", () => {
  const timeScale = {
    fitContent: jest.fn(),
    setVisibleRange: jest.fn(),
    setVisibleLogicalRange: jest.fn(),
    subscribeVisibleLogicalRangeChange: jest.fn(),
    subscribeVisibleTimeRangeChange: jest.fn(),
  };
  const pane = { setStretchFactor: jest.fn(), getHeight: () => 100, getStretchFactor: () => 1, getHTMLElement: () => null };
  return {
    createChart: () => ({
      addSeries: (_type: unknown, options: { title?: string }) => {
        const series: Series = { title: options.title, data: [] };
        mockSeries.push(series);
        return { setData: (data: Series["data"]) => (series.data = data), createPriceLine: jest.fn() };
      },
      addPane: jest.fn(),
      panes: () => [pane, pane, pane, pane],
      priceScale: () => ({ applyOptions: jest.fn() }),
      timeScale: () => timeScale,
      subscribeCrosshairMove: jest.fn(),
      subscribeClick: jest.fn(),
      applyOptions: jest.fn(),
      remove: jest.fn(),
    }),
    createSeriesMarkers: jest.fn(),
    ColorType: {},
    CrosshairMode: {},
    PriceScaleMode: {},
  };
});
// The network: the candles request and the backend's GraphQL core query.
jest.mock("../../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
jest.mock("../../api/preferences", () => ({
  fetchChartPreferences: jest.fn(),
  saveChartPreferences: jest.fn().mockResolvedValue(undefined),
}));
jest.mock("@sb/webapp-core/hooks/useTheme", () => ({ useTheme: () => ({ theme: "light" }) }));

beforeAll(() => {
  window.matchMedia = jest.fn().mockReturnValue({
    matches: false,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  });
  window.ResizeObserver = class {
    observe = jest.fn();
    unobserve = jest.fn();
    disconnect = jest.fn();
  };
});

const DAYS = ["2026-12-07", "2026-12-08", "2026-12-09"];

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  mockSeries.length = 0;
  setActiveTenantId("tenant-1");
  jest.mocked(fetchChartPreferences).mockResolvedValue({
    userId: "u1",
    configured: true,
    settings: {
      ...DEFAULTS,
      "1D": {
        ...DEFAULTS["1D"],
        indicators: { ...DEFAULTS["1D"].indicators, ema10: true, ema21: true, sma50: true, sma200: true },
      },
    },
  });
  jest.mocked(authenticatedFetch).mockImplementation(async (input) => {
    const url = String(input);
    if (url.startsWith("/api/backtests/candles")) {
      return json({
        ticker: "NVDA",
        candles: DAYS.map((date) => ({ date, open: 180, high: 182, low: 179, close: 181, volume: 1000, closeadj: 181 })),
      });
    }
    if (url === "/api/graphql/") {
      // The stored columns: a missing ema21d on the first day, and no stored row at all on the last.
      return json({
        data: {
          sigmarailCoreQuery: {
            columns: ["date", "sma10d", "ema21d", "sma50d", "sma200d"],
            rows: [
              { date: "2026-12-07", sma10d: 180.4449, ema21d: null, sma50d: 175.005, sma200d: 150.1 },
              { date: "2026-12-08", sma10d: 180.8361, ema21d: 178.2219, sma50d: 175.3349, sma200d: 150.2 },
            ],
          },
        },
      });
    }
    throw new Error(`unexpected request ${url}`);
  });
});

test("the daily view draws the stored moving averages, rounded as the chart page draws them (#1088)", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MembershipPriceChart
        ticker="NVDA"
        summary={{ dates: DAYS, member_counts: [3, 3, 3] } as never}
        window={{ from: "2026-12-07", to: "2026-12-09" }}
      />
    </QueryClientProvider>,
  );
  const line = (title: string) => [...mockSeries].reverse().find((s) => s.title === title);
  await waitFor(() => expect(line("10D")?.data.length).toBeGreaterThan(0));

  // Each line carries only the days with a stored value; the 9th has none, so nothing is drawn there.
  expect(line("10D")!.data).toEqual([
    { time: "2026-12-07", value: 180.44 },
    { time: "2026-12-08", value: 180.84 },
  ]);
  expect(line("21D")!.data).toEqual([{ time: "2026-12-08", value: 178.22 }]);
  expect(line("50D")!.data).toEqual([
    // 175.005 is stored just below the half cent, so the chart page shows 175.00.
    { time: "2026-12-07", value: 175 },
    { time: "2026-12-08", value: 175.33 },
  ]);
  expect(line("200D")!.data).toEqual([
    { time: "2026-12-07", value: 150.1 },
    { time: "2026-12-08", value: 150.2 },
  ]);

  // One query for the stored columns of the ticker over the loaded dates (window plus 400 days back).
  const call = jest.mocked(authenticatedFetch).mock.calls.find(([url]) => url === "/api/graphql/")!;
  const { variables } = JSON.parse(String(call[1]!.body));
  expect(variables.tenantId).toBe("tenant-1");
  const body = variables.query;
  expect(body.dataset_id).toBe("sigmarail.core.screener_price_tech_daily");
  expect(body.select.map((field: { alias: string }) => field.alias)).toEqual(["date", "sma10d", "ema21d", "sma50d", "sma200d"]);
  expect(body.where).toEqual({ op: "eq", field_id: "sigmarail.field.screener_price_tech_daily.ticker.ticker", value: "NVDA" });
  expect([body.start_date, body.end_date]).toEqual(["2025-11-02", "2026-12-09"]);
});
