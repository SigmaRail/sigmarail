import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { readFileSync } from "fs";
import { join } from "path";
import { fetchRunFacts, type RunFacts } from "../../api/runFacts";
import { fetchV3Authoring } from "../../api/strategyV3";
import type { V3Authoring } from "../strategyV3/v3Document";
import { RunExecutionTab } from "./RunExecutionTab";
import { RunRiskTab } from "./RunRiskTab";
import { RunUniverseTab } from "./RunUniverseTab";
import { noRiskRules, orderOrigin, orderPurpose, riskRuleTotals, universeExcludedBy, universeSummaries } from "./runSlotModel";

jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
const facts = jest.mocked(fetchRunFacts);
// The served authoring document: unanswered unless a test serves the Spec's own (#1004).
jest.mock("../../api/strategyV3", () => ({ fetchV3Authoring: jest.fn(() => new Promise(() => undefined)) }));
const authoringFetch = jest.mocked(fetchV3Authoring);
const SPEC_AUTHORING = JSON.parse(
  readFileSync(join(__dirname, "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json"), "utf-8"),
) as V3Authoring;

const page = (view: RunFacts["view"], rows: RunFacts["rows"]): RunFacts => ({
  run_id: "run-1",
  view,
  source: "v3_sessions",
  sessions_total: rows.length,
  first_session: (rows[0]?.session as string) ?? null,
  last_session: (rows[rows.length - 1]?.session as string) ?? null,
  from: (rows[0]?.session as string) ?? null,
  to: (rows[rows.length - 1]?.session as string) ?? null,
  next_cursor: null,
  page_limit: 260,
  tickers: null,
  rows,
});

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const cells = (row: Element) => [...row.querySelectorAll("td")].map((td) => td.textContent);

beforeEach(() => facts.mockReset());

// -- Universe ----------------------------------------------------------------------------------

const include = (id = "u1") => ({ id, status: "matched", unknown: [], skipped: null, effects: [{ kind: "include" }] });
const exclude = (id: string) => ({ id, status: "matched", unknown: [], skipped: null, effects: [{ kind: "exclude" }] });
const missed = (id = "u1") => ({ id, status: "false", unknown: [], skipped: null, effects: [] });
const urow = (symbol: string, included: boolean, rules = [included ? include() : missed()]) => ({ symbol, rules, stopped_by: null, included });

const UNIVERSE_ROWS = [
  { session: "2026-11-02", skipped: null, traces: [urow("AAA", true), urow("BBB", true), urow("CCC", false)] },
  { session: "2026-11-03", skipped: "no data for the session" , traces: [] },
  {
    session: "2026-11-04",
    skipped: null,
    traces: [urow("AAA", true), urow("BBB", false, [include(), exclude("u2")]), urow("CCC", true), urow("DDD", false)],
  },
];

describe("Universe (#330)", () => {
  it("derives entries, exits and turnover from consecutive sessions, past a skipped one", () => {
    const [first, skipped, third] = universeSummaries(UNIVERSE_ROWS);
    expect(first).toMatchObject({ members: ["AAA", "BBB"], entered: null, left: null, turnover: null });
    expect(skipped).toMatchObject({ skipped: "no data for the session", entered: null });
    expect(third).toMatchObject({ members: ["AAA", "CCC"], entered: ["CCC"], left: ["BBB"], turnover: 0.5 });
    expect(universeExcludedBy(UNIVERSE_ROWS[2]!.traces[1] as never)).toBe("u2");
    expect(universeExcludedBy(UNIVERSE_ROWS[2]!.traces[3] as never)).toBeNull();
  });

  it("shows members per session and a session's tickers", async () => {
    facts.mockResolvedValue(page("universe", UNIVERSE_ROWS));
    wrap(<RunUniverseTab runId="run-1" />);
    const table = await screen.findByTestId("run-universe-sessions");
    expect(cells(within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!)).toEqual(["3", "2", "—", "—", "—"]);
    expect(cells(within(table).getByRole("button", { name: "4 Nov 2026" }).closest("tr")!)).toEqual(["4", "2", "1", "1", "50.0%"]);
    fireEvent.click(within(table).getByRole("button", { name: "4 Nov 2026" }));
    const session = screen.getByTestId("universe-session");
    // One row per ticker, members first (#536).
    const members = within(session).getByTestId("universe-members");
    expect(members).toHaveTextContent("2 members, 1 entered, 1 left.");
    const tickers = [...members.querySelectorAll("[data-universe-ticker]")].map((r) => r.getAttribute("data-universe-ticker"));
    expect(tickers).toEqual(["AAA", "CCC", "BBB", "DDD"]);
    expect(cells(members.querySelector('[data-universe-ticker="CCC"]')!)).toEqual(["CCC", "Member", "Entered", expect.stringMatching(/^included/)]);
    expect(cells(members.querySelector('[data-universe-ticker="BBB"]')!)).toEqual(["BBB", "Left out", "Left", "left out by rule u2"]);
    expect(cells(members.querySelector('[data-universe-ticker="DDD"]')!)).toEqual(["DDD", "Left out", "—", "no include rule matched"]);
    fireEvent.click(within(table).getByRole("button", { name: "3 Nov 2026" }));
    expect(screen.getByTestId("universe-session")).toHaveTextContent("The session decided nothing: no data for the session.");
    expect(screen.getByText(/how many rows each query condition removed, are not recorded/)).toBeTruthy();
  });

  it("says when no Universe rows are recorded", async () => {
    facts.mockResolvedValue(page("universe", [{ session: "2026-11-02", traces: [] }]));
    wrap(<RunUniverseTab runId="run-1" />);
    expect(await screen.findByText("No Universe rows are recorded for these sessions.")).toBeTruthy();
  });
});

// -- Risk ---------------------------------------------------------------------------------------

const RISK_ROWS = [
  {
    session: "2026-11-02",
    skipped: null,
    traces: [
      {
        symbol: "AAA",
        rules: [
          { id: "r1", status: "matched", unknown: [], skipped: null, effects: [{ kind: "set_stop", price: 38.5, basis: "raw" }] },
          { id: "r2", status: "false", unknown: [], skipped: null, effects: [] },
        ],
        stopped_by: null,
      },
      {
        symbol: "BBB",
        rules: [
          { id: "r1", status: "false", unknown: [], skipped: null, effects: [] },
          { id: "r2", status: "matched", unknown: [], skipped: null, effects: [{ kind: "exit" }] },
        ],
        stopped_by: "r2",
      },
    ],
    stops: [
      { symbol: "AAA", stop: 38.5, rule: "r1" },
      { symbol: "BBB", stop: null, rule: null },
    ],
    positions: { AAA: { quantity: 100, close: 41.2 }, BBB: { quantity: 50, close: 12 } },
  },
];

describe("Risk (#330)", () => {
  it("groups exits and stop changes by rule", () => {
    expect(riskRuleTotals(RISK_ROWS)).toEqual([
      { rule: "r1", exits: 0, stopChanges: 1, other: 0 },
      { rule: "r2", exits: 1, stopChanges: 0, other: 0 },
    ]);
    expect(noRiskRules(RISK_ROWS)).toBe(false);
  });

  it("shows the stop in force and its rule, and what Risk did, per position", async () => {
    facts.mockResolvedValue(page("risk", RISK_ROWS));
    wrap(<RunRiskTab runId="run-1" />);
    const rules = await screen.findByTestId("run-risk-rules");
    expect(cells(rules.querySelector('[data-risk-rule="r2"]')!)).toEqual(["rule r2", "1", "0", "0"]);
    const table = screen.getByTestId("run-risk-sessions");
    expect(cells(within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!)).toEqual(["2", "1", "1", "1"]);
    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("risk-session");
    expect(session.querySelector('[data-risk-ticker="AAA"]')).toHaveTextContent("AAA100$41.20$38.50 (rule r1)stop set to $38.50 by rule r1");
    expect(session.querySelector('[data-risk-ticker="BBB"]')).toHaveTextContent("BBB50$12.00noneexit by rule r2");
  });

  it("names what Risk did by each action's served title, as the rule editor heads it (#1004)", async () => {
    authoringFetch.mockResolvedValueOnce(SPEC_AUTHORING);
    facts.mockResolvedValue(page("risk", RISK_ROWS));
    wrap(<RunRiskTab runId="run-1" />);
    const table = await screen.findByTestId("run-risk-sessions");
    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("risk-session");
    await waitFor(() => expect(session.querySelector('[data-risk-ticker="AAA"]')).toHaveTextContent("Set the stop ($38.50), by rule r1"));
    expect(session.querySelector('[data-risk-ticker="BBB"]')).toHaveTextContent("Exit the position, by rule r2");
  });

  it("says how long entries were paused, or that the length was not recorded (#1003)", async () => {
    const row = {
      ...RISK_ROWS[0]!,
      traces: [
        { symbol: "AAA", rules: [{ id: "r1", status: "matched", unknown: [], skipped: null, effects: [{ kind: "pause_entries", days: 1 }] }], stopped_by: null },
        { symbol: "BBB", rules: [{ id: "r2", status: "matched", unknown: [], skipped: null, effects: [{ kind: "pause_entries" }] }], stopped_by: null },
      ],
    };
    facts.mockResolvedValue(page("risk", [row]));
    wrap(<RunRiskTab runId="run-1" />);
    const table = await screen.findByTestId("run-risk-sessions");
    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("risk-session");
    expect(session.querySelector('[data-risk-ticker="AAA"]')).toHaveTextContent("entries paused for 1 day by rule r1");
    expect(session.querySelector('[data-risk-ticker="BBB"]')).toHaveTextContent("entries paused (days not recorded) by rule r2");
  });

  it("says when the strategy has no Risk rules", async () => {
    const held = { session: "2026-11-02", skipped: null, traces: [], stops: [{ symbol: "AAA", stop: null, rule: null }], positions: { AAA: { quantity: 10 } } };
    // Bought in the only loaded session: Risk never decided on it, so nothing can be said yet.
    expect(noRiskRules([held])).toBe(false);
    const rows = [held, { ...held, session: "2026-11-03" }];
    expect(noRiskRules(rows)).toBe(true);
    facts.mockResolvedValue(page("risk", rows));
    wrap(<RunRiskTab runId="run-1" />);
    expect((await screen.findByTestId("no-risk-rules")).textContent).toMatch(/There are no Risk rules in this strategy/);
  });

  it("says when nothing was held", async () => {
    facts.mockResolvedValue(page("risk", [{ session: "2026-11-02", skipped: null, traces: [], stops: [], positions: {} }]));
    wrap(<RunRiskTab runId="run-1" />);
    expect(await screen.findByText(/No positions were held in these sessions/)).toBeTruthy();
    expect(screen.queryByTestId("no-risk-rules")).toBeNull();
  });
});

// -- Execution ------------------------------------------------------------------------------------

const EXECUTION_ROWS = [
  {
    session: "2026-11-02",
    skipped: null,
    traces: [],
    intents: [
      { symbol: "AAA", quantity: 100, order_type: "moo", tag: "v3:e1", reason: { target_weight: 0.2, target_quantity: 100, setup: "breakout" } },
      { symbol: "BBB", quantity: 40, order_type: "limit_day", tag: "v3:e2", reason: { target_weight: 0.1 }, limit: 25 },
    ],
    unsized: [{ symbol: "CCC", target_weight: 0.1, reason: "no price for the data date to convert a weight to shares" }],
    side_changed: [{ symbol: "DDD", rule: "e2", side: "buy", price: 80, target_weight: 0.05, shares: 0 }],
    orders: [
      { order_id: 1, symbol: "AAA", quantity: 100, order_type: "moo", tag: "v3:e1", setup: "breakout", status: "filled", fill_price: 41.25, fill_quantity: 100, fees: 1 },
      { order_id: 2, symbol: "BBB", quantity: 40, order_type: "limit_day", tag: "v3:e2", status: "canceled", fill_quantity: 0, fees: 0, limit: 25, expired: true },
      { order_id: 3, symbol: "EEE", quantity: -10, order_type: "moo", tag: "v3:e1", status: "rejected", fill_quantity: 0, fees: 0 },
    ],
  },
];

describe("Execution (#330)", () => {
  it("reads an order's origin from its recorded tag", () => {
    expect(orderOrigin({ tag: "v3:e1" })).toBe("rule e1");
    expect(orderOrigin({ tag: "v3:attach_stop:7" })).toBe("protective stop for order 7");
    expect(orderOrigin({ tag: "" })).toBeNull();
  });

  it("shows orders per session with status counts, not-placed targets and cost totals", async () => {
    facts.mockResolvedValue(page("execution", EXECUTION_ROWS));
    wrap(<RunExecutionTab runId="run-1" />);
    expect((await screen.findByTestId("run-execution-totals")).textContent).toBe(
      "Loaded sessions: 3 orders, 1 filled, 1 rejected, 1 canceled; fees $1.00.",
    );
    const table = screen.getByTestId("run-execution-sessions");
    expect(cells(within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!)).toEqual(["3", "1", "0", "1", "1", "2", "$1.00"]);
    // #871: the table starts on sessions with orders; the box shows every session.
    const rowsShown = () => within(screen.getByTestId("run-execution-sessions")).getAllByRole("row").length;
    const withOrders = rowsShown();
    fireEvent.click(screen.getByTestId("execution-only-with-orders"));
    expect(rowsShown()).toBeGreaterThanOrEqual(withOrders);
    fireEvent.click(screen.getByTestId("execution-only-with-orders"));
    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("execution-session");
    expect(session.querySelector('[data-order="1"]')).toHaveTextContent("AAAOpen: buy 100 shares+100Market on openFilled100 @ $41.25$1.00rule e1 · entry setup “breakout”");
    expect(session.querySelector('[data-order="2"]')).toHaveTextContent("Limit, for the day · limit $25.00Canceled (expired at the close)");
    expect(session.querySelector('[data-order="3"]')).toHaveTextContent("EEEnot recorded-10Market on openRejected");
    expect(screen.getByTestId("run-execution-purposes")).toHaveTextContent(
      "What they were for: 1 opened a position, 0 added to one, 0 trimmed one, 0 took one to zero shares (a share target of zero); for 2 the run kept no share target, so what they were for can't be told.",
    );
    // #577: says what Trades counts as closed, so the two counts don't read as a contradiction.
    expect(screen.getByTestId("run-execution-purposes")).toHaveTextContent(
      "Trades counts a closed trade each time a fill reduces a position",
    );
    const unplaced = screen.getByTestId("execution-not-placed");
    expect(unplaced).toHaveTextContent("CCC: no price for the data date to convert a weight to shares");
    expect(unplaced).toHaveTextContent("DDD: rule e2: a buy decided, but at 80 the target gives 0 shares, so none was placed");
    // #865: with no stated slippage in the report, nothing claims it was or wasn't recorded.
    expect(screen.queryByText(/Slippage is not recorded/)).toBeNull();
  });

  it("says what each order was for, from the recorded target and order shares (#566)", () => {
    const intent = (quantity: number, target: number | null, weight: number | null = 0.1) => ({
      symbol: "AAA",
      quantity,
      order_type: "moo",
      reason: { target_quantity: target, target_weight: weight },
    });
    const order = { tag: "v3:e1", quantity: 0 };
    expect(orderPurpose(order, intent(22, 22))).toEqual({ kind: "open", words: "Open: buy 22 shares" });
    expect(orderPurpose(order, intent(1, 65))).toEqual({ kind: "add", words: "Add 1 share: 64 → 65 shares" });
    expect(orderPurpose(order, intent(-158, 1154))).toEqual({ kind: "trim", words: "Trim 158 shares: 1,312 → 1,154 shares" });
    expect(orderPurpose(order, intent(-40, 0, null))).toEqual({ kind: "close", words: "Close: sell all 40 shares" });
    expect(orderPurpose({ tag: "v3:attach_stop:7", quantity: -10 }, null)?.kind).toBe("protective_stop");
    expect(orderPurpose(order, intent(5, null))).toBeNull();
    expect(orderPurpose(order, null)).toBeNull();
  });

  it("states a skipped session's recorded reason, or that none was recorded (#566)", async () => {
    facts.mockResolvedValue(
      page("execution", [
        { session: "2026-09-01", skipped: "no completed 2026-08-31 bar for any symbol: data not loaded", traces: [], intents: [], orders: [] },
        { session: "2026-09-02", skipped: "", traces: [], intents: [], orders: [] },
        { session: "2026-09-03", skipped: null, traces: [], intents: [EXECUTION_ROWS[0]!.intents[0]], orders: [EXECUTION_ROWS[0]!.orders[0]] },
      ]),
    );
    wrap(<RunExecutionTab runId="run-1" />);
    const table = await screen.findByTestId("run-execution-sessions");
    expect(within(table).getByRole("button", { name: "1 Sep 2026" }).closest("tr")).toHaveTextContent(
      // The runtime's words, said plainly with the date as the page writes dates (#1003).
      "1 Sep 2026 skipped: no prices loaded for 31 Aug 2026",
    );
    expect(within(table).getByRole("button", { name: "2 Sep 2026" }).closest("tr")).toHaveTextContent("skipped: reason not recorded");
    expect(within(table).getByRole("button", { name: "3 Sep 2026" }).closest("tr")).not.toHaveTextContent("skipped");
  });

  it("says when no orders were placed", async () => {
    facts.mockResolvedValue(page("execution", [{ session: "2026-11-02", skipped: null, traces: [], intents: [], orders: [] }]));
    wrap(<RunExecutionTab runId="run-1" />);
    expect(await screen.findByText("No orders were placed in these sessions.")).toBeTruthy();
  });
});
