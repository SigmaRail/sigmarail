import { render, waitFor } from "@testing-library/react";

import { fetchChartPreferences } from "../../api/preferences";
import { DEFAULTS } from "../../lib/chartSettings";
import type { ChartCandlePoint } from "../../types";
import { StockChartEngine } from "./StockChartEngine";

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

beforeEach(() => {
  mockSeries.length = 0;
  jest.mocked(fetchChartPreferences).mockResolvedValue({
    userId: "u1",
    configured: true,
    settings: {
      ...DEFAULTS,
      "1D": { ...DEFAULTS["1D"], indicators: { ...DEFAULTS["1D"].indicators, epsLine: true, valuationCorridor: true } },
    },
  });
});

const DAYS = ["2026-12-07", "2026-12-08"];

function candles(eps: number | null): ChartCandlePoint[] {
  return DAYS.map(
    (time) =>
      ({ time, open: 40, high: 40, low: 40, close: 40, volume: 1000, eps_trailing_12m: eps }) as ChartCandlePoint,
  );
}

/** The series the valuation toggles draw, by the title each one carries in the legend. */
async function valuationSeries(median: number | null, eps: number | null) {
  render(
    <StockChartEngine
      candles={candles(eps)}
      screenAsOfDate={DAYS[1]!}
      inspectedDate={DAYS[1]!}
      onSelectDate={jest.fn()}
      revealFuture
      historicalMedianPe={median}
      customGrowthRate={10}
    />,
  );
  const find = (title: RegExp) => [...mockSeries].reverse().find((s) => title.test(s.title ?? ""));
  await waitFor(() => expect(find(/^EPS/)).toBeDefined());
  const at = mockSeries.indexOf(find(/^EPS/)!);
  // Drawn in this order: the EPS line, the 15x area, the median-multiple line.
  return mockSeries.slice(at, at + 3).map((s) => ({ title: s.title, values: s.data.map((d) => d.value) }));
}

test.each([
  ["the median multiple is unknown", null, 2],
  ["there is no EPS", 20, null],
  ["EPS is a loss", 20, -1],
  ["EPS is zero", 20, 0],
])("a custom growth rate draws no projection when %s (#1078)", async (_name, median, eps) => {
  const title = median === null ? ["EPS", "15x", ""] : ["EPS (20x)", "15x", "20x"];

  expect(await valuationSeries(median, eps)).toEqual(title.map((t) => ({ title: t, values: [] })));
});

test("a custom growth rate still projects from a known median and EPS", async () => {
  // From the anchor (the inspected, latest day) EPS 2.00: 2 x 15 = 30, 2 x 20 = 40.
  expect(await valuationSeries(20, 2)).toEqual([
    { title: "EPS (20x)", values: [] },
    { title: "15x", values: [30] },
    { title: "20x", values: [40] },
  ]);
});
