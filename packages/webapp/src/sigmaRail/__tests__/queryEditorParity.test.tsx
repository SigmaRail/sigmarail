/**
 * #1142 T4: one query reads the same on Strategy → Universe and on the Screener (ADR 0113 rule 2):
 * the same sentences, the same "left · alone · unknown" on each row and the same "top N of M",
 * from the same funnel request. Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { fetchAsOfRange } from "../api/screens";
import { fetchV3Authoring, fetchV3UniverseHistory, fetchV3UniverseMembers, validateV3Document } from "../api/strategyV3";
import { fetchUniverseFunnel, type UniverseFunnel } from "../api/universeFunnel";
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

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function renderUniverse() {
  return render(
    <QueryClientProvider client={client()}>
      <V3StrategyEditor
        doc={DOC}
        onChange={() => undefined}
        authoring={authoring}
        diagnostics={[]}
        activeTab="universe"
        onTabChange={() => undefined}
        expressionDescriptions={exprText}
        universeResults={<V3UniverseResults doc={DOC} authoring={authoring} onFieldsChange={() => undefined} />}
      />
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
  return {
    rows,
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
  expect(universeCall[1]).toBe("2026-11-27");
});
