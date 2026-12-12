import { readFileSync } from "fs";
import { join } from "path";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchBacktestRuns } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { fetchV3UniverseHistory, fetchV3UniverseMembers } from "../../api/strategyV3";
import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
import { LearnProvider, useLearn } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3StrategyEditor } from "./V3StrategyEditor";
import { V3UniverseResults } from "./V3UniverseResults";
import { documentForEditing, type V3Authoring, type V3Document } from "./v3Document";

jest.mock("../../api/screens", () => ({
  fetchAsOfRange: jest.fn(),
  fetchUniverseRangeSummary: jest.fn(),
  fetchUniverseSectorRangeSummary: jest.fn(),
  fetchStockIntrospection: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../../api/strategyV3", () => ({ fetchV3UniverseMembers: jest.fn(), fetchV3UniverseHistory: jest.fn() }));
jest.mock("../../api/backtests", () => ({ fetchTickerCandles: jest.fn(), fetchBacktestRuns: jest.fn() }));
jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
jest.mock("../../api/universeFunnel", () => ({
  fetchUniverseFunnel: jest.fn(),
  UniverseFunnelError: class UniverseFunnelError extends Error {},
}));
jest.mock("../workbench/StockChartEngine", () => ({ StockChartEngine: () => null }));
jest.mock("../workbench/StockIntrospectionPanel", () => ({ StockIntrospectionPanel: () => null }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const doc = documentForEditing(read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json")));
const exprText = read<Record<string, Record<string, string>>>(join(SPEC, "tests/fixtures/editing/describe-expressions.json"))["trend-template-breakout"]!;
const CONTENT = learnContentFromSpec(specTeachingFromAuthoring(authoring));

const FUNNEL: UniverseFunnel = {
  as_of: "2026-11-27",
  rows_scanned: 5210,
  lines: [
    { path: "universe.query.where.items[0]", text: "a", after: 980, removes_alone: 300, redundant: false, true: 980, false: 4100, unknown: 130 },
    { path: "universe.query.where.items[1]", text: "b", after: 412, removes_alone: 0, redundant: true, true: 4900, false: 310, unknown: 0 },
  ],
  matched: 412,
  limit: 50,
  members: 50,
};

let current: V3Document = doc;
let opened: string | null = null;

function LearnProbe() {
  opened = useLearn()?.entry?.topic ?? null;
  return null;
}

function Harness() {
  const [d, setD] = useState(doc);
  current = d;
  return (
    <V3StrategyEditor
      doc={d}
      onChange={setD}
      authoring={authoring}
      diagnostics={[]}
      activeTab="universe"
      onTabChange={() => undefined}
      expressionDescriptions={exprText}
      universeResults={
        <V3UniverseResults
          doc={d}
          authoring={authoring}
          onFieldsChange={(fields) => setD((c) => ({ ...c, universe: { ...c.universe, query: { ...c.universe.query!, fields } } }))}
        />
      }
    />
  );
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LearnProvider content={CONTENT} storage={null}>
        <LearnProbe />
        <Harness />
      </LearnProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  current = doc;
  opened = null;
  jest.mocked(fetchAsOfRange).mockResolvedValue(["2026-11-27", "2026-11-26"]);
  jest.mocked(fetchBacktestRuns).mockResolvedValue([]);
  jest.mocked(fetchV3UniverseMembers).mockResolvedValue({
    as_of: "2026-11-27",
    requested_as_of: "2026-11-27",
    fields: Object.keys(doc.universe.query!.fields),
    rows: [{ ticker: "AAA", rs_rating: 99 }],
    count: 1,
    sql_hash: "sha256:x",
    sectors: null,
  } as any);
  jest.mocked(fetchV3UniverseHistory).mockResolvedValue({
    start_date: "2025-11-27",
    end_date: "2026-11-27",
    dates: [],
    member_counts: [],
    sector_counts: [],
    summary: { trading_days: 0, points: 0 },
  } as any);
  jest.mocked(fetchUniverseFunnel).mockReset();
  jest.mocked(fetchV3UniverseMembers).mockClear();
  jest.mocked(fetchUniverseFunnel).mockResolvedValue(FUNNEL);
});

const lines = () => [...document.querySelectorAll<HTMLElement>("[data-condition-path]")];
const fieldNames = () => Object.keys(current.universe.query!.fields);
const menu = (name: string) => document.querySelector<HTMLElement>(`[data-column-menu="${name}"]`)!;

describe("funnel counts on each query condition (#833)", () => {
  test("each condition reads on its own line with its left, alone and unknown counts", async () => {
    renderPage();
    await waitFor(() => expect(screen.getByTestId("query-funnel-scanned")).toHaveTextContent("5,210 scanned · counts for 27 Nov 2026"));
    expect(lines()).toHaveLength(5);
    // Each line reads as its part of the query's sentence, its row fields by their plain names (#831).
    expect(lines()[1]).toHaveTextContent("Relative strength rating (percentile 0-100) is at least 80");
    expect(lines()[0]).toHaveTextContent("Trend Template, all 8 conditions met (yes/no)");
    for (const line of lines()) expect(line.textContent).not.toMatch(/minervini_tt_all_conditions_full|rs_rating|adv20_dollar/);
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toHaveTextContent("980 left · −300 alone · 130 unknown"));
    expect(within(lines()[1]!).getByTestId("query-condition-counts")).toHaveTextContent(/^412 left · none alone$/);
    expect(within(lines()[2]!).queryByTestId("query-condition-counts")).toBeNull();
    expect(screen.getByTestId("query-limit-counts")).toHaveTextContent("keeps 50 of 412");
    // The separate funnel block is gone; the table's top line stays.
    expect(screen.queryByText("Funnel by condition")).toBeNull();
    expect(screen.getByTestId("v3-universe-funnel-line")).toHaveTextContent("412 matched, limit keeps 50");
  });

  test("a number opens the topic that explains the counts", async () => {
    renderPage();
    const counts = await waitFor(() => within(lines()[0]!).getByTestId("query-condition-counts"));
    fireEvent.click(counts);
    expect(opened).toBe("slot:universe.funnel");
  });

  test("a failed count says so with retry and hides the numbers", async () => {
    jest.mocked(fetchUniverseFunnel).mockRejectedValueOnce(new Error("The funnel scan ran past its 30-second limit."));
    renderPage();
    const retry = await screen.findByRole("button", { name: "Couldn’t count; retry" });
    expect(screen.queryByTestId("query-condition-counts")).toBeNull();
    fireEvent.click(retry);
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toHaveTextContent("980 left"));
  });

  test("removing a condition edits the query's all", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 2" }));
    expect((current.universe.query!.where as unknown as { items: unknown[] }).items).toHaveLength(4);
    // The removal can be undone (#833 review).
    fireEvent.click(within(screen.getByTestId("condition-undo")).getByRole("button", { name: "Undo" }));
    expect(current.universe.query!.where).toEqual(doc.universe.query!.where);
  });

  test("after an edit, no line shows counts of the old filter until it is counted (#834 review)", async () => {
    renderPage();
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 1" }));
    // The old line 2's counts would now sit on line 1: every line says Counting… instead.
    expect(within(lines()[0]!).queryByTestId("query-condition-counts")).toBeNull();
    expect(within(lines()[0]!).getByTestId("query-condition-counting")).toHaveTextContent(/^Counting…$/);
    expect(screen.getByTestId("query-funnel-scanned")).toHaveTextContent(/ · Counting…$/);
    // Once the edited filter is counted, the numbers come back.
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toBeTruthy(), { timeout: 3_000 });
  });

  test("removing the last condition clears the filter rather than leaving an empty all (#834 review)", async () => {
    renderPage();
    for (let n = 5; n >= 1; n--) fireEvent.click(screen.getByRole("button", { name: `Remove condition ${n}` }));
    expect(current.universe.query!.where).toBeNull();
  });

  test("a cleared filter shows an empty state with + Condition, never a bare select (#836)", async () => {
    renderPage();
    for (let n = 5; n >= 1; n--) fireEvent.click(screen.getByRole("button", { name: `Remove condition ${n}` }));
    expect(screen.getByTestId("query-conditions-empty")).toHaveTextContent("No conditions yet.");
    expect(screen.queryByLabelText("Query filter")).toBeNull();
    // The last removal can still be undone from the empty state.
    expect(screen.getByTestId("condition-undo")).toHaveTextContent("Removed condition 1.");
    // + Condition opens a new condition; choosing its kind makes the filter an all again.
    fireEvent.click(screen.getByRole("button", { name: "+ Condition" }));
    const kind = screen.getByLabelText("New condition") as HTMLSelectElement;
    const first = Array.from(kind.options).find((o) => o.value)!.value;
    fireEvent.change(kind, { target: { value: first } });
    expect(current.universe.query!.where).toMatchObject({ type: "all", items: [{ type: first }] });
    expect(screen.queryByTestId("query-conditions-empty")).toBeNull();
  });

  test("the conditions combine as all or any, and can be wrapped in not and unwrapped (#834 review)", async () => {
    renderPage();
    const items = (current.universe.query!.where as unknown as { items: unknown[] }).items;
    fireEvent.change(screen.getByLabelText("How the conditions combine"), { target: { value: "any" } });
    expect(current.universe.query!.where).toMatchObject({ type: "any", items });
    fireEvent.change(screen.getByLabelText("How the conditions combine"), { target: { value: "not" } });
    expect(current.universe.query!.where).toMatchObject({ type: "not", item: { type: "any", items } });
    fireEvent.click(screen.getByRole("button", { name: "Unwrap not" }));
    fireEvent.change(screen.getByLabelText("How the conditions combine"), { target: { value: "all" } });
    expect(current.universe.query!.where).toEqual(doc.universe.query!.where);
  });

  test("another edit disarms a condition's undo (#834 review)", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 5" }));
    expect(screen.getByTestId("condition-undo")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 4" }));
    // The newest removal is the one undo offers; undoing it keeps the earlier one.
    fireEvent.click(within(screen.getByTestId("condition-undo")).getByRole("button", { name: "Undo" }));
    expect((current.universe.query!.where as unknown as { items: unknown[] }).items).toHaveLength(4);
  });
});

describe("returned fields are the table's columns (#833)", () => {
  test("the query editor has no Return list; the columns are the query's fields, Ticker first with no menu", async () => {
    renderPage();
    expect(screen.queryByText("Return", { exact: true })).toBeNull();
    const rows = await screen.findByTestId("v3-universe-rows");
    const headers = within(rows).getAllByRole("columnheader");
    expect(headers[0]).toHaveTextContent("ticker");
    expect(menu("ticker")).toBeNull();
    for (const name of fieldNames().slice(1)) expect(menu(name)).not.toBeNull();
  });

  test("+ Column doesn't offer a field the data doesn't compute yet (#889 review)", async () => {
    const ema = authoring.fields.find((f) => f.ns === "row" && f.name === "ema130d")!;
    ema.built = false;
    try {
      renderPage();
      await screen.findByTestId("v3-universe-rows");
      fireEvent.click(screen.getAllByTestId("add-column")[0]!);
      fireEvent.change(screen.getByLabelText("Find a field"), { target: { value: "ema" } });
      const choices = within(screen.getByTestId("add-column-choices"));
      // Choices read by their served titles; the exact name is in the hover (#1004).
      expect(choices.queryByText("130-day exponential moving average (price)")).toBeNull();
      expect(choices.getByText("21-day exponential moving average (price)").closest("button")).toHaveAttribute("title", expect.stringMatching(/Exact name: ema21d$/));
    } finally {
      delete ema.built;
    }
  });

  test("+ Column adds a screener field to the query, last", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(screen.getAllByTestId("add-column")[0]!);
    fireEvent.change(screen.getByLabelText("Find a field"), { target: { value: "adv20" } });
    const adv = within(screen.getByTestId("add-column-choices")).getByText("Average daily dollar volume, 20 sessions (USD)");
    expect(adv.closest("button")).toHaveAttribute("data-field", "adv20_dollar"); // e2e finds a choice by it
    fireEvent.click(adv);
    expect(fieldNames().at(-1)).toBe("adv20_dollar");
    expect(current.universe.query!.fields.adv20_dollar).toEqual({ type: "ref", ns: "row", field: "adv20_dollar" });
  });

  test("removing a column a rule reads warns first, removes on Remove anyway, and can be undone", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(menu("atr_14_pct"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove column" }));
    expect(screen.getByTestId("column-remove-warning")).toHaveTextContent(/Read by .+\. Removing it makes/);
    // The sizing rule reads it: a rule, not a setting (#833 review wording).
    expect(screen.getByTestId("column-remove-warning")).toHaveTextContent(/makes (that rule|those rules) fail Check/);
    expect(fieldNames()).toContain("atr_14_pct");
    fireEvent.click(screen.getByRole("button", { name: "Remove anyway" }));
    expect(fieldNames()).not.toContain("atr_14_pct");
    fireEvent.click(within(screen.getByTestId("column-undo")).getByRole("button", { name: "Undo" }));
    expect(fieldNames()).toEqual(Object.keys(doc.universe.query!.fields));
  });

  test("a column's undo puts back only that column, and another column edit disarms it (#834 review)", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(menu("rs_rating"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove column" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove anyway" }));
    fireEvent.click(within(screen.getByTestId("column-undo")).getByRole("button", { name: "Undo" }));
    expect(fieldNames()).toEqual(Object.keys(doc.universe.query!.fields));
    // A removal followed by another column edit: the undo goes away rather than revert that edit.
    fireEvent.click(menu("rs_rating"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove column" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove anyway" }));
    fireEvent.click(screen.getAllByTestId("add-column")[0]!);
    fireEvent.change(screen.getByLabelText("Find a field"), { target: { value: "adv20" } });
    fireEvent.click(within(screen.getByTestId("add-column-choices")).getByText("Average daily dollar volume, 20 sessions (USD)"));
    expect(screen.queryByTestId("column-undo")).toBeNull();
    expect(fieldNames()).toContain("adv20_dollar");
  });

  test("a column edit doesn't rerun the funnel scan (#834 review)", async () => {
    renderPage();
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toBeTruthy());
    const before = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    const rowsBefore = jest.mocked(fetchV3UniverseMembers).mock.calls.length;
    fireEvent.click(screen.getAllByTestId("add-column")[0]!);
    fireEvent.change(screen.getByLabelText("Find a field"), { target: { value: "adv20" } });
    fireEvent.click(within(screen.getByTestId("add-column-choices")).getByText("Average daily dollar volume, 20 sessions (USD)"));
    // The rows refetch with the new column; the funnel does not.
    await waitFor(() => expect(jest.mocked(fetchV3UniverseMembers).mock.calls.length).toBeGreaterThan(rowsBefore), { timeout: 3_000 });
    expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBe(before);
  });

  test("Rename renames the field in place, keeping its order", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(menu("rs_rating"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    const input = screen.getByLabelText("Column name");
    fireEvent.change(input, { target: { value: "Bad Name" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByRole("alert")).toHaveTextContent("lowercase");
    fireEvent.change(input, { target: { value: "rs" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(fieldNames()).toEqual(Object.keys(doc.universe.query!.fields).map((n) => (n === "rs_rating" ? "rs" : n)));
  });

  test("the panel names its column; Cancel and Esc put an edited expression back (#833 review)", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(menu("rs_rating"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit expression" }));
    const panel = screen.getByRole("region", { name: "Expression of column rs_rating" });
    fireEvent.change(within(panel).getByLabelText("Field rs_rating"), { target: { value: "lit" } });
    expect(current.universe.query!.fields.rs_rating!.type).toBe("lit");
    fireEvent.keyDown(panel, { key: "Escape" });
    expect(current.universe.query!.fields.rs_rating).toEqual(doc.universe.query!.fields.rs_rating);
    expect(screen.queryByTestId("column-panel")).toBeNull();
  });
});
