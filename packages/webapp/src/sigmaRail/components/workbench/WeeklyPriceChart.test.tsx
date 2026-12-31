import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchStockIntrospection } from "../../api/screens";
import type { StockReviewBar } from "../../types";
import { V3TickerQuickLook } from "../strategyV3/V3TickerQuickLook";
import { WeeklyPriceChart } from "./WeeklyPriceChart";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({ ...jest.requireActual("../../api/screens"), fetchStockIntrospection: jest.fn() }));
jest.mock("../../api/stockSummary", () => ({ fetchStockLinks: jest.fn().mockResolvedValue({ names: {}, listing: null }) }));

const bar = (time: string, close: number | null) => ({ time, open: close, high: close, low: close, close, volume: null });

/** Daily bars on the weekdays up to `last`, one for each close, oldest first; `holidays` have no bar. */
function daily(last: string, closes: number[], holidays: string[] = []) {
  const bars: StockReviewBar[] = [];
  const day = new Date(`${last}T00:00:00Z`);
  while (bars.length < closes.length) {
    const time = day.toISOString().slice(0, 10);
    if (day.getUTCDay() % 6 !== 0 && !holidays.includes(time)) {
      bars.unshift(bar(time, closes[closes.length - 1 - bars.length]!));
    }
    day.setUTCDate(day.getUTCDate() - 1);
  }
  return bars;
}

function renderChart(asOfDate: string, candles: StockReviewBar[]) {
  render(<MemoryRouter><WeeklyPriceChart ticker="ZZQ" asOfDate={asOfDate} candles={candles} /></MemoryRouter>);
}
const shown = (label: string) => screen.getByText(label).nextElementSibling!;
const LABELS = ["1W", "1M", "3M", "6M", "YTD", "1Y"];

it("measures a return from the last day with a stored close (#1102)", () => {
  // The five sessions before 2026-12-03 skip 2026-11-27, which has no close, and end at 50.
  const candles = [
    bar("2026-11-25", 50), bar("2026-11-26", 80), bar("2026-11-27", null), bar("2026-11-30", 90),
    bar("2026-12-01", 90), bar("2026-12-02", 90), bar("2026-12-03", 100), bar("2026-12-04", null),
  ];
  renderChart("2026-12-04", candles);
  expect(shown("1W").textContent).toBe("+100.0%");
  // Two priced weeks, 80 then 100: the line starts at the bottom and ends at the top, never at 0.
  expect(screen.getByRole("img", { name: "ZZQ weekly closing prices" }).querySelector("polyline")!.getAttribute("points"))
    .toBe("0.0,170.0 1000.0,20.0");
});

it("shows the same returns as the quick look on the same closes (#1466)", async () => {
  // 253 sessions closing at 100, 101, … 352.
  const candles = daily("2026-12-18", Array.from({ length: 253 }, (_, i) => 100 + i));
  jest.mocked(fetchStockIntrospection).mockResolvedValue({ ticker: "ZZQ", as_of: "2026-12-18", as_of_kpis: {}, chart_series: candles } as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <V3TickerQuickLook ticker="ZZQ" asOf="2026-12-18" tickers={["ZZQ"]} row={null} fields={[]} onStep={jest.fn()} onClose={jest.fn()} />
    </QueryClientProvider>
  );
  const quickLook = within(await screen.findByTestId("v3-quick-look-returns"));
  renderChart("2026-12-18", candles);
  for (const [label, quickLabel, value] of [
    ["1W", "1 week", "+1.4%"], // 352 / 347
    ["1M", "1 month", "+6.3%"], // 352 / 331
    ["3M", "3 months", "+21.8%"], // 352 / 289
    ["6M", "6 months", "+55.8%"], // 352 / 226
    ["1Y", "1 year", "+252.0%"], // 352 / 100
  ] as const) {
    expect([label, shown(label).textContent]).toEqual([label, value]);
    expect([label, quickLook.getByText(quickLabel).nextElementSibling!.textContent]).toEqual([label, value]);
  }
});

it("counts sessions, not calendar days, across a holiday (#1466)", () => {
  // 2026-11-26 has no session, so five sessions before Wednesday 2026-12-02 is 2026-11-24, at 80; a week before is 100.
  renderChart("2026-12-02", daily("2026-12-02", [80, 100, 100, 100, 100, 120], ["2026-11-26"]));
  expect(shown("1W").textContent).toBe("+50.0%");
  expect(screen.getByText("To the close of 2026-12-02")).toBeTruthy();
});

it("counts back from a last close two weeks old and says its date (#1466)", () => {
  renderChart("2026-12-18", daily("2026-12-03", [80, 90, 90, 90, 90, 100]));
  expect(shown("1W").textContent).toBe("+25.0%");
  expect(screen.getByText("To the close of 2026-12-03, the last known close before 2026-12-18")).toBeTruthy();
});

it("shows every return as unknown with no close on or before the date (#1466)", () => {
  renderChart("2026-12-18", [bar("2026-12-17", null), bar("2026-12-21", 100), bar("2026-12-22", 110)]);
  expect(screen.getByText("No known close on or before 2026-12-18")).toBeTruthy();
  expect(screen.getByText("Not enough weekly price history")).toBeTruthy();
  for (const label of LABELS) {
    expect([label, shown(label).textContent]).toEqual([label, "—"]);
    expect(shown(label).className).toContain("text-ink-muted");
  }
});

it.each([["1W", 5], ["1M", 21], ["3M", 63], ["6M", 126], ["1Y", 252]] as const)(
  "shows %s only with more than %i closes (#1466)",
  (label, sessions) => {
    const closes = [100, ...Array.from({ length: sessions }, () => 110)];
    const { unmount } = render(
      <MemoryRouter><WeeklyPriceChart ticker="ZZQ" asOfDate="2026-12-18" candles={daily("2026-12-18", closes.slice(0, -1))} /></MemoryRouter>
    );
    expect(shown(label).textContent).toBe("—");
    unmount();
    renderChart("2026-12-18", daily("2026-12-18", closes));
    expect(shown(label).textContent).toBe("+10.0%");
  }
);

it.each([
  ["a gain", 110, "+10.0%", "text-emerald-500"],
  ["a loss", 90, "−10.0%", "text-rose-500"],
  ["a loss that rounds to zero", 99.99, "0.0%", "text-rose-500"],
  ["an unchanged price", 100, "0.0%", "text-ink-muted"],
])("colours %s by its sign (#1466)", (_, last, text, colour) => {
  renderChart("2026-12-18", daily("2026-12-18", [100, 100, 100, 100, 100, last]));
  expect(shown("1W").textContent).toBe(text);
  expect(shown("1W").className).toContain(colour);
});

it("starts YTD from the last close of the previous year", () => {
  renderChart("2026-12-18", [bar("2025-12-30", 40), bar("2025-12-31", 50), bar("2026-01-02", 55), bar("2026-12-18", 60)]);
  expect(shown("YTD").textContent).toBe("+20.0%");
});

it("shows YTD as unknown when the last close is in an earlier year (#1466)", () => {
  renderChart("2027-01-05", daily("2026-12-30", [80, 90, 90, 90, 90, 100]));
  expect(shown("YTD").textContent).toBe("—");
  expect(shown("YTD").className).toContain("text-ink-muted");
  expect(shown("1W").textContent).toBe("+25.0%");
});
