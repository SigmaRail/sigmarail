import { readFileSync } from "fs";
import { join } from "path";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fetchBacktestRuns } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { parseExpression, printExpression } from "../../api/expressionText";
import { fetchV3UniverseHistory, fetchV3UniverseMembers } from "../../api/strategyV3";
import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
import { LearnProvider, useLearn } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3StrategyEditor } from "./V3StrategyEditor";
import { V3UniverseResults } from "./V3UniverseResults";
import { documentForEditing, type V3Authoring, type V3Document, type V3Expr, type V3Rule } from "./v3Document";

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
// The Expression editor dialog's print and parse are the server's (ADR 0107 rule 7): only the network is mocked.
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(),
  printExpression: jest.fn(),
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

const SECTOR: V3Expr = { type: "ref", ns: "row", field: "sector" };

let current: V3Document = doc;
let opened: string | null = null;

function LearnProbe() {
  opened = useLearn()?.entry?.topic ?? null;
  return null;
}

function Harness({ start }: { start: V3Document }) {
  const [d, setD] = useState(start);
  current = d;
  return (
    <V3StrategyEditor
      doc={d}
      onChange={setD}
      authoring={authoring}
      diagnostics={[]}
      activeTab="universe"
      onTabChange={() => undefined}
      // Like the strategy panel, descriptions are only ever for the document shown: an edit drops them.
      expressionDescriptions={d === doc ? exprText : undefined}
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

function renderPage(start = doc) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LearnProvider content={CONTENT} storage={null}>
        <LearnProbe />
        <Harness start={start} />
      </LearnProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  current = doc;
  opened = null;
  // The Spec's own answers (sigmarail_spec.lang.text) for the texts these tests type.
  jest.mocked(printExpression).mockReset();
  jest.mocked(parseExpression).mockReset();
  jest.mocked(printExpression).mockResolvedValue({ writable: true, text: "px.rs_rating >= 80", reason: null });
  jest.mocked(parseExpression).mockImplementation(async (text) => {
    if (text === "px.rs_rating >= 85") return { tree: RS85, result_type: "bool", diagnostics: [] };
    if (text.replace(/\s+/g, " ") === "px.rs_rating >= 80") return { tree: docItems[1] as V3Expr, result_type: "bool", diagnostics: [] };
    throw new Error(`no answer for ${JSON.stringify(text)}`);
  });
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
    expect(screen.getByTestId("query-keep-row")).toHaveTextContent(/^Keep top 50 of 412$/);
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
    const retry = await screen.findByRole("button", { name: "Try again" });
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
    expect(screen.getByTestId("query-conditions-empty")).toHaveTextContent(/^No conditions yet\. Every scanned symbol passes the filter\.$/);
    expect(screen.queryByLabelText("Query filter")).toBeNull();
    // The last removal can still be undone from the empty state.
    expect(screen.getByTestId("condition-undo")).toHaveTextContent("Removed condition 1.");
    // + Condition opens a new condition as text; saving it makes the filter an all again.
    fireEvent.click(screen.getByRole("button", { name: "+ Condition" }));
    const dialog = screen.getByRole("dialog", { name: "New condition" });
    fireEvent.change(within(dialog).getByLabelText("Condition"), { target: { value: "px.rs_rating >= 85" } });
    await waitFor(() => expect((within(dialog).getByRole("button", { name: "Save condition" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save condition" }));
    expect(current.universe.query!.where).toEqual({ type: "all", items: [RS85] });
    expect(screen.queryByTestId("query-conditions-empty")).toBeNull();
  });

  test("there is no Combine control on the page (#1091)", () => {
    renderPage();
    expect(screen.queryByLabelText("How the conditions combine")).toBeNull();
  });

  test("a removed condition's Undo stays until another edit: there is no timer", () => {
    jest.useFakeTimers();
    try {
      renderPage();
      fireEvent.click(screen.getByRole("button", { name: "Remove condition 5" }));
      act(() => {
        jest.advanceTimersByTime(60_000);
      });
      expect(screen.getByTestId("condition-undo")).toHaveTextContent("Removed condition 5.");
      fireEvent.click(within(screen.getByTestId("condition-undo")).getByRole("button", { name: "Undo" }));
      expect(whereItems()).toEqual(docItems);
    } finally {
      jest.useRealTimers();
    }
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

type Where = { type: string; items: unknown[] };
const whereItems = () => (current.universe.query!.where as unknown as Where).items;
const docItems = (doc.universe.query!.where as unknown as Where).items;
const RS85 = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 85 } };
const sentences = () => lines().map((line) => within(line).getByTestId("query-condition-text").textContent);

describe("one readable row per condition (#1091)", () => {
  test("each row reads handle, sentence, counts, Move up, Move down, Edit and Remove, with no selects", () => {
    renderPage();
    const first = lines()[0]!;
    expect(within(first).getByRole("img", { name: "Drag to reorder condition 1" })).toBeTruthy();
    expect(within(first).getByTestId("query-condition-text").textContent).toBe("Trend Template, all 8 conditions met (yes/no)");
    // The first row has no Up and the last no Down.
    expect(within(first).queryByRole("button", { name: "Move condition 1 up" })).toBeNull();
    expect(within(first).getByRole("button", { name: "Move condition 1 down" })).toBeTruthy();
    expect(within(lines()[4]!).getByRole("button", { name: "Move condition 5 up" })).toBeTruthy();
    expect(within(lines()[4]!).queryByRole("button", { name: "Move condition 5 down" })).toBeNull();
    expect(within(first).getByRole("button", { name: "Edit condition 1" })).toBeTruthy();
    expect(within(first).getByRole("button", { name: "Remove condition 1" })).toBeTruthy();
    expect(document.querySelectorAll("[data-condition-path] select")).toHaveLength(0);
    for (const line of lines()) expect(line.textContent).not.toMatch(/\bfield\b|\bRow\b/);
  });

  test("Move down and Move up change only the order of the where items", () => {
    renderPage();
    const before = sentences();
    fireEvent.click(screen.getByRole("button", { name: "Move condition 1 down" }));
    expect(whereItems()).toEqual([docItems[1], docItems[0], docItems[2], docItems[3], docItems[4]]);
    // Everything else in the strategy is unchanged.
    expect({ ...current.universe.query!, where: null }).toEqual({ ...doc.universe.query!, where: null });
    expect({ ...current, universe: null }).toEqual({ ...doc, universe: null });
    // The sentences move with their conditions.
    expect(sentences()).toEqual([before[1], before[0], before[2], before[3], before[4]]);
    fireEvent.click(screen.getByRole("button", { name: "Move condition 5 up" }));
    expect(whereItems()).toEqual([docItems[1], docItems[0], docItems[2], docItems[4], docItems[3]]);
  });

  test("dragging a row by its handle onto another row moves it there", () => {
    renderPage();
    const data = { effectAllowed: "", dropEffect: "", setData: () => undefined };
    fireEvent.dragStart(within(lines()[0]!).getByTestId("condition-handle"), { dataTransfer: data });
    fireEvent.dragOver(lines()[2]!, { dataTransfer: data });
    fireEvent.drop(lines()[2]!, { dataTransfer: data });
    expect(whereItems()).toEqual([docItems[1], docItems[2], docItems[0], docItems[3], docItems[4]]);
  });

  test("after a move every row says Counting…, never the old numbers beside the new order", async () => {
    let answer: (funnel: UniverseFunnel) => void = () => undefined;
    renderPage();
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toHaveTextContent("980 left"));
    const calls = jest.mocked(fetchUniverseFunnel).mock.calls.length;
    jest.mocked(fetchUniverseFunnel).mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    fireEvent.click(screen.getByRole("button", { name: "Move condition 1 down" }));
    for (const line of lines()) expect(within(line).queryByTestId("query-condition-counts")).toBeNull();
    expect(within(lines()[0]!).getByTestId("query-condition-counting")).toHaveTextContent(/^Counting…$/);
    expect(within(lines()[1]!).getByTestId("query-condition-counting")).toHaveTextContent(/^Counting…$/);
    await waitFor(() => expect(jest.mocked(fetchUniverseFunnel).mock.calls.length).toBeGreaterThan(calls), { timeout: 3_000 });
    answer({
      ...FUNNEL,
      lines: [
        { ...FUNNEL.lines[1]!, path: "universe.query.where.items[0]", after: 4900 },
        { ...FUNNEL.lines[0]!, path: "universe.query.where.items[1]", after: 412 },
      ],
    });
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toHaveTextContent(/^4,900 left · none alone$/));
    expect(within(lines()[1]!).getByTestId("query-condition-counts")).toHaveTextContent(/^412 left · −300 alone · 130 unknown$/);
  });

  test("the date in the scanned line is the results' session picker", async () => {
    renderPage();
    const date = await screen.findByRole("button", { name: /^counts for 27 Nov 2026/ });
    fireEvent.click(date);
    const picker = within(screen.getByRole("dialog", { name: "Counts date" })).getByLabelText("Counts date") as HTMLInputElement;
    expect(picker.value).toBe("2026-11-27");
    fireEvent.change(picker, { target: { value: "2026-11-26" } });
    // The results move to the same session.
    expect((screen.getByLabelText("Results date") as HTMLInputElement).value).toBe("2026-11-26");
    // Changing the results' date changes the scanned line's.
    fireEvent.change(screen.getByLabelText("Results date"), { target: { value: "2026-11-27" } });
    fireEvent.click(screen.getByRole("button", { name: /^counts for/ }));
    expect((within(screen.getByRole("dialog", { name: "Counts date" })).getByLabelText("Counts date") as HTMLInputElement).value).toBe("2026-11-27");
  });

  test("Edit opens that condition as text in the Expression editor dialog, with no form on the page", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Edit condition 2" }));
    const dialog = screen.getByRole("dialog", { name: "Edit condition 2" });
    expect(jest.mocked(printExpression)).toHaveBeenCalledWith(docItems[1], expect.anything());
    await waitFor(() => expect((within(dialog).getByLabelText("Condition") as HTMLTextAreaElement).value).toBe("px.rs_rating >= 80"));
    expect(document.querySelector('[data-path="universe.query.where.items[1]"]')).toBeNull();
    expect(document.querySelectorAll("[data-condition-path] select")).toHaveLength(0);
  });

  test("Save with an unchanged tree is off, and the document stays byte-identical", async () => {
    renderPage();
    const before = JSON.stringify(current);
    fireEvent.click(screen.getByRole("button", { name: "Edit condition 2" }));
    const dialog = screen.getByRole("dialog", { name: "Edit condition 2" });
    await waitFor(() => expect(within(dialog).getByTestId("condition-result-type")).toHaveTextContent("Result: true or false"));
    // Only spacing changed: the same tree, so nothing is written.
    fireEvent.change(within(dialog).getByLabelText("Condition"), { target: { value: "px.rs_rating  >=   80" } });
    await waitFor(() => expect(jest.mocked(parseExpression)).toHaveBeenCalledWith("px.rs_rating  >=   80", "universe.query.where", expect.anything(), expect.anything()));
    await waitFor(() => expect(within(dialog).getByTestId("condition-result-type")).toBeTruthy());
    const save = within(dialog).getByRole("button", { name: "Save condition" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(save);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Discard" }));
    expect(screen.queryByRole("dialog", { name: "Edit condition 2" })).toBeNull();
    expect(JSON.stringify(current)).toBe(before);
  });

  test("Save with a changed tree replaces only that condition's node", async () => {
    renderPage();
    const before = current;
    fireEvent.click(screen.getByRole("button", { name: "Edit condition 2" }));
    const dialog = screen.getByRole("dialog", { name: "Edit condition 2" });
    await waitFor(() => expect(within(dialog).getByTestId("condition-result-type")).toBeTruthy());
    fireEvent.change(within(dialog).getByLabelText("Condition"), { target: { value: "px.rs_rating >= 85" } });
    await waitFor(() => expect((within(dialog).getByRole("button", { name: "Save condition" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save condition" }));
    expect(screen.queryByRole("dialog", { name: "Edit condition 2" })).toBeNull();
    expect(whereItems()).toEqual([docItems[0], RS85, docItems[2], docItems[3], docItems[4]]);
    // Every other key, in its order, is the same: sort, limit, fields and the other slots.
    const replaced = JSON.parse(JSON.stringify(before)) as V3Document;
    (replaced.universe.query!.where as unknown as Where).items[1] = RS85;
    expect(JSON.stringify(current)).toBe(JSON.stringify(replaced));
  });

  test("+ Condition saves a new condition last; Cancel adds nothing", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "+ Condition" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "New condition" })).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "New condition" })).toBeNull();
    expect(whereItems()).toEqual(docItems);
    fireEvent.click(screen.getByRole("button", { name: "+ Condition" }));
    const dialog = screen.getByRole("dialog", { name: "New condition" });
    fireEvent.change(within(dialog).getByLabelText("Condition"), { target: { value: "px.rs_rating >= 85" } });
    await waitFor(() => expect((within(dialog).getByRole("button", { name: "Save condition" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save condition" }));
    expect(whereItems()).toEqual([...docItems, RS85]);
    expect(lines()).toHaveLength(6);
  });

  test("a condition with no text form opens read-only with the reason, and writes nothing", async () => {
    jest.mocked(printExpression).mockResolvedValueOnce({
      writable: false,
      text: null,
      reason: "Its text would read back as a different expression, so it opens read-only.",
    });
    renderPage();
    const before = JSON.stringify(current);
    fireEvent.click(screen.getByRole("button", { name: "Edit condition 1" }));
    const dialog = screen.getByRole("dialog", { name: "Edit condition 1" });
    expect(await within(dialog).findByTestId("condition-read-only-reason")).toHaveTextContent(
      /^Its text would read back as a different expression, so it opens read-only\.$/,
    );
    expect(within(dialog).getByTestId("condition-read-only")).toHaveTextContent("Trend Template, all 8 conditions met (yes/no)");
    expect(within(dialog).queryByRole("button", { name: "Save condition" })).toBeNull();
    fireEvent.click(within(dialog).getAllByRole("button", { name: "Close" })[0]!);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(JSON.stringify(current)).toBe(before);
  });

  test("Sort by and Keep each read as one row with an Edit button", async () => {
    renderPage();
    expect(screen.getByTestId("query-sort-text").textContent).toBe("Relative strength rating (percentile 0-100), descending · Ticker (text), ascending");
    fireEvent.click(screen.getByRole("button", { name: "Edit sort order" }));
    expect(document.querySelector('[data-path="universe.query.order_by:close"]')).not.toBeNull();
    await waitFor(() => expect(screen.getByTestId("query-keep-row")).toHaveTextContent(/^Keep top 50 of 412$/));
    fireEvent.click(screen.getByRole("button", { name: "Edit limit" }));
    expect(document.querySelector('[data-path="universe.query.limit"]')).not.toBeNull();
  });

  test("the Sort by line names only the keys that read something; a key with nothing chosen says nothing", () => {
    const [rs, ticker] = doc.universe.query!.order_by;
    const sortedBy = (...keys: unknown[]): V3Document => ({
      ...doc,
      universe: { ...doc.universe, query: { ...doc.universe.query!, order_by: keys as never } },
    });
    const unpicked = { expr: { type: "ref", ns: null, field: null }, direction: "desc" };
    const { unmount } = renderPage(sortedBy(unpicked, rs, { expr: null, direction: "asc" }, ticker));
    expect(screen.getByTestId("query-sort-text").textContent).toBe("Relative strength rating (percentile 0-100), descending · Ticker (text), ascending");
    unmount();
    renderPage(sortedBy(unpicked, { expr: { type: "add", left: null, right: null }, direction: "asc" }));
    expect(screen.getByTestId("query-sort-text").textContent).toBe("none");
  });

  test("a filter that is not one all reads as one row with its matched total, and no handle", async () => {
    const anyDoc: V3Document = {
      ...doc,
      universe: { ...doc.universe, query: { ...doc.universe.query!, where: { ...(doc.universe.query!.where as object), type: "any" } as never } },
    };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function AnyHarness() {
      const [d, setD] = useState<V3Document>(anyDoc);
      current = d;
      return (
        <V3StrategyEditor
          doc={d}
          onChange={setD}
          authoring={authoring}
          diagnostics={[]}
          activeTab="universe"
          onTabChange={() => undefined}
          universeResults={<V3UniverseResults doc={d} authoring={authoring} onFieldsChange={() => undefined} />}
        />
      );
    }
    render(
      <QueryClientProvider client={client}>
        <LearnProvider content={CONTENT} storage={null}>
          <AnyHarness />
        </LearnProvider>
      </QueryClientProvider>,
    );
    expect(lines()).toHaveLength(1);
    expect(screen.queryByTestId("condition-handle")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Move condition/ })).toBeNull();
    await waitFor(() => expect(within(lines()[0]!).getByTestId("query-condition-counts")).toHaveTextContent(/^412 matched$/));
    expect(screen.getByRole("button", { name: "Edit condition 1" }).getAttribute("data-path")).toBe("universe.query.where:open");
    // Its Edit opens the whole filter in the dialog.
    fireEvent.click(screen.getByRole("button", { name: "Edit condition 1" }));
    expect(screen.getByRole("dialog", { name: "Edit condition 1" })).toBeTruthy();
    expect(jest.mocked(printExpression)).toHaveBeenLastCalledWith(anyDoc.universe.query!.where, expect.anything());
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 1" }));
    expect(current.universe.query!.where).toBeNull();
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
    const ema = authoring.fields.find((f) => f.ns === "row" && f.name === "ema50d")!;
    ema.built = false;
    try {
      renderPage();
      await screen.findByTestId("v3-universe-rows");
      fireEvent.click(screen.getAllByTestId("add-column")[0]!);
      fireEvent.change(screen.getByLabelText("Find a field"), { target: { value: "ema" } });
      const choices = within(screen.getByTestId("add-column-choices"));
      // Choices read by their served titles; the exact name is in the hover (#1004).
      expect(choices.queryByText("50-day exponential moving average (price)")).toBeNull();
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
    // The sizing rule reads it, and so does the stop's definition, which Check reports only at the rules that use it.
    expect(screen.getByTestId("column-remove-warning")).toHaveTextContent(
      "Read by p1, definition stop_distance. Removing it makes that rule, and any other rule or setting that uses that definition, fail Check.",
    );
    expect(fieldNames()).toContain("atr_14_pct");
    fireEvent.click(screen.getByRole("button", { name: "Remove anyway" }));
    expect(fieldNames()).not.toContain("atr_14_pct");
    fireEvent.click(within(screen.getByTestId("column-undo")).getByRole("button", { name: "Undo" }));
    expect(fieldNames()).toEqual(Object.keys(doc.universe.query!.fields));
  });

  const technology: V3Expr = { type: "eq", left: SECTOR, right: { type: "lit", value: "Technology" } };
  const sectorLimit: V3Document["portfolio"] = {
    ...doc.portfolio,
    allocation: { ...doc.portfolio.allocation, groups: [
      { by: "sector", max_positions: { type: "lit", value: 2 }, max_weight: null, overflow: "skip" },
    ] },
  };
  const riskRules = (doc.risk as { rules: V3Rule[] }).rules;
  const sectorRules = (...ids: string[]) => ({
    rules: riskRules.map((rule) => (ids.includes(rule.id ?? "") ? { ...rule, when: technology } : rule)),
  });
  const oneDef = { in_tech: technology };
  const twoDefs = { in_tech: technology, not_tech: { type: "not", item: technology } as V3Expr };

  test.each<[string, string, Partial<V3Document>]>([
    ["a rule", "Read by r2. Removing it makes that rule fail Check.", { risk: sectorRules("r2") }],
    ["rules", "Read by r2, r3. Removing it makes those rules fail Check.", { risk: sectorRules("r2", "r3") }],
    ["a group limit", "Read by portfolio allocation. Removing it makes that setting fail Check.", { portfolio: sectorLimit }],
    ["a rule and a group limit", "Read by portfolio allocation, r2. Removing it makes those rules and settings fail Check.",
      { portfolio: sectorLimit, risk: sectorRules("r2") }],
    ["a definition", "Read by definition in_tech. Removing it makes any rule or setting that uses that definition fail Check.",
      { defs: oneDef }],
    ["definitions", "Read by definition in_tech, definition not_tech. Removing it makes any rule or setting that uses those definitions fail Check.",
      { defs: twoDefs }],
    ["a rule and definitions", "Read by r2, definition in_tech, definition not_tech. Removing it makes that rule, and any other rule or setting that uses those definitions, fail Check.",
      { risk: sectorRules("r2"), defs: twoDefs }],
    ["rules and a definition", "Read by r2, r3, definition in_tech. Removing it makes those rules, and any other rule or setting that uses that definition, fail Check.",
      { risk: sectorRules("r2", "r3"), defs: oneDef }],
    ["a group limit and a definition", "Read by portfolio allocation, definition in_tech. Removing it makes that setting, and any other rule or setting that uses that definition, fail Check.",
      { portfolio: sectorLimit, defs: oneDef }],
    ["a rule, a group limit and a definition", "Read by portfolio allocation, r2, definition in_tech. Removing it makes those rules and settings, and any other rule or setting that uses that definition, fail Check.",
      { portfolio: sectorLimit, risk: sectorRules("r2"), defs: oneDef }],
  ])("removing a column read by %s warns first", async (_, warning, change) => {
    const query = { ...doc.universe.query!, fields: { ...doc.universe.query!.fields, sector: SECTOR } };
    renderPage({ ...doc, ...change, universe: { ...doc.universe, query } });
    await screen.findByTestId("v3-universe-rows");
    fireEvent.click(menu("sector"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove column" }));
    expect(fieldNames()).toContain("sector");
    expect(within(screen.getByTestId("column-remove-warning")).getByText(warning)).toBeInTheDocument();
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

  test("Move left and Move right reorder the query's fields; ticker stays first (#1142)", async () => {
    renderPage();
    await screen.findByTestId("v3-universe-rows");
    const start = Object.keys(doc.universe.query!.fields);
    expect(start[0]).toBe("ticker");
    const [second, third] = [start[1]!, start[2]!];
    // The column beside ticker can't move left of it; it moves right past the next one.
    fireEvent.click(menu(second));
    expect(screen.queryByRole("menuitem", { name: "Move left" })).toBeNull();
    fireEvent.click(screen.getByRole("menuitem", { name: "Move right" }));
    expect(fieldNames()).toEqual(["ticker", third, second, ...start.slice(3)]);
    fireEvent.click(menu(second));
    fireEvent.click(screen.getByRole("menuitem", { name: "Move left" }));
    expect(fieldNames()).toEqual(start);
    // The last column has no Move right.
    fireEvent.click(menu(start[start.length - 1]!));
    expect(screen.queryByRole("menuitem", { name: "Move right" })).toBeNull();
    expect(screen.getByRole("menuitem", { name: "Move left" })).toBeInTheDocument();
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
