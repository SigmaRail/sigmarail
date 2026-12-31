import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import { resizeAll, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { mockChartOptions, mockSeries, mockTimeScale } from "../../../tests/mocks/lightweightCharts";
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
  fireEvent.click(screen.getByRole("button", { name: /^50 SMA/ }));
  await waitFor(() => expect(saveChartPreferences).toHaveBeenCalled());
  const daily = jest.mocked(saveChartPreferences).mock.lastCall![0]["1D"];
  expect([daily.range, daily.indicators.sma50, daily.indicators.forecast]).toEqual(["6Y", !saved["1D"].indicators.sma50, true]);
});

test("the chart on the other pages keeps its own controls", async () => {
  render(chart({}));
  await settled();
  expect(screen.getByLabelText("Chart height")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "LIN" })).toBeInTheDocument();
});

test("a range saved as 5Y on the stock page is 6Y on the other pages, and showing it doesn't save it", async () => {
  jest.mocked(fetchChartPreferences).mockResolvedValue({
    userId: "u1", configured: true, settings: { ...DEFAULTS, "1D": { ...DEFAULTS["1D"], range: "5Y" } },
  });
  // One bar a year, 2019 to 2028: 2026's is the screen's date, and the last two are the forecast.
  const forecast = Array.from({ length: 10 }, (_, at) => ({ ...candles[0], time: `${2019 + at}-12-08`, is_future: at > 7 }));
  render(chart({ candles: forecast, revealFuture: true }));
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Chart range" })).toHaveTextContent("6Y · 4+2"));
  // Four years back from 2026 is bar 3. The last is bar 9, with 5 bars of room after it.
  expect(mockTimeScale.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 3, to: 14 });
  expect(saveChartPreferences).not.toHaveBeenCalled();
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

/** One bar a year, 2019 to 2026: 5 years back starts at bar 3 and 1 year at bar 6. The last is bar 7, with 5 bars of room. */
const yearly = Array.from({ length: 8 }, (_, at) => ({ ...candles[0], time: `${2019 + at}-12-08` }));
const FIVE_YEARS = { from: 3, to: 12 };
const BY_HAND = { from: 4.5, to: 8.25 };
// The same lists and function every time, so rendering again doesn't by itself draw the chart again.
const NONE: never[] = [];
const ignore = () => {};
const page = (props: Partial<Parameters<typeof StockChartEngine>[0]> = {}) =>
  chart({ frame: FRAME, candles: yearly, ticker: "AAA", accountSettings: false, earningsEvents: NONE, quarterlyGrowth: NONE, onSelectDate: ignore, ...props });

/** The library reports each range it draws, whoever set it. */
const drawn = (range: { from: number; to: number }) =>
  act(() => mockTimeScale.subscribeVisibleLogicalRangeChange.mock.lastCall![0](range));
const canvas = () => screen.getByTestId("stock-chart-engine").lastElementChild!.lastElementChild!;
function zoom(range: { from: number; to: number }) {
  fireEvent.wheel(canvas());
  drawn(range);
}
/** The bars are 300 px wide here, and the price axis is to their right. jsdom has no PointerEvent with a position. */
function press(x: number) {
  Object.assign(mockTimeScale, { width: () => 300 });
  fireEvent(canvas(), new MouseEvent("pointerdown", { bubbles: true, clientX: x }));
}
function drag(range: { from: number; to: number }) {
  press(299);
  drawn(range);
}
function dragPriceAxis(range: { from: number; to: number }) {
  press(300);
  drawn(range);
}
/** The range the chart is left with after taking a width. */
function shownAt(width: number) {
  mockTimeScale.setVisibleLogicalRange.mockClear();
  act(() => resizeAll(width, 340));
  return mockTimeScale.setVisibleLogicalRange.mock.lastCall?.[0];
}
const enter = (option: HTMLElement) => fireEvent.keyDown(option, { key: "Enter" });
async function choose(range: string, pick: (option: HTMLElement) => unknown = enter) {
  window.HTMLElement.prototype.hasPointerCapture = jest.fn();
  window.HTMLElement.prototype.scrollIntoView = jest.fn();
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Chart range" }), { key: "Enter" });
  pick(screen.getByRole("option", { name: range }));
  await settled();
}
async function openPage() {
  const view = render(page());
  await settled();
  await choose("5Y");
  return view;
}

test.each([
  ["the wheel", zoom],
  ["a drag", drag],
])("a framed chart keeps a view set by hand with %s through every width change", async (_, setByHand) => {
  await openPage();
  shownAt(700);
  setByHand(BY_HAND);
  const kept = [500, 700, 702].map((width) => {
    const range = shownAt(width);
    // Taking a width first draws the old bar spacing at the new width. Nobody set that view.
    drawn({ from: 1, to: 8.25 });
    return range;
  });
  expect(kept).toEqual([BY_HAND, BY_HAND, BY_HAND]);
});

test("a drag on the price axis leaves a framed chart's dates as they were", async () => {
  await openPage();
  shownAt(700);
  // Wider price labels leave less room for the bars, so the library draws fewer.
  dragPriceAxis({ from: 3.5, to: 12 });
  expect(shownAt(900)).toEqual(FIVE_YEARS);

  drag(BY_HAND);
  dragPriceAxis({ from: 4.75, to: 8.25 });
  expect(shownAt(700)).toEqual(BY_HAND);
});

test("a framed chart nobody moved shows the whole range again, also when it is drawn again", async () => {
  const { rerender } = await openPage();
  // The library reports a range that nobody set by hand.
  drawn({ from: 5, to: 12 });
  expect(shownAt(900)).toEqual(FIVE_YEARS);
  drawn({ from: 5, to: 12 });
  mockTimeScale.setVisibleLogicalRange.mockClear();
  rerender(page({ candles: [...yearly] }));
  expect(mockTimeScale.setVisibleLogicalRange.mock.lastCall).toEqual([FIVE_YEARS]);
});

test.each<[string, (rerender: (page: ReactElement) => void) => unknown]>([
  ["the same range chosen again with Enter", () => choose("5Y")],
  ["the same range chosen again with a mouse", () => choose("5Y", (option) => fireEvent.pointerUp(option))],
  ["the same range chosen again with a click", () => choose("5Y", (option) => fireEvent.click(option))],
  ["another ticker", (rerender) => rerender(page({ ticker: "BBB", candles: [...yearly] }))],
  ["another date", (rerender) => rerender(page({ screenAsOfDate: "2026-12-07" }))],
  ["another bar size and back", () => {
    fireEvent.click(screen.getByRole("button", { name: "1W" }));
    fireEvent.click(screen.getByRole("button", { name: "1D" }));
  }],
])("%s takes a framed chart back to the chosen range", async (_, change) => {
  const { rerender } = await openPage();
  shownAt(700);
  zoom(BY_HAND);
  mockTimeScale.setVisibleLogicalRange.mockClear();
  await change(rerender);
  await settled();
  expect(mockTimeScale.setVisibleLogicalRange.mock.lastCall).toEqual([FIVE_YEARS]);
  expect(shownAt(500)).toEqual(FIVE_YEARS);
});

test("a framed chart doesn't name its ticker, which the page's header does", async () => {
  await openPage();
  expect(screen.queryByTestId("chart-ticker")).toBeNull();
});

describe("the 10-period average is named for what it draws (#1101)", () => {
  // One session a week for eleven weeks, each with its stored 10-day simple average.
  const closes = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 210];
  const weeks = closes.map((close, i) => ({
    ...candles[0],
    time: new Date(Date.UTC(2026, 8, 29 + 7 * i)).toISOString().slice(0, 10),
    close,
    sma10: 500 + i,
  }));
  const drawn = (title: string) => mockSeries.filter((s) => s.title === title).at(-1)?.data.map(({ value }) => value);
  const search = (text: string) => fireEvent.change(screen.getByPlaceholderText("Search indicators..."), { target: { value: text } });
  const names = () => screen.queryAllByRole("button", { name: /^10/ }).map((button) => button.textContent);

  beforeEach(async () => {
    // As an account saved it before the label changed: the setting keeps its key.
    const on = { ...DEFAULTS["1D"].indicators, ema10: true };
    jest.mocked(fetchChartPreferences).mockResolvedValue({
      userId: "u1",
      configured: true,
      settings: { ...DEFAULTS, "1D": { range: "ALL", indicators: on }, "1W": { range: "ALL", indicators: on } },
    });
    mockSeries.length = 0;
    render(chart({ candles: weeks }));
    await settled();
    fireEvent.click(screen.getByRole("button", { name: /^Indicators/ }));
  });

  test("daily: 10 SMA, the stored simple average, found by its own words", () => {
    const row = screen.getByRole("button", { name: /^10 SMA/ });
    expect(row).toHaveTextContent("10-day simple moving average");
    expect(row).toHaveAttribute("aria-pressed", "true");
    expect(drawn("10D")).toEqual([500, 501, 502, 503, 504, 505, 506, 507, 508, 509, 510]);
    expect(document.body.textContent).not.toContain("10 EMA");
    for (const [text, found] of [["SMA", 1], ["simple", 1], ["10 EMA", 0], ["exponential", 0]] as const) {
      search(text);
      expect([text, names()]).toEqual([text, found ? [row.textContent] : []]);
    }
  });

  test("weekly: 10W EMA, the exponential average of the weekly closes", () => {
    fireEvent.click(screen.getByRole("button", { name: "1W" }));
    if (!screen.queryByPlaceholderText("Search indicators...")) fireEvent.click(screen.getByRole("button", { name: /^Indicators/ }));
    const row = screen.getByRole("button", { name: /^10W EMA/ });
    expect(row).toHaveTextContent("10-week exponential moving average");
    // Seeded with the first ten weeks' mean, 55; then 210 x 2/11 + 55 x 9/11. A simple average would be 75.
    expect(drawn("10W")).toEqual([55, 83.18]);
    for (const [text, found] of [["EMA", 1], ["exponential", 1], ["simple", 0]] as const) {
      search(text);
      expect([text, names()]).toEqual([text, found ? [row.textContent] : []]);
    }
  });
});

test("a framed chart draws, lists and counts no 10-day average on daily bars, and keeps the account's choice of it", async () => {
  const on = { ...saved["1D"].indicators, rsLine: false, ema10: true, ema21: false, sma50: true, sma200: false, spxOverlay: false };
  jest.mocked(fetchChartPreferences).mockResolvedValue({
    userId: "u1",
    configured: true,
    settings: { ...saved, "1D": { range: "1Y", indicators: on }, "1W": { range: "2Y", indicators: on } },
  });
  mockSeries.length = 0;
  render(chart({ frame: FRAME }));
  await settled();
  const menu = () => screen.getByRole("button", { name: /^Indicators/ });
  expect(menu()).toHaveTextContent(/^Indicators1$/);
  fireEvent.click(menu());
  expect(screen.queryByRole("button", { name: /^10 (EMA|SMA)/ })).toBeNull();
  expect(mockSeries.map(({ title }) => title)).not.toContain("10D");

  mockSeries.length = 0;
  fireEvent.click(screen.getByRole("button", { name: "1W" }));
  expect(menu()).toHaveTextContent(/^Indicators2$/);
  expect(screen.getByRole("button", { name: /^10W EMA/ })).toBeInTheDocument();
  expect(mockSeries.map(({ title }) => title)).toContain("10W");

  fireEvent.click(screen.getByRole("button", { name: "1D" }));
  fireEvent.click(screen.getByRole("button", { name: "1W" }));
  expect(menu()).toHaveTextContent(/^Indicators2$/);
  await waitFor(() => expect(saveChartPreferences).toHaveBeenCalled());
  expect(jest.mocked(saveChartPreferences).mock.lastCall![0]["1D"].indicators.ema10).toBe(true);
});

test("a framed chart tells the page its range once the account's settings are in, and each time one is chosen", async () => {
  jest.mocked(fetchChartPreferences).mockResolvedValue({
    userId: "u1",
    configured: true,
    settings: { ...saved, "1D": { ...saved["1D"], range: "ALL" }, "1W": { ...saved["1W"], range: "2Y" } },
  });
  const onRange = jest.fn();
  const told = () => onRange.mock.calls.splice(0).map(([range]) => range);
  render(chart({ frame: { ...FRAME, onRange } }));
  expect(told()).toEqual([]);
  await settled();
  expect(told()).toEqual(["ALL"]);
  fireEvent.click(screen.getByRole("button", { name: "1W" }));
  expect(told()).toEqual(["2Y"]);
  await choose("1Y");
  expect(told()).toEqual(["1Y"]);
  await choose("1Y");
  expect(told()).toEqual(["1Y"]);
});

/** Two more years before the same bars, so each bar's place is two later. */
const earlier = ["2017-12-08", "2018-12-08"].map((time) => ({ ...candles[0], time })).concat(yearly);

test("earlier prices leave a view set by hand on the same dates", async () => {
  const { rerender } = await openPage();
  zoom(BY_HAND);
  rerender(page({ candles: earlier }));
  expect(mockTimeScale.setVisibleLogicalRange.mock.lastCall).toEqual([{ from: 6.5, to: 10.25 }]);
  expect(shownAt(500)).toEqual({ from: 6.5, to: 10.25 });
  // Nobody has moved the chart since this choice, so it shows every bar: 10 of them, with 5 of room.
  await choose("ALL");
  expect(shownAt(700)).toEqual({ from: 0, to: 14 });
});

test("a framed chart can draw its bars close enough to show every one of them on a phone", async () => {
  const days = (count: number) => Array.from({ length: count }, (_, at) => ({ ...candles[0], time: new Date(Date.UTC(2000, 0, 1 + at)).toISOString().slice(0, 10) }));
  const closest = async (props: Partial<Parameters<typeof StockChartEngine>[0]>) => {
    const { unmount } = render(chart(props));
    await settled();
    unmount();
    return mockChartOptions.at(-1)?.timeScale?.minBarSpacing;
  };
  // 150 pixels over 7,500 bars and over 1,250 bars; the library's own half pixel is enough for 200.
  expect(await closest({ frame: FRAME, candles: days(7500) })).toBe(0.02);
  expect(await closest({ frame: FRAME, candles: days(1250) })).toBe(0.12);
  expect(await closest({ frame: FRAME, candles: days(200) })).toBe(0.5);
  expect(await closest({ candles: days(1250) })).toBe(0.5);
});

test("the page's notice lies over the chart, and the chart keeps its bars", async () => {
  render(page({ frame: { ...FRAME, notice: <p>Loading earlier prices for AAA…</p> } }));
  await settled();
  const notice = screen.getByText("Loading earlier prices for AAA…");
  expect(notice.closest(".absolute")).toHaveClass("left-2", "top-2");
  expect(canvas()).toBeInTheDocument();
});
