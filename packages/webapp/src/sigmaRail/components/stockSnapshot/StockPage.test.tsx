import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

import { stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { mockSeries } from "../../../tests/mocks/lightweightCharts";
import { authenticatedFetch } from "../../api/authenticatedFetch";
import type { StockBar, StockSummary } from "../../api/stockSummary";
import { DEFAULTS, type ChartRangePreset } from "../../lib/chartSettings";
import { setActiveTenantId } from "../../lib/tenantRequest";

import { StockPage } from "./StockPage";

jest.mock("lightweight-charts", () => jest.requireActual("../../../tests/mocks/lightweightCharts"));
jest.mock("@sb/webapp-core/hooks/useTheme", () => ({ useTheme: () => ({ theme: "light" }) }));
jest.mock("../../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

const bar = (date: string, close: number): StockBar => ({
  date, open: 100, high: 130, low: 90, close, volume: 2_000_000, sma50d: 110, sma200d: null, ema21d: 115, spyClose: 600,
});
const EARLIER = [bar("2009-01-05", 30), bar("2009-01-06", 33)];
const BARS = [bar("2026-12-18", 108), bar("2026-12-21", 120)];

/** Every figure differs from the others, so a mix-up shows. */
const SUMMARY: StockSummary = {
  ticker: "ABCD",
  asOfDate: "2026-12-21",
  requestedAsOfDate: null,
  latestAvailableDate: "2026-12-21",
  latestLoadedDate: "2026-12-21",
  availabilityStatus: "latest_available",
  hasEarlierBars: true,
  names: { companyName: "Abcd Corp", exchange: "NASDAQ", sector: "Technology", industry: "Semiconductors" },
  listing: { isdelisted: false, companysite: "https://abcd.example", secfilings: "https://www.sec.gov/abcd" },
  price: { close: 120, sma50d: 110.5, sma200d: 98.25, high52w: 150, low52w: 80, avgVol50d: 2_500_000, atr14Pct: 3.4, priceVs52wHigh: 80 },
  strength: { perf5d: 0.011, perf1m: -0.022, perf3m: 0.033, perf6m: 0.044, perf1y: 0, rsRating: 91, industryGroupRank: 12 },
  ratings: { technicalRating: 81, setupQualityRating: 71, growthRating: 61, overallScore: 0 },
  valuation: { marketcap: 45_600, pe: 31.2, ps: 0 },
  growth: { arqRevenueGrowthYoy: 0.21, arqEpsGrowthYoy: 0.31, aryRevenueYoyGrowth: 0.22, aryEpsGrowthYoy: -0.32 },
  restated: { mrtGrossmargin: 0.51, mrtNetmargin: 0.41, mrtRoe: 0.305, mrtRoic: 0.205, mrqDe: 0 },
  ownership: { instShrholders: 1234, instShrholdersQoqPct: 5.6, instCalendardate: "2026-09-30" },
  quarters: [
    { reportperiod: "2026-06-30", datekey: "2026-08-01", revenueusd: 1_000_000_000, epsdilUsd: 1, grossmargin: 0.5, netmargin: 0.4 },
    { reportperiod: "2026-09-30", datekey: "2026-11-01", revenueusd: 1_200_000_000, epsdilUsd: 1.25, grossmargin: 0.52, netmargin: 0.42 },
  ],
  years: [{ reportperiod: "2025-12-31", datekey: "2026-02-15", revenueusd: 4_000_000_000, epsdilUsd: 4 }],
  bars: BARS,
};

type Request = { query: string; variables: { tenantId?: string; ticker?: string; asOfDate?: string | null } };
type Reply = Response | Promise<Response>;

const answer = (data: unknown, errors?: { message: string; path: string[] }[]) =>
  new Response(JSON.stringify({ data, errors }), { status: 200, headers: { "Content-Type": "application/json" } });
const summary = (changes: Partial<StockSummary> = {}, errors?: { message: string; path: string[] }[]) =>
  answer({ sigmarailStockSummary: { ...SUMMARY, ...changes } }, errors);
const whole = () => answer({ sigmarailStockSummary: { bars: [...EARLIER, ...BARS] } });
const refused = (message: string) => answer({ sigmarailStockSummary: null }, [{ message, path: ["sigmarailStockSummary"] }]);

let requests: { first: Request["variables"][]; whole: Request["variables"][] };

/** Answers each kind of request in turn, the last answer again once they run out. */
function server({ first, all = [whole], range = "1Y" }: { first: (() => Reply)[]; all?: (() => Reply)[]; range?: ChartRangePreset }) {
  requests = { first: [], whole: [] };
  const settings = { ...DEFAULTS, "1D": { ...DEFAULTS["1D"], range } };
  jest.mocked(authenticatedFetch).mockImplementation(async (_url, init) => {
    const { query, variables } = JSON.parse(String(init?.body)) as Request;
    if (!query.includes("sigmarailStockSummary")) return answer({ currentUser: { id: "u1", chartPreferences: settings } });
    const [asked, replies] = query.includes("bars(sessions: 1260)") ? [requests.first, first] : [requests.whole, all];
    asked.push(variables);
    return replies[Math.min(asked.length, replies.length) - 1]!();
  });
}

function open({ date = null, address = "/charts/ABCD" }: { date?: string | null; address?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = (props: { ticker: string; date: string | null }) => (
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[address]}>
        <StockPage {...props} onTicker={jest.fn()} onDate={jest.fn()} />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(page({ ticker: "ABCD", date }));
  return { ...view, show: (props: { ticker: string; date: string | null }) => view.rerender(page(props)) };
}

const table = (name: string) =>
  within(screen.getByRole("table", { name }))
    .getAllByRole("rowheader")
    .map((label) => [label.textContent, ...within(label.closest("tr")!).queryAllByRole("cell").map((cell) => cell.textContent)]);
const loaded = () => screen.findByRole("table", { name: RATINGS });
const chart = () => within(screen.getByRole("region", { name: "ABCD" }));
const drawnDays = () => mockSeries.findLast(({ data }) => data.length > 0)!.data.map(({ time }) => time);
const RATINGS = "Ratings (0 to 100)";
const settled = () => act(async () => {});

async function choose(range: ChartRangePreset) {
  fireEvent.keyDown(chart().getByRole("combobox", { name: "Chart range" }), { key: "Enter" });
  fireEvent.keyDown(await screen.findByRole("option", { name: range }), { key: "Enter" });
  await settled();
}

beforeAll(stubBrowserLayout);
beforeEach(() => {
  window.localStorage.clear();
  mockSeries.length = 0;
  setActiveTenantId("tenant-1");
  jest.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ width: 1120, height: 500 } as DOMRect);
});
afterEach(() => {
  setActiveTenantId(null);
  jest.useRealTimers();
  jest.restoreAllMocks();
});

test("each served figure is shown in its own place, in its own unit, and a zero is a figure", async () => {
  server({ first: [summary] });
  open();
  await loaded();
  expect(requests).toEqual({ first: [{ tenantId: "tenant-1", ticker: "ABCD", asOfDate: null }], whole: [] });
  const header = within(screen.getAllByRole("banner")[0]!);
  expect(header.getByRole("heading").textContent).toContain("Abcd Corp");
  expect(header.getByText("$120.00")).toBeInTheDocument();
  expect(table("Key facts")).toEqual([
    ["Market cap", "$45.6B"],
    ["Average volume, 50 days", "2.5M"],
    ["Average true range, 14 days", "3.4%"],
    ["52-week high", "$150.00"],
    ["52-week low", "$80.00"],
    ["Below 52-week high", "20.0%"],
    ["50-day average", "$110.50"],
    ["200-day average", "$98.25"],
  ]);
  expect(table("Returns")).toEqual([
    ["5 days", "+1.1%", ""],
    ["1 month", "−2.2%", "Not yet available"],
    ["3 months", "+3.3%"],
    ["6 months", "+4.4%"],
    ["1 year", "0.0%"],
  ]);
  expect(table(RATINGS)).toEqual([
    ["Relative strength", "91"],
    ["Technical", "81"],
    ["Setup", "71"],
    ["Growth", "61"],
    ["Overall", "0"],
    ["Industry group", "12"],
  ]);
  expect(table("Valuation").map(([label, stock]) => [label, stock])).toEqual([
    ["P/E", "31.2"],
    ["P/S", "<0.1"],
    ["P/B", "Not yet available"],
    ["EV/EBIT", "Not yet available"],
    ["EV/EBITDA", "Not yet available"],
  ]);
  expect(table("Profitability").map(([label, stock]) => [label, stock])).toEqual([
    ["Gross margin, 12 months", "51.0%"],
    ["Net margin, 12 months", "41.0%"],
    ["Return on equity", "30.5%"],
    ["Return on invested capital", "20.5%"],
  ]);
  expect(table("Financial strength").slice(0, 2)).toEqual([
    ["Liabilities to equity", "0.00"],
    ["Interest cover", "Not yet available"],
  ]);
  expect(table("Growth")).toEqual([
    ["Sales", "+21.0%", "+22.0%", "Not yet available"],
    ["EPS", "+31.0%", "−32.0%"],
  ]);
  expect(screen.getByText("1,234")).toBeInTheDocument();
  expect(screen.getByText("+5.6%")).toBeInTheDocument();
  expect(drawnDays()).toEqual(["2026-12-18", "2026-12-21"]);
});

test("an unknown figure is a dash, never a zero", async () => {
  const nulls = <T extends object>(part: T | null | undefined) => Object.fromEntries(Object.keys(part!).map((key) => [key, null])) as T;
  server({
    first: [() => summary({
      price: nulls(SUMMARY.price), strength: nulls(SUMMARY.strength), ratings: nulls(SUMMARY.ratings), valuation: nulls(SUMMARY.valuation),
      restated: nulls(SUMMARY.restated), growth: nulls(SUMMARY.growth), ownership: nulls(SUMMARY.ownership), quarters: [], years: [],
    })],
  });
  open();
  await loaded();
  expect(table("Key facts").map(([, value]) => value)).toEqual(Array(8).fill("—"));
  expect(table(RATINGS).map(([, value]) => value)).toEqual(Array(6).fill("—"));
  expect(table("Profitability").map(([, value]) => value)).toEqual(Array(4).fill("—"));
  expect(table("Growth").map(([, quarter, year]) => [quarter, year])).toEqual([["—", "—"], ["—", "—"]]);
  expect(table("Valuation").slice(0, 2).map(([label, stock]) => [label, stock])).toEqual([["P/E", "—"], ["P/S", "—"]]);
  const ownership = within(screen.getByRole("table", { name: "Ownership" }));
  expect(ownership.getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["—", "—"]);
  expect(screen.getByText("SigmaRail has no quarterly figures for ABCD on this date.")).toBeInTheDocument();
});

test("a thinly traded stock's average volume never reads as zero", async () => {
  server({ first: [() => summary({ price: { ...SUMMARY.price!, avgVol50d: 30_000 } })] });
  open();
  await loaded();
  expect(table("Key facts")[1]).toEqual(["Average volume, 50 days", "30k"]);
});

const outsideLinks = () => screen.queryAllByRole("link", { name: /opens in a new tab/ }).map((link) => [link.textContent, link.getAttribute("href")]);
const MARKET_LINKS = [
  ["Yahoo Finance", "https://finance.yahoo.com/quote/ABCD/"],
  ["TradingView", "https://www.tradingview.com/chart/?symbol=NASDAQ%3AABCD"],
  ["Finviz", "https://finviz.com/quote.ashx?t=ABCD"],
  ["StockAnalysis", "https://stockanalysis.com/stocks/abcd/"],
];

test("the header links to the stock's pages on other sites", async () => {
  server({ first: [summary] });
  open();
  await loaded();
  expect(outsideLinks()).toEqual([...MARKET_LINKS, ["Company website", "https://abcd.example"], ["SEC filings", "https://www.sec.gov/abcd"]]);
});

test("a listing that fails takes only its own links, and the name stays", async () => {
  server({ first: [() => summary({ listing: null }, [{ message: "no", path: ["sigmarailStockSummary", "listing"] }])] });
  open();
  await loaded();
  expect(outsideLinks()).toEqual(MARKET_LINKS);
  expect(screen.getByText("The company website and SEC filings links did not load.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("ABCDAbcd Corp");
  expect(screen.queryAllByRole("alert")).toEqual([]);
});

test("a delisted stock links only to its stored addresses", async () => {
  server({ first: [() => summary({ listing: { isdelisted: true, companysite: null, secfilings: "https://www.sec.gov/abcd" } })] });
  open();
  await loaded();
  expect(outsideLinks()).toEqual([["SEC filings", "https://www.sec.gov/abcd"]]);
});

test("a part that fails says so in its panels, the others stay, and Try again asks again", async () => {
  const failure = { message: "Couldn't load the valuation. It isn't unknown: the read failed. Try again.", path: ["sigmarailStockSummary", "valuation"] };
  server({ first: [() => summary({ valuation: null }, [failure]), summary] });
  open();
  await loaded();
  expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toEqual([
    "Couldn't load the key facts for ABCD.Try again",
    "Couldn't load the valuation figures for ABCD.Try again",
  ]);
  expect(table(RATINGS)[0]).toEqual(["Relative strength", "91"]);
  fireEvent.click(within(screen.getByRole("region", { name: "Valuation" })).getByRole("button", { name: "Try again" }));
  expect((await screen.findByRole("table", { name: "Valuation" })).textContent).toContain("31.2");
  expect(screen.queryAllByRole("alert")).toEqual([]);
  expect(requests.first).toHaveLength(2);
});

test("bars that fail leave the figures, and the chart offers Try again", async () => {
  server({ first: [() => summary({ bars: null }, [{ message: "no", path: ["sigmarailStockSummary", "bars"] }])] });
  open();
  await loaded();
  expect(chart().getByRole("alert").textContent).toBe("Couldn't load the prices for ABCD.Try again");
});

test("a request that fails as a whole gives the server's reason once, and Try again loads the page", async () => {
  server({ first: [() => refused("Stock data can't be read right now."), summary] });
  open();
  expect((await screen.findByRole("alert")).textContent).toBe("Couldn't load ABCD. Stock data can't be read right now.Try again");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await loaded();
});

test("a ticker nobody knows, and one with no prices yet, each say which", async () => {
  const none = { asOfDate: null, names: null, listing: null, price: null, strength: null, ratings: null, valuation: null, growth: null, restated: null, ownership: null, quarters: null, years: null, bars: null, hasEarlierBars: null };
  server({ first: [() => summary({ ...none, latestAvailableDate: null, availabilityStatus: "no_data" })] });
  const { unmount } = open();
  expect(await screen.findByText("SigmaRail has no stock with the ticker ABCD. Check the spelling, then try again.")).toBeInTheDocument();
  expect(outsideLinks()).toEqual([]);
  unmount();
  server({ first: [() => summary({ ...none, requestedAsOfDate: "1999-01-04", availabilityStatus: "no_data_on_or_before_as_of" })] });
  open({ date: "1999-01-04" });
  expect(await screen.findByText("ABCD has no prices on or before 4 Jan 1999. Choose a later date.")).toBeInTheDocument();
  expect(requests.first).toEqual([{ tenantId: "tenant-1", ticker: "ABCD", asOfDate: "1999-01-04" }]);
});

test("the page says when its session isn't the one expected, and holds restated figures back", async () => {
  const restated = { mrtGrossmargin: null, mrtNetmargin: null, mrtRoe: null, mrtRoic: null, mrqDe: null };
  server({ first: [() => summary({ asOfDate: "2026-12-18", latestAvailableDate: "2026-12-18", restated })] });
  const { unmount } = open();
  await loaded();
  expect(screen.getByText("SigmaRail has no prices for ABCD after 18 Dec 2026.")).toBeInTheDocument();
  expect(table("Profitability").map(([, stock]) => stock)).toEqual(["—", "—", "—", "—"]);
  fireEvent.click(screen.getByRole("rowheader", { name: "Return on equity" }));
  fireEvent.click(screen.getByRole("rowheader", { name: "Liabilities to equity" }));
  const why = "This page has only the restated figure, which may not have been known on this date.";
  expect(screen.getAllByRole("tooltip").map((tip) => tip.textContent)).toEqual([why, why]);
  unmount();
  server({ first: [() => summary({ asOfDate: "2026-12-18", requestedAsOfDate: "2026-12-20", availabilityStatus: "prior_available", restated })] });
  open({ date: "2026-12-20" });
  await loaded();
  expect(screen.getByText("SigmaRail has no prices for ABCD on 20 Dec 2026. This is 18 Dec 2026.")).toBeInTheDocument();
});

test("only ALL asks for the whole history: not 5Y, and not a stock with nothing earlier", async () => {
  server({ first: [summary] });
  const { unmount } = open();
  await loaded();
  await choose("5Y");
  expect(requests.whole).toEqual([]);
  await choose("ALL");
  await waitFor(() => expect(drawnDays()).toEqual(["2009-01-05", "2009-01-06", "2026-12-18", "2026-12-21"]));
  expect(requests).toMatchObject({ first: { length: 1 }, whole: [{ tenantId: "tenant-1", ticker: "ABCD", asOfDate: "2026-12-21" }] });
  expect(chart().queryByRole("status")).toBeNull();
  unmount();

  server({ first: [() => summary({ hasEarlierBars: false })], range: "ALL" });
  open();
  await loaded();
  await settled();
  expect(requests.whole).toEqual([]);
  expect(chart().queryByRole("status")).toBeNull();
});

test("a saved ALL asks as the page opens; a failure keeps the bars, and Try again or ALL again tries again", async () => {
  const fails = () => refused("Couldn't look up the sessions for this stock, so nothing was loaded. Try again.");
  server({ first: [summary], all: [fails, fails, fails, whole], range: "ALL" });
  open();
  const alert = "Couldn't load the earlier prices for ABCD.Try again";
  await waitFor(() => expect(chart().getByRole("alert").textContent).toBe(alert));
  expect(drawnDays()).toEqual(["2026-12-18", "2026-12-21"]);
  fireEvent.click(chart().getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(requests.whole).toHaveLength(2));
  await waitFor(() => expect(chart().getByRole("alert").textContent).toBe(alert));
  await choose("ALL");
  await waitFor(() => expect(requests.whole).toHaveLength(3));
  await waitFor(() => expect(chart().getByRole("alert").textContent).toBe(alert));
  await choose("1Y");
  expect(chart().queryByRole("alert")).toBeNull();
  await choose("ALL");
  await waitFor(() => expect(drawnDays()).toHaveLength(4));
  expect(requests.whole).toHaveLength(4);
});

test("a chart closed on ALL asks for nothing more until the next stock's chart gives its own range", async () => {
  server({ first: [summary], range: "1Y" });
  const { show } = open();
  await loaded();
  await choose("ALL");
  await waitFor(() => expect(requests.whole).toHaveLength(1));
  // The other stock's chart opens on the account's saved range, as if ALL couldn't be saved.
  show({ ticker: "WXYZ", date: null });
  await waitFor(() => expect(requests.first).toHaveLength(2));
  await loaded();
  await settled();
  expect(requests.whole.map(({ ticker }) => ticker)).toEqual(["ABCD"]);
});

test("Try again on a page that is taking too long drops the first request and sends another", async () => {
  jest.useFakeTimers();
  server({ first: [() => new Promise<Response>(() => {}), summary] });
  open();
  await act(() => jest.advanceTimersByTimeAsync(30_000));
  fireEvent.click(within(screen.getByRole("region", { name: RATINGS })).getByRole("button", { name: "Try again" }));
  await act(() => jest.advanceTimersByTimeAsync(10));
  expect(table(RATINGS)[0]).toEqual(["Relative strength", "91"]);
  expect(requests.first).toHaveLength(2);
});

test("the page keeps the line that leads back to where it was opened from", async () => {
  server({ first: [summary] });
  open({ address: "/charts/ABCD?from=screen:s1" });
  await loaded();
  expect(screen.getByTestId("charts-workspace").textContent).toContain("From");
});
