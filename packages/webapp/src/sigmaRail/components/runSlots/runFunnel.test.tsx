import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";

import { fetchRunFacts, type RunFacts } from "../../api/runFacts";
import { RunFunnelPanel } from "./RunFunnelPanel";
import { funnelSessions, funnelSummary } from "./runFunnel";

jest.mock("../../api/runFacts", () => ({ fetchRunFacts: jest.fn() }));
const facts = jest.mocked(fetchRunFacts);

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

const decision = (symbol: string, status: string) => ({ symbol, status, weight: 0.1, reason: "recorded" });

const PORTFOLIO = [
  {
    session: "2026-11-02",
    skipped: null,
    traces: [],
    allocation: { limits: null, decisions: [decision("AAA", "added"), decision("BBB", "skipped"), decision("CCC", "kept")], targets: {} },
  },
  { session: "2026-11-03", skipped: "no data for the session", traces: [], allocation: null },
  {
    session: "2026-11-04",
    skipped: null,
    traces: [],
    allocation: { limits: null, decisions: [decision("AAA", "kept"), decision("CCC", "kept"), decision("DDD", "scaled")], targets: {} },
  },
];

const OVERVIEW = [
  { session: "2026-11-02", counts: { universe_rows: 400, universe_members: 50, alpha_matched: 8 }, account: { positions: 2 } },
  { session: "2026-11-03", skipped: "no data for the session", counts: { universe_rows: 0 }, account: { positions: 2 } },
  { session: "2026-11-04", counts: { universe_rows: 600, universe_members: 30, alpha_matched: 4 }, account: { positions: 3 } },
];

function wrap(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => facts.mockReset());

describe("run funnel model (#439)", () => {
  it("joins the overview counts with Portfolio's decisions per session, and leaves skipped sessions out", () => {
    const sessions = funnelSessions(PORTFOLIO, OVERVIEW);
    expect(sessions[0]).toEqual({ session: "2026-11-02", skipped: null, rows: 400, members: 50, picks: 8, taken: 2, held: 2 });
    expect(sessions[1]).toMatchObject({ skipped: "no data for the session", rows: null, taken: null, held: 2 });
    // DDD was scaled: Portfolio still took it.
    expect(sessions[2]).toMatchObject({ rows: 600, members: 30, picks: 4, taken: 3, held: 3 });
    const summary = funnelSummary(sessions);
    expect(summary.sessions).toBe(2);
    expect(summary.stages.map((s) => [s.key, s.average])).toEqual([
      ["rows", 500],
      ["members", 40],
      ["picks", 6],
      ["taken", 2.5],
      ["held", 2.5],
    ]);
    expect(summary.stages[1]!.ofPrevious).toBeCloseTo(0.08);
    expect(summary.stages[0]!.ofPrevious).toBeNull();
  });

  it("counts a decided session without an allocation as taking nothing, and compares shares over the same sessions", () => {
    const decidedNoAllocation = { session: "2026-11-05", skipped: null, traces: [], allocation: null };
    const overview = [...OVERVIEW, { session: "2026-11-05", counts: { universe_rows: 100, universe_members: 10 }, account: { positions: 3 } }];
    const sessions = funnelSessions([...PORTFOLIO, decidedNoAllocation], overview);
    expect(sessions[3]).toMatchObject({ taken: 0, picks: null });
    const picks = funnelSummary(sessions).stages.find((s) => s.key === "picks")!;
    // Picks over members only where both were recorded: (8 + 4) / (50 + 30).
    expect(picks.ofPrevious).toBeCloseTo(12 / 80);
  });

  it("has no averages when nothing was decided", () => {
    const summary = funnelSummary(funnelSessions([PORTFOLIO[1]!], [OVERVIEW[1]!]));
    expect(summary.sessions).toBe(0);
    expect(summary.stages.every((s) => s.average == null)).toBe(true);
  });
});

describe("RunFunnelPanel (#439)", () => {
  it("shows each stage's average and share of the one before, and each session on request", async () => {
    facts.mockImplementation(async ({ view }) => (view === "overview" ? page("overview", OVERVIEW) : page("portfolio", PORTFOLIO)));
    wrap(<RunFunnelPanel runId="run-1" />);
    const stages = await screen.findByTestId("run-funnel-stages");
    expect(stages.querySelector('[data-stage="rows"]')).toHaveTextContent("Universe rows500");
    expect(stages.querySelector('[data-stage="members"]')).toHaveTextContent("Members40.08.0% of the stage before");
    expect(stages.querySelector('[data-stage="picks"]')).toHaveTextContent("Alpha picks6.015.0% of the stage before");
    expect(stages.querySelector('[data-stage="taken"]')).toHaveTextContent("Targeted2.541.7% of the stage before");
    expect(screen.getByText(/over the 2 loaded sessions that decided/)).toBeTruthy();
    expect(screen.getByText(/return of the Alpha picks as a basket, are not recorded/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Show each session" }));
    const table = screen.getByTestId("run-funnel-sessions");
    const skipped = [...table.querySelectorAll("tbody tr")][1]!;
    expect(skipped).toHaveTextContent("3 Nov 2026 skipped: no data for the session————2");
  });

  it("says when no loaded session decided anything", async () => {
    facts.mockImplementation(async ({ view }) => (view === "overview" ? page("overview", [OVERVIEW[1]!]) : page("portfolio", [PORTFOLIO[1]!])));
    wrap(<RunFunnelPanel runId="run-1" />);
    expect(await screen.findByText(/None of the loaded sessions decided anything/)).toBeTruthy();
  });

  it("shows a failed record with Try again", async () => {
    facts.mockRejectedValue(new Error("boom"));
    wrap(<RunFunnelPanel runId="run-1" />);
    expect(await screen.findByTestId("run-funnel-error")).toHaveTextContent(/^Couldn't load the run's funnel\./);
  });
});
