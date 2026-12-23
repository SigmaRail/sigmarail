import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { fetchRunFacts, type RunFactsRequest } from "../../api/runFacts";
import { ApiError } from "../../api/httpErrors";
import { fetchBacktestSpecDetail } from "../../api/backtests";
import { RunRuleNames } from "../runSlots/ruleNames";
import type { V3Authoring } from "../strategyV3/v3Document";
import { TradeDecisions } from "./TradeDecisions";

jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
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

/** Answers each view with the MRNA rows that fall in the request's dates. */
function mrna(overrides: (request: RunFactsRequest) => Page | null = () => null) {
  facts.mockImplementation(async (request: RunFactsRequest) => {
    const custom = overrides(request);
    if (custom) return page(request, custom);
    const inRange = (row: { session: string }) => (!request.from || row.session >= request.from) && (!request.to || row.session <= request.to);
    const rows = request.view === "alpha" ? [signal] : request.view === "execution" ? [entryRow] : [];
    return page(request, { rows: rows.filter(inRange) });
  });
}

function renderTrade({ firstFill = "2026-08-28", end = "2026-09-15" as string | null, runHash = "h1" } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RunRuleNames irId="strat-1" runHash={runHash}>
        <TradeDecisions runId="run-1" ticker="MRNA" firstFill={firstFill} end={end} strategyHash={runHash || null} />
      </RunRuleNames>
    </QueryClientProvider>,
  );
}

const entries = () => screen.queryAllByTestId("trade-decision").map((li) => li.textContent);

describe("a version 3 trade window's decisions (#1212)", () => {
  beforeEach(() => {
    facts.mockReset();
    detail.mockReset();
    detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1", spec: null });
  });

  it("says it is reading, then lists the MRNA signal and its entry from the run's record", async () => {
    mrna();
    renderTrade();
    expect(screen.getByRole("status")).toHaveTextContent("Reading the run's decisions for MRNA…");
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(entries()).toEqual([
      "Alpha19 Aug 2026Signal up for 10 sessions, by rule a1.Session high at a new 90-day high (yes/no): yes",
      "Execution28 Aug 2026Open: buy 25 shares, market on close.Filled 25 at $138.06 on 28 Aug 2026; fees $1.00.",
    ]);
    // Phase two reads every slot from the signal's session, ten days back for the Universe row before it.
    const views = facts.mock.calls.map(([r]: [RunFactsRequest]) => `${r.view} ${r.from} ${r.to ?? ""}`);
    expect(views).toEqual([
      "execution 2026-08-18 2026-08-28",
      "alpha 2025-08-23 2026-08-28",
      "universe 2026-08-09 2026-09-15",
      "alpha 2026-08-09 2026-09-15",
      "portfolio 2026-08-09 2026-09-15",
      "risk 2026-08-09 2026-09-15",
      "execution 2026-08-09 2026-09-15",
    ]);
  });

  it("puts the hint behind the “?”", async () => {
    mrna();
    renderTrade();
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(screen.queryByText("Sessions where nothing changed for MRNA are left out.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "About this list" }));
    expect(screen.getByText("Sessions where nothing changed for MRNA are left out.")).toBeTruthy();
  });

  it("reads to the run's end for a position still open", async () => {
    mrna();
    renderTrade({ end: null });
    await waitFor(() => expect(entries()).toHaveLength(2));
    expect(facts.mock.calls.slice(2).every(([r]: [RunFactsRequest]) => r.to === undefined)).toBe(true);
  });

  it("says the record holds none for these dates when nothing changed", async () => {
    mrna(() => ({ rows: [] }));
    renderTrade();
    expect(await screen.findByText("The run's record holds no decisions for MRNA from 28 Aug 2026 to 15 Sep 2026.")).toBeTruthy();
  });

  it("says it couldn't read, with Try again that reads again", async () => {
    facts.mockRejectedValue(new ApiError("fetch failed", 0, null));
    renderTrade();
    expect(
      await screen.findByText(
        "Couldn't read this run's decisions for MRNA: couldn't reach the server. Check your connection. Try again; the trade's prices and fills above are not affected.",
      ),
    ).toBeTruthy();
    mrna();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(entries()).toHaveLength(2));
  });

  it("says the run has no decision record", async () => {
    facts.mockRejectedValue(new Error("no version 3 session record for run run-1"));
    renderTrade();
    expect(await screen.findByText("This run has no decision record, so its decisions can't be shown here.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("keeps what was read when a later page fails, and says to where", async () => {
    mrna((r) => {
      if (r.view !== "risk" || r.from !== "2026-08-09") return null;
      if (!r.cursor) return { rows: [], next_cursor: "p2", to: "2026-09-01" };
      throw new ApiError("unavailable", 503, null);
    });
    renderTrade();
    expect(
      await screen.findByText("Showing decisions up to 1 Sep 2026. The rest couldn't be read: the server isn't available right now."),
    ).toBeTruthy();
    expect(entries()).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("says the run stopped early when its last session is before the trade's end", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [], failure: { session: "2026-09-10", error: "boom" }, last_session: "2026-09-09" } : null));
    renderTrade();
    expect(
      await screen.findByText("The run stopped with an error on 10 Sep 2026, so its record holds no decisions for MRNA after 9 Sep 2026."),
    ).toBeTruthy();
  });

  it("doesn't say the run stopped early when it stopped after the trade's end", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [signal], failure: { session: "2026-12-05", error: "boom" }, last_session: "2026-12-04" } : null));
    renderTrade();
    await waitFor(() => expect(entries().length).toBeGreaterThan(0));
    expect(screen.queryByText(/The run stopped with an error/)).toBeNull();
  });

  it("fails the read, with Try again, when a later page of the entry's Execution read fails", async () => {
    mrna((r) => {
      if (r.view !== "execution" || r.from !== "2026-08-18") return null;
      if (!r.cursor) return { rows: [], next_cursor: "p2" };
      throw new ApiError("unavailable", 503, null);
    });
    renderTrade();
    expect(
      await screen.findByText(
        "Couldn't read this run's decisions for MRNA: the server isn't available right now. Try again; the trade's prices and fills above are not affected.",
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
    renderTrade();
    const retry = await screen.findByRole("button", { name: "Try again" });
    const about = screen.getByRole("button", { name: "About this list" });
    for (const button of [retry, about]) {
      expect(button.className.split(" ")).toEqual(expect.arrayContaining(["max-lg:h-11", "max-lg:min-w-11"]));
    }
  });

  it("says which sessions' records couldn't be read", async () => {
    mrna((r) => (r.from === "2026-08-09" ? { rows: [], unreadable: [{ session: "2026-09-02", reason: "bad line" }, { session: "2026-09-03", reason: "bad line" }] } : null));
    renderTrade();
    expect(
      await screen.findByText("2 sessions in these dates are left out because their record couldn't be read: 2 Sep 2026, 3 Sep 2026."),
    ).toBeTruthy();
  });

  it("says rules are shown by their ids when the strategy changed since the run", async () => {
    detail.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h2", spec: null });
    mrna();
    renderTrade();
    expect(await screen.findByText("Rules are shown by their ids because the strategy has changed since this run.")).toBeTruthy();
  });

  it("says rules are shown by their ids when the run's version can't be read", async () => {
    mrna();
    renderTrade({ runHash: "" });
    expect(await screen.findByText("Rules are shown by their ids because the strategy version this run used can't be read.")).toBeTruthy();
  });
});
