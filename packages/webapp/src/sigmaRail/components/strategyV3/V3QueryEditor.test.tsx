import { readFileSync } from "fs";
import { join } from "path";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { V3ExprViewProvider } from "./V3ExprView";
import { V3QueryEditor, withQuerySentences, type QueryCounts } from "./V3QueryEditor";
import { blankV3Document, type V3Authoring, type V3Expr, type V3Query } from "./v3Document";

// The dialog's parse and print are the server's: only the network is mocked (none is called here).
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(),
  printExpression: jest.fn(),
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
    fireEvent.click(screen.getByRole("button", { name: "Couldn’t count; retry" }));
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
