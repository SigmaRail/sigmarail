/**
 * #1142 T4: one query reads the same on Strategy → Universe and on the Screener (ADR 0113 rule 2):
 * the same sentences, the same "left · alone · unknown" on each row and the same "top N of M",
 * from the same funnel request; and the same condition charts over the same period, from the same
 * condition-counts request (#1143). Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { fetchAsOfRange } from "../api/screens";
import { fetchV3Authoring, fetchV3UniverseHistory, fetchV3UniverseMembers, validateV3Document } from "../api/strategyV3";
import { fetchUniverseFunnel, type UniverseFunnel } from "../api/universeFunnel";
import { fetchConditionCounts, type ConditionCounts } from "../api/conditionCounts";
import { ConditionPeriodProvider } from "../components/strategyV3/V3ConditionCharts";
import { V3StrategyEditor } from "../components/strategyV3/V3StrategyEditor";
import { V3UniverseResults } from "../components/strategyV3/V3UniverseResults";
import { screenDocument } from "../components/strategyV3/screenDocument";
import type { V3Authoring, V3Document, V3Query } from "../components/strategyV3/v3Document";
import { InlineScreenerPanel } from "../components/workbench/InlineScreenerPanel";

jest.mock("../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchUniverseRangeSummary: jest.fn(),
  fetchUniverseSectorRangeSummary: jest.fn(),
  fetchScreenSparklines: jest.fn(),
  deleteSavedScreen: jest.fn(),
  fetchStockIntrospection: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../api/strategyV3", () => ({
  fetchV3UniverseMembers: jest.fn(),
  fetchV3UniverseHistory: jest.fn(),
  fetchV3Authoring: jest.fn(),
  validateV3Document: jest.fn(),
}));
jest.mock("../api/backtests", () => ({ fetchTickerCandles: jest.fn(), fetchBacktestRuns: jest.fn().mockResolvedValue([]) }));
jest.mock("../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
jest.mock("../api/universeFunnel", () => ({
  fetchUniverseFunnel: jest.fn(),
  UniverseFunnelError: class UniverseFunnelError extends Error {},
}));
jest.mock("../api/conditionCounts", () => ({
  ...jest.requireActual("../api/conditionCounts"),
  fetchConditionCounts: jest.fn(),
}));
jest.mock("../components/workbench/SectorMembershipAreaChart", () => ({
  SectorMembershipAreaChart: ({ dates, memberCounts }: { dates: string[]; memberCounts: number[] }) => (
    <p data-testid="membership-points">{dates.map((d, i) => `${d}: ${memberCounts[i]}`).join(", ")}</p>
  ),
}));
jest.mock("../components/workbench/StockChartEngine", () => ({ StockChartEngine: () => null }));
jest.mock("../components/workbench/StockIntrospectionPanel", () => ({ StockIntrospectionPanel: () => null }));

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const example = read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json"));
const exprText = read<Record<string, Record<string, string>>>(join(SPEC, "tests/fixtures/editing/describe-expressions.json"))["trend-template-breakout"]!;
// The example's Universe query, which names no parameter or definition: a screen (ADR 0113 rule 1).
const QUERY = example.universe.query as V3Query;
const DOC = screenDocument(QUERY);

const FUNNEL: UniverseFunnel = {
  as_of: "2026-11-27",
  rows_scanned: 5210,
  lines: [
    { path: "universe.query.where.items[0]", text: "a", after: 980, removes_alone: 300, redundant: false, true: 980, false: 4100, unknown: 130 },
    { path: "universe.query.where.items[1]", text: "b", after: 412, removes_alone: 0, redundant: true, true: 4900, false: 310, unknown: 0 },
    { path: "universe.query.where.items[2]", text: "c", after: 412, removes_alone: 7, redundant: false, true: 4000, false: 1210, unknown: 0 },
  ],
  matched: 412,
  limit: 50,
  members: 50,
};

const stat = (values: (number | null)[]) => ({ mean: values, least: values, most: values });
/** The reader's answer over the two sessions: each condition's left and alone on each. */
const COUNTS: ConditionCounts = {
  start: "2026-11-26",
  end: "2026-11-27",
  bucket: "session",
  limit: 50,
  summary: { sessions: 2, counted: 2, not_counted: 0, query: { scanned: { mean: 5200, least: 5190, most: 5210 }, matched: { mean: 410, least: 408, most: 412 }, members: { mean: 50, least: 50, most: 50 }, cut: { mean: 360, least: 358, most: 362 } } },
  series: {
    bucket: "session",
    start: ["2026-11-26", "2026-11-27"],
    end: ["2026-11-26", "2026-11-27"],
    sessions: [1, 1],
    counted: [1, 1],
    query: { scanned: stat([5190, 5210]), matched: stat([408, 412]), members: stat([50, 50]), cut: stat([358, 362]) },
    lines: [
      { path: "where.items[0]", text: "a", left: stat([1010, 980]), alone: stat([310, 300]), unknown: stat([128, 130]) },
      { path: "where.items[1]", text: "b", left: stat([408, 412]), alone: stat([0, 0]), unknown: stat([0, 0]) },
      { path: "where.items[2]", text: "c", left: stat([408, 412]), alone: stat([9, 7]), unknown: stat([0, 0]) },
      { path: "where.items[3]", text: "d", left: stat([2612, null]), alone: stat([61, null]), unknown: stat([0, null]) },
      { path: "where.items[4]", text: "e", left: stat([null, null]), alone: stat([null, null]), unknown: stat([null, null]) },
    ],
    sectors: [{ sector: "Technology", matched: stat([408, 412]), members: stat([50, 50]) }],
  },
};

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function renderUniverse(doc: V3Document = DOC) {
  return render(
    <QueryClientProvider client={client()}>
      {/* As V3StrategyPanel sets it: no backtest yet, so a new backtest's period (#1143). */}
      <ConditionPeriodProvider source>
      <V3StrategyEditor
        doc={doc}
        onChange={() => undefined}
        authoring={authoring}
        diagnostics={[]}
        activeTab="universe"
        onTabChange={() => undefined}
        expressionDescriptions={exprText}
        universeResults={<V3UniverseResults doc={doc} authoring={authoring} onFieldsChange={() => undefined} />}
      />
      </ConditionPeriodProvider>
    </QueryClientProvider>,
  );
}

function renderScreener() {
  return render(
    <QueryClientProvider client={client()}>
      <InlineScreenerPanel
        query={QUERY}
        loaded
        onQueryChange={() => undefined}
        asOf={null}
        onAsOfChange={() => undefined}
        presets={[]}
        savedScreens={[]}
        onSelectPreset={() => undefined}
        onSelectSaved={() => undefined}
        screenName="Trend template breakout"
        screenKind="Saved screen"
      />
    </QueryClientProvider>,
  );
}

/** What a person reads of the query on the page: each row's sentence and counts, and Keep. */
async function readQuery() {
  await waitFor(() => expect(screen.getAllByTestId("query-condition-counts")).toHaveLength(3));
  await waitFor(() => expect(screen.getByTestId("query-limit-counts")).toHaveTextContent("of 412"));
  const rows = [...document.querySelectorAll<HTMLElement>("[data-condition-path]")].map((row) => ({
    path: row.getAttribute("data-condition-path"),
    sentence: within(row).getByTestId("query-condition-text").textContent,
    counts: within(row).queryByTestId("query-condition-counts")?.textContent ?? null,
  }));
  await waitFor(() => expect(screen.getAllByTestId("condition-chart-max-left")).toHaveLength(4));
  return {
    rows,
    charts: screen.getAllByTestId("condition-chart").map((chart) => ({
      left: within(chart).queryByTestId("condition-chart-max-left")?.textContent ?? null,
      alone: within(chart).queryByTestId("condition-chart-max-alone")?.textContent ?? null,
    })),
    keep: screen.getByTestId("query-keep-row").textContent,
    sort: screen.getByTestId("query-sort-text").textContent,
    scanned: screen.getByTestId("query-funnel-scanned").textContent,
  };
}

beforeEach(() => {
  jest.mocked(fetchAsOfRange).mockResolvedValue(["2026-11-27", "2026-11-26"]);
  jest.mocked(fetchV3Authoring).mockResolvedValue(authoring);
  // The checker's answer for this document: the same descriptions Universe is given.
  jest.mocked(validateV3Document).mockResolvedValue({ valid: true, diagnostics: [], expressions: exprText });
  jest.mocked(fetchV3UniverseMembers).mockResolvedValue({
    as_of: "2026-11-27",
    requested_as_of: "2026-11-27",
    fields: Object.keys(QUERY.fields),
    rows: [{ ticker: "AAA", rs_rating: 99 }],
    count: 1,
    sql_hash: "sha256:x",
    sectors: null,
  } as never);
  jest.mocked(fetchV3UniverseHistory).mockResolvedValue({
    start_date: "2025-11-27",
    end_date: "2026-11-27",
    dates: [],
    member_counts: [],
    sector_counts: [],
    summary: { trading_days: 0, points: 0 },
  } as never);
  jest.mocked(fetchConditionCounts).mockReset();
  jest.mocked(fetchConditionCounts).mockResolvedValue(COUNTS);
  jest.mocked(fetchUniverseFunnel).mockReset();
  jest.mocked(fetchUniverseFunnel).mockResolvedValue(FUNNEL);
});

test("the Screener reads a query exactly as Strategy → Universe does, from the same funnel request", async () => {
  const universe = renderUniverse();
  const onUniverse = await readQuery();
  const universeCall = jest.mocked(fetchUniverseFunnel).mock.calls[0]!;
  universe.unmount();
  jest.mocked(fetchUniverseFunnel).mockClear();

  renderScreener();
  const onScreener = await readQuery();
  const screenerCall = jest.mocked(fetchUniverseFunnel).mock.calls[0]!;

  // Hand-worked from FUNNEL: condition 1 removes 300 alone and 130 are unknown; 2 removes none.
  expect(onScreener.rows.slice(0, 3).map((r) => r.counts)).toEqual([
    "980 left · −300 alone · 130 unknown",
    "412 left · none alone",
    "412 left · −7 alone",
  ]);
  expect(onScreener.keep).toBe("Keep top 50 of 412");
  expect(onScreener.rows[1]!.sentence).toBe("Relative strength rating (percentile 0-100) is at least 80");
  // Both chart the same period; only Universe says where it comes from (#1143, decision 1).
  expect(onUniverse.scanned).toContain("Charts: 26 Nov 2026 – 27 Nov 2026, the period a new backtest starts with ▾");
  expect(onScreener).toEqual({ ...onUniverse, scanned: onUniverse.scanned.replace(", the period a new backtest starts with", "") });
  // One call shape on both screens: the same query, counted on the same session.
  expect(screenerCall[0].universe.query).toEqual(universeCall[0].universe.query);
  expect(screenerCall[1]).toBe("2026-11-27");
  // The charts: each lane's largest value over the period, hand-worked from COUNTS, on both screens.
  expect(onScreener.charts).toEqual([
    { left: "1,010", alone: "−310" },
    { left: "412", alone: "0" },
    { left: "412", alone: "−9" },
    // A session with no count is left out of the lane's largest value, never read as zero;
    // a condition with none counted prints none.
    { left: "2,612", alone: "−61" },
    { left: null, alone: null },
  ]);
  expect(universeCall[1]).toBe("2026-11-27");
});

test("both screens ask for the charts with the same query and period; Universe sends the strategy's params and defs", async () => {
  const defs = { liquid: { type: "gte", left: { type: "ref", ns: "row", field: "adv20_dollar" }, right: { type: "lit", value: 1e7 } } };
  const doc = { ...DOC, params: { min_rs: { type: "number" as const, value: 80 } }, defs } as V3Document;
  const universe = renderUniverse(doc);
  await waitFor(() => expect(jest.mocked(fetchConditionCounts).mock.calls.some((call) => !call[2]?.groupBy)).toBe(true));
  const charts = jest.mocked(fetchConditionCounts).mock.calls.find((call) => !call[2]?.groupBy)!;
  expect(charts[0]).toEqual(QUERY);
  expect(charts[1]).toEqual({ start: "2026-11-26", end: "2026-11-27" });
  // Studio asks for every session and groups columns itself (ADR 0114 rule 5).
  expect(charts[2]).toMatchObject({ params: { min_rs: 80 }, defs, bucket: "session" });
  // Membership history: the same operation over the same period, per sector (#1143 task 5).
  await waitFor(() => expect(jest.mocked(fetchConditionCounts).mock.calls.some((call) => call[2]?.groupBy === "sector")).toBe(true));
  const history = jest.mocked(fetchConditionCounts).mock.calls.find((call) => call[2]?.groupBy === "sector")!;
  expect(history[1]).toEqual({ start: "2026-11-26", end: "2026-11-27" });
  // Membership history in the reader's 0053 buckets.
  expect(history[2]?.bucket).toBeUndefined();
  // Each session's members from that answer, every session drawn.
  expect((await screen.findByTestId("membership-points")).textContent).toBe("2026-11-26: 50, 2026-11-27: 50");
  universe.unmount();
  jest.mocked(fetchConditionCounts).mockClear();

  renderScreener();
  await waitFor(() => expect(fetchConditionCounts).toHaveBeenCalled());
  const onScreener = jest.mocked(fetchConditionCounts).mock.calls[0]!;
  expect(onScreener[0]).toEqual(QUERY);
  expect(onScreener[1]).toEqual({ start: "2026-11-26", end: "2026-11-27" });
});
