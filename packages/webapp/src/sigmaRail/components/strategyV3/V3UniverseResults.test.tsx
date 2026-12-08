import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchTickerCandles } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { fetchV3UniverseHistory, fetchV3UniverseMembers, type V3UniverseMembers } from "../../api/strategyV3";
import { ApiError } from "../../api/httpErrors";
import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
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
jest.mock("../../api/universeFunnel", () => ({
  fetchUniverseFunnel: jest.fn(),
  UniverseFunnelError: class UniverseFunnelError extends Error {},
}));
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

const FUNNEL: UniverseFunnel = {
  as_of: "2026-11-27",
  rows_scanned: 5210,
  lines: [
    { path: "universe.query.where.items[0]", text: "rs_rating >= 80", after: 980, removes_alone: 300, redundant: false, true: 980, false: 4100, unknown: 130 },
    { path: "universe.query.where.items[1]", text: "close > 5", after: 412, removes_alone: 0, redundant: true, true: 4900, false: 310, unknown: 0 },
  ],
  matched: 412,
  limit: 50,
  members: 50,
};

function renderResults(chartOrigin: ChartOrigin | null = null, document: V3Document = doc) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (d: V3Document) => (
    <QueryClientProvider client={client}>
      <V3UniverseResults doc={d} chartOrigin={chartOrigin} />
    </QueryClientProvider>
  );
  const result = render(tree(document));
  return { ...result, rerenderDoc: (d: V3Document) => result.rerender(tree(d)) };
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
  jest.mocked(fetchUniverseFunnel).mockReset();
  jest.mocked(fetchUniverseFunnel).mockResolvedValue(FUNNEL);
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

describe("the Universe funnel (issue #506)", () => {
  test("shows tickers scanned, each condition with what remains and what it alone removes, and the limit", async () => {
    renderResults();
    const funnel = await screen.findByTestId("v3-universe-funnel");
    await within(funnel).findByText(/tickers scanned/);
    expect(fetchUniverseFunnel).toHaveBeenCalledWith(doc, "2026-11-27", expect.anything());
    expect(funnel).toHaveTextContent("Funnel on 2026-11-27");
    expect(funnel).toHaveTextContent("5,210 tickers scanned");
    const first = funnel.querySelector('[data-funnel-line="universe.query.where.items[0]"]')!;
    expect(first).toHaveTextContent("rs_rating >= 80");
    expect(first).toHaveTextContent("980 remain");
    expect(first).toHaveTextContent("removes 300 alone");
    expect(first).toHaveTextContent("130 unknown (no data)");
    const second = funnel.querySelector('[data-funnel-line="universe.query.where.items[1]"]')!;
    expect(second).toHaveTextContent("removes no tickers");
    expect(second).not.toHaveTextContent("unknown");
    expect(within(funnel).getByTestId("v3-universe-funnel-matched")).toHaveTextContent("412 matched, limit keeps 50");
    // Why "removes alone" can move when another condition removes nothing (#536).
    expect(within(funnel).getByTestId("v3-universe-funnel-note")).toHaveTextContent(/only this condition rules out/);
  });

  test("says only how many matched when the limit cuts nothing", async () => {
    jest.mocked(fetchUniverseFunnel).mockResolvedValue({ ...FUNNEL, limit: null, members: 412 });
    renderResults();
    expect(await screen.findByTestId("v3-universe-funnel-matched")).toHaveTextContent(/^412 matched$/);
  });

  test("a date picked for the results counts the funnel and the rows for that date", async () => {
    jest
      .mocked(fetchV3UniverseMembers)
      .mockImplementation(async (_doc, asOf) => ({ ...MEMBERS, as_of: asOf, requested_as_of: asOf }));
    renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-26" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-26"));
    await waitFor(() => expect(fetchUniverseFunnel).toHaveBeenLastCalledWith(doc, "2026-11-26", expect.anything()));
  });

  test("a date with no session counts the session the rows show, not the empty date", async () => {
    jest
      .mocked(fetchV3UniverseMembers)
      .mockImplementation(async (_doc, asOf) => ({ ...MEMBERS, as_of: "2026-11-27", requested_as_of: asOf }));
    renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-29" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-29"));
    await screen.findByText("No session on 2026-11-29; showing 2026-11-27.");
    expect(jest.mocked(fetchUniverseFunnel).mock.calls.every(([, date]) => date === "2026-11-27")).toBe(true);
  });

  test("keeps the last funnel shown while the rows for a new date load", async () => {
    let release: (value: V3UniverseMembers) => void = () => {};
    renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    jest.mocked(fetchV3UniverseMembers).mockReturnValue(new Promise((resolve) => (release = resolve)));
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-26" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-26"));
    expect(screen.getByTestId("v3-universe-funnel-matched")).toHaveTextContent("412 matched");
    expect(screen.queryByTestId("v3-universe-funnel-pending")).toBeNull();
    release({ ...MEMBERS, as_of: "2026-11-26", requested_as_of: "2026-11-26" });
    await waitFor(() => expect(fetchUniverseFunnel).toHaveBeenLastCalledWith(doc, "2026-11-26", expect.anything()));
  });

  test("says there is nothing to count before the first session", async () => {
    jest
      .mocked(fetchV3UniverseMembers)
      .mockImplementation(async (_doc, asOf) =>
        asOf === "1990-01-02" ? { ...MEMBERS, as_of: null, requested_as_of: asOf, rows: [], count: 0, sectors: null } : MEMBERS,
      );
    renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "1990-01-02" } });
    expect(await screen.findByTestId("v3-universe-funnel-no-session")).toHaveTextContent(
      "No screener session on or before 1990-01-02",
    );
    expect(screen.queryByTestId("v3-universe-funnel")).toBeNull();
  });

  test("counts the picked date when the rows fail", async () => {
    jest.mocked(fetchV3UniverseMembers).mockRejectedValue(new Error("Preview failed"));
    renderResults();
    await waitFor(() => expect(fetchUniverseFunnel).toHaveBeenCalledWith(doc, "2026-11-27", expect.anything()));
  });

  test("editing a definition the query uses recounts the funnel", async () => {
    const { rerenderDoc } = renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    const before = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    rerenderDoc({ ...doc, defs: { ...doc.defs, added_def: { lit: 1 } } } as unknown as V3Document);
    await waitFor(() => expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBeGreaterThan(before), { timeout: 2_000 });
  });

  test("editing the query recounts the funnel, without a backtest", async () => {
    const { rerenderDoc } = renderResults();
    await screen.findByTestId("v3-universe-funnel-matched");
    const before = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    const edited = { ...doc, params: { ...doc.params, edited_param: { type: "number", value: 1 } } } as V3Document;
    rerenderDoc(edited);
    await waitFor(() => expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBeGreaterThan(before), { timeout: 2_000 });
    expect(jest.mocked(fetchUniverseFunnel).mock.calls.at(-1)![0]).toEqual(edited);
  });

  test("a failed count says so, with Retry", async () => {
    jest.mocked(fetchUniverseFunnel).mockRejectedValueOnce(new Error("The funnel scan ran past its 30-second limit and was stopped."));
    renderResults();
    const error = await screen.findByTestId("v3-universe-funnel-error");
    expect(error).toHaveTextContent("Could not count the funnel");
    expect(error).toHaveTextContent("30-second limit");
    fireEvent.click(within(error).getByRole("button", { name: /Retry/ }));
    expect(await screen.findByTestId("v3-universe-funnel-matched")).toHaveTextContent("412 matched");
  });
});
