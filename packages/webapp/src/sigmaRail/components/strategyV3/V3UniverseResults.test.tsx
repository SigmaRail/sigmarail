import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchTickerCandles } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { fetchV3UniverseHistory, fetchV3UniverseMembers, type V3UniverseMembers } from "../../api/strategyV3";
import { ApiError } from "../../api/httpErrors";
import type { ChartOrigin } from "../../routes";
import { V3UniverseResults } from "./V3UniverseResults";
import type { V3Document } from "./v3Document";

jest.mock("../../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchUniverseRangeSummary: jest.fn(),
  fetchUniverseSectorRangeSummary: jest.fn(),
  fetchStockIntrospection: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../../api/strategyV3", () => ({
  fetchV3UniverseMembers: jest.fn(),
  fetchV3UniverseHistory: jest.fn(),
}));
jest.mock("../../api/backtests", () => ({ fetchTickerCandles: jest.fn() }));
// lightweight-charts needs a canvas; the stub shows what the engine was given (#240).
const engineProps: Array<Record<string, any>> = [];
jest.mock("../workbench/StockChartEngine", () => ({
  StockChartEngine: (props: Record<string, any>) => {
    engineProps.push(props);
    return (
      <div data-testid="price-engine">
        {props.ticker} · {props.candles.length} candles · panes {props.extraPanes.map((p: any) => p.key).join(",")} ·
        range {props.visibleRange.from}→{props.visibleRange.to}
      </div>
    );
  },
}));
jest.mock("../workbench/StockIntrospectionPanel", () => ({
  StockIntrospectionPanel: ({ ticker }: { ticker: string }) => <div>review {ticker}</div>,
}));

const EXAMPLE = join(__dirname, "../../../../../sigmarail-spec/examples/v3/trend-template-breakout.json");
const doc = JSON.parse(readFileSync(EXAMPLE, "utf-8")) as V3Document;

const metric = (median: number) => ({ count: 2, mean: median, q1: median - 1, median, q3: median + 1 });
const MEMBERS: V3UniverseMembers = {
  as_of: "2026-11-27",
  requested_as_of: "2026-11-27",
  fields: ["ticker", "rs_rating", "close"],
  rows: [
    { ticker: "AAA", rs_rating: 99, close: 10.5 },
    { ticker: "BBB", rs_rating: 97, close: 30 },
    { ticker: "CCC", rs_rating: 95, close: 20 },
  ],
  count: 3,
  sql_hash: "sha256:x",
  sectors: {
    as_of: "2026-11-27",
    count: 3,
    universe: { count: 3, rs_rating: metric(97), atr_14_pct: metric(4) },
    sectors: [
      { sector: "Technology", count: 2, rs_rating: metric(98), atr_14_pct: metric(5) },
      { sector: "Energy", count: 1, rs_rating: metric(95), atr_14_pct: null },
    ],
  },
};

function renderResults(chartOrigin: ChartOrigin | null = null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <V3UniverseResults doc={doc} chartOrigin={chartOrigin} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  engineProps.length = 0;
  jest.mocked(fetchTickerCandles).mockImplementation(async (ticker: string) => ({
    ticker,
    candles: [
      { date: "2026-11-26", open: 10, high: 11, low: 9, close: 10.5, volume: 1000 },
      { date: "2026-11-27", open: 10.5, high: 12, low: 10, close: 11.5, volume: 1200 },
    ],
  }) as any);
  jest.mocked(fetchAsOfRange).mockResolvedValue(["2026-11-27", "2026-11-26"]);
  jest.mocked(fetchV3UniverseMembers).mockResolvedValue(MEMBERS);
  jest.mocked(fetchV3UniverseHistory).mockResolvedValue({
    start_date: "2025-11-27",
    end_date: "2026-11-27",
    dates: ["2026-11-26", "2026-11-27"],
    member_counts: [2, 3],
    sector_counts: [
      { date: "2026-11-26", sector: "Technology", count: 2 },
      { date: "2026-11-27", sector: "Technology", count: 2 },
      { date: "2026-11-27", sector: "Energy", count: 1 },
    ],
    summary: { trading_days: 251, points: 2, sampled: true, avg_members_per_day: 2.5, min_members_per_day: 2, max_members_per_day: 3 },
  });
});

test("shows members over time, the sector summary and the query's rows", async () => {
  renderResults();

  // Members over time: the v3 history of the document's query, with the sector mix.
  await waitFor(() => expect(fetchV3UniverseHistory).toHaveBeenCalled());
  expect(jest.mocked(fetchV3UniverseHistory).mock.calls[0]![0]).toEqual(doc);
  // #240: one chart: the first row's price, with members and sector mix in panes below.
  const engine = await screen.findByTestId("price-engine");
  expect(engine).toHaveTextContent("AAA · 2 candles · panes members,sector-mix");
  // #255: one readout line for the latest date, and the sector colours folded away.
  expect(screen.getByTestId("membership-readout")).toHaveTextContent(
    "2026-11-27 · members 3 · Technology 67% · Energy 33%");
  expect(screen.getByRole("button", { name: "Show sector colours (2)" })).toBeTruthy();
  expect(screen.queryByLabelText("Sector colours")).toBeNull();
  expect(screen.getByRole("link", { name: "Charts by TradingView" })).toBeTruthy();
  expect(screen.getByText(/points=2 of 251 sessions/)).toBeTruthy();

  // Sector summary over all members; no score columns for the v3 screener.
  const sectorTable = await screen.findByTestId("universe-sector-mix");
  expect(within(sectorTable).getByText("Technology")).toBeTruthy();
  expect(within(sectorTable).getByText(/Share of 3 members/)).toBeTruthy();
  expect(within(sectorTable).queryByText("Score median")).toBeNull();

  // The rows on the latest session, with exactly the query's fields, in query order.
  expect(fetchV3UniverseMembers).toHaveBeenCalledWith(doc, "2026-11-27");
  const rows = screen.getByTestId("v3-universe-rows");
  expect(within(rows).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["ticker", "rs_rating", "close"]);
  expect(screen.getByText(/3 matches · 2026-11-27/)).toBeTruthy();
});

test("sorting by a field reorders the rows", async () => {
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  await within(rows).findByText("AAA");
  fireEvent.click(within(rows).getByRole("button", { name: /close/ }));
  const tickers = () => within(rows).getAllByRole("link", { name: /^(AAA|BBB|CCC)$/ }).map((b) => b.textContent);
  expect(tickers()).toEqual(["BBB", "CCC", "AAA"]);
});

test("an invalid document shows the server's message", async () => {
  jest.mocked(fetchV3UniverseMembers).mockRejectedValue(
    new ApiError("where: not true/false", 400, { detail: "where: not true/false" }),
  );
  renderResults();
  expect(await screen.findByRole("alert")).toHaveTextContent("where: not true/false");
});


test("selecting a row charts that ticker; the range controls drive the visible dates", async () => {
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  expect(await screen.findByTestId("price-engine")).toHaveTextContent(/^AAA/);

  fireEvent.click(within(rows).getByRole("link", { name: "BBB" }));
  await waitFor(() => expect(screen.getByTestId("price-engine")).toHaveTextContent(/^BBB/));
  expect(fetchTickerCandles).toHaveBeenLastCalledWith("BBB", expect.any(String), expect.any(String));
  const last = engineProps[engineProps.length - 1]!;
  expect(last.visibleRange.to).toBe("2026-11-27");

  // The 3M preset moves the visible dates without leaving the selected ticker.
  fireEvent.click(screen.getByRole("button", { name: "3M" }));
  await waitFor(() => expect(engineProps[engineProps.length - 1]!.visibleRange.from).toBe("2026-08-27"));
  expect(screen.getByTestId("price-engine")).toHaveTextContent(/^BBB/);

  // The stock review opens from the chart, as the summary panel for the charted ticker.
  fireEvent.click(screen.getByRole("button", { name: "Stock review" }));
  expect((await screen.findByTestId("v3-quick-look")).getAttribute("aria-label")).toBe("BBB quick look");
});


test("switching ticker keeps the chart mounted while the new prices load (#240 review)", async () => {
  let resolve: (value: unknown) => void = () => {};
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  expect(await screen.findByTestId("price-engine")).toHaveTextContent(/^AAA/);
  jest.mocked(fetchTickerCandles).mockImplementationOnce(() => new Promise((r) => { resolve = r; }) as any);

  fireEvent.click(within(rows).getByRole("link", { name: "BBB" }));
  // Still the same chart (AAA's prices) while BBB loads: no "Loading" placeholder in its place.
  expect(await screen.findByText(/loading BBB/)).toBeTruthy();
  expect(screen.getByTestId("price-engine")).toHaveTextContent(/^AAA/);
  expect(screen.queryByText(/Loading BBB prices/)).toBeNull();

  resolve({ ticker: "BBB", candles: [{ date: "2026-11-27", open: 1, high: 2, low: 1, close: 2, volume: 10 }] });
  await waitFor(() => expect(screen.getByTestId("price-engine")).toHaveTextContent(/^BBB · 1 candles/));
});

test("each ticker links to its chart on the shown date, naming the saved strategy (issue #473)", async () => {
  renderResults({ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" });
  const rows = await screen.findByTestId("v3-universe-rows");
  const link = await within(rows).findByRole("link", { name: "AAA" });
  expect(link.getAttribute("href")).toMatch(/\/stock\/AAA\/chart\?as_of=\d{4}-\d{2}-\d{2}&from=strategy%3Ars-leaders%403f2a91c0b7aa$/);
});

test("a ticker click opens the quick look over the results; Down steps, Esc closes (issue #474)", async () => {
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  fireEvent.click(await within(rows).findByRole("link", { name: "AAA" }));
  const panel = await screen.findByTestId("v3-quick-look");
  expect(panel.getAttribute("aria-label")).toBe("AAA quick look");
  fireEvent.keyDown(window, { key: "ArrowDown" });
  await waitFor(() => expect(screen.getByTestId("v3-quick-look").getAttribute("aria-label")).toBe("BBB quick look"));
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByTestId("v3-quick-look")).toBeNull());
  // The results are still there underneath, as they were.
  expect(screen.getByTestId("v3-universe-rows")).toBeTruthy();
});
