import { TooltipProvider } from "@sb/webapp-core/components/ui/tooltip";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { MemoryRouter } from "react-router-dom";

import { resizeObservers, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { mockSeries } from "../../../tests/mocks/lightweightCharts";
import type { ChartCandlePoint } from "../../types";
import * as pages from "../stories/stockSnapshotFixtures";

import { StockSnapshot } from "./StockSnapshot";
import { TrendCharts } from "./TrendPanel";
import type { Figure, Trend, TrendQuarter } from "./types";

jest.mock("lightweight-charts", () => jest.requireActual("../../../tests/mocks/lightweightCharts"));
jest.mock("@sb/webapp-core/hooks/useTheme", () => ({ useTheme: () => ({ theme: "light" }) }));

beforeAll(stubBrowserLayout);
beforeEach(() => window.localStorage.clear());
afterEach(() => {
  jest.useRealTimers();
  jest.restoreAllMocks();
});

type Page = Omit<ComponentProps<typeof StockSnapshot>, "onTicker" | "onDate" | "onRetry">;

function open(page: Page, width: number) {
  // jsdom has no layout, so the content area's width is given.
  jest.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ width, height: 500 } as DOMRect);
  const onRetry = jest.fn();
  const view = render(
    <MemoryRouter>
      <StockSnapshot {...page} chartAccountSettings={false} onTicker={jest.fn()} onDate={jest.fn()} onRetry={onRetry} />
    </MemoryRouter>,
  );
  return { ...view, onRetry };
}

/** Each row of a panel's table as its label and figures. */
const table = (name: string) =>
  within(screen.getByRole("table", { name }))
    .getAllByRole("rowheader")
    .map((label) => [label.textContent, ...within(label.closest("tr")!).queryAllByRole("cell").map((cell) => cell.textContent)]);

test("a loss-making company shows Loss for each ratio on negative earnings", () => {
  open(pages.lossMaking, 1120);
  expect(table("Valuation")).toEqual([
    ["P/E", "Loss", "14.2"],
    ["P/S", "2.7", "0.9"],
    ["P/B", "3.8", "1.8"],
    ["EV/EBIT", "Loss", "12.6"],
    ["EV/EBITDA", "Loss", "8.3"],
  ]);
});

test("with more cash than market value and debt, the EV ratios are dashes and P/E is still Loss", () => {
  open(pages.negativeEv, 1120);
  expect(table("Valuation").map(([label, stock]) => [label, stock])).toEqual([
    ["P/E", "Loss"],
    ["P/S", "2.7"],
    ["P/B", "3.8"],
    ["EV/EBIT", "—"],
    ["EV/EBITDA", "—"],
  ]);
});

test("the first build has one missing cell for the whole Industry column", () => {
  open(pages.firstBuildPage, 1120);
  expect(table("Profitability")).toEqual([
    ["Gross margin, 12 months", "44.9%", "Not yet available"],
    ["Net margin, 12 months", "17.6%"],
    ["Return on equity", "23.3%"],
    ["Return on invested capital", "17.8%"],
  ]);
});

test("restated figures are unknown on an earlier date and shown on the latest session", () => {
  const { unmount } = open(pages.earlierDate, 1120);
  expect(table("Profitability").map((row) => row[1])).toEqual(["—", "—", "—", "—"]);
  expect(table("Financial strength")[0]).toEqual(["Liabilities to equity", "—"]);
  unmount();

  open(pages.firstBuildPage, 1120);
  expect(table("Financial strength")[0]).toEqual(["Liabilities to equity", "1.18"]);
});

const closingPanels = () =>
  ["Financial strength", "Growth", "Ownership"].map((name) => screen.queryByRole("button", { name })?.getAttribute("aria-expanded") ?? null);

test("below 1000 px the last three panels start closed with their first figure", () => {
  open(pages.fullData, 999);
  expect(closingPanels()).toEqual(["false", "false", "false"]);
  expect(["Financial strength", "Growth", "Ownership"].map((name) => screen.queryByRole("table", { name }))).toEqual([null, null, null]);
  const header = (name: string) => screen.getByRole("region", { name }).textContent;
  expect(header("Financial strength")).toBe("Financial strengthRestatedLiabilities to equity1.18");
  expect(header("Growth")).toBe("GrowthSales, 1 year+14.9%");
  expect(header("Ownership")).toBe("OwnershipInstitutions2,841");
});

test("a panel left open is open on the next visit, and the others stay closed", () => {
  const { unmount } = open(pages.fullData, 660);
  fireEvent.click(screen.getByRole("button", { name: "Growth" }));
  unmount();

  open(pages.fullData, 660);
  expect(closingPanels()).toEqual(["false", "true", "false"]);
  expect(table("Growth")[0]).toEqual(["Sales", "+16.0%", "+14.9%", "+10.3%"]);
});

test("from 1000 px every panel is open and none can be closed", () => {
  open(pages.fullData, 1000);
  expect(closingPanels()).toEqual([null, null, null]);
  expect(screen.getByRole("table", { name: "Ownership" }).textContent).toBe("Institutions holding2,841Change on the quarter before+1.3%");
});

test("one failed panel says so and retries itself; the others keep their figures", () => {
  const { onRetry } = open(pages.onePanelFailed, 1120);
  const valuation = within(screen.getByRole("region", { name: "Valuation" }));
  expect(valuation.queryByRole("table")).toBeNull();
  fireEvent.click(valuation.getByRole("button", { name: "Try again" }));
  expect(onRetry.mock.calls).toEqual([["valuation"]]);
  expect(table("Ratings (0 to 100)")[0]).toEqual(["Relative strength", "84"]);
});

test("on a phone Expand is an icon that keeps its name", () => {
  const { unmount } = open(pages.fullData, 343);
  expect(screen.getByRole("button", { name: "Expand" }).textContent).toBe("");
  unmount();

  open(pages.fullData, 736);
  expect(screen.getByRole("button", { name: "Expand" }).textContent).toBe("Expand");
});

test("the first and latest dates take one period's width each, so they sit under their own points", () => {
  open(pages.fullData, 1120);
  const margins = within(screen.getByRole("figure", { name: "Margins (%)" }));
  // Eight quarters: 100% / 8.
  expect(margins.getAllByText(/^\w{3} '?\d{2,4}$/).map((date) => date.style.width)).toEqual(["12.5%", "12.5%"]);
});

const region = (name: string) => screen.getByRole("region", { name });
const buttons = (name: string) => within(region(name)).queryAllByRole("button").map((button) => button.textContent);
const NOT_KNOWN = "This figure is not known for this stock on this date.";
const NO_FIGURE_YET = "SigmaRail cannot show this figure for any stock yet.";

test("in a closed header only the panel and Restated can be tapped; a dash explains itself once open", () => {
  open(pages.shortHistory, 736);
  expect(region("Growth").textContent).toBe("GrowthSales, 1 year—");
  expect(buttons("Growth")).toEqual(["Growth"]);
  expect(buttons("Financial strength")).toEqual(["Financial strength", "Restated"]);

  fireEvent.click(screen.getByRole("button", { name: "Growth" }));
  fireEvent.click(within(region("Growth")).getAllByRole("button", { name: "—" })[0]);
  expect(screen.getByRole("tooltip").textContent).toBe(NOT_KNOWN);
});

test("below 480 px a closed header leaves out Restated, and the open panel shows it", () => {
  open(pages.fullData, 343);
  expect(region("Financial strength").textContent).toBe("Financial strengthLiabilities to equity1.18");
  fireEvent.click(screen.getByRole("button", { name: "Financial strength" }));
  expect(buttons("Financial strength")).toEqual(["Financial strength", "Restated"]);
});

test("a tap anywhere on a row opens its figure's explanation, and a tap on the explanation closes it", () => {
  open(pages.lossMaking, 1120);
  const loss = "The company made a loss over the 12 months this ratio covers, so it does not show how cheap or expensive the stock is.";
  fireEvent.click(screen.getByRole("rowheader", { name: "P/E" }));
  expect(screen.getByRole("tooltip").textContent).toBe(loss);
  // Radix repeats the text for screen readers inside the bubble, so the bubble is the first match.
  fireEvent.click(screen.getAllByText(loss)[0]);
  expect(screen.queryByRole("tooltip")).toBeNull();

  fireEvent.click(screen.getByRole("cell", { name: "14.2" }));
  expect(screen.getByRole("tooltip").textContent).toBe(loss);
});

test("a row without an explanation opens none, and one row's explanation replaces another's", () => {
  open(pages.firstBuildPage, 1120);
  const strength = within(screen.getByRole("table", { name: "Financial strength" }));
  fireEvent.click(strength.getByRole("rowheader", { name: "Liabilities to equity" }));
  expect(screen.queryByRole("tooltip")).toBeNull();

  const profitability = within(screen.getByRole("table", { name: "Profitability" }));
  fireEvent.click(profitability.getByRole("rowheader", { name: "Net margin, 12 months" }));
  expect(screen.getAllByRole("tooltip").map((tip) => tip.textContent)).toEqual([NO_FIGURE_YET]);
});

test("a company with no annual figures says so in one sentence, without charts", () => {
  open(pages.shortHistory, 736);
  const trend = within(region("Sales, earnings and margins"));
  expect(trend.getAllByRole("figure")).toHaveLength(3);
  fireEvent.click(trend.getByRole("button", { name: "Annual" }));
  expect(trend.queryAllByRole("figure")).toEqual([]);
  expect(region("Sales, earnings and margins").textContent).toBe(
    "Sales, earnings and marginsAnnualQuarterlySigmaRail has no annual figures for HLBX on this date.",
  );
});

const charts = (trend: Trend) =>
  render(
    <TooltipProvider>
      <TrendCharts trend={trend} view="quarterly" ticker="HLBX" wide />
    </TooltipProvider>,
  );

test("a company with no quarterly figures says so in one sentence", () => {
  const { container } = charts({ quarterly: { state: "unknown" }, annual: { state: "unknown" } });
  expect(container.textContent).toBe("SigmaRail has no quarterly figures for HLBX on this date.");
});

test("a quarter known between two unknown ones always shows its dot", () => {
  const margins = [null, 0.4, null, 0.41, 0.42];
  const periods = margins.map(
    (grossMargin, index): TrendQuarter => ({ periodEnd: `2025-0${index + 1}-28`, filed: "2026-01-02", salesUsd: 1e9, epsUsd: 1, grossMargin, netMargin: null }),
  );
  charts({ quarterly: { state: "known", periods }, annual: { state: "unknown" } });
  // The lone second quarter and the latest one; the fourth is on a line, so its dot waits for hover.
  expect(screen.getAllByTestId("dot-grossMargin").map((dot) => !dot.classList.contains("hidden"))).toEqual([true, false, true]);
});

test("a bar's detail gives its period, its filing date and its figure", () => {
  open(pages.lossMaking, 1120);
  const bars = () => within(screen.getByRole("figure", { name: "Sales ($)" })).getAllByRole("button");
  fireEvent.click(bars()[7]);
  expect(screen.getByRole("tooltip").textContent).toBe("Quarter ending 30 Sep 2026, filed 5 Nov 2026. Sales $1.6B.");
  fireEvent.click(screen.getByRole("button", { name: "Annual" }));
  expect(bars()[3]).toHaveAccessibleName("Fiscal year ending 31 Dec 2025, filed 19 Feb 2026. Sales $5.4B.");
});

test("the loss-making story's latest quarter has sales growth to show", () => {
  open(pages.lossMaking, 1120);
  expect(table("Growth")[0]).toEqual(["Sales", "+5.4%", "−3.9%", "—"]);
});

test("a stock with 108 sessions has dashes for figures over a longer time, never zero", () => {
  open(pages.shortHistory, 1120);
  const facts = Object.fromEntries(table("Key facts"));
  expect([facts["52-week high"], facts["52-week low"], facts["Below 52-week high"], facts["200-day average"]]).toEqual(["—", "—", "—", "—"]);
  expect(facts["Market cap"]).toBe("$4.2B");
  expect(table("Returns").slice(3).map((row) => row[1])).toEqual(["—", "—"]);
  expect(table("Valuation").map((row) => row[1])).toEqual(["—", "—", "Not yet available", "Not yet available", "Not yet available"]);
});

test("a loading panel counts no seconds, and from 30 s says it is slow and offers Try again", () => {
  jest.useFakeTimers();
  const { onRetry } = open(pages.loading, 1120);
  const valuation = () => region("Valuation").textContent;
  act(() => jest.advanceTimersByTime(29_000));
  expect(valuation()).toBe("ValuationLoading NGDX…");
  act(() => jest.advanceTimersByTime(1_000));
  expect(valuation()).toBe("ValuationLoading NGDX…This is taking longer than usual.Try again");
  fireEvent.click(within(region("Valuation")).getByRole("button", { name: "Try again" }));
  expect(onRetry.mock.calls).toEqual([["valuation"]]);
});

test("a panel holds a height only while it loads", () => {
  const held = () => region("Sales, earnings and margins").innerHTML.includes("min-h-[360px]");
  const { unmount } = open(pages.loading, 736);
  expect(held()).toBe(true);
  unmount();
  open(pages.fullData, 736);
  expect(held()).toBe(false);
});

test("when the whole page fails there is one message and one Try again", () => {
  const { onRetry } = open(pages.pageFailed, 1120);
  expect(screen.queryAllByRole("region")).toEqual([]);
  expect(screen.getByRole("alert").textContent).toBe("Couldn't load NGDX.Try again");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(onRetry.mock.calls).toEqual([["page"]]);
});

test.each<[string, Page, string]>([
  ["a ticker SigmaRail doesn't have", pages.noSuchTicker, "SigmaRail has no stock with the ticker ZZZZQ. Check the spelling, then try again."],
  ["a date before the first price", pages.noPrices, "HLBX has no prices on or before 1 Jul 2026. Choose a later date."],
])("%s gets one sentence and no panels", (_name, page, sentence) => {
  open(page, 1120);
  expect(screen.getByText(sentence)).toBeInTheDocument();
  expect(screen.queryAllByRole("region")).toEqual([]);
});

/** The page's own header: jsdom also counts each panel's as a banner. */
const pageHeader = () => within(screen.getAllByRole("banner")[0]);

test.each<[string, Page, string]>([
  ["the date asked for has no prices", pages.dateNotLoaded, "SigmaRail has no prices for NGDX on 22 Dec 2026. This is 18 Dec 2026."],
  ["the stock has no recent prices", pages.stoppedTrading, "SigmaRail has no prices for VLTM after 3 Mar 2026."],
])("when %s, one line says so above the figures", (_name, page, sentence) => {
  open(page, 1120);
  expect(screen.getAllByText(/SigmaRail has no prices/).map((line) => line.textContent)).toEqual([sentence]);
  expect(screen.queryByText(/not loaded yet/)).toBeNull();
  expect(table("Ratings (0 to 100)")).toHaveLength(6);
});

test("a stock with no recent prices shows its last session in both places, without restated figures", () => {
  open(pages.stoppedTrading, 1120);
  expect(pageHeader().getByText("3 Mar 2026")).toBeInTheDocument();
  expect(screen.getByLabelText("Date")).toHaveValue("2026-03-03");
  expect(table("Profitability").map((row) => row[1])).toEqual(["—", "—", "—", "—"]);
});

test("when the name and price fail, the page still shows its session and says it isn't the date asked for", () => {
  open({ ...pages.dateNotLoaded, header: { status: "failed", error: null } }, 1120);
  expect(pageHeader().getByText("18 Dec 2026")).toBeInTheDocument();
  expect(screen.getByText("SigmaRail has no prices for NGDX on 22 Dec 2026. This is 18 Dec 2026.")).toBeInTheDocument();
});

test("Ownership says which quarter it counts, only while the panel is open and its count is known", () => {
  const { unmount } = open(pages.fullData, 1120);
  const quarter = () => region("Ownership").querySelector("header")!.textContent;
  expect(quarter()).toBe("OwnershipQuarter ending 30 Sep 2026");
  unmount();

  const closed = open(pages.fullData, 736);
  expect(quarter()).toBe("OwnershipInstitutions2,841");
  closed.unmount();

  const unknown = { status: "ready", data: { institutions: { state: "unknown" }, changeOnQuarter: { state: "unknown" }, quarterEnd: "2026-09-30" } } as const;
  open({ ...pages.fullData, panels: { ...pages.fullData.panels, ownership: unknown } }, 1120);
  expect(quarter()).toBe("Ownership");
});

const NAMES_THEN = "The company's name, sector, industry and exchange may not be the ones it had on this date.";
const RANK_THEN = "This rank may use industries that some stocks didn't have on this date.";

test("on an earlier session the industry line and the industry rank say they may not be that day's", () => {
  const { unmount } = open(pages.earlierDate, 1120);
  for (const [name, text] of [["Technology > Consumer Electronics > NASDAQ", NAMES_THEN], ["Industry group", RANK_THEN]]) {
    const label = screen.getByRole("button", { name });
    expect(label).toHaveClass("underline", "decoration-dotted");
    fireEvent.click(label);
    expect(screen.getAllByRole("tooltip").map((tip) => tip.textContent)).toContain(text);
  }
  unmount();

  open(pages.fullData, 1120);
  expect(screen.getByText("Technology > Consumer Electronics > NASDAQ")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Technology > Consumer Electronics > NASDAQ" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Industry group" })).toBeNull();
});

test("on an earlier session an unknown industry keeps its own dash and explanation", () => {
  const page = pages.earlierDate;
  if (page.header.status !== "ready") throw new Error("the story has no header");
  open({ ...page, header: { status: "ready", data: { ...page.header.data, industry: null } } }, 1120);
  const line = pageHeader();
  expect(line.getAllByRole("button").map((button) => button.textContent)).toEqual(["Technology", "—", "NASDAQ"]);
  fireEvent.click(line.getByRole("button", { name: "—" }));
  expect(screen.getByRole("tooltip").textContent).toBe(NOT_KNOWN);
});

test("a price to sales ratio returned as zero reads <0.1, and an unknown one stays a dash", () => {
  const withSales = (ps: Figure): Page => {
    const valuation = pages.fullData.panels.valuation;
    if (valuation.status !== "ready") throw new Error("the story has no valuation");
    return { ...pages.fullData, panels: { ...pages.fullData.panels, valuation: { status: "ready", data: { ...valuation.data, ps: { stock: ps, industry: { state: "unknown" } } } } } };
  };
  const { unmount } = open(withSales({ state: "known", value: 0 }), 1120);
  expect(table("Valuation")[1]).toEqual(["P/S", "<0.1", "—"]);
  unmount();
  open(withSales({ state: "unknown" }), 1120);
  expect(table("Valuation")[1]).toEqual(["P/S", "—", "—"]);
});

test("while the whole history loads the chart says so, and from 30 s offers Try again", () => {
  jest.useFakeTimers();
  const { onRetry } = open(pages.allLoading, 1120);
  const chart = within(region("NGDX"));
  expect(chart.getByRole("status").textContent).toBe("Loading earlier prices for NGDX…");
  expect(chart.queryByRole("button", { name: "Try again" })).toBeNull();
  act(() => jest.advanceTimersByTime(30_000));
  expect(chart.getByRole("status").textContent).toBe("Loading earlier prices for NGDX…This is taking longer than usual.Try again");
  fireEvent.click(chart.getByRole("button", { name: "Try again" }));
  expect(onRetry.mock.calls).toEqual([["earlierPrices"]]);
  expect(chart.getByTestId("stock-chart-engine")).toBeInTheDocument();
});

test("when the whole history fails the chart keeps its bars and offers Try again", () => {
  const { onRetry } = open(pages.allFailed, 1120);
  const chart = within(region("NGDX"));
  expect(chart.getByRole("alert").textContent).toBe("Couldn't load the earlier prices for NGDX.Try again");
  expect(chart.getByTestId("stock-chart-engine")).toBeInTheDocument();
  fireEvent.click(chart.getByRole("button", { name: "Try again" }));
  expect(onRetry.mock.calls).toEqual([["earlierPrices"]]);
});

test("the page keeps its size observer when it renders again", () => {
  const { container } = open(pages.fullData, 1120);
  const observing = () => resizeObservers.filter(({ elements }) => elements.has(container.querySelector("[data-form]")!));
  const [first, ...others] = observing();
  expect(others).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Annual" }));
  expect(observing()[0]).toBe(first);
});

const TRUE_RANGE =
  "The average of the last 14 sessions' true range, as a percent of the closing price. A session's true range runs from its high to its low and includes any gap from the previous close.";

test("a tap anywhere on the average true range row opens what it means", () => {
  open(pages.fullData, 1120);
  const label = screen.getByRole("button", { name: "Average true range, 14 days" });
  expect(label).toHaveClass("underline", "decoration-dotted");
  const row = label.closest("tr")!;
  expect(within(row).getByRole("cell").textContent).toMatch(/^\d+\.\d%$/);
  for (const target of [label, within(row).getByRole("rowheader"), within(row).getByRole("cell")]) {
    fireEvent.click(target);
    expect(screen.getByRole("tooltip").textContent).toBe(TRUE_RANGE);
    fireEvent.click(screen.getAllByText(TRUE_RANGE)[0]);
    expect(screen.queryByRole("tooltip")).toBeNull();
  }
});

test("only the dashes for an enterprise value below zero have the underline", () => {
  const underlined = (name: string) =>
    within(screen.getByRole("table", { name })).getAllByRole("button", { name: "—" }).map((dash) => dash.classList.contains("underline"));
  const { unmount } = open(pages.negativeEv, 1120);
  expect(underlined("Valuation")).toEqual([true, true]);
  unmount();
  open(pages.shortHistory, 1120);
  expect(underlined("Valuation")).toEqual([false, false]);
});

test.each<[string, Page]>([
  ["full data", pages.fullData],
  ["a loss", pages.lossMaking],
  ["a short history", pages.shortHistory],
])("with %s the averages in Key facts are the chart's", (_name, page) => {
  if (page.prices.status !== "ready" || page.panels.keyFacts.status !== "ready") throw new Error("the story has no figures");
  const last = page.prices.data[page.prices.data.length - 1];
  const facts = page.panels.keyFacts.data;
  const figure = (value: number | null | undefined) => (value == null ? { state: "unknown" } : { state: "known", value });
  expect([facts.average50dUsd, facts.average200dUsd]).toEqual([figure(last.sma50), figure(last.sma200)]);
});

test("the stories' average true range counts a gap from the previous close", () => {
  const bar = (high: number, low: number, close: number) => ({ high, low, close }) as ChartCandlePoint;
  // Thirteen sessions of 2, then one that gaps up from 100 to 109-110: 10. (13 x 2 + 10) / 14 / 110.
  const bars = [...Array.from({ length: 14 }, () => bar(101, 99, 100)), bar(110, 109, 110)];
  expect(pages.averageTrueRange(bars)).toBeCloseTo(36 / 1540, 12);
});

test.each([
  [375, true],
  [999, true],
  [1000, false],
])("at %i px of content, whether every figure row is 32 px tall to tap: %s", (width, tall) => {
  open(pages.fullData, width);
  for (const button of screen.queryAllByRole("button", { expanded: false })) {
    if (button.closest("h2, h3")) fireEvent.click(button);
  }
  const rows = screen.getAllByRole("table").flatMap((figures) => within(figures).getAllByRole("rowheader").map((label) => label.closest("tr")!));
  // Key facts 8, returns 5, ratings 6, valuation 5, profitability 4, financial strength 4, growth 2, ownership 2 (one line when wide).
  expect([rows.length, rows.every((row) => row.classList.contains("h-8")), rows.some((row) => row.classList.contains("h-8"))]).toEqual([36, tall, tall]);
});

test.each([
  // Each row takes 32 px below 1000 px of content: key facts are 8 rows and 8 px of padding, 264 px.
  [999, ["264", "168", "200", "168", "136"]],
  [1000, ["184", "118", "140", "118", "96"]],
])("at %i px of content, a loading panel holds the height of its rows", (width, heights) => {
  open(pages.loading, width);
  const held = ["Key facts", "Returns", "Ratings (0 to 100)", "Valuation", "Profitability"].map(
    (name) => region(name).innerHTML.match(/min-h-\[(\d+)px\]/)?.[1]
  );
  expect(held).toEqual(heights);
});

test.each([
  // Measured in a browser at 375 px: Profitability's labels wrap there, and the charts stand one above the other.
  [343, ["157", "374"]],
  [736, ["136", "360"]],
])("at %i px of content, Profitability and the trend chart load at the height they fill", (width, heights) => {
  open(pages.loading, width);
  const held = ["Profitability", "Sales, earnings and margins"].map((name) => region(name).innerHTML.match(/min-h-\[(\d+)px\]/)?.[1]);
  expect(held).toEqual(heights);
});

test("below 1000 px of content, Financial strength loads at the height its own rows will take", () => {
  const { unmount } = open(pages.fullData, 999);
  // The panel starts closed at this width, and the next page remembers that it was opened.
  fireEvent.click(within(region("Financial strength")).getByRole("button", { name: "Financial strength" }));
  const rows = within(region("Financial strength")).getAllByRole("rowheader").length;
  unmount();
  open(pages.loading, 999);
  // 32 px a row and 8 px of padding. This table has no column names.
  expect(region("Financial strength").innerHTML).toContain(`min-h-[${rows * 32 + 8}px]`);
});

test("the chart isn't drawn again when the page renders again, which would end a drag", () => {
  open(pages.fullData, 1120);
  mockSeries.length = 0;
  fireEvent.click(screen.getByRole("button", { name: "Expand" }));
  expect(mockSeries).toEqual([]);
});

test.each([
  ["", 362, 320],
  // Expanded, the chart takes the window but for its controls (65 px) and 16 px below it.
  ["Expand", 731, 320],
])("a phone turned on its side and back shows the chart at its first height again: %s", (button, upright, onItsSide) => {
  const page = document.documentElement;
  let layout = 812;
  jest.spyOn(page, "clientHeight", "get").mockImplementation(() => layout);
  const inner = window.innerHeight;
  const turn = (innerHeight: number, clientHeight: number) => {
    layout = clientHeight;
    window.innerHeight = innerHeight;
    fireEvent(window, new Event("resize"));
  };
  try {
    window.innerHeight = 812;
    open(pages.fullData, 375);
    jest.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ width: 375, height: 500, top: 0 } as DOMRect);
    if (button) fireEvent.click(screen.getByRole("button", { name: button }));
    const height = () => (screen.getByTestId("stock-chart-engine").lastElementChild!.lastElementChild as HTMLElement).style.height;
    const heights = [height()];
    turn(375, 375);
    heights.push(height());
    // The browser zooms out to fit the chart, still as wide as on its side, and sends no second event.
    turn(969, 812);
    heights.push(height());
    expect(heights).toEqual([`${upright}px`, `${onItsSide}px`, `${upright}px`]);
  } finally {
    window.innerHeight = inner;
  }
});

test.each<[string, () => void]>([
  ["its X", () => fireEvent.click(screen.getByRole("button", { name: "Expand" }))],
  ["Escape", () => fireEvent.keyDown(window, { key: "Escape" })],
])("Expand fits the chart below the page's header, and closing it with %s goes back to where the page was", (_name, close) => {
  jest.spyOn(document.documentElement, "clientHeight", "get").mockReturnValue(812);
  const { container } = open(pages.fullData, 375);
  // The page scrolls inside the app, and one with only the chart on it has less to scroll: the browser moves it up.
  let scrolled = 120;
  container.style.overflowY = "auto";
  Object.defineProperty(container, "scrollTop", {
    get: () => (scrolled = Math.min(scrolled, screen.queryByRole("region", { name: "Returns" }) ? 1666 : 52)),
    set: (to: number) => (scrolled = to),
  });
  // Not scrolled, the expanded panel is 92 px down: headers of 76 px, then the page's 16 px of padding.
  jest
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockImplementation(() => ({ width: 375, height: 500, top: 92 - container.scrollTop }) as DOMRect);

  fireEvent.click(screen.getByRole("button", { name: "Expand" }));
  // 812 px less the 92 above the panel, its controls (65) and the padding below it (16).
  expect((screen.getByTestId("stock-chart-engine").lastElementChild!.lastElementChild as HTMLElement).style.height).toBe("639px");
  expect(container.scrollTop).toBe(0);

  close();
  expect(screen.getByRole("region", { name: "Returns" })).toBeInTheDocument();
  expect(container.scrollTop).toBe(120);
});
