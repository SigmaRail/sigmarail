import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchBacktestRuns, fetchTickerCandles } from "../../api/backtests";
import { fetchRunFacts } from "../../api/runFacts";
import { fetchAsOfRange } from "../../api/screens";
import { fetchV3UniverseHistory, fetchV3UniverseMembers, type V3UniverseMembers } from "../../api/strategyV3";
import { ApiError } from "../../api/httpErrors";
import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
import { fetchUniverseAfterRules } from "../../api/universeAfterRules";
import type { ChartOrigin } from "../../routes";
import { V3UniverseResults } from "./V3UniverseResults";
import type { V3Document } from "./v3Document";

jest.mock("../../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchUniverseRangeSummary: jest.fn(),
  fetchUniverseSectorRangeSummary: jest.fn(),
  fetchStockIntrospection: jest.fn(() => new Promise(() => {})),
  fetchScreenSparklines: jest.fn(async () => ({ as_of: "2026-11-27", weeks: 26, series: {} })),
}));
jest.mock("../../api/stockSummary", () => ({ fetchStockLinks: jest.fn(() => new Promise(() => {})) }));
jest.mock("../../api/strategyV3", () => ({
  fetchV3UniverseMembers: jest.fn(),
  fetchV3UniverseHistory: jest.fn(),
}));
jest.mock("../../api/backtests", () => ({ fetchTickerCandles: jest.fn(), fetchBacktestRuns: jest.fn() }));
jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
jest.mock("../../api/universeAfterRules", () => ({
  ...jest.requireActual("../../api/universeAfterRules"),
  fetchUniverseAfterRules: jest.fn(),
}));
const ONCE_REASON =
  "A Universe rule here acts only once per run, so its members depend on the run's history; run a backtest to see them.";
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
      { sector: "Technology", count: 2, tickers: ["AAA", "BBB"], rs_rating: metric(98), atr_14_pct: metric(5) },
      { sector: "Energy", count: 1, tickers: ["CCC"], rs_rating: metric(95), atr_14_pct: null },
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

function renderResults(
  chartOrigin: ChartOrigin | null = null,
  document: V3Document = doc,
  savedRevision: { irId: string; hash: string } | null = null,
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (d: V3Document) => (
    <QueryClientProvider client={client}>
      <V3UniverseResults doc={d} chartOrigin={chartOrigin} savedRevision={savedRevision} />
    </QueryClientProvider>
  );
  const result = render(tree(document));
  return { ...result, client, rerenderDoc: (d: V3Document) => result.rerender(tree(d)) };
}

beforeEach(() => {
  jest.mocked(fetchUniverseAfterRules).mockReset();
  jest.mocked(fetchUniverseAfterRules).mockResolvedValue({ refused: { code: "once_rule", reason: ONCE_REASON, problems: [] } });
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

test("membership chart, then the sector table for the session, then the rows with the funnel line (#750)", async () => {
  const { container } = renderResults();

  // Membership over time: the v3 history of the document's query, as query rows with the sector
  // mix; no price chart, no benchmark (#750).
  await waitFor(() => expect(fetchV3UniverseHistory).toHaveBeenCalled());
  expect(jest.mocked(fetchV3UniverseHistory).mock.calls[0]![0]).toEqual(doc);
  const chart = await screen.findByRole("img", { name: /stacked sector membership/ });
  expect(screen.queryByTestId("price-engine")).toBeNull();
  expect(screen.getByTestId("v3-universe-membership")).toHaveTextContent("Query rows");
  // The selected session is marked on the chart; the latest by default.
  await waitFor(() => expect(chart.querySelector('[data-testid="sector-chart-mark"]')?.getAttribute("data-date")).toBe("2026-11-27"));
  // No preview (refused) and no run: the note says why, in the record's words (ADR 0097 rule 3).
  expect(await screen.findByTestId("v3-universe-after-rules-refused")).toHaveTextContent(ONCE_REASON);
  // The chart's stats line names its line as the legend does, in plain words (#810 review).
  expect(screen.getByTestId("v3-universe-membership")).toHaveTextContent("Average 2.5 query rows · 2 of 251 sessions shown");
  // The window it covers, written as every Studio page writes dates (#1003); its ends follow today, so the form is checked.
  expect(screen.getByTestId("membership-summary").textContent).toMatch(/· \d{1,2} [A-Z][a-z]{2} \d{4} → \d{1,2} [A-Z][a-z]{2} \d{4}$/);

  // The session named above the sector table.
  expect(await screen.findByTestId("v3-universe-session")).toHaveTextContent("Query rows on 27 Nov 2026");
  const sectorTable = await screen.findByTestId("universe-sector-mix");
  expect(within(sectorTable).getByText(/Share of 3 rows/)).toBeTruthy();
  expect(within(sectorTable).queryByText("Score median")).toBeNull();

  // The rows on the latest session, with exactly the query's fields, the funnel line on top.
  expect(fetchV3UniverseMembers).toHaveBeenCalledWith(doc, "2026-11-27");
  const rows = screen.getByTestId("v3-universe-rows");
  expect(within(rows).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["ticker", "rs_rating", "close"]);
  await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent(/^412 matched, limit keeps 50$/));
  // No membership claimed from the query alone (#750 data amendment).
  expect(screen.getByRole("region", { name: "Result table" })).not.toHaveTextContent("members");

  // In page order: chart, sectors, rows.
  const order = [screen.getByTestId("v3-universe-membership"), sectorTable, rows];
  for (let i = 1; i < order.length; i++) {
    expect(order[i - 1]!.compareDocumentPosition(order[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
  expect(container.textContent).not.toContain("Membership history");
});

test("a sector filters the rows; its members expand inline (#750)", async () => {
  jest.mocked(fetchV3UniverseMembers).mockResolvedValue({
    ...MEMBERS,
    fields: ["ticker", "sector", "rs_rating"],
    rows: [
      { ticker: "AAA", sector: "Technology", rs_rating: 99 },
      { ticker: "BBB", sector: "Technology", rs_rating: 97 },
      { ticker: "CCC", sector: "Energy", rs_rating: 95 },
    ],
  });
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  await within(rows).findByText("CCC");
  const sectorTable = screen.getByTestId("universe-sector-mix");
  fireEvent.click(within(sectorTable).getByRole("button", { name: "Energy" }));
  await waitFor(() => expect(within(rows).queryByText("AAA")).toBeNull());
  expect(within(rows).getByText("CCC")).toBeTruthy();
  expect(within(sectorTable).getByRole("button", { name: "Energy" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Every sector" }));
  await within(rows).findByText("AAA");

  fireEvent.click(within(sectorTable).getByRole("button", { name: "Show Technology members" }));
  expect(sectorTable.querySelector('[data-sector-members="Technology"]')).toHaveTextContent("AAA, BBB");
});

test("a sector filters the rows of a query that returns no sector, by the sector table's own members (#1207)", async () => {
  // MEMBERS' rows carry ticker, rs_rating and close only: the sectors come from the summary.
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  await within(rows).findByText("CCC");
  const sectorTable = screen.getByTestId("universe-sector-mix");
  fireEvent.click(within(sectorTable).getByRole("button", { name: "Technology" }));
  await waitFor(() => expect(within(rows).queryByText("CCC")).toBeNull());
  expect(within(rows).getByText("AAA")).toBeTruthy();
  expect(within(rows).getByText("BBB")).toBeTruthy();
  expect(screen.getByText(/showing 2 in Technology/)).toBeTruthy();

  fireEvent.click(within(sectorTable).getByRole("button", { name: "Show Energy members" }));
  expect(sectorTable.querySelector('[data-sector-members="Energy"]')).toHaveTextContent("CCC");
});

test("a click on the chart picks the session for the sectors and rows", async () => {
  jest
    .mocked(fetchV3UniverseMembers)
    .mockImplementation(async (_doc, asOf) => ({ ...MEMBERS, as_of: asOf, requested_as_of: asOf }));
  renderResults();
  const chart = await screen.findByRole("img", { name: /stacked sector membership/ });
  chart.getBoundingClientRect = () => ({ left: 0, width: 1000, top: 0, height: 100, right: 1000, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
  fireEvent.click(chart, { clientX: 0 });
  await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-26"));
  expect(await screen.findByTestId("v3-universe-session")).toHaveTextContent("Query rows on 26 Nov 2026 (picked)");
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

test("the pinned ticker cell shades with its row when selected and on hover (#827 review)", async () => {
  renderResults();
  const rows = await screen.findByTestId("v3-universe-rows");
  const link = await within(rows).findByRole("link", { name: "BBB" });
  const shade = () => within(rows).getByRole("link", { name: "BBB" }).closest("td")!.querySelector("[data-ticker-shade]")!;
  expect(link.closest("tr")!.className).toContain("group");
  expect(shade().getAttribute("class")).toContain("group-hover:bg-muted/50");
  expect(shade().getAttribute("class")).not.toContain("bg-accent/10");
  fireEvent.click(link);
  await waitFor(() => expect(shade().getAttribute("class")).toContain("bg-accent/10"));
  expect(link.closest("tr")!.className).toContain("bg-accent/10");
});

describe("the Universe funnel line (issue #506, #833)", () => {
  test("says only how many matched when the limit cuts nothing", async () => {
    jest.mocked(fetchUniverseFunnel).mockResolvedValue({ ...FUNNEL, limit: null, members: 412 });
    renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent(/^412 matched$/));
  });

  test("a date picked for the results counts the funnel and the rows for that date", async () => {
    jest
      .mocked(fetchV3UniverseMembers)
      .mockImplementation(async (_doc, asOf) => ({ ...MEMBERS, as_of: asOf, requested_as_of: asOf }));
    renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-26" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-26"));
    await waitFor(() => expect(fetchUniverseFunnel).toHaveBeenLastCalledWith(doc, "2026-11-26", expect.anything()));
  });

  test("a date with no session counts the session the rows show, not the empty date", async () => {
    jest
      .mocked(fetchV3UniverseMembers)
      .mockImplementation(async (_doc, asOf) => ({ ...MEMBERS, as_of: "2026-11-27", requested_as_of: asOf }));
    renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-29" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-29"));
    await screen.findByText("No session on 2026-11-29; showing 2026-11-27.");
    expect(jest.mocked(fetchUniverseFunnel).mock.calls.every(([, date]) => date === "2026-11-27")).toBe(true);
  });

  test("keeps the last funnel shown while the rows for a new date load", async () => {
    let release: (value: V3UniverseMembers) => void = () => {};
    renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    jest.mocked(fetchV3UniverseMembers).mockReturnValue(new Promise((resolve) => (release = resolve)));
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-26" } });
    await waitFor(() => expect(fetchV3UniverseMembers).toHaveBeenLastCalledWith(doc, "2026-11-26"));
    expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("412 matched");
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
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "1990-01-02" } });
    expect(await screen.findByTestId("v3-universe-funnel-no-session")).toHaveTextContent(
      "No screener session on or before 1990-01-02",
    );
    expect(screen.queryByTestId("v3-universe-funnel-line")).toBeNull();
  });

  test("counts the picked date when the rows fail", async () => {
    jest.mocked(fetchV3UniverseMembers).mockRejectedValue(new Error("Preview failed"));
    renderResults();
    await waitFor(() => expect(fetchUniverseFunnel).toHaveBeenCalledWith(doc, "2026-11-27", expect.anything()));
  });

  test("editing a definition the query uses recounts the funnel", async () => {
    const { rerenderDoc } = renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    const before = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    rerenderDoc({ ...doc, defs: { ...doc.defs, added_def: { lit: 1 } } } as unknown as V3Document);
    await waitFor(() => expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBeGreaterThan(before), { timeout: 2_000 });
  });

  test("editing the query recounts the funnel, without a backtest", async () => {
    const { rerenderDoc } = renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("matched"));
    const before = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    const edited = { ...doc, params: { ...doc.params, edited_param: { type: "number", value: 1 } } } as V3Document;
    rerenderDoc(edited);
    await waitFor(() => expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBeGreaterThan(before), { timeout: 2_000 });
    expect(jest.mocked(fetchUniverseFunnel).mock.calls.at(-1)![0]).toEqual(edited);
  });
});

describe("members after the rules, from a run of this revision (#750 data amendment)", () => {
  const REV = { irId: "rs-leaders", hash: "sha256:rev1" };
  const trace = (symbol: string, included: boolean, rule: string, kind: "include" | "exclude") => ({
    symbol,
    included,
    rules: [{ id: rule, status: "matched", effects: [{ kind }] }],
  });

  beforeEach(() => {
    jest.mocked(fetchBacktestRuns).mockClear();
    jest.mocked(fetchRunFacts).mockClear();
    jest.mocked(fetchBacktestRuns).mockResolvedValue([
      { run_id: "7bbffb95abcdef", ir_content_hash: "sha256:rev1", status: "done", period_start: "2026-11-27", period_end: "2026-11-30" },
    ] as any);
    jest.mocked(fetchRunFacts).mockImplementation(async (req: any) => {
      if (req.view === "overview") {
        return {
          next_cursor: null,
          rows: [
            // Decision sessions read the session before (trade at the open): keyed by data date.
            { session: "2026-11-27", data_through: "2026-11-26", skipped: null, counts: { universe_members: 1 } },
            { session: "2026-11-30", data_through: "2026-11-27", skipped: null, counts: { universe_members: 2 } },
          ],
        } as any;
      }
      expect(req).toMatchObject({ view: "universe", from: "2026-11-30", to: "2026-11-30" });
      return {
        next_cursor: null,
        rows: [
          {
            session: "2026-11-30",
            skipped: null,
            traces: [trace("AAA", true, "u1", "include"), trace("BBB", true, "u1", "include"), trace("CCC", false, "u2", "exclude")],
          },
        ],
      } as any;
    });
  });

  test("with the preview refused, draws the run's line, says why, and words each row's outcome (#812)", async () => {
    renderResults(null, doc, REV);
    expect(await screen.findByTestId("sector-chart-after-rules-legend")).toHaveTextContent(
      "Members after rules (from this version's backtest, 27 Nov 2026 → 30 Nov 2026)",
    );
    expect(fetchBacktestRuns).toHaveBeenCalledWith(expect.objectContaining({ irId: "rs-leaders", irContentHash: "sha256:rev1" }));
    expect(await screen.findByTestId("v3-universe-after-rules-refused")).toHaveTextContent(
      `${ONCE_REASON} Members after the rules below are from the latest run of the saved strategy.`,
    );
    const rows = screen.getByTestId("v3-universe-rows");
    await waitFor(() =>
      expect(within(rows).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
        "ticker", "rs_rating", "close", "Included", "Outcome",
      ]),
    );
    const ccc = within(rows).getByText("CCC").closest("tr")!;
    expect(ccc).toHaveTextContent("Excluded");
    expect(ccc).toHaveTextContent("Left out by: u2");
    expect(within(rows).getByText("AAA").closest("tr")!).toHaveTextContent("Kept by: Include query rows");
    expect(screen.queryByText(/Deciding rule/)).toBeNull();
    expect(await screen.findByTestId("v3-universe-run-members")).toHaveTextContent("· 2 members");
  });

  test("a run of another revision claims nothing", async () => {
    jest.mocked(fetchBacktestRuns).mockResolvedValue([{ run_id: "old", ir_content_hash: "sha256:old", status: "done" }] as any);
    renderResults(null, doc, REV);
    await waitFor(() => expect(fetchBacktestRuns).toHaveBeenCalled());
    expect(await screen.findByTestId("v3-universe-after-rules-note")).toBeTruthy();
    expect(fetchRunFacts).not.toHaveBeenCalled();
    const rows = screen.getByTestId("v3-universe-rows");
    await within(rows).findByText("AAA");
    expect(within(rows).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["ticker", "rs_rating", "close"]);
  });

  test("plots the run's counts only on the sessions the chart shows (#881)", async () => {
    jest.mocked(fetchV3UniverseHistory).mockResolvedValueOnce({
      start_date: "2025-11-27",
      end_date: "2026-11-30",
      dates: ["2026-11-20", "2026-11-27", "2026-11-30"],
      member_counts: [2, 2, 3],
      sector_counts: [
        { date: "2026-11-20", sector: "Technology", count: 2 },
        { date: "2026-11-27", sector: "Technology", count: 2 },
        { date: "2026-11-30", sector: "Technology", count: 3 },
      ],
      summary: { trading_days: 300, points: 3, sampled: true, avg_members_per_day: 2.3 },
    } as any);
    renderResults(null, doc, REV);
    const line = await screen.findByTestId("sector-chart-after-rules");
    // The run read 2026-11-26 and 2026-11-27; only 11-27 is a session the chart shows.
    expect(line.getAttribute("points")!.trim().split(" ")).toHaveLength(1);
    expect(screen.getByTestId("sector-chart-after-rules-legend")).toHaveTextContent("Members after rules (from this version's backtest");
  });

  test("a run outside the window keeps its legend, saying to widen the window (#810 review)", async () => {
    jest.mocked(fetchV3UniverseHistory).mockResolvedValueOnce({
      start_date: "2025-01-01",
      end_date: "2025-06-30",
      dates: ["2025-06-27", "2025-06-30"],
      member_counts: [2, 3],
      sector_counts: [
        { date: "2025-06-27", sector: "Technology", count: 2 },
        { date: "2025-06-30", sector: "Technology", count: 3 },
      ],
      summary: { trading_days: 120, points: 2, sampled: true, avg_members_per_day: 2.5 },
    } as any);
    renderResults(null, doc, REV);
    expect(await screen.findByTestId("sector-chart-after-rules-legend")).toHaveTextContent(
      "Members after rules: this version's backtest covers 27 Nov 2026 → 30 Nov 2026; widen the window",
    );
    expect(screen.queryByTestId("sector-chart-after-rules")).toBeNull();
  });

  test("unsaved edits (no saved revision) look for no run", async () => {
    renderResults();
    await screen.findByTestId("v3-universe-rows");
    expect(fetchBacktestRuns).not.toHaveBeenCalled();
  });
});

describe("members after the rules for the document as edited (ADR 0097, #812)", () => {
  const preview = (asOf: string) => ({
    start_date: "2025-11-27",
    end_date: "2026-11-27",
    sessions: 2,
    bucket: "session",
    series_label: "mean over sessions",
    points: [
      { bucket_start: "2026-11-26", bucket_end: "2026-11-26", last_session: "2026-11-26", sessions: 1, members_after_rules: 1, members_after_rules_min: 1, members_after_rules_max: 1, query_members: 2 },
      { bucket_start: "2026-11-27", bucket_end: "2026-11-27", last_session: "2026-11-27", sessions: 1, members_after_rules: 2, members_after_rules_min: 2, members_after_rules_max: 2, query_members: 3 },
    ],
    members: {
      as_of: asOf,
      count: 2,
      fields: ["ticker"],
      rows: [
        { ticker: "AAA", included: true, matched: [{ id: "u1", effects: ["include"] }], statuses: [] },
        { ticker: "BBB", included: true, matched: [{ id: "u1", effects: ["include"] }], statuses: [] },
        { ticker: "CCC", included: false, matched: [{ id: "u1", effects: ["include"] }, { id: "u2", effects: ["exclude"] }], statuses: [] },
      ],
    },
    note: "Members for the strategy as edited, read on each data date before Alpha.",
    regime_note: "The regime is replayed from 2025-11-27, as a backtest over this range starts; a run that started earlier can differ in the first 3 sessions.",
  });

  test("draws the preview's line, shows its notes, and words each row's outcome from matched", async () => {
    jest.mocked(fetchUniverseAfterRules).mockImplementation(async (_doc, _window, asOf) => preview(asOf ?? "2026-11-27"));
    renderResults();
    expect(await screen.findByTestId("sector-chart-after-rules-legend")).toHaveTextContent(
      "Members after rules (preview of the strategy as edited)",
    );
    expect(screen.getByTestId("v3-universe-after-rules-note")).toHaveTextContent("before Alpha");
    expect(screen.getByTestId("v3-universe-regime-note")).toHaveTextContent("replayed from 2025-11-27");
    const rows = screen.getByTestId("v3-universe-rows");
    await waitFor(() => expect(within(rows).getByText("CCC").closest("tr")!).toHaveTextContent("Left out by: u2"));
    expect(within(rows).getByText("AAA").closest("tr")!).toHaveTextContent("Kept by: Include query rows");
    expect(await screen.findByTestId("v3-universe-run-members")).toHaveTextContent("· 2 members");
    // The edited document, the chart's window and the shown session are what is asked for.
    const [, window, asOf] = jest.mocked(fetchUniverseAfterRules).mock.calls.at(-1)!;
    expect(window.end_date).toBe("2026-11-27");
    expect(asOf).toBe("2026-11-27");
    // No run is read while the preview answers.
    expect(fetchBacktestRuns).not.toHaveBeenCalled();
  });

  test("a refusal for Check problems lists them", async () => {
    jest.mocked(fetchUniverseAfterRules).mockResolvedValue({
      refused: {
        code: "check_problems",
        reason: "Fix the Universe's problems to see its members after the rules.",
        problems: [{ code: "x", path: "universe.rules[id=u1].when", message: "This condition is empty." }],
      },
    });
    renderResults();
    await waitFor(() => expect(screen.getByTestId("v3-universe-after-rules-note")).toHaveTextContent("Fix the Universe's problems"));
    expect(screen.getByTestId("v3-universe-after-rules-note")).toHaveTextContent("This condition is empty.");
  });

  test("a refusal leaves out look-back problems, which stand at their fields, and says any other once (#1385)", async () => {
    const lookBack = { code: "unsupported_look_back", message: "Universe can't use Revenue while it also looks back." };
    const empty = { code: "x", message: "This condition is empty." };
    jest.mocked(fetchUniverseAfterRules).mockResolvedValue({
      refused: {
        code: "check_problems",
        reason: "Fix the Universe's problems to see its members after the rules.",
        problems: [
          { ...lookBack, path: "universe.query.order_by[0]" },
          { ...lookBack, path: "universe.query.fields.score" },
          { ...empty, path: "universe.rules[id=u1].when" },
          { ...empty, path: "universe.rules[id=u2].when" },
        ],
      },
    });
    renderResults();
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent("Fix the Universe's problems");
    expect(within(note).getAllByRole("listitem").map((item) => item.textContent)).toEqual([empty.message]);
  });

  test("an empty sort key leaves no note under the chart, only the chart's own sentence (#1436)", async () => {
    const TOO_LONG = "Pick a shorter range to see the members after the rules.";
    const answers = async (_doc: unknown, window: { start_date: string }, asOf?: string | null) =>
      window.start_date < "2026-01-01"
        ? { refused: { code: "range_too_long", reason: TOO_LONG, problems: [] } }
        : preview(asOf ?? "2026-11-27");
    jest.mocked(fetchUniverseAfterRules).mockImplementation(answers as typeof fetchUniverseAfterRules);
    const { rerenderDoc } = renderResults();
    const note = () => screen.queryByTestId("v3-universe-after-rules-note");
    // A range that is too long, with no empty key: the served refusal stays.
    await waitFor(() => expect(note()).toHaveTextContent(TOO_LONG));
    fireEvent.click(within(screen.getByTestId("v3-universe-membership")).getByRole("button", { name: "6M" }));
    const query = doc.universe.query!;
    const withKey = { ...doc, universe: { ...doc.universe, query: { ...query, order_by: [...query.order_by!, { expr: null, direction: "desc" as const }] } } };
    rerenderDoc(withKey as V3Document);
    expect(await screen.findByText("This chart can't load until the empty sort key is filled in or removed.")).toBeTruthy();
    expect(note()).toBeNull();
    expect(screen.queryByTestId("v3-universe-regime-note")).toBeNull();
    expect(document.body.textContent).not.toContain(TOO_LONG);
    // Removing the key brings the preview and its notes back.
    rerenderDoc(doc);
    await waitFor(() => expect(note()).toHaveTextContent("before Alpha"));
    expect(document.body.textContent).not.toContain(TOO_LONG);
  });
});


describe("the query's rows and dates in the shared states (#1000)", () => {
  test("a failed load of the rows says so with Try again, never as an empty table", async () => {
    jest.mocked(fetchV3UniverseMembers).mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null)).mockResolvedValueOnce(MEMBERS);
    renderResults();
    await screen.findByText(/^Couldn't load the query's rows\./);
    const failed = screen.getByTestId("v3-universe-rows-state");
    expect(failed).toHaveTextContent(/^Couldn't load the query's rows\. The server took too long to answer\.Try again$/);
    expect(screen.queryByText("No members for this date.")).toBeNull();
    // The rows table draws no loading text of its own under a failure (Architect on b0906863).
    expect(screen.getByTestId("v3-universe-rows")).not.toHaveTextContent(/Loading/);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("AAA")).toBeTruthy();
  });

  test("a failed refetch of the same date shows the failure, not that date's rows (Architect on ade12acd)", async () => {
    const { client } = renderResults();
    expect(await screen.findByText("AAA")).toBeTruthy();
    jest.mocked(fetchV3UniverseMembers).mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null));
    await act(async () => {
      await client.refetchQueries({ queryKey: ["v3-universe-members"] });
    });
    expect(await screen.findByText(/^Couldn't load the query's rows\./)).toBeTruthy();
    expect(within(screen.getByTestId("v3-universe-rows")).queryByText("AAA")).toBeNull();
    expect(screen.getByTestId("v3-universe-rows")).not.toHaveTextContent(/Loading/);
  });

  test("says it is loading the query's rows while they are on their way", async () => {
    jest.mocked(fetchV3UniverseMembers).mockReturnValue(new Promise(() => undefined));
    renderResults();
    expect(await screen.findByTestId("v3-universe-rows-state")).toHaveTextContent(/^Loading the query's rows…$/);
  });

  test("says it is loading the market dates, and a failed load has Try again", async () => {
    jest.mocked(fetchAsOfRange).mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null));
    renderResults();
    await screen.findByText(/^Couldn't load the market dates\./);
    const failed = screen.getByTestId("v3-universe-dates-state");
    expect(failed).toHaveTextContent(/^Couldn't load the market dates\. The server took too long to answer\.Try again$/);
  });

  test("while the rows refetch, Updating… sits beside the count, not at the line's end (designer on ade12acd)", async () => {
    const { client } = renderResults();
    expect(await screen.findByText("AAA")).toBeTruthy();
    jest.mocked(fetchV3UniverseMembers).mockReturnValue(new Promise(() => undefined));
    act(() => {
      void client.refetchQueries({ queryKey: ["v3-universe-members"] });
    });
    const badge = (await screen.findByText("Updating…")).closest("[role=status]")!;
    expect(badge.parentElement).toBe(screen.getByTestId("v3-universe-funnel-line").parentElement);
  });
});



describe("the chart grid in Universe results (#1197)", () => {
  const AFTER_RULES = {
    start_date: "2025-11-27",
    end_date: "2026-11-27",
    sessions: 1,
    bucket: "session",
    series_label: "mean over sessions",
    points: [
      { bucket_start: "2026-11-27", bucket_end: "2026-11-27", last_session: "2026-11-27", sessions: 1, members_after_rules: 2, members_after_rules_min: 2, members_after_rules_max: 2, query_members: 3 },
    ],
    members: {
      as_of: "2026-11-27",
      count: 2,
      fields: ["ticker"],
      rows: [
        { ticker: "AAA", included: true, matched: [{ id: "u1", effects: ["include"] }], statuses: [] },
        { ticker: "BBB", included: true, matched: [{ id: "u1", effects: ["include"] }], statuses: [] },
        { ticker: "CCC", included: false, matched: [{ id: "u1", effects: ["include"] }, { id: "u2", effects: ["exclude"] }], statuses: [] },
      ],
    },
    note: "Members for the strategy as edited, read on each data date before Alpha.",
    regime_note: null,
  };

  function renderView(view: "list" | "grid", onViewChange = jest.fn()) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = (v: "list" | "grid") => (
      <QueryClientProvider client={client}>
        <V3UniverseResults doc={doc} view={v} onViewChange={onViewChange} />
      </QueryClientProvider>
    );
    const result = render(tree(view));
    return { ...result, onViewChange, showView: (v: "list" | "grid") => result.rerender(tree(v)) };
  }
  const cardTickers = () =>
    screen.getAllByTestId("screen-card").map((card) => within(card).getByRole("link", { name: /^(AAA|BBB|CCC)$/ }).textContent);

  test("the switch ends the results heading line, after Session, and says which view is on", async () => {
    const { onViewChange } = renderView("grid");
    const heading = await screen.findByTestId("v3-universe-session");
    const line = heading.parentElement!;
    const switcher = within(line).getByTestId("results-view-switch");
    expect(line.lastElementChild!.contains(switcher)).toBe(true);
    expect(line.querySelector("input[aria-label='Results date']")!.compareDocumentPosition(switcher) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(switcher).getByRole("button", { name: "Chart grid view" })).toHaveAttribute("aria-pressed", "true");
    expect(within(switcher).getByRole("button", { name: "List view" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(within(switcher).getByRole("button", { name: "List view" }));
    expect(onViewChange).toHaveBeenCalledWith("list");
  });

  test("cards in the list's order, each saying Included or Excluded, with the members count", async () => {
    jest.mocked(fetchUniverseAfterRules).mockResolvedValue(AFTER_RULES as any);
    renderView("grid");
    await waitFor(() => expect(screen.getAllByTestId("card-verdict")).toHaveLength(3));
    expect(cardTickers()).toEqual(["AAA", "BBB", "CCC"]);
    expect(screen.getAllByTestId("card-verdict").map((chip) => chip.textContent)).toEqual(["Included", "Included", "Excluded"]);
    expect(screen.getAllByTestId("screen-card").map((card) => card.getAttribute("data-verdict"))).toEqual(["included", "included", "excluded"]);
    expect(screen.getByTestId("v3-universe-run-members")).toHaveTextContent("· 2 members");
    expect(screen.queryByTestId("v3-universe-rows")).toBeNull();
  });

  test("a sort picked in the list carries to the grid", async () => {
    const { showView } = renderView("list");
    const rows = await screen.findByTestId("v3-universe-rows");
    await within(rows).findByText("AAA");
    fireEvent.click(within(rows).getByRole("button", { name: /close/ }));
    showView("grid");
    expect(cardTickers()).toEqual(["BBB", "CCC", "AAA"]);
  });

  test("a card opens the quick look at its row with the Outcome words; Close leaves that card selected", async () => {
    jest.mocked(fetchUniverseAfterRules).mockResolvedValue(AFTER_RULES as any);
    renderView("grid");
    await waitFor(() => expect(screen.getAllByTestId("card-verdict")).toHaveLength(3));
    fireEvent.click(screen.getAllByTestId("screen-card")[2]!);
    const look = await screen.findByTestId("v3-quick-look");
    expect(look).toHaveTextContent("Row 3 of 3");
    expect(within(look).getByTestId("v3-quick-look-verdict")).toHaveTextContent(/^IncludedExcludedOutcomeLeft out by: u2$/);
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(screen.getByTestId("v3-quick-look")).toHaveTextContent("Row 2 of 3");
    expect(within(screen.getByTestId("v3-quick-look")).getByTestId("v3-quick-look-verdict")).toHaveTextContent(
      /^IncludedIncludedOutcomeKept by: Include query rows$/,
    );
    fireEvent.click(within(screen.getByTestId("v3-quick-look")).getByRole("button", { name: "Close quick look" }));
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();
    expect(screen.getAllByTestId("screen-card").map((card) => card.getAttribute("data-selected"))).toEqual([null, "true", null]);
  });

  test("no rows show the list's words, never an empty grid", async () => {
    jest.mocked(fetchV3UniverseMembers).mockResolvedValue({ ...MEMBERS, rows: [], count: 0 });
    renderView("grid");
    expect(await screen.findByTestId("v3-universe-no-cards")).toHaveTextContent(/^No members for this date\.$/);
    expect(screen.queryByTestId("screen-cards")).toBeNull();
  });

  test("a failed load shows the same state as the list, not cards", async () => {
    jest.mocked(fetchV3UniverseMembers).mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null));
    renderView("grid");
    await screen.findByText(/^Couldn't load the query's rows\./);
    expect(screen.getByTestId("v3-universe-rows-state")).toHaveTextContent(/^Couldn't load the query's rows\. The server took too long to answer\.Try again$/);
    expect(screen.queryByTestId("screen-cards")).toBeNull();
  });
});
