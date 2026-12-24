import { readFileSync } from "fs";
import { join } from "path";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { parseExpression, printExpression } from "../../api/expressionText";
import { V3ExprViewProvider } from "./V3ExprView";
import { V3QueryEditor, withQuerySentences, type QueryCounts } from "./V3QueryEditor";
import { blankV3Document, type V3Authoring, type V3Expr, type V3Query } from "./v3Document";

// The dialog's parse and print are the server's: only the network is mocked (none is called here).
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(),
  printExpression: jest.fn(),
  completeExpression: jest.fn(async () => ({ word: null, suggestions: [] })),
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;

/** The query lives under another path than Universe's, as the Screener's will (#1142). */
const PATH = "screen.query";
const A: V3Expr = { type: "gte", left: { type: "ref", ns: "row", field: "closeunadj" }, right: { type: "lit", value: 5 } };
const B: V3Expr = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 85 } };
const QUERY: V3Query = {
  ...blankV3Document("q").universe.query!,
  where: { type: "all", items: [A, B] },
  limit: { type: "lit", value: 50 },
};
const SENTENCES = {
  [`${PATH}.where.items[0]`]: "Close is at least 5",
  [`${PATH}.where.items[1]`]: "Relative strength rating is at least 85",
  [`${PATH}.limit`]: "50",
};

const COUNTS: QueryCounts = {
  asOf: "2026-12-10",
  picker: { value: "2026-12-10", latest: "2026-12-10", pinned: false, pick: () => undefined },
  funnel: {
    rows_scanned: 12380,
    matched: 1177,
    lines: [
      { path: `${PATH}.where.items[0]`, text: "a", after: 4518, removes_alone: 0, redundant: false, true: 4518, false: 7862, unknown: 0 },
      { path: `${PATH}.where.items[1]`, text: "b", after: 1177, removes_alone: 9199, redundant: false, true: 3181, false: 9070, unknown: 129 },
    ],
  },
  failed: false,
  fetching: false,
  whereChanged: false,
  limitChanged: false,
  retry: () => undefined,
};

function renderEditor(props: Partial<Parameters<typeof V3QueryEditor>[0]> = {}) {
  const onChange = jest.fn();
  const doc = blankV3Document("q");
  render(
    <V3ExprViewProvider descriptions={SENTENCES}>
      <V3QueryEditor
        query={QUERY}
        onChange={onChange}
        path={PATH}
        doc={{ ...doc, universe: { ...doc.universe, query: QUERY } }}
        authoring={authoring}
        diagnostics={[]}
        counts={COUNTS}
        {...props}
      />
    </V3ExprViewProvider>,
  );
  return onChange;
}

const rows = () => [...document.querySelectorAll<HTMLElement>("[data-condition-path]")];

describe("the query editor takes a version 3 query and its counts (#1141)", () => {
  test("rows, counts, sort and keep read word for word under the query's own path", () => {
    renderEditor();
    expect(screen.getByTestId("query-funnel-scanned").textContent).toBe("12,380 scanned · counts for 10 Dec 2026 ▾");
    expect(rows().map((row) => row.dataset.conditionPath)).toEqual([`${PATH}.where.items[0]`, `${PATH}.where.items[1]`]);
    expect(rows().map((row) => within(row).getByTestId("query-condition-text").textContent)).toEqual([
      "Close is at least 5",
      "Relative strength rating is at least 85",
    ]);
    expect(screen.getAllByTestId("query-condition-counts").map((el) => el.textContent)).toEqual([
      "4,518 left · none alone",
      "1,177 left · −9,199 alone · 129 unknown",
    ]);
    expect(screen.getByTestId("query-keep-row").textContent).toBe("Keep top 50 of 1,177");
    expect(document.querySelector(`[data-path="${PATH}.where.items:add"]`)?.textContent).toBe("+ Condition");
  });

  test("no counts: no scanned line and no numbers beside the rows", () => {
    renderEditor({ counts: null });
    expect(screen.queryByTestId("query-funnel-scanned")).toBeNull();
    expect(screen.queryByTestId("query-condition-counts")).toBeNull();
    expect(screen.queryByTestId("query-limit-counts")).toBeNull();
    expect(rows()).toHaveLength(2);
  });

  test("a failed count says so with retry, and no row shows a number", () => {
    const retry = jest.fn();
    renderEditor({ counts: { ...COUNTS, failed: true, retry } });
    expect(screen.getByTestId("query-funnel-scanned").textContent).toMatch(/^Couldn’t count\. Try again/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("query-condition-counts")).toBeNull();
    expect(screen.queryByTestId("query-limit-counts")).toBeNull();
  });

  test("counts of another filter never show beside the rows: each says Counting…", () => {
    renderEditor({ counts: { ...COUNTS, whereChanged: true, limitChanged: true } });
    expect(screen.getAllByTestId("query-condition-counting").map((el) => el.textContent)).toEqual(["Counting…", "Counting…"]);
    expect(screen.getByTestId("query-limit-counting").textContent).toBe("Counting…");
    expect(screen.getByTestId("query-funnel-scanned").textContent).toBe("12,380 scanned · counts for 10 Dec 2026 ▾ · Counting…");
  });

  test("Move down gives back the same query with only the where items' order changed", () => {
    const onChange = renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Move condition 1 down" }));
    expect(onChange).toHaveBeenCalledTimes(1);
    const next = onChange.mock.calls[0]![0] as V3Query;
    expect(next).toEqual({ ...QUERY, where: { type: "all", items: [B, A] } });
    expect(next.order_by).toBe(QUERY.order_by);
    expect(next.limit).toBe(QUERY.limit);
  });

  test("the charts' period line sits after the counts date, on the line above the rows", () => {
    renderEditor({ chartPeriod: <span data-testid="period">Charts: 11 Dec 2025 – 10 Dec 2026</span> });
    expect(screen.getByTestId("query-funnel-scanned").textContent).toBe(
      "12,380 scanned · counts for 10 Dec 2026 ▾ · Charts: 11 Dec 2025 – 10 Dec 2026",
    );
  });

  test("the chart slot sits under the sentence and above the counts, the sentence's full width", () => {
    renderEditor({ conditionChart: (path) => <span data-testid="chart">{path}</span> });
    const [first] = rows();
    const text = within(first!).getByTestId("query-condition-text");
    const slot = within(first!).getByTestId("query-condition-chart");
    const counts = within(first!).getByTestId("query-condition-counts");
    expect(slot.textContent).toBe(`${PATH}.where.items[0]`);
    expect(slot.className).toBe("min-h-10 w-full min-w-0");
    expect(text.compareDocumentPosition(slot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(slot.compareDocumentPosition(counts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  test("without a chart no slot is reserved", () => {
    renderEditor();
    expect(screen.queryByTestId("query-condition-chart")).toBeNull();
  });
});

describe("withQuerySentences (#833, #831)", () => {
  test("splits the filter's sentence into its conditions and reads row fields by their plain names, under the path", () => {
    const titles = new Map(authoring.fields.filter((f) => f.ns === "row").map((f) => [f.name, f.title]));
    const out = withQuerySentences({ [`${PATH}.where`]: "closeunadj is at least 5 and rs_rating is at least 85" }, QUERY, PATH, authoring);
    expect(out[`${PATH}.where.items[0]`]).toBe(`${titles.get("closeunadj")} is at least 5`);
    expect(out[`${PATH}.where.items[1]`]).toBe(`${titles.get("rs_rating")} is at least 85`);
  });
});

describe("a look-back problem shows at what reads the field (#1360)", () => {
  const DEBT = "Debt to equity, quarter as reported (ratio)";
  const problemOf = (title: string) =>
    `Universe can't use ${title} while it also looks back over past sessions. Remove the field, or remove what looks back: a condition, a computed column or the sort order.`;
  const problem = (at: string, title = DEBT) => ({
    code: "unsupported_look_back",
    path: `${PATH}.${at}`,
    message: problemOf(title),
    rule_id: null,
  });
  const LOW_DEBT: V3Expr = { type: "lte", left: { type: "ref", ns: "row", field: "arq_de" }, right: { type: "lit", value: 1 } };
  const problemsIn = (place: HTMLElement) =>
    [...place.querySelectorAll<HTMLElement>(".border-l-amber-700")].map((e) => e.textContent);

  test("in the filter: under the condition that reads it, once", () => {
    const query: V3Query = { ...QUERY, where: { type: "all", items: [A, LOW_DEBT, B] } };
    renderEditor({ query, diagnostics: [problem("where")] });
    expect(rows().map(problemsIn)).toEqual([[], [problemOf(DEBT)], []]);
    expect(screen.getAllByText(problemOf(DEBT))).toHaveLength(1);
  });

  test("in the filter through a definition: under the condition that uses it", () => {
    const query: V3Query = { ...QUERY, where: { type: "all", items: [A, { type: "ref", ns: "def", field: "low_debt" }] } };
    renderEditor({ query, doc: { ...blankV3Document("q"), defs: { low_debt: LOW_DEBT } }, diagnostics: [problem("where")] });
    expect(rows().map(problemsIn)).toEqual([[], [problemOf(DEBT)]]);
  });

  // Two fields are both titled "Close distance from the 50-day moving average (fraction)".
  test.each([
    ["price_vs_sma50d", "sma50d_trend"],
    ["sma50d_trend", "price_vs_sma50d"],
  ])("in the filter, a title two of its fields share (%s, then %s): in the list below, under neither", (...fields) => {
    const title = "Close distance from the 50-day moving average (fraction)";
    const items = fields.map((field): V3Expr => ({ ...LOW_DEBT, left: { type: "ref", ns: "row", field } }));
    renderEditor({ query: { ...QUERY, where: { type: "all", items } }, diagnostics: [problem("where", title)] });
    expect(rows().map(problemsIn)).toEqual([[], []]);
    expect(screen.getByRole("alert").textContent).toBe(problemOf(title));
  });

  test("in a filter that isn't one list: under its row", () => {
    const query: V3Query = { ...QUERY, where: { type: "any", items: [A, LOW_DEBT] } };
    renderEditor({ query, diagnostics: [problem("where")] });
    expect(rows().map(problemsIn)).toEqual([[problemOf(DEBT)]]);
  });

  test("in the sort: after Sort by and before Keep", () => {
    renderEditor({ diagnostics: [problem("order_by[0].expr")] });
    const shown = screen.getByText(problemOf(DEBT));
    expect(shown.closest(".border-l-amber-700")).not.toBeNull();
    const follows = (a: HTMLElement, b: HTMLElement) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(screen.getByTestId("query-sort-row"), shown)).toBe(true);
    expect(follows(shown, screen.getByTestId("query-keep-row"))).toBe(true);
  });

  test("in a column: with the column's name only where the title doesn't name it", () => {
    const debt: V3Expr = { type: "ref", ns: "row", field: "arq_de" };
    const query: V3Query = { ...QUERY, fields: { ...QUERY.fields, arq_de: debt, debt } };
    renderEditor({ query, diagnostics: [problem("fields.arq_de"), problem("fields.debt")] });
    expect(screen.getAllByRole("alert").map((e) => e.textContent)).toEqual([problemOf(DEBT), `debt${problemOf(DEBT)}`]);
  });

  test("a problem no condition explains shows below with the same look, apart from any other kind", () => {
    renderEditor({ diagnostics: [problem("where"), { code: "type_error", path: `${PATH}.limit`, message: "Not a number." }] });
    expect(rows().map(problemsIn)).toEqual([[], []]);
    const [lookBack, other, ...more] = screen.getAllByRole("alert");
    expect(more).toEqual([]);
    expect(problemsIn(lookBack!)).toEqual([problemOf(DEBT)]);
    expect(lookBack!.querySelector("[data-diagnostic-path]")!.getAttribute("data-diagnostic-path")).toBe(`${PATH}.where`);
    // Any other kind keeps the general list's look, and the look-back problem isn't repeated in it.
    expect(other!.textContent).toBe("Not a number.");
    expect(problemsIn(other!)).toEqual([]);
  });

  // jsdom lays nothing out: this holds the classes that keep the sentence off the chart box above it.
  test("under a condition: with a gap above it", () => {
    const query: V3Query = { ...QUERY, where: { type: "all", items: [A, LOW_DEBT] } };
    renderEditor({ query, diagnostics: [problem("where")] });
    expect(within(rows()[1]!).getByRole("alert").className.split(" ")).toEqual(expect.arrayContaining(["mt-2", "mb-1", "ml-5"]));
    renderEditor({ query: { ...QUERY, where: { type: "any", items: [A, LOW_DEBT] } }, diagnostics: [problem("where")] });
    expect(within(rows()[2]!).getByRole("alert").className.split(" ")).toEqual(expect.arrayContaining(["mt-2", "mb-1"]));
  });
});

/** The editor as a page holds it: what it changes comes back to it. */
function Page() {
  const [query, setQuery] = useState<V3Query>(QUERY);
  const doc = blankV3Document("q");
  return (
    <V3ExprViewProvider descriptions={SENTENCES}>
      <input data-focus-home="page" aria-label="Name of this strategy" />
      <V3QueryEditor
        query={query}
        onChange={(next) => setQuery(next)}
        path={PATH}
        doc={{ ...doc, universe: { ...doc.universe, query } }}
        authoring={authoring}
        diagnostics={[]}
        counts={null}
      />
    </V3ExprViewProvider>
  );
}

describe("where focus goes when the condition dialog closes (#1412)", () => {
  const C: V3Expr = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 90 } };

  beforeEach(() => {
    jest.mocked(printExpression).mockResolvedValue({ writable: true, text: "px.rs_rating >= 85", reason: null });
    jest.mocked(parseExpression).mockImplementation(async (text) => ({
      tree: text === "px.rs_rating >= 90" ? C : B,
      result_type: "bool",
      diagnostics: [],
      sentence: text,
    }));
  });

  /** Opened by keyboard from its button, then with `text` typed over what it holds. */
  async function open(name: string, text?: string) {
    render(<Page />);
    const opener = screen.getByRole("button", { name });
    opener.focus();
    await userEvent.keyboard("{Enter}");
    const box = await screen.findByTestId<HTMLTextAreaElement>("v3-condition-text");
    if (text) {
      await userEvent.clear(box);
      await userEvent.type(box, text);
    }
    return opener;
  }
  const save = async () => {
    await waitFor(() => expect(screen.getByRole("button", { name: "Save condition" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Save condition" }));
  };
  const backOn = async (opener: HTMLElement) => {
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(opener).toHaveFocus());
  };

  test("Save condition: the condition's edit button", async () => {
    const opener = await open("Edit condition 2", "px.rs_rating >= 90");
    await save();
    await backOn(opener);
  });

  test("Save condition for a new one: + Condition", async () => {
    const opener = await open("+ Condition", "px.rs_rating >= 90");
    await save();
    await backOn(opener);
    expect(rows()).toHaveLength(3);
  });

  test.each(["Cancel", "Close"])("%s with nothing changed: the edit button", async (name) => {
    const opener = await open("Edit condition 1");
    await userEvent.click(screen.getByRole("button", { name }));
    await backOn(opener);
  });

  test("Escape: the edit button", async () => {
    const opener = await open("Edit condition 1");
    await userEvent.keyboard("{Escape}");
    await backOn(opener);
  });

  test("a click outside: the edit button", async () => {
    const opener = await open("Edit condition 1");
    // As the pointer goes down outside; Radix hears it from its next tick on.
    await waitFor(() => {
      fireEvent.pointerDown(document.body);
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await backOn(opener);
  });

  test("Cancel, then Discard: the edit button, and nothing is written", async () => {
    const opener = await open("Edit condition 2", "px.rs_rating >= 90");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    await backOn(opener);
    expect(within(rows()[1]!).getByTestId("query-condition-text").textContent).toBe("Relative strength rating is at least 85");
  });
});

describe("controls to tap at 1024 px wide and below are 44 px (#1396)", () => {
  const TAP = ["max-[1024px]:min-h-11", "max-[1024px]:min-w-11"];
  const classes = (el: Element) => el.className.split(" ");

  test("the sort editor: each key's direction, Move up and Remove, + add sort key and Done", () => {
    renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Edit sort order" }));
    const key = screen.getByRole("combobox", { name: "Sort by 1 direction" }).parentElement!;
    for (const el of [
      within(key).getByRole("combobox", { name: "Sort by 1 direction" }),
      within(key).getByRole("button", { name: "Move up" }),
      within(key).getByRole("button", { name: "Remove sort key" }),
      screen.getByRole("button", { name: "+ add sort key" }),
      screen.getByRole("button", { name: "Done editing Sort by" }),
    ]) {
      expect(classes(el)).toEqual(expect.arrayContaining(TAP));
    }
  });

  test("Undo after a condition is removed, with no margin pulling it over its neighbours", () => {
    render(<Page />);
    fireEvent.click(screen.getByRole("button", { name: "Remove condition 1" }));
    expect(classes(screen.getByRole("button", { name: /^Undo/ }))).toEqual(expect.arrayContaining([...TAP, "max-[1024px]:my-0"]));
  });
});
