import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { resizeAll, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { authenticatedFetch } from "../../api/authenticatedFetch";
import { setActiveTenantId } from "../../lib/tenantRequest";
import type { MarketSection } from "../../routes";
import { MarketView } from "./MarketView";

jest.mock("../../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));

/** 60 sessions, one a day from 1 October; the last is 29 November. */
const SESSIONS = Array.from({ length: 60 }, (_, i) => new Date(Date.UTC(2026, 9, 1 + i)).toISOString().slice(0, 10));
const LAST = SESSIONS[59];
const WEEKS = [SESSIONS[44], SESSIONS[49], SESSIONS[54], LAST];

type Row = Record<string, unknown>;
const groupRow = (level: string, name: string, date: string, above: number | null): Row => ({
  level, group_name: name, date, member_count: 40, pct_above_ema21d: above, pct_above_sma50d: above, pct_above_sma200d: above,
  new_highs_52w: date === SESSIONS[54] ? 30 : 12, new_lows_52w: date === SESSIONS[54] ? 10 : 20,
});
/** 46% now, 50% a week ago, 55% a month (20 sessions) ago. */
const marketShare: Record<string, number> = { [LAST]: 0.46, [SESSIONS[39]]: 0.55 };

const path = (id: string, name: string, strength: Array<number | null>, change: Array<number | null>, more: Row = {}): Row => ({
  id, name, ticker: null, sector: name, industry: null, member_count: 40, strength, change, ...more,
});
const stock = (id: number, ticker: string, state: string | null, more: Row = {}) =>
  path(String(id), `${ticker} Corporation`, [1, 1, 1, 2], [1, 1, 1, 2], {
    ticker, sector: "Energy", industry: "Drilling", leader_state: state, rs_rating: 90 + id, ext21d_atr: 1.5, total_return: 0.021, ...more,
  });

let rotationRows: Record<string, Row[]>;
let tables: Record<string, Row[] | ((query: string) => Row[])>;
let sectorsFail: boolean;
/** A session stored with its leader counts unknown, and so no rating to find a leader by. */
function leadersUnknownOn(session: string) {
  const counts = { leaders: null, below_sma50d: null, near_ema21d: null, trending: null, extended: null };
  tables.market_leaders_daily = (tables.market_leaders_daily as Row[]).map((row) => (row.date === session ? { ...row, ...counts } : row));
  const listed = tables.market_stock_daily as (query: string) => Row[];
  tables.market_stock_daily = (query) => (query.includes(`"${session}"`) ? [] : listed(query));
}

beforeEach(() => {
  sectorsFail = false;
  openStock.mockClear();
  stubBrowserLayout();
  HTMLCanvasElement.prototype.getContext = jest.fn().mockReturnValue(null);
  setActiveTenantId("tenant-1");
  rotationRows = {
    sector: [
      path("Energy", "Energy", [1, 1, 1, 2], [1, 1, 1, 2]),
      // Weakening to Lagging in the last week.
      path("Utilities", "Utilities", [1, 1, 1, -1], [-1, -1, -1, -1]),
      path("Materials", "Materials", [-2, -2, -2, -2], [1, 1, 1, 1]),
      path("Health Care", "Health Care", [1, 1, null, null], [1, 1, null, null]),
    ],
    industry: [
      // Improving to Leading, and Leading to Weakening.
      path("Drilling", "Drilling", [-1, -1, -1, 1], [1, 1, 1, 1], { sector: "Energy" }),
      path("Water", "Water", [1, 1, 1, 1], [1, 1, 1, -1], { sector: "Utilities" }),
    ],
    stock: [stock(1, "AAAA", "trending"), stock(2, "BBBB", "extended"), stock(3, "CCCC", null), stock(4, "DDDD", "below_sma50d", { industry: null, total_return: null })],
  };
  tables = {
    market_group_daily: (query) =>
      query.includes('"market"')
        ? SESSIONS.map((date) => groupRow("market", "Broad market", date, marketShare[date] ?? 0.5))
        : SESSIONS.flatMap((date) => [
            groupRow("sector", "Utilities", date, date === LAST ? 0.2 : 0.3),
            groupRow("sector", "Energy", date, date === LAST ? 0.7 : date === SESSIONS[39] ? null : 0.6),
            groupRow("size", "Under $2 billion", date, 0.4),
            groupRow("size", "Over $200 billion", date, 0.5),
          ]).filter((row) => query.includes(`"${row.date}"`)),
    screener_split_prices_daily: SESSIONS.flatMap((date) => [
      { ticker: "SPY", date, close: 105, ema21d: date === LAST ? 100 : 99, sma50d: 110, sma200d: 90 },
      { ticker: "QQQ", date, close: 90, ema21d: 100, sma50d: 100, sma200d: 100 },
      { ticker: "IWM", date, close: 110, ema21d: 100, sma50d: 100, sma200d: null },
    ]),
    market_leaders_daily: SESSIONS.map((date) => ({
      date, leaders: 3, below_sma50d: 1, near_ema21d: 0, trending: 1, extended: date === SESSIONS[49] ? 7 : 1,
      leaders_20d_ago: 8, held_sma50d: date === SESSIONS[49] ? 6 : 5,
    })),
    market_stock_daily: (query) => (query.includes(`"${LAST}"`) ? ["AAAA", "BBBB", "DDDD"] : ["BBBB", "DDDD", "HHHH", "IIII"]).map((ticker) => ({ ticker, above_sma50d: true, ext21d_atr: 1 })),
    breadth_mcclellan_daily: (query) => SESSIONS.map((date) => ({ date, mco: 0.0424, mcsi: query.includes('"sp500"') ? 5.25 : 3.25, mcsi_sma10: 4.1 })),
  };
  jest.mocked(authenticatedFetch).mockImplementation(async (_url, init) => {
    const { variables } = JSON.parse(String(init?.body));
    if (variables.level === "sector" && sectorsFail) return new Response(JSON.stringify({ errors: [{ message: "down" }] }));
    if (variables.level) return new Response(JSON.stringify({ data: { sigmarailMarketRotation: { as_of: LAST, level: variables.level, sessions: WEEKS, rows: rotationRows[variables.level] } } }));
    const held = tables[variables.query.dataset_id.replace("sigmarail.core.", "")] ?? [];
    return new Response(JSON.stringify({ data: { sigmarailCoreQuery: { rows: typeof held === "function" ? held(JSON.stringify(variables.query.where)) : held } } }));
  });
});
afterEach(() => {
  setActiveTenantId(null);
  jest.useRealTimers();
});

const openStock = jest.fn();
function Page({ start, asOf = LAST }: { start: MarketSection; asOf?: string }) {
  const [section, setSection] = useState(start);
  return <MarketView asOf={asOf} availableDates={[...SESSIONS].reverse()} onSelectDate={jest.fn()} section={section} onSelectSection={setSection} onOpenStock={openStock} />;
}
const open = (start: MarketSection, asOf?: string) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = (date?: string) => (
    <QueryClientProvider client={client}>
      <Page start={start} asOf={date} />
    </QueryClientProvider>
  );
  const view = render(page(asOf));
  return { ...view, choose: (date: string) => view.rerender(page(date)) };
};
const rowOf = (name: string, inside: HTMLElement) => within(inside).getByRole("button", { name }).closest("tr")!;
const cells = (row: HTMLElement) => [...row.querySelectorAll("td")].map((cell) => cell.textContent);

describe("Overview", () => {
  it("leads with the index, breadth against a month ago, and the sectors that rose", async () => {
    open("overview");
    expect(await screen.findByText("The S&P 500 is above its 21-day average and below its 50-day, while 46.0% of stocks are above their own 50-day, down from 55.0% a month ago.")).toBeInTheDocument();
    // Energy's month-ago figure isn't stored, so only Utilities is compared.
    expect(await screen.findByText("More stocks are above their 50-day average than a month ago in 0 of 1 sectors. The largest falls are in Utilities (−10 points).")).toBeInTheDocument();
  });

  it("gives the four steps their stored figures and readings, and opens the tab of one", async () => {
    open("overview");
    const steps = screen.getByTestId("market-steps");
    await waitFor(() => expect(steps).not.toHaveTextContent("…"));
    expect(steps).toHaveTextContent("1. Price2 of 3 aboveindex funds above their 21-day average; not stored for RSP and QQQES&P 500:CautionFavors holding, and being selective");
    expect(steps).toHaveTextContent("2. Breadth46.0%of stocks above their 50-day average; 50.0% a week agoCaution");
    expect(steps).toHaveTextContent("3. Rotation1 leadingof 3 sectors: Energy; unknown for 1");
    expect(steps).toHaveTextContent("4. Leaders62.5%of the leaders of 20 sessions ago are above their 50-day averagePositiveFavors new buys");
    fireEvent.click(within(steps).getByRole("button", { name: /2\. Breadth/ }));
    expect(screen.getByRole("tab", { name: "Breadth" })).toHaveAttribute("aria-selected", "true");
  });

  it("lists what changed in the week, and opens Rotation on the one clicked", async () => {
    open("overview");
    const week = screen.getByTestId("market-week");
    await waitFor(() => expect(week).toHaveTextContent("1 joined the list and 2 left it."));
    await waitFor(() => expect(week).toHaveTextContent("New 52-week highs minus lows: −8 on 29 Nov 2026, +20 on 24 Nov 2026."));
    expect(week).toHaveTextContent("Utilities: Weakening to LaggingUnknown for 1 of 4.");
    expect(week).toHaveTextContent("Industries that started leadingDrilling");
    expect(week).toHaveTextContent("Industries that stopped leadingWater");
    fireEvent.click(within(week).getByRole("button", { name: "Water" }));
    expect(await screen.findByTestId("rotation-selected")).toHaveTextContent("WaterWeakeningWeakening for 1 week.");
  });

  it("shows each index's distance from its averages and charts the one chosen; a fund with no row is unknown", async () => {
    open("overview");
    const table = await screen.findByTestId("market-indexes");
    const fund = (name: string) => within(table).getAllByRole("button").find((button) => button.textContent === name)!;
    const cellsOf = (name: string) => cells(fund(name).closest("tr")!).slice(1);
    expect(cellsOf("S&P 500SPY")).toEqual(["+5.0%", "−4.5%", "+16.7%", "Caution"]);
    expect(cellsOf("S&P 500, equal weightRSP")).toEqual(["—", "—", "—", "Unknown"]);
    expect(cellsOf("Russell 2000IWM")).toEqual(["+10.0%", "+10.0%", "—", "Positive"]);
    const chart = screen.getByTestId("market-index-chart");
    expect(chart).toHaveTextContent("S&P 500 is 5.0% above its 21-day averageThat average is higher than a week ago.");
    fireEvent.click(fund("Nasdaq-100QQQ"));
    expect(chart).toHaveTextContent("Nasdaq-100 is 10.0% below its 21-day averageThat average is the same as a week ago.");
  });

  it("reads every figure for the latest session the market tables hold, the index prices too", async () => {
    // Prices go one session further than the market tables.
    const NEXT = "2026-11-30";
    tables.screener_split_prices_daily = [
      ...(tables.screener_split_prices_daily as Row[]),
      { ticker: "SPY", date: NEXT, close: 50, ema21d: 100, sma50d: 110, sma200d: 90 },
    ];
    const held = tables.screener_split_prices_daily;
    tables.screener_split_prices_daily = (query) => held.filter((row) => query.includes(NEXT) || row.date !== NEXT);
    open("overview", NEXT);
    expect(await screen.findByTestId("overview-session-note")).toHaveTextContent(
      "No market figures are stored for 30 Nov 2026. Every figure here is for 29 Nov 2026, the latest session that has them.",
    );
    expect(await screen.findByText(/The S&P 500 is above its 21-day average/)).toBeInTheDocument();
    expect(screen.getByTestId("market-index-chart")).toHaveTextContent("S&P 500 is 5.0% above its 21-day average");
    await waitFor(() => expect(screen.getByTestId("market-week")).toHaveTextContent("24 Nov 2026 to 29 Nov 2026"));
    expect(screen.getByTestId("market-week")).not.toHaveTextContent(/today/i);
  });

  it("says so for the index card when that session has no index prices, instead of reading an older one", async () => {
    tables.screener_split_prices_daily = (tables.screener_split_prices_daily as Row[]).filter((row) => row.date !== LAST);
    open("overview");
    expect(await screen.findByText("No index fund prices are stored for 29 Nov 2026.")).toBeInTheDocument();
    expect(screen.getByTestId("market-steps")).toHaveTextContent("1. PriceUnknown");
    expect(await screen.findByText(/^Where the S&P 500 stands against its averages is unknown, while 46\.0%/)).toBeInTheDocument();
  });

  it("says the zones are unknown, not that none leads, when no sector has a strength", async () => {
    rotationRows.sector = [path("Energy", "Energy", [null, null, null, null], [null, null, null, null])];
    rotationRows.industry = [];
    open("overview");
    const steps = screen.getByTestId("market-steps");
    await waitFor(() => expect(steps).toHaveTextContent("3. RotationUnknownNo sector's zone is known."));
    const week = screen.getByTestId("market-week");
    await waitFor(() => expect(week).toHaveTextContent("Sectors that changed zoneUnknown."));
    await waitFor(() => expect(week).toHaveTextContent("Industries that started leadingUnknown."));
    expect(week).not.toHaveTextContent("None.");
  });

  it("doesn't compare the leaders with a session whose leaders are unknown", async () => {
    leadersUnknownOn(SESSIONS[54]);
    open("overview");
    await waitFor(() => expect(screen.getByTestId("market-week")).toHaveTextContent("Leading stocksUnknown: the leaders of 24 Nov 2026 aren't known."));
  });

  it("gives the leading stocks an error and a retry when the sectors couldn't be loaded", async () => {
    sectorsFail = true;
    open("overview");
    const row = (await screen.findByText("Leading stocks")).parentElement!;
    expect(await within(row).findByRole("button", { name: /try again/i })).toBeInTheDocument();
    sectorsFail = false;
    fireEvent.click(within(row).getByRole("button", { name: /try again/i }));
    await waitFor(() => expect(row).toHaveTextContent("1 joined the list and 2 left it."));
  });

  it("says a figure couldn't be loaded instead of drawing an empty list", async () => {
    jest.mocked(authenticatedFetch).mockRejectedValue(new Error("down"));
    open("overview");
    await waitFor(() => expect(screen.getByTestId("market-week")).toHaveTextContent(/couldn't/i));
    expect(screen.getByTestId("market-week")).not.toHaveTextContent("None.");
    expect(screen.queryByTestId("market-lead")).toBeNull();
  });
});

describe("Breadth", () => {
  it("shows every fifth session back to fifty, the sectors by share and the sizes largest first", async () => {
    open("breadth");
    const table = await screen.findByTestId("breadth-table");
    expect([...table.querySelectorAll("tbody button")].map((button) => button.textContent)).toEqual(["Broad market", "Energy", "Utilities", "Over $200 billion", "Under $2 billion"]);
    // The month change is the last column less the one 20 sessions earlier, both on show.
    expect(cells(rowOf("Broad market", table))).toEqual([...Array(6).fill("50%"), "55%", ...Array(3).fill("50%"), "46%", "−9"]);
    expect(table).toHaveTextContent("Month change is against the column 20 sessions earlier, in points.");
    expect(cells(rowOf("Utilities", table)).slice(-2)).toEqual(["20%", "−10"]);
    expect(cells(rowOf("Energy", table)).slice(-2)).toEqual(["70%", "—"]);
  });

  it("follows the chosen group and average, and the same row again returns to all stocks", async () => {
    open("breadth");
    const table = await screen.findByTestId("breadth-table");
    fireEvent.click(within(table).getByRole("button", { name: "Utilities" }));
    fireEvent.click(screen.getByRole("button", { name: "200-day" }));
    expect(screen.getByTestId("market-lead")).toHaveTextContent("20.0% of Utilities stocks are above their 200-day average, against 30.0% a month ago.NegativeFavors selling or waiting");
    expect(screen.getByTestId("breadth-compare")).toHaveTextContent("Utilities: percent above the 200-day average");
    fireEvent.click(within(screen.getByTestId("breadth-table")).getByRole("button", { name: "Utilities" }));
    expect(screen.getByTestId("market-lead")).toHaveTextContent("46.0% of stocks are above their 200-day average");
  });

  it("reads the McClellan pair for the stocks chosen", async () => {
    open("breadth");
    const card = screen.getByTestId("breadth-mcclellan");
    await waitFor(() => expect(card).toHaveTextContent("The summation index is above its 10-day average"));
    expect(card).toHaveTextContent("PositiveFavors new buys");
    expect(card).toHaveTextContent("The oscillator is above zero");
    fireEvent.click(within(card).getByRole("button", { name: "Broad market" }));
    await waitFor(() => expect(card).toHaveTextContent("The summation index is below its 10-day average"));
    expect(card).toHaveTextContent("CautionFavors holding, and being selective");
  });

  it("explains the scale of the McClellan figures", async () => {
    open("breadth");
    const card = screen.getByTestId("breadth-mcclellan");
    fireEvent.click(within(card).getByRole("button", { name: "About the McClellan figures" }));
    expect(card).toHaveTextContent("Charts that multiply the share by 1,000 show figures 1,000 times larger than these.");
  });

  it("keeps the decimals of the McClellan figures, which are stored as small ratios", async () => {
    open("breadth");
    const tables = await screen.findAllByText("The same figures in a table");
    for (const summary of tables.slice(-2)) {
      const details = summary.closest("details")!;
      details.open = true;
      fireEvent(details, new Event("toggle"));
    }
    const newest = (summary: HTMLElement) => within(summary.closest("details")!).getAllByRole("row")[1];
    await waitFor(() => expect(newest(tables[tables.length - 2])).toHaveTextContent(/^29 Nov 2026(3|5)\.254\.10$/));
    expect(newest(tables[tables.length - 1])).toHaveTextContent(/^29 Nov 20260\.042$/);
  });
});

describe("Rotation", () => {
  const table = () => screen.getByTestId("rotation-table");

  it("lists the week's figures strongest first, and says how many have none", async () => {
    open("rotation");
    await screen.findByTestId("rotation-table");
    expect(cells(rowOf("Energy", table()))).toEqual(["Energy", "Leading", "Leading", "+2.0%", "+2.0"]);
    expect([...table().querySelectorAll("tbody button")].map((button) => button.textContent)).toEqual(["Energy", "Utilities", "Materials"]);
    expect(screen.getByTestId("rotation-without")).toHaveTextContent("1 of 4 has no figures for this week and is left out.");
    expect(screen.getByTestId("rotation-moves")).toHaveTextContent("Changed zone that week1 of 3");
    expect(screen.getByTestId("rotation-moves")).toHaveTextContent("Into Lagging1Utilities from Weakening");
  });

  it("goes back a week with the slider", async () => {
    open("rotation");
    const slider = await screen.findByRole("slider", { name: "Week" });
    expect(screen.getByTestId("market-lead")).toHaveTextContent(/^Energy is leading\. Materials is behind the market but stronger than two weeks ago\./);
    fireEvent.change(slider, { target: { value: "2" } });
    expect(screen.getByTestId("market-lead")).toHaveTextContent(/^Week to 24 Nov 2026: Energy is leading\. Materials is behind the market but stronger than two weeks earlier\./);
    expect(screen.getByTestId("rotation-week")).toHaveTextContent("Week to 24 Nov 2026");
    expect(cells(rowOf("Utilities", table()))).toEqual(["Utilities", "Weakening", "Weakening", "+1.0%", "−1.0"]);
  });

  it("opens a sector's industries, then an industry's stocks, and can keep only the leaders", async () => {
    open("rotation");
    await screen.findByTestId("rotation-table");
    fireEvent.click(within(table()).getByRole("button", { name: "Energy" }));
    expect(screen.getByTestId("rotation-selected")).toHaveTextContent("Leading for at least 4 weeks. Ahead of the market, and stronger than two weeks ago. Strength +2.0%, +2.0 points over two weeks.");
    fireEvent.click(screen.getByRole("button", { name: "Its industries" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Sector" })).toHaveValue("Energy"));
    expect(within(table()).queryByRole("button", { name: "Water" })).toBeNull();
    fireEvent.click(within(table()).getByRole("button", { name: "Drilling" }));
    fireEvent.click(screen.getByRole("button", { name: "Its stocks" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Industry" })).toHaveValue("Drilling"));
    expect(table().querySelectorAll("tbody tr")).toHaveLength(3);
    fireEvent.click(screen.getByRole("checkbox", { name: "Leaders only" }));
    expect(table().querySelectorAll("tbody tr")).toHaveLength(2);
  });

  it("says when a chosen sector leaves out an industry that has no single sector, and opens all of that one's stocks", async () => {
    rotationRows.industry.push(path("Equipment", "Equipment", [1, 1, 1, 3], [1, 1, 1, 1], { sector: null }));
    rotationRows.stock.push(stock(5, "EEEE", null, { industry: "Equipment" }), stock(6, "FFFF", null, { sector: "Utilities", industry: "Equipment" }));
    open("rotation");
    await screen.findByTestId("rotation-table");
    fireEvent.click(screen.getByRole("button", { name: "Industries" }));
    const sector = await screen.findByRole("combobox", { name: "Sector" });
    await waitFor(() => expect(within(table()).getByRole("button", { name: "Equipment" })).toBeInTheDocument());
    expect(screen.queryByTestId("rotation-spanning")).toBeNull();
    fireEvent.change(sector, { target: { value: "Energy" } });
    expect(within(table()).queryByRole("button", { name: "Equipment" })).toBeNull();
    expect(screen.getByTestId("rotation-spanning")).toHaveTextContent(/^1 industry with stocks in more than one sector is shown only under All sectors\.$/);
    fireEvent.change(sector, { target: { value: "" } });
    fireEvent.click(within(table()).getByRole("button", { name: "Equipment" }));
    fireEvent.click(screen.getByRole("button", { name: "Its stocks" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Industry" })).toHaveValue("Equipment"));
    expect(screen.getByRole("combobox", { name: "Sector" })).toHaveValue("");
    expect(table().querySelectorAll("tbody tr")).toHaveLength(2);
  });

  it.each([
    [false, "No leaders match these choices."],
    [true, "is unknown."],
  ])("says why Leaders only leaves nothing (who leads unknown: %s)", async (unknown, words) => {
    rotationRows.stock = rotationRows.stock.map((row) => ({ ...row, leader_state: null }));
    if (unknown) leadersUnknownOn(LAST);
    open("rotation");
    await screen.findByTestId("rotation-table");
    fireEvent.click(screen.getByRole("button", { name: "Stocks" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: "Leaders only" }));
    await waitFor(() => expect(table()).toHaveTextContent(words));
    expect(screen.getByTestId("rotation-moves")).toHaveTextContent(words);
  });

  it("keeps a chosen industry in view when the new session has no stocks of it", async () => {
    const view = open("leaders");
    fireEvent.click(within(await screen.findByTestId("leader-industries")).getByRole("button", { name: "Drilling" }));
    await screen.findByTestId("rotation-table");
    rotationRows.stock = [stock(5, "EEEE", "trending", { sector: "Utilities", industry: "Water" })];
    view.choose(SESSIONS[58]);
    expect(await screen.findByTestId("rotation-filter-empty")).toHaveTextContent("No stocks in Drilling can be shown for this session.");
    expect(screen.getByRole("combobox", { name: "Industry" })).toHaveValue("Drilling");
    fireEvent.change(screen.getByRole("combobox", { name: "Industry" }), { target: { value: "" } });
    await waitFor(() => expect(table()).toHaveTextContent("EEEE"));
    expect(screen.queryByTestId("rotation-filter-empty")).toBeNull();
  });

  it("gives each zone its reading and direction once, in the key", async () => {
    open("rotation");
    expect(await screen.findByTestId("zone-key")).toHaveTextContent(
      "Improving: CautionFavors holding, and being selective.Leading: PositiveFavors new buys.Weakening: CautionFavors holding, and being selective.Lagging: NegativeFavors selling or waiting.",
    );
  });

  it("names the point under the pointer and follows it on a click", async () => {
    open("rotation");
    const chart = await screen.findByTestId("rotation-chart");
    act(() => resizeAll(500, 300));
    // jsdom has no pointer events with places, so the whole chart is searched for the point.
    let found = false;
    for (let x = 40; x < 490 && !found; x += 8)
      for (let y = 12; y < 466 && !found; y += 8) {
        fireEvent(chart, new MouseEvent("pointermove", { bubbles: true, clientX: x, clientY: y }));
        found = screen.queryByTestId("rotation-hover")?.textContent?.startsWith("Materials") ?? false;
        if (found) fireEvent.click(chart, { clientX: x, clientY: y });
      }
    expect(screen.getByTestId("rotation-hover")).toHaveTextContent("MaterialsImproving: behind the market, but stronger than two weeks agoStrength −2.0%, two-week change +1.0 points");
    expect(screen.getByTestId("rotation-selected")).toHaveTextContent("Materials");
  });

  it("plays from the first week to the last, leaves the table alone meanwhile, and pauses on a whole week", async () => {
    open("rotation");
    await screen.findByTestId("rotation-table");
    const frames: FrameRequestCallback[] = [];
    jest.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => frames.push(callback));
    jest.spyOn(window, "cancelAnimationFrame").mockImplementation(() => undefined);
    const frame = (time: number) => act(() => frames.splice(0).forEach((callback) => callback(time)));
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(screen.getByTestId("rotation-week")).toHaveTextContent("Week to 19 Nov 2026");
    frame(0);
    frame(455); // 0.7 of a week
    expect(screen.getByTestId("rotation-week")).toHaveTextContent("Week to 24 Nov 2026");
    expect(screen.getByTestId("market-lead")).toHaveTextContent(/^Week to 24 Nov 2026: Energy is leading/);
    // Room is kept for the longest headline, so the chart stays where it is.
    expect(within(screen.getByTestId("market-lead")).getByRole("heading")).toHaveAttribute("data-room", expect.stringMatching(/^Week to /));
    expect(table()).toHaveTextContent("Week to 29 Nov 2026");
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(table()).toHaveTextContent("Week to 24 Nov 2026");
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    frame(1000);
    frame(1650);
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
    expect(table()).toHaveTextContent("Week to 29 Nov 2026");
    jest.restoreAllMocks();
  });
});

describe("Leaders", () => {
  it("says so when who joined and who left couldn't be loaded", async () => {
    tables.market_stock_daily = () => {
      throw new Error("down");
    };
    open("leaders");
    await waitFor(() => expect(screen.getByTestId("market-lead")).toHaveTextContent("There are 3 now. Couldn't load who joined and who left this week."));
  });

  it("says how the earlier leaders did, how many there are, and who joined and left", async () => {
    open("leaders");
    const lead = await screen.findByTestId("market-lead");
    expect(lead).toHaveTextContent("62.5% of the leaders of 20 sessions ago are still above their 50-day average, against 75.0% two weeks ago.PositiveFavors new buys");
    await waitFor(() => expect(lead).toHaveTextContent("There are 3 now: 1 joined this week and 2 left."));
  });

  it("filters the list by a state, and a second click shows all again", async () => {
    open("leaders");
    const list = await screen.findByTestId("leader-stocks");
    await waitFor(() => expect(list).toHaveTextContent("joined this week"));
    expect(list).toHaveTextContent("All leaders3 stocks");
    expect([...list.querySelectorAll("tbody a")].map((link) => link.textContent)).toEqual(["DDDD", "BBBB", "AAAA"]);
    expect(list.querySelectorAll("tbody tr")[0]).toHaveTextContent("Unknown");
    const extended = screen.getByRole("button", { name: /Extended/ });
    expect(extended).toHaveTextContent("1Extended: CautionFavors holding, and being selective.More than 3 average true ranges above the 21-day average. Two weeks ago: 7");
    fireEvent.click(extended);
    expect(list).toHaveTextContent("Extended1 stock");
    fireEvent.click(extended);
    expect(list).toHaveTextContent("All leaders3 stocks");
  });

  it("links a stock to its own page on this session", async () => {
    open("leaders");
    expect(await screen.findByRole("link", { name: "AAAA" })).toHaveAttribute("href", `/en/stock/AAAA/chart?as_of=${LAST}`);
  });

  it("opens a stock inside the app on a plain click, and leaves a modified click to the browser", async () => {
    open("leaders");
    const link = await screen.findByRole("link", { name: "AAAA" });
    expect(fireEvent.click(link, { metaKey: true })).toBe(true);
    expect(openStock).not.toHaveBeenCalled();
    expect(fireEvent.click(link)).toBe(false);
    expect(openStock.mock.calls).toEqual([["AAAA"]]);
  });

  it("says the lists can't be compared when either session's leaders are unknown, and never counts none", async () => {
    leadersUnknownOn(SESSIONS[54]);
    open("leaders");
    const lead = await screen.findByTestId("market-lead");
    await waitFor(() => expect(lead).toHaveTextContent("There are 3 now. Who joined and who left this week is unknown: the leaders of 24 Nov 2026 aren't known."));
    expect(screen.getByTestId("leader-stocks")).not.toHaveTextContent("joined this week");
  });

  it("says which stocks lead is unknown when the session's leaders are", async () => {
    leadersUnknownOn(LAST);
    rotationRows.stock = [stock(1, "AAAA", null), stock(2, "BBBB", null)];
    open("leaders");
    expect(await screen.findByTestId("leaders-unknown")).toHaveTextContent("Which stocks lead on 29 Nov 2026 is unknown.");
    expect(screen.queryByTestId("leader-stocks")).toBeNull();
    expect(screen.getByTestId("market-lead")).toHaveTextContent("How many there are now is unknown.");
  });

  it("counts an industry's leaders among its stocks, and opens them in Rotation", async () => {
    open("leaders");
    const industries = await screen.findByTestId("leader-industries");
    expect(cells(rowOf("Drilling", industries))).toEqual(["Drilling", "2", "3", "0", "1", "0"]);
    fireEvent.click(within(industries).getByRole("button", { name: "Drilling" }));
    expect(await screen.findByRole("checkbox", { name: "Leaders only" })).toBeChecked();
    expect(screen.getByRole("combobox", { name: "Industry" })).toHaveValue("Drilling");
  });
});

it.each([["overview", "overview"], ["breadth", "breadth"], ["rotation", "rotation"], ["leaders", "leaders"]] as const)(
  "%s says when its figures are for an earlier session, and its charts have a table of the same figures",
  async (section, id) => {
    open(section, "2026-11-30");
    const note = section === "overview" ? "No market figures are stored for 30 Nov 2026. Every figure here is for 29 Nov 2026, the latest session that has them." : "No figures are stored for 30 Nov 2026. These are for 29 Nov 2026, the latest session before it.";
    expect(await screen.findByTestId(`${id}-session-note`)).toHaveTextContent(note);
    if (section === "rotation") return;
    const details = (await screen.findAllByText("The same figures in a table"))[0].closest("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    await waitFor(() => expect(details).toHaveTextContent("29 Nov 2026"));
  },
);

it.each(["overview", "breadth", "rotation", "leaders"] as const)("%s says so when nothing is stored", async (section) => {
  tables = {};
  rotationRows = { sector: [], industry: [], stock: [] };
  open(section);
  await waitFor(() => expect(screen.getAllByText(/are stored on or before 29 Nov 2026\./).length).toBeGreaterThan(0));
  expect(document.body).not.toHaveTextContent(/\b0%/);
});
