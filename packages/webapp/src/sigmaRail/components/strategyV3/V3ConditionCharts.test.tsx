import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fetchConditionCounts } from "../../api/conditionCounts";
import { fetchAsOfRange } from "../../api/screens";
import type { ConditionCounts } from "../../api/conditionCounts";
import { ChartPeriodLine, ConditionPeriodProvider, lineFor, useConditionCharts, useConditionPeriod, sessionsEndingOn, sessionsIn, type AnsweredCounts, type ChartsStatus } from "./V3ConditionCharts";
import { blankV3Document, type V3Diagnostic, type V3Expr } from "./v3Document";

jest.mock("../../api/screens", () => ({ fetchAsOfRange: jest.fn() }));
jest.mock("../../api/conditionCounts", () => ({ ...jest.requireActual("../../api/conditionCounts"), fetchConditionCounts: jest.fn() }));

const A: V3Expr = { type: "ref", ns: "row", field: "price_above_sma50d" };
const B: V3Expr = { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 80 } };
const C: V3Expr = { type: "ref", ns: "row", field: "breakout_signal" };
const stat = (v: number) => ({ mean: [v], least: [v], most: [v] });
const line = (i: number, left: number) => ({ path: `where.items[${i}]`, text: "", left: stat(left), alone: stat(0), unknown: stat(0) });
const ANSWER: AnsweredCounts = {
  query: { ...blankV3Document("q").universe.query!, where: { type: "all", items: [A, B] } },
  counts: { series: { lines: [line(0, 4518), line(1, 2210)] } } as unknown as ConditionCounts,
};

describe("lineFor", () => {
  test("the line at the condition's path, relative to the query", () => {
    expect(lineFor(ANSWER, "screen.query", "screen.query.where.items[1]", B)?.left.most).toEqual([2210]);
  });
  test("a moved condition keeps its own line; a new one has none", () => {
    expect(lineFor(ANSWER, "screen.query", "screen.query.where.items[0]", B)?.left.most).toEqual([2210]);
    expect(lineFor(ANSWER, "screen.query", "screen.query.where.items[1]", C)).toBeNull();
  });
});

describe("the period", () => {
  const DESC = ["2026-12-10", "2026-12-09", "2026-12-08", "2026-12-07", "2026-12-04"];
  test("the sessions ending on the page's date, from the session list", () => {
    expect(sessionsEndingOn(DESC, "2026-12-09", 3)).toEqual({ start: "2026-12-07", end: "2026-12-09" });
    // A weekend date ends on the session before it; a list shorter than asked starts at its first.
    expect(sessionsEndingOn(DESC, "2026-12-06", 252)).toEqual({ start: "2026-12-04", end: "2026-12-04" });
    expect(sessionsIn(DESC, { start: "2026-12-07", end: "2026-12-10" })).toBe(4);
  });
});

function renderLine(status: ChartsStatus, extra: { date?: string; source?: "backtest" | "default" | null } = {}) {
  const onChange = jest.fn();
  const onRetry = jest.fn();
  render(
    <ChartPeriodLine
      period={{ start: "2025-12-11", end: "2026-12-10" }}
      source={extra.source ?? null}
      date={extra.date ?? "2026-12-10"}
      status={status}
      onChange={onChange}
      onRetry={onRetry}
    />,
  );
  return { onChange, onRetry, text: () => screen.getByTestId("condition-charts-period").textContent };
}

describe("ChartPeriodLine", () => {
  test("Universe with no backtest says where the period comes from", () => {
    const { text } = renderLine({ kind: "ready" }, { source: "default" });
    expect(text()).toBe("Charts: 11 Dec 2025 – 10 Dec 2026, the period a new backtest starts with ▾");
  });
  test("the page's date outside the period", () => {
    const { text } = renderLine({ kind: "ready" }, { date: "2027-01-04", source: "backtest" });
    expect(text()).toBe("Charts: 11 Dec 2025 – 10 Dec 2026, the last backtest's period ▾ · 4 Jan 2027 is outside this period");
  });
  test("counting", () => {
    const { text } = renderLine({ kind: "counting", sessions: 252 });
    expect(text()).toBe("Charts: 11 Dec 2025 – 10 Dec 2026 ▾ · Counting 252 sessions… ");
  });
  test("refused for the time limit: Choose a shorter period opens the picker", () => {
    const { text, onChange } = renderLine({ kind: "refused", code: "query_time_limit" });
    expect(text()).toBe(
      "Charts: 11 Dec 2025 – 10 Dec 2026 ▾ · Too long to count within the time limit. Choose a shorter period",
    );
    fireEvent.click(screen.getByRole("button", { name: "Choose a shorter period" }));
    fireEvent.click(screen.getByRole("button", { name: "1M" }));
    expect(onChange).toHaveBeenCalledWith({ start: "2026-11-10", end: "2026-12-10" });
  });
  test("refused for the memory limit: the Architect's sentence and the same button", () => {
    const { text } = renderLine({ kind: "refused", code: "query_memory_limit" });
    expect(text()).toBe(
      "Charts: 11 Dec 2025 – 10 Dec 2026 ▾ · These conditions need more memory than one count may use. Choose a shorter period",
    );
  });
  test("a failure: Try again", () => {
    const { text, onRetry } = renderLine({ kind: "failed" });
    expect(text()).toBe("Charts: 11 Dec 2025 – 10 Dec 2026 ▾ · Couldn't load the charts. Try again");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("the page's period and requests", () => {
  const DATES = ["2026-12-10", "2026-12-09", "2026-12-08"];
  beforeEach(() => {
    jest.mocked(fetchAsOfRange).mockResolvedValue(DATES);
    jest.mocked(fetchConditionCounts).mockReset();
    jest.mocked(fetchConditionCounts).mockReturnValue(new Promise(() => {}));
  });
  const wrap = (ui: React.ReactNode) => (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>
  );
  function Period({ id }: { id: string }) {
    const p = useConditionPeriod()?.period;
    return <p data-testid={id}>{p ? `${p.start}..${p.end}` : "none"}</p>;
  }

  test("while the last backtest is loading there is no period, so nothing is counted on the default", async () => {
    render(
      wrap(
        <>
          <ConditionPeriodProvider source pending><Period id="loading" /></ConditionPeriodProvider>
          <ConditionPeriodProvider source><Period id="none-yet" /></ConditionPeriodProvider>
        </>,
      ),
    );
    // The sessions are loaded: a strategy with no backtest has the default period, ...
    await waitFor(() => expect(screen.getByTestId("none-yet").textContent).toBe("2026-12-08..2026-12-10"));
    // ... and one whose last backtest is still loading has none yet.
    expect(screen.getByTestId("loading").textContent).toBe("none");
  });

  test("an edit is counted once it settles, 500 ms after the last change", async () => {
    function Charts({ query }: { query: typeof ANSWER.query }) {
      useConditionCharts({ query, enabled: true, date: "2026-12-10", onPickDate: () => undefined, queryPath: "universe.query" });
      return null;
    }
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (query: typeof ANSWER.query) => (
      <QueryClientProvider client={client}>
        <ConditionPeriodProvider source={false}><Charts query={query} /></ConditionPeriodProvider>
      </QueryClientProvider>
    );
    const { rerender } = render(page(ANSWER.query));
    await waitFor(() => expect(fetchConditionCounts).toHaveBeenCalledTimes(1));
    expect(jest.mocked(fetchConditionCounts).mock.calls[0]![1]).toEqual({ start: "2026-12-08", end: "2026-12-10" });
    const edited = { ...ANSWER.query, where: { type: "all" as const, items: [A] } };
    rerender(page(edited));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 300)));
    expect(fetchConditionCounts).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(fetchConditionCounts).toHaveBeenCalledTimes(2));
    expect(jest.mocked(fetchConditionCounts).mock.calls[1]![0]).toEqual(edited);
  });

  describe("the query's problems (#1409)", () => {
    const problem = (code: string, at = "where"): V3Diagnostic =>
      ({ code, path: `universe.query.${at}`, message: "A problem.", rule_id: null }) as V3Diagnostic;
    const LOOK_BACK = problem("unsupported_look_back");
    const OTHER = problem("unknown_field");
    const just = (item: V3Expr) => ({ ...ANSWER.query, where: { type: "all" as const, items: [item] } });
    function Charts({ id, query, problems }: { id: string; query: typeof ANSWER.query; problems: V3Diagnostic[] }) {
      const { chartPeriod } = useConditionCharts({ query, enabled: true, date: "2026-12-10", onPickDate: () => undefined, queryPath: "universe.query", problems });
      return <div data-testid={id}>{chartPeriod}</div>;
    }
    const message = (id: string) => screen.getByTestId(id).querySelector('[data-testid="condition-charts-message"]')?.textContent?.replace(/^ · /, "").trim() ?? null;

    test("a problem other than look-back sends no request; look-back alone still asks", async () => {
      // Three pages on one period: the one whose only problem is a look-back is the only one to ask.
      render(
        wrap(
          <ConditionPeriodProvider source={false}>
            <Charts id="other" query={just(A)} problems={[OTHER]} />
            <Charts id="both" query={just(B)} problems={[OTHER, LOOK_BACK]} />
            <Charts id="look-back" query={just(C)} problems={[LOOK_BACK]} />
          </ConditionPeriodProvider>,
        ),
      );
      await waitFor(() => expect(fetchConditionCounts).toHaveBeenCalled());
      expect(jest.mocked(fetchConditionCounts).mock.calls.map(([query]) => query)).toEqual([just(C)]);
      // Not asked, so nothing is claimed of the charts; a look-back in the filter would refuse them all the same.
      expect(message("other")).toBeNull();
      expect(message("both")).toBe("These charts can't load until the problem with looking back over past sessions is fixed.");
    });

    test("an empty sort key sends no request and says so", async () => {
      const emptyKey = { ...just(A), order_by: [{ expr: null, direction: "desc" as const }] };
      render(
        wrap(
          <ConditionPeriodProvider source={false}>
            <Charts id="empty" query={emptyKey} problems={[]} />
            <Charts id="asks" query={just(C)} problems={[]} />
          </ConditionPeriodProvider>,
        ),
      );
      await waitFor(() => expect(fetchConditionCounts).toHaveBeenCalled());
      expect(jest.mocked(fetchConditionCounts).mock.calls.map(([query]) => query)).toEqual([just(C)]);
      expect(message("empty")).toBe("These charts can't load until the empty sort key is filled in or removed.");
    });
  });
});
