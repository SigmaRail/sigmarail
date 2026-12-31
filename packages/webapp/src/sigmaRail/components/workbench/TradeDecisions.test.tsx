import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { fetchRunFacts, RunFactsRefusal, type RunFactsRequest, type TradeFacts, type TradeFactsRequest } from "../../api/runFacts";
import { ApiError } from "../../api/httpErrors";
import { fetchBacktestSpecDetail } from "../../api/backtests";
import { RunRuleNames } from "../runSlots/ruleNames";
import type { V3Authoring } from "../strategyV3/v3Document";
import { TradeDecisions, type TradeEntryRead } from "./TradeDecisions";
import { alphaRow, breakout, closeRow, foxaTrade, portfolioRow, tradeFacts } from "./tradeFacts.fixture";

jest.mock("../../api/runFacts", () => ({ ...jest.requireActual("../../api/runFacts"), fetchRunFacts: jest.fn() }));
jest.mock("../../api/backtests", () => ({ fetchBacktestSpecDetail: jest.fn() }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const mockAuthoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;
jest.mock("../../lib/useAuthoring", () => ({ useAuthoring: () => mockAuthoring }));

const facts = fetchRunFacts as jest.Mock;
const detail = fetchBacktestSpecDetail as jest.Mock;

// The MRNA trade on run 1e7b3765, as runFacts returns it (synthetic copy): a breakout signal on
// 19 Aug, a market-on-close entry on 28 Aug filled the same session.
const signal = {
  session: "2026-08-19",
  data_through: "2026-08-19",
  skipped: null,
  traces: [
    {
      symbol: "MRNA",
      stopped_by: "a1",
      rules: [
        {
          id: "a1",
          status: "matched",
          unknown: [],
          read: { "row.breakout_signal": true },
          effects: [{ kind: "insight", direction: "up", period_days: 10, setup: "a1", symbol: "MRNA" }],
        },
      ],
    },
  ],
};
const entryRow = {
  session: "2026-08-28",
  data_through: "2026-08-28",
  skipped: null,
  traces: [],
  intents: [{ symbol: "MRNA", quantity: 25, order_type: "moc", tag: "v3:e1", reason: { setup: "a1", target_quantity: 25, target_weight: null } }],
  unsized: [],
  side_changed: [],
  orders: [
    {
      order_id: 88,
      symbol: "MRNA",
      quantity: 25,
      order_type: "moc",
      tag: "v3:e1",
      setup: "a1",
      status: "filled",
      submitted_for: "2026-08-28",
      fill_price: 138.058995,
      fill_quantity: 25,
      fees: 1,
      events: [{ status: "filled", time: "2026-08-28T16:00:00", message: "" }],
    },
  ],
};

type Page = { rows: unknown[]; next_cursor?: string | null; failure?: unknown; unreadable?: unknown[]; to?: string; last_session?: string };

function page(request: RunFactsRequest, p: Page) {
  return {
    run_id: request.run,
    view: request.view,
    source: "v3_sessions",
    sessions_total: 252,
    first_session: "2025-12-04",
    last_session: p.last_session ?? "2026-12-04",
    from: request.from ?? null,
    to: p.to ?? request.to ?? null,
    next_cursor: p.next_cursor ?? null,
    page_limit: 260,
    tickers: request.tickers ?? null,
    rows: p.rows,
    ...(p.failure ? { failure: p.failure } : {}),
    ...(p.unreadable ? { unreadable: p.unreadable } : {}),
  };
}

/** Why the MRNA trade was made, as the `trade` view answers for its entry session. */
const mrnaTrade = tradeFacts({
  trade: { ...foxaTrade, ticker: "MRNA", entry_session: "2026-08-28", exit_session: "2026-09-15" },
  rows: [
    { ...alphaRow, session: "2026-08-19" },
    { ...portfolioRow, session: "2026-08-28" },
    { ...closeRow, session: "2026-09-15", decided_on: "2026-09-14" },
  ],
});
/** The same trade in a run whose strategy gives its rules no labels. */
const unlabelled = { ...mrnaTrade, rows: [{ ...alphaRow, session: "2026-08-19", rule: { ...breakout, label: "a1" }, rules: [{ ...breakout, label: "a1" }] }] };
const refuse = () => {
  throw new RunFactsRefusal("not_found", "This run opened no trade in MRNA on 28 August 2026.");
};

/** Answers each slot view with the MRNA rows that fall in the request's dates, and the trade view with `trade`. */
function mrna(
  overrides: (request: RunFactsRequest) => Page | null = () => null,
  trade: (request: TradeFactsRequest) => TradeFacts = () => mrnaTrade,
) {
  facts.mockImplementation(async (request: RunFactsRequest | TradeFactsRequest) => {
    if (request.view === "trade") return trade(request);
    const custom = overrides(request);
    if (custom) return page(request, custom);
    const inRange = (row: { session: string }) => (!request.from || row.session >= request.from) && (!request.to || row.session <= request.to);
    const rows = request.view === "alpha" ? [signal] : request.view === "execution" ? [entryRow] : [];
    return page(request, { rows: rows.filter(inRange) });
  });
}

type Shown = { firstFill?: string; end?: string | null; runHash?: string; openedOn?: string; entry?: TradeEntryRead; onRetryOrders?: () => void };

function renderTrade({
  firstFill = "2026-08-28",
  end = "2026-09-15",
  runHash = "h1",
  openedOn = "2026-08-28",
  entry = { session: "2026-08-28", dayCertain: true },
  onRetryOrders = () => undefined,
}: Shown = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RunRuleNames irId="strat-1" runHash={runHash}>
        <TradeDecisions
          runId="run-1"
          ticker="MRNA"
          openedOn={openedOn}
          entry={entry}
          onRetryOrders={onRetryOrders}
          firstFill={firstFill}
          end={end}
          strategyHash={runHash || null}
        />
      </RunRuleNames>
    </QueryClientProvider>,
  );
}

const listButton = () => screen.getByRole("button", { name: "MRNA, session by session" });
function renderList(shown: Shown = {}) {
  renderTrade(shown);
  fireEvent.click(listButton());
}
/** Every read so far: a slot view with its dates, or the trade view with its entry session. */
const reads = () =>
  facts.mock.calls.map(([r]: [RunFactsRequest | TradeFactsRequest]) => (r.view === "trade" ? `trade ${r.entrySession}` : `${r.view} ${r.from} ${r.to ?? ""}`));
const slotReads = (from: string, to: string) => ["universe", "alpha", "portfolio", "risk", "execution"].map((view) => `${view} ${from} ${to}`);

const entries = () => screen.queryAllByTestId("trade-decision").map((li) => li.textContent);

describe("a version 3 trade window's decisions (#1212)", () => {
  beforeEach(() => {
    facts.mockReset();
    detail.mockReset();
    detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1", spec: null });
  });

  it("says it is reading, then lists the MRNA signal and its entry from the run's record", async () => {
    mrna();
    renderList();
    expect(await screen.findByText("Reading the run's decisions for MRNA…")).toBeTruthy();
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(entries()).toEqual([
      "Alpha19 Aug 2026Signal up for 10 sessions, by Breakout.Session high at a new 90-day high (yes/no): yes",
      "Execution28 Aug 2026Open: buy 25 shares, market on close.Filled 25 at $138.06 on 28 Aug 2026; fees $1.00.",
    ]);
    // One read explains the trade and starts the list at its signal; the slots are read from ten days
    // before it, for the Universe row before it.
    expect(reads()).toEqual(["trade 2026-08-28", ...slotReads("2026-08-09", "2026-09-15")]);
  });

  it("puts the hint behind the “?”", async () => {
    mrna();
    renderList();
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(screen.queryByText("This list covers MRNA from 19 Aug 2026 to 15 Sep 2026, including any other trades in it between those dates. Sessions where nothing changed are left out.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "About this list" }));
    expect(screen.getByText("This list covers MRNA from 19 Aug 2026 to 15 Sep 2026, including any other trades in it between those dates. Sessions where nothing changed are left out.")).toBeTruthy();
  });

  it("reads to the run's end for a position still open", async () => {
    mrna();
    renderList({ end: null });
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(reads()).toEqual(["trade 2026-08-28", ...slotReads("2026-08-09", "")]);
  });

  it("says the record holds none for these dates when nothing changed", async () => {
    mrna(() => ({ rows: [] }));
    renderList();
    expect(await screen.findByText("The run's record holds no decisions for MRNA from 19 Aug 2026 to 15 Sep 2026.")).toBeTruthy();
  });

  it("says it couldn't read, with Try again that reads again", async () => {
    mrna(() => {
      throw new ApiError("fetch failed", 0, null);
    });
    renderList();
    expect(
      await screen.findByText(
        "Couldn't read this run's decisions for MRNA: couldn't reach the server. Check your connection. Try again; the trade's prices and fills are not affected.",
      ),
    ).toBeTruthy();
    mrna();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(entries()).toHaveLength(2));
  });

  it("says the run has no decision record", async () => {
    mrna(() => {
      throw new Error("no version 3 session record for run run-1");
    });
    renderList();
    expect(await screen.findByText("This run has no decision record, so its decisions can't be shown here.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("keeps what was read when a later page fails, and says to where", async () => {
    mrna((r) => {
      if (r.view !== "risk" || r.from !== "2026-08-09") return null;
      if (!r.cursor) return { rows: [], next_cursor: "p2", to: "2026-09-01" };
      throw new ApiError("unavailable", 503, null);
    });
    renderList();
    expect(
      await screen.findByText("Showing decisions up to 1 Sep 2026. The rest couldn't be read: the server isn't available right now."),
    ).toBeTruthy();
    expect(entries()).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("says the run stopped early when its last session is before the trade's end", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [], failure: { session: "2026-09-10", error: "boom" }, last_session: "2026-09-09" } : null));
    renderList();
    expect(
      await screen.findByText("The run stopped with an error on 10 Sep 2026, so its record holds no decisions for MRNA after 9 Sep 2026."),
    ).toBeTruthy();
  });

  it("doesn't say the run stopped early when it stopped after the trade's end", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [signal], failure: { session: "2026-12-05", error: "boom" }, last_session: "2026-12-04" } : null));
    renderList();
    await waitFor(() => expect(entries().length).toBeGreaterThan(0));
    expect(screen.queryByText(/The run stopped with an error/)).toBeNull();
  });

  it("fails the read, with Try again, when an Execution read can't be read at all", async () => {
    mrna((r) => {
      if (r.view !== "execution") return null;
      throw new ApiError("unavailable", 503, null);
    });
    renderList();
    expect(
      await screen.findByText(
        "Couldn't read this run's decisions for MRNA: the server isn't available right now. Try again; the trade's prices and fills are not affected.",
      ),
    ).toBeTruthy();
    expect(entries()).toHaveLength(0);
    mrna();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(entries()).toHaveLength(2));
  });

  it("gives the “?” and Try again a 44 px tap area below 1024 px wide", async () => {
    mrna((r) => {
      if (r.view !== "risk" || r.from !== "2026-08-09") return null;
      if (!r.cursor) return { rows: [], next_cursor: "p2", to: "2026-09-01" };
      throw new ApiError("unavailable", 503, null);
    });
    renderList();
    const retry = await screen.findByRole("button", { name: "Try again" });
    const about = screen.getByRole("button", { name: "About this list" });
    for (const button of [retry, about]) {
      expect(button.className.split(" ")).toEqual(expect.arrayContaining(["max-lg:h-11", "max-lg:min-w-11"]));
    }
  });

  it("says which sessions' records couldn't be read", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [], unreadable: [{ session: "2026-09-02", reason: "bad line" }, { session: "2026-09-03", reason: "bad line" }] } : null));
    renderList();
    expect(
      await screen.findByText("2 sessions in these dates are left out because their record couldn't be read: 2 Sep 2026, 3 Sep 2026."),
    ).toBeTruthy();
  });

  it("says rules are shown by their ids when the strategy changed since the run", async () => {
    detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h2", spec: null });
    mrna(undefined, () => unlabelled);
    renderList();
    expect(await screen.findByText("Rules are shown by their ids because the strategy has changed since this run.")).toBeTruthy();
  });

  it("says rules are shown by their ids when the run's version can't be read", async () => {
    mrna(undefined, () => unlabelled);
    renderList({ runHash: "" });
    expect(await screen.findByText("Rules are shown by their ids because the strategy version this run used can't be read.")).toBeTruthy();
  });

  it("calls a rule by the trade view's label, and says rules are shown by their ids only when one is", async () => {
    mrna();
    renderList({ runHash: "" });
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(entries()[0]).toContain("Signal up for 10 sessions, by Breakout.");
    expect(screen.queryByText(/Rules are shown by their ids/)).toBeNull();
  });
});

describe("why this trade, above the session list (#1559)", () => {
  const explanation = () => screen.getByTestId("trade-explanation");
  const second = tradeFacts({ trade: { ...foxaTrade, ticker: "MRNA", entry_session: "2026-10-05", exit_session: "2026-11-02" } });

  beforeEach(() => {
    facts.mockReset();
    detail.mockReset();
    detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1", spec: null });
  });

  it("explains the trade with one read, and reads the session list only when it is first opened", async () => {
    mrna();
    renderTrade();
    expect(screen.getByRole("status").textContent).toBe("Reading why this trade was made…");
    expect(await screen.findByText("28 Aug 2026 → 15 Sep 2026")).toBeTruthy();
    expect(reads()).toEqual(["trade 2026-08-28"]);
    expect(listButton().getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(listButton());
    await waitFor(() => expect(entries()).toHaveLength(2));
    fireEvent.click(listButton());
    expect(entries()).toHaveLength(0);
    fireEvent.click(listButton());
    expect(entries()).toHaveLength(2);
    expect(reads()).toEqual(["trade 2026-08-28", ...slotReads("2026-08-09", "2026-09-15")]);
  });

  it("explains a second trade in the ticker by its own entry, and starts the list at the first trade's signal", async () => {
    mrna(undefined, (r) => (r.entrySession === "2026-10-05" ? second : mrnaTrade));
    renderList({ entry: { session: "2026-10-05", dayCertain: true }, openedOn: "2026-10-05", end: "2026-11-02" });
    expect(await screen.findByText("5 Oct 2026 → 2 Nov 2026")).toBeTruthy();
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(reads()).toEqual(["trade 2026-10-05", "trade 2026-08-28", ...slotReads("2026-08-09", "2026-11-02")]);
  });

  it("explains the whole trade for a lot added later, and says so", async () => {
    mrna();
    renderTrade({ openedOn: "2026-09-02" });
    expect(
      await screen.findByText("This lot was bought on 2 Sep 2026, in a trade that opened on 28 Aug 2026. The whole trade is explained here."),
    ).toBeTruthy();
    expect(reads()).toEqual(["trade 2026-08-28"]);
  });

  it("starts at the session before the entry's when the run records no signal for it", async () => {
    const unsignalled = tradeFacts({ trade: mrnaTrade.trade, rows: [{ ...alphaRow, session: null }, { ...portfolioRow, session: "2026-08-28" }] });
    const before = { ...entryRow, session: "2026-08-27", intents: [], orders: [] };
    mrna((r) => (r.view === "execution" ? { rows: [before, entryRow] } : null), () => unsignalled);
    renderList();
    await waitFor(() => expect(entries()).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "About this list" }));
    expect(screen.getByText(/^This list covers MRNA from 27 Aug 2026 to 15 Sep 2026,/)).toBeTruthy();
    expect(reads()).toEqual(["trade 2026-08-28", ...slotReads("2026-08-18", "2026-09-15")]);
  });

  it("with no session record shows only the server's sentence, and no list", async () => {
    const words = "This run has no session record, so its trades can't be explained. Its report is still available.";
    mrna(undefined, () => ({ ...mrnaTrade, trade: null, rows: [], sessions_total: null, last_session: null, reason: words }));
    renderTrade();
    expect(await screen.findByText(words)).toBeTruthy();
    expect(screen.queryByTestId("trade-session-list")).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(reads()).toEqual(["trade 2026-08-28"]);
  });

  it("shows a paper run's sentence as served, with the list open", async () => {
    const words = "A paper deployment's record doesn't hold fills or how a position closed, so its trades can't be explained.";
    mrna(undefined, () => ({ ...mrnaTrade, source: "paper_sessions", trade: null, rows: [], reason: words }));
    renderTrade();
    expect(await screen.findByText(words)).toBeTruthy();
    expect(listButton().getAttribute("aria-expanded")).toBe("true");
  });

  it("shows the no-such-trade sentence as served, with no Try again, and starts the list at the first fill", async () => {
    mrna(undefined, refuse);
    renderTrade();
    expect(await screen.findByText("This run opened no trade in MRNA on 28 August 2026.")).toBeTruthy();
    expect(
      await screen.findByText("This list starts on 28 Aug 2026. Earlier decisions for MRNA, such as the signal behind the entry, aren't shown."),
    ).toBeTruthy();
    expect(entries()).toEqual(["Execution28 Aug 2026Open: buy 25 shares, market on close.Filled 25 at $138.06 on 28 Aug 2026; fees $1.00."]);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("an opening order filled over two sessions and dated by its last fill isn't read as no trade", async () => {
    mrna(undefined, refuse);
    renderTrade({ entry: { session: "2026-08-28", dayCertain: false } });
    expect(
      await screen.findByText("This run's orders hold no first buy for this row, so this window can't tell which trade it belongs to."),
    ).toBeTruthy();
    expect(screen.queryByText(/opened no trade/)).toBeNull();
    expect(listButton().getAttribute("aria-expanded")).toBe("true");
  });

  it("explains an order whose fill day wasn't certain when the run's record has its trade", async () => {
    mrna();
    renderTrade({ entry: { session: "2026-08-28", dayCertain: false } });
    expect(await screen.findByText("28 Aug 2026 → 15 Sep 2026")).toBeTruthy();
  });

  it("keeps the list when the explanation can't be read, and Try again reads it", async () => {
    mrna(undefined, () => {
      throw new ApiError("unavailable", 503, null);
    });
    renderTrade();
    expect(
      await screen.findByText(
        "Couldn't read why this trade was made: the server isn't available right now. Try again; the trade's prices and fills are not affected.",
      ),
    ).toBeTruthy();
    await waitFor(() => expect(entries()).toHaveLength(1));
    mrna();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("28 Aug 2026 → 15 Sep 2026")).toBeTruthy();
    // The list is read again from the signal, now that its session is known.
    await waitFor(() => expect(entries()).toHaveLength(2));
  });

  it("reads the ticker's first trade again when it couldn't be, and then lists its signal", async () => {
    let failing = true;
    mrna(undefined, (request) => {
      if (request.entrySession === "2026-08-28" && failing) throw new Error("network down");
      return mrnaTrade;
    });
    renderList({ entry: { session: "2026-09-10", dayCertain: true }, openedOn: "2026-09-10" });
    const said = await screen.findByText("This list starts on 28 Aug 2026. Earlier decisions for MRNA, such as the signal behind the entry, aren't shown.");
    expect(entries()).toHaveLength(1);
    failing = false;
    fireEvent.click(within(said.parentElement!).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(entries()[0]).toContain("19 Aug 2026");
    expect(screen.queryByText(/^This list starts on /)).toBeNull();
  });

  it("keeps the explanation when the list can't be read", async () => {
    mrna(() => {
      throw new ApiError("unavailable", 503, null);
    });
    renderList();
    expect(await screen.findByText(/^Couldn't read this run's decisions for MRNA:/)).toBeTruthy();
    expect(explanation().textContent).toContain("28 Aug 2026 → 15 Sep 2026");
  });

  it("asks for no explanation while the orders are read, nor when the trade can't be told", async () => {
    mrna();
    renderTrade({ entry: null });
    expect(screen.getByRole("status").textContent).toBe("Reading why this trade was made…");
    expect(reads()).toEqual([]);
  });

  it("says why the trade can't be told, and opens the list", async () => {
    mrna();
    renderTrade({ entry: { gap: "orders_cut_short" }, openedOn: "2026-10-05" });
    expect(
      screen.getByText("This window can't read all of this run's orders for MRNA, so it can't tell which trade this row belongs to."),
    ).toBeTruthy();
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(screen.queryByTestId("trade-explanation")).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("asks for the orders and splits again when they couldn't be loaded", async () => {
    const onRetryOrders = jest.fn();
    mrna();
    renderTrade({ entry: { gap: "not_loaded" }, onRetryOrders });
    expect(
      screen.getByText("This run's orders and splits couldn't be loaded, so this window can't tell which trade this row belongs to."),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetryOrders).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(entries()).toHaveLength(2));
  });
});
