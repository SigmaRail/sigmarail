import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { fetchChartPreferences, saveChartPreferences } from "../../api/preferences";
import { DEFAULTS } from "../../lib/chartSettings";
import type { ChartCandlePoint } from "../../types";

import { StockChartEngine } from "./StockChartEngine";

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
      addSeries: () => ({ setData: jest.fn(), createPriceLine: jest.fn() }),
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

const saved = {
  ...DEFAULTS,
  "1D": { ...DEFAULTS["1D"], range: "6Y" as const, indicators: { ...DEFAULTS["1D"].indicators, ema10: false, forecast: true } },
};
beforeEach(() => {
  jest.clearAllMocks();
  jest.mocked(fetchChartPreferences).mockResolvedValue({ userId: "u1", configured: true, settings: saved });
});

const DAY = "2026-12-08";
const candles = [{ time: DAY, open: 40, high: 41, low: 39, close: 40, volume: 1000, eps_trailing_12m: 2 } as ChartCandlePoint];
const chart = (props: Partial<Parameters<typeof StockChartEngine>[0]>) => (
  <StockChartEngine candles={candles} screenAsOfDate={DAY} inspectedDate={DAY} onSelectDate={jest.fn()} revealFuture={false} {...props} />
);
const FRAME = { height: 340, action: <button type="button">Expand</button> };
const settled = () => act(async () => {});

test("the chart reads the account's settings unless the page says not to", async () => {
  const { unmount } = render(chart({}));
  await settled();
  expect(fetchChartPreferences).toHaveBeenCalledTimes(1);
  unmount();
  jest.clearAllMocks();

  render(chart({ accountSettings: false, frame: FRAME }));
  fireEvent.click(screen.getByRole("button", { name: "1W" }));
  await settled();
  expect(screen.getByRole("button", { name: "1W" })).toHaveAttribute("aria-pressed", "true");
  expect([jest.mocked(fetchChartPreferences).mock.calls, jest.mocked(saveChartPreferences).mock.calls]).toEqual([[], []]);
});

test("a framed chart has only the bar size, range, indicators and the page's own button", async () => {
  render(chart({ frame: FRAME }));
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Chart range" })).toHaveTextContent("5Y"));
  expect(screen.getAllByRole("button").map((button) => button.textContent?.replace(/\d+$/, ""))).toEqual(["1D", "1W", "Indicators", "Expand"]);
  expect(screen.queryByLabelText("Chart height")).toBeNull();
});

test("a change in a framed chart keeps the account's settings that it doesn't show", async () => {
  render(chart({ frame: FRAME }));
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Chart range" })).toHaveTextContent("5Y"));
  fireEvent.click(screen.getByRole("button", { name: /^Indicators/ }));
  expect(screen.queryByRole("button", { name: /forecast/i })).toBeNull();
  jest.mocked(saveChartPreferences).mockClear();
  fireEvent.click(screen.getByRole("button", { name: /10.*EMA|EMA.*10/i }));
  await waitFor(() => expect(saveChartPreferences).toHaveBeenCalled());
  const daily = jest.mocked(saveChartPreferences).mock.lastCall![0]["1D"];
  expect([daily.range, daily.indicators.ema10, daily.indicators.forecast]).toEqual(["6Y", true, true]);
});

test("the chart on the other pages keeps its own controls", async () => {
  render(chart({}));
  await settled();
  expect(screen.getByLabelText("Chart height")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "LIN" })).toBeInTheDocument();
});
