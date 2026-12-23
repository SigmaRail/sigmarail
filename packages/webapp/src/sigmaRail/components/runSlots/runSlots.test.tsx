import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { fetchRunFacts, type RunFacts } from "../../api/runFacts";
import { RunAlphaTab } from "./RunAlphaTab";
import { RunPortfolioTab } from "./RunPortfolioTab";
import { alphaSessionSummary, alphaTickerOutcome, decisionOutcome, insightSessions, portfolioSessionSummary } from "./runSlotModel";
import { formatDate } from "../../lib/format";

jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
const facts = jest.mocked(fetchRunFacts);

const page = (view: RunFacts["view"], rows: RunFacts["rows"], extra: Partial<RunFacts> = {}): RunFacts => ({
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
  ...extra,
});

const insight = (direction: string, period_days: number, setup?: string) => ({ kind: "insight", symbol: "X", direction, period_days, setup });

const ALPHA_ROWS = [
  {
    session: "2026-11-02",
    data_through: "2026-10-30",
    skipped: null,
    traces: [
      {
        symbol: "AAA",
        rules: [
          { id: "a1", status: "matched", unknown: [], skipped: null, effects: [insight("up", 20, "breakout")] },
          { id: "a2", status: "skipped", unknown: [], skipped: "stopped by a1", effects: [] },
        ],
        stopped_by: "a1",
        also_true: ["a2"],
      },
      {
        symbol: "BBB",
        rules: [
          { id: "a1", status: "false", unknown: [], skipped: null, effects: [] },
          { id: "a2", status: "unknown", unknown: ["row.eps_growth"], skipped: null, effects: [] },
        ],
        stopped_by: null,
      },
      {
        symbol: "CCC",
        rules: [
          { id: "a1", status: "false", unknown: [], skipped: null, effects: [] },
          { id: "a2", status: "matched", unknown: [], skipped: null, effects: [insight("up", 2.5)] },
        ],
        stopped_by: "a2",
      },
    ],
  },
  { session: "2026-11-03", data_through: "2026-11-02", skipped: "no data for the session", traces: [] },
];

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => facts.mockReset());

describe("run slot model (#330)", () => {
  it("counts what each Alpha rule fired, no-match tickers and shadowing", () => {
    expect(alphaSessionSummary(ALPHA_ROWS[0]!)).toMatchObject({ traced: 3, fired: { a1: 1, a2: 1 }, noMatch: 1, shadowed: 1 });
  });

  it("takes the signal from the terminal rule and its recorded insight", () => {
    const outcome = alphaTickerOutcome(ALPHA_ROWS[0]!.traces[0] as never);
    expect(outcome).toMatchObject({ signalRule: "a1", insight: { direction: "up", period_days: 20, setup: "breakout" }, alsoTrue: ["a2"] });
    expect(alphaTickerOutcome(ALPHA_ROWS[0]!.traces[1] as never)).toMatchObject({ signalRule: null, unknown: [{ id: "a2", paths: ["row.eps_growth"] }] });
  });

  it("counts an insight's life in sessions as the runtime does: rounded half to even, at least 1 (#1215)", () => {
    expect([10, 2.5, 3.5, 2.6, 0.4, 0].map(insightSessions)).toEqual([10, 2, 4, 3, 1, 1]);
  });

  it("maps recorded allocation statuses to taken, held, scaled, skipped or exited", () => {
    expect(decisionOutcome("added")).toBe("taken");
    // #535: these three are recorded only for a position already held.
    expect(["kept", "increased", "retargeted"].map((s) => decisionOutcome(s))).toEqual(["held", "held", "held"]);
    // A holding retargeted to 0 is sold in full.
    expect(decisionOutcome("retargeted", 0)).toBe("exited");
    expect(decisionOutcome("retargeted", 0.1)).toBe("held");
    expect(["scaled", "clipped", "capped_max_weight", "capped_room"].map((s) => decisionOutcome(s))).toEqual(["scaled", "scaled", "scaled", "scaled"]);
    expect(decisionOutcome("skipped")).toBe("skipped");
    expect(decisionOutcome("exited")).toBe("exited");
    expect(decisionOutcome("something_new")).toBeNull();
    expect(
      portfolioSessionSummary({
        session: "s",
        allocation: { decisions: [{ symbol: "A", status: "added", weight: 0.1, reason: "fits all limits" }], targets: { A: 0.1, B: 0.25 } },
      }),
    ).toMatchObject({ outcomes: { taken: 1, held: 0, scaled: 0, skipped: 0, exited: 0 }, largestTarget: { symbol: "B", weight: 0.25 } });
  });

  it("counts each candidate once, by its last recorded decision", () => {
    const decisions = [
      { symbol: "A", status: "capped_max_weight", weight: 0.3, reason: "capped to max_weight 0.3" },
      { symbol: "A", status: "scaled", weight: 0.2, reason: "scaled to fit max_exposure" },
      { symbol: "B", status: "kept", weight: 0.1, reason: "held" },
    ];
    expect(portfolioSessionSummary({ session: "s", allocation: { decisions, targets: {} } }).outcomes).toEqual({
      taken: 0,
      held: 1,
      scaled: 1,
      skipped: 0,
      exited: 0,
    });
  });

  it("counts holdings whose target changed as Held, and new entries as Taken (#535)", () => {
    // Shaped like run 4fdebd57, session 2026-12-04: five holdings, no new entry, and live
    // insights the max_positions limit left out.
    const decisions = [
      { symbol: "H1", status: "retargeted", weight: 0.1, reason: "a Portfolio rule set a new target" },
      { symbol: "H2", status: "kept", weight: 0.1, reason: "held; no rule changed it" },
      { symbol: "H3", status: "kept", weight: 0.1, reason: "held; no rule changed it" },
      { symbol: "H4", status: "increased", weight: 0.1, reason: "a Portfolio rule raised the target; fits all limits", held: 0.09, requested: 0.1 },
      { symbol: "H5", status: "increased", weight: 0.1, reason: "a Portfolio rule raised the target; fits all limits", held: 0.08, requested: 0.1 },
      ...["C1", "C2", "C3"].map((symbol) => ({ symbol, status: "skipped", weight: 0, reason: "max_positions 5 reached" })),
    ];
    expect(portfolioSessionSummary({ session: "2026-12-04", allocation: { decisions, targets: {} } }).outcomes).toEqual({
      taken: 0,
      held: 5,
      scaled: 0,
      skipped: 3,
      exited: 0,
    });
  });
});

describe("RunAlphaTab (#330)", () => {
  it("shows per-rule fired counts per session, and a session's tickers with signal, shadowing and no-match", async () => {
    facts.mockResolvedValue(page("alpha", ALPHA_ROWS));
    wrap(<RunAlphaTab runId="run-1" />);
    const table = await screen.findByTestId("run-alpha-sessions");
    expect(facts).toHaveBeenCalledWith({ run: "run-1", view: "alpha", cursor: undefined });
    expect(screen.getByTestId("run-facts-progress")).toHaveTextContent("2 of 2 sessions loaded (2 Nov 2026 → 3 Nov 2026).");
    const first = within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!;
    // Traced, a1, a2, no rule matched, shadowed.
    expect([...first.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["3", "1", "1", "1", "1"]);
    expect(within(table).getByRole("button", { name: "3 Nov 2026" }).closest("tr")).toHaveTextContent("skipped");

    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("alpha-session");
    const aaa = session.querySelector('[data-alpha-ticker="AAA"]')!;
    expect(aaa).toHaveTextContent("signal from rule a1 · up · 20 sessions · setup breakout");
    expect(aaa).toHaveTextContent("Also true, shadowed by rule a1: rule a2");
    const bbb = session.querySelector('[data-alpha-ticker="BBB"]')!;
    expect(bbb).toHaveTextContent("No rule matched: no new insight.");
    expect(bbb).toHaveTextContent("Rule a2 could not be decided: no value for row.eps_growth.");
    expect(session.querySelector('[data-alpha-ticker="CCC"]')).toHaveTextContent("signal from rule a2 · up · 2 sessions");
    expect(screen.getByText(/values each rule compared are not recorded for this run/)).toBeTruthy();

    fireEvent.click(within(table).getByRole("button", { name: "3 Nov 2026" }));
    expect(screen.getByTestId("alpha-session")).toHaveTextContent("The session decided nothing: no data for the session.");
  });

  it("shows a skip with no recorded reason as skipped, reason not recorded (#574)", async () => {
    // runFacts serves "" for a skip without a reason; null would mean the session was not skipped.
    facts.mockResolvedValue(page("alpha", [ALPHA_ROWS[0]!, { ...ALPHA_ROWS[1]!, skipped: "" }]));
    wrap(<RunAlphaTab runId="run-1" />);
    const table = await screen.findByTestId("run-alpha-sessions");
    // The session's button is named by its date as the page writes it (#1003).
    const day = formatDate(ALPHA_ROWS[1]!.session);
    expect(within(table).getByRole("button", { name: day }).closest("tr")).toHaveTextContent("skipped: reason not recorded");
    fireEvent.click(within(table).getByRole("button", { name: day }));
    const session = screen.getByTestId("alpha-session");
    expect(session).toHaveTextContent("The session decided nothing: reason not recorded.");
    expect(session).not.toHaveTextContent("No tickers reached Alpha");
  });

  it("loads one page of sessions and the next on request", async () => {
    facts
      .mockResolvedValueOnce(page("alpha", [ALPHA_ROWS[0]!], { sessions_total: 2, next_cursor: "2026-11-03" }))
      .mockResolvedValueOnce(page("alpha", [ALPHA_ROWS[1]!], { sessions_total: 2 }));
    wrap(<RunAlphaTab runId="run-1" />);
    expect(await screen.findByTestId("run-facts-progress")).toHaveTextContent("1 of 2 sessions loaded");
    fireEvent.click(screen.getByRole("button", { name: "Load the next sessions" }));
    await waitFor(() => expect(screen.getByTestId("run-facts-progress")).toHaveTextContent("2 of 2 sessions loaded"));
    expect(facts).toHaveBeenLastCalledWith({ run: "run-1", view: "alpha", cursor: "2026-11-03" });
    expect(screen.queryByRole("button", { name: "Load the next sessions" })).toBeNull();
  });

  it("keeps the loaded sessions when the next page fails, and retries only that page", async () => {
    facts
      .mockResolvedValueOnce(page("alpha", [ALPHA_ROWS[0]!], { sessions_total: 2, next_cursor: "2026-11-03" }))
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce(page("alpha", [ALPHA_ROWS[1]!], { sessions_total: 2 }));
    wrap(<RunAlphaTab runId="run-1" />);
    await screen.findByTestId("run-alpha-sessions");
    fireEvent.click(screen.getByRole("button", { name: "Load the next sessions" }));
    expect(await screen.findByText(/^Couldn't load the next sessions\./)).toBeTruthy();
    expect(screen.getByTestId("run-alpha-sessions")).toBeTruthy();
    expect(screen.queryByTestId("run-alpha-error")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByTestId("run-facts-progress")).toHaveTextContent("2 of 2 sessions loaded"));
    expect(facts).toHaveBeenLastCalledWith({ run: "run-1", view: "alpha", cursor: "2026-11-03" });
  });

  it("says so when no Alpha traces are recorded, and when the record can't be read", async () => {
    facts.mockResolvedValueOnce(page("alpha", [{ session: "2026-11-02", traces: [] }]));
    const { unmount } = wrap(<RunAlphaTab runId="run-1" />);
    expect(await screen.findByText("No Alpha rule traces are recorded for these sessions.")).toBeTruthy();
    unmount();
    facts.mockRejectedValueOnce(new Error("no version 3 session record for run run-2"));
    wrap(<RunAlphaTab runId="run-2" />);
    expect(await screen.findByTestId("run-alpha-error")).toHaveTextContent(/^Couldn't load the run's Alpha record\./);
  });
});

describe("RunPortfolioTab (#330)", () => {
  const PORTFOLIO_ROWS = [
    {
      session: "2026-11-02",
      skipped: null,
      traces: [],
      allocation: {
        limits: { max_positions: 2, max_weight: 0.3, max_exposure: 1, cash_buffer: 0.05 },
        decisions: [
          { symbol: "AAA", status: "added", weight: 0.3, reason: "fits all limits" },
          { symbol: "BBB", status: "capped_max_weight", weight: 0.3, reason: "capped to max_weight 0.3" },
          { symbol: "CCC", status: "skipped", weight: 0, reason: "max_positions 2 reached" },
        ],
        targets: { AAA: 0.3, BBB: 0.3 },
      },
    },
  ];

  it("shows taken, scaled and skipped per session with the account, and a session's decisions in recorded words", async () => {
    facts.mockImplementation(async ({ view }) =>
      view === "overview"
        ? page("overview", [{ session: "2026-11-02", account: { cash: 41000, equity: 100000, exposure: 0.59 }, decision: { drawdown: 0.031 } }])
        : page("portfolio", PORTFOLIO_ROWS),
    );
    wrap(<RunPortfolioTab runId="run-1" />);
    const table = await screen.findByTestId("run-portfolio-sessions");
    expect(facts).toHaveBeenCalledWith({ run: "run-1", view: "overview", from: "2026-11-02", to: "2026-11-02" });
    const row = within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!;
    expect([...row.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["1", "0", "1", "1", "0", "AAA 30.0%", "$41,000", "59.0%", "3.1%"]);

    fireEvent.click(within(table).getByRole("button", { name: "2 Nov 2026" }));
    const session = screen.getByTestId("portfolio-session");
    // In words, with percentages (#536).
    expect(session.querySelector('[data-testid="portfolio-limits"]')).toHaveTextContent(
      "Limits: at most 2 positions; at most 30% in one position; invested at most 100%; cash kept back 5%.",
    );
    expect(session.querySelector('[data-decision="AAA"]')).toHaveTextContent("Taken");
    expect(session.querySelector('[data-decision="BBB"]')).toHaveTextContent("Scaled (capped per position)30.0%capped at the 30% limit per position");
    expect(session.querySelector('[data-decision="CCC"]')).toHaveTextContent("Skipped0.0%the strategy already holds its limit of 2 positions");
    expect(session).toHaveTextContent("Targets: AAA 30.0%, BBB 30.0%");
  });

  it("still shows the decisions when the account figures can't be loaded", async () => {
    facts.mockImplementation(async ({ view }) => {
      if (view === "overview") throw new Error("overview failed");
      return page("portfolio", PORTFOLIO_ROWS);
    });
    wrap(<RunPortfolioTab runId="run-1" />);
    const table = await screen.findByTestId("run-portfolio-sessions");
    expect(screen.getByText(/Cash, exposure and drawdown could not be loaded/)).toBeTruthy();
    const row = within(table).getByRole("button", { name: "2 Nov 2026" }).closest("tr")!;
    expect([...row.querySelectorAll("td")].slice(-3).map((td) => td.textContent)).toEqual(["—", "—", "—"]);
  });

  it("says when a session recorded no allocation", async () => {
    facts.mockImplementation(async ({ view }) =>
      view === "overview" ? page("overview", []) : page("portfolio", [{ session: "2026-11-02", skipped: null, traces: [], allocation: null }]),
    );
    wrap(<RunPortfolioTab runId="run-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "2 Nov 2026" }));
    expect(screen.getByTestId("portfolio-session")).toHaveTextContent("No allocation was recorded this session.");
    expect(screen.getByText("No allocation decisions are recorded for these sessions.")).toBeTruthy();
  });
});
