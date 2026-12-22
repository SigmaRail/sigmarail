import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { resizeAll, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { mockTimeScale } from "../../../tests/mocks/lightweightCharts";
import { fetchChartPreferences, saveChartPreferences } from "../../api/preferences";
import { DEFAULTS } from "../../lib/chartSettings";
import type { ChartCandlePoint } from "../../types";

import { StockChartEngine } from "./StockChartEngine";

jest.mock("lightweight-charts", () => jest.requireActual("../../../tests/mocks/lightweightCharts"));
jest.mock("../../api/preferences", () => ({
  fetchChartPreferences: jest.fn(),
  saveChartPreferences: jest.fn().mockResolvedValue(undefined),
}));
jest.mock("@sb/webapp-core/hooks/useTheme", () => ({ useTheme: () => ({ theme: "light" }) }));

beforeEach(stubBrowserLayout);
afterEach(() => jest.restoreAllMocks());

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

/** How often the chart fits the chosen range again as it takes each size. */
async function refits(props: Partial<Parameters<typeof StockChartEngine>[0]>, sizes: [number, number][]) {
  render(chart(props));
  await settled();
  return sizes.map(([width, height]) => {
    mockTimeScale.setVisibleLogicalRange.mockClear();
    act(() => resizeAll(width, height));
    return mockTimeScale.setVisibleLogicalRange.mock.calls.length;
  });
}

test("a framed chart shows the whole range again when its width changes, not its height", async () => {
  expect(await refits({ frame: FRAME }, [[700, 340], [500, 340], [500, 400], [900, 400]])).toEqual([1, 1, 0, 1]);
});

test("the chart on the other pages keeps the reader's place when its width changes", async () => {
  expect(await refits({}, [[700, 340], [500, 340], [900, 400]])).toEqual([0, 0, 0]);
});

test("a fraction of a pixel in a framed chart's width doesn't fit the range again", async () => {
  jest.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(700);
  expect(await refits({ frame: FRAME }, [[700.4, 340], [699.6, 340], [701.2, 340]])).toEqual([0, 0, 1]);
});

test("a framed chart keeps the range the reader picked when its width changes", async () => {
  window.HTMLElement.prototype.hasPointerCapture = jest.fn();
  window.HTMLElement.prototype.scrollIntoView = jest.fn();
  // One bar a year, 2019 to 2026. The last is bar 7, and the chart leaves 5 bars of room after it.
  const yearly = Array.from({ length: 8 }, (_, at) => ({ ...candles[0], time: `${2019 + at}-12-08` }));
  render(chart({ frame: FRAME, candles: yearly }));
  await settled();
  const shown = (width: number) => {
    mockTimeScale.setVisibleLogicalRange.mockClear();
    act(() => resizeAll(width, 340));
    return mockTimeScale.setVisibleLogicalRange.mock.calls;
  };
  // 5 years of 365 days back from 8 Dec 2026 is 9 Dec 2021, so the first bar is 2022's.
  expect(shown(700)).toEqual([[{ from: 3, to: 12 }]]);

  fireEvent.keyDown(screen.getByRole("combobox", { name: "Chart range" }), { key: "Enter" });
  fireEvent.keyDown(screen.getByRole("option", { name: "1Y" }), { key: "Enter" });
  await settled();
  expect(screen.getByRole("combobox", { name: "Chart range" })).toHaveTextContent("1Y");
  expect(shown(500)).toEqual([[{ from: 6, to: 12 }]]);
});
