import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import * as backtests from "../api/backtests";
import * as live from "../api/live";
import * as paper from "../api/paperDeployments";
import type { BacktestRunSummary } from "../types";
import { StageBar, stagesFor } from "./StageBar";

jest.mock("../api/backtests");
jest.mock("../api/live");
jest.mock("../api/paperDeployments", () => ({ ...jest.requireActual("../api/paperDeployments"), fetchPaperDeployments: jest.fn() }));

const run: BacktestRunSummary = { run_id: "r1", ir_id: "s1", status: "done", schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" } };
const REQUIREMENT =
  "Paper needs a finished run with its trading costs stated, and a Validator review that accepted that version. The workspace's owner can override a rejection.";
const STRATEGY_APPROVED = "A finished run of this strategy is approved for paper. A person starts that run's version on Deploy.";
const STOPPED: paper.PaperDeployment = {
  deployment_id: "d1", ir_id: "s1", approval_run_id: "r0", status: "registered", requested_action: "stop", requested_at: null,
  runner_status: "stopped", container_name: null, heartbeat_at: null, created_at: null, stopped_at: null,
  holds_slot: false, ended: true, holds_account: false, sale_pending: false, can_start: true, can_sell: true, sell_refused: null,
  starting_cash: 100000, account_type: "cash",
};
const byId = (stages: ReturnType<typeof stagesFor>) => Object.fromEntries(stages.map((s) => [s.id, s]));

describe("a strategy's stages (#929)", () => {
  it("says each stage's state, its gate and who can pass it", () => {
    const s = byId(stagesFor({ saved: true, runs: [run], readiness: { kind: "closed", text: "x" }, paperRunning: 0, paperEver: 0, deployments: "read" }));
    expect(s.strategy).toMatchObject({ state: "Written", status: "reached" });
    expect(s.backtests).toMatchObject({ state: "1 run", status: "reached" });
    expect(s.backtests!.gate).toBe(
      "Paper needs a finished run with its trading costs stated, and a Validator review that accepted that version. The workspace's owner can override a rejection.",
    );
    expect(s.paper).toMatchObject({ state: "Not approved", status: "closed" });
    // How it got to Paper is apart from what comes after it (#929 review 4).
    expect(s.paper!.reachedBy).toBe("A person starts a deployment of an approved run. Anyone, agents too, can stop it.");
    expect(s.paper!.gate).toBe("Live trading isn't built yet.");
    expect(s.live!.gate).toBeNull();
    expect(s.live).toMatchObject({ state: "Not built", status: "closed" });
  });

  it("says a running deployment's version was rejected, and that it keeps running (#942)", () => {
    const s = byId(stagesFor({ saved: true, runs: [run], readiness: { kind: "open" }, paperRunning: 1, paperEver: 1, deployments: "read", paperLapse: { code: "validator_rejected", message: "Not approved for paper: the Validator review rejected this version." } }));
    expect(s.paper).toMatchObject({ state: "Running, rejected in Validator review", status: "reached" });
    expect(s.paper!.gate).toBe("Stop it on Deploy, or have the workspace's owner override the rejection. It keeps running until you stop it.");
  });

  it("opens Paper once a run is approved, and marks it reached while a deployment runs", () => {
    expect(byId(stagesFor({ saved: true, runs: [run], readiness: { kind: "open" }, paperRunning: 0, paperEver: 0, deployments: "read" })).paper)
      .toMatchObject({ state: "Approved", status: "open" });
    expect(byId(stagesFor({ saved: true, runs: [run], readiness: { kind: "open" }, paperRunning: 1, paperEver: 1, deployments: "read" })).paper)
      .toMatchObject({ state: "Running", status: "reached" });
  });

  it("never calls an unread approval open, and a strategy without runs isn't approved", () => {
    expect(byId(stagesFor({ saved: true, runs: [run], readiness: { kind: "unknown", text: "x" }, paperRunning: 0, paperEver: 0, deployments: "read" })).paper!.state)
      .toBe("Couldn't check");
    expect(byId(stagesFor({ saved: true, runs: [], readiness: { kind: "open" }, paperRunning: 0, paperEver: 0, deployments: "read" })).paper)
      .toMatchObject({ state: "Not deployed", status: "closed" });
  });

  it("never calls a strategy approved when all its runs trade at the close: none of them is checked (#929 review 1)", () => {
    const atClose: BacktestRunSummary = { ...run, schedule: { decide: "at_close", title: "Trade at the close" } };
    const s = byId(stagesFor({ saved: true, runs: [atClose], readiness: { kind: "open" }, paperRunning: 0, paperEver: 0, deployments: "read" }));
    expect(s.paper).toMatchObject({ state: "Not at the close", status: "closed" });
    expect(s.backtests!.gate).toMatch(/^This strategy trades at the close\. Paper trading at the close isn't available yet/);
  });

  it("renders one bar with the current stage marked", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run]);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true });
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <StageBar irId="s1" current="paper" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Approved"));
    expect(screen.getByTestId("stage-paper")).toHaveAttribute("aria-current", "step");
    // One "Next:" line: what gets the strategy past the last stage it reached.
    await waitFor(() => expect(screen.getByTestId("stage-next").textContent).toBe(`Next: ${STRATEGY_APPROVED}`));
    // Got here by and To go on open on click, not inline.
    expect(screen.queryByTestId("stage-paper-details")).toBeNull();
    fireEvent.click(screen.getByTestId("stage-paper"));
    expect(await screen.findByTestId("stage-paper-details")).toHaveTextContent("Got here by: A person starts a deployment");
    expect(screen.getByRole("navigation", { name: "Strategy stages" })).toBeTruthy();
  });

  // jsdom lays nothing out, so this holds the rule the layout follows: from 768 px up the chips
  // wrap inside whatever width the page gives the bar (1024 px with Learn open gives less than
  // they need on one line); below 768 px the row scrolls inside itself. Neither widens the page.
  it.each(["strategy", "backtests"] as const)("keeps its chips inside the page on the %s page (#1360 fault B)", async (current) => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run]);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true });
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <StageBar irId="s1" current={current} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("stage-live")).toHaveTextContent("4 Live · Not built"));
    const row = screen.getByTestId("stage-live").closest("ol")!;
    const classes = row.className.split(/\s+/);
    expect(classes).toEqual(expect.arrayContaining(["overflow-x-auto", "md:flex-wrap", "md:overflow-visible"]));
    // The row can be narrower than its chips.
    expect(classes).toContain("min-w-0");
    // Each "›" is inside the item of the chip after it, so it never ends a line alone.
    expect([...row.children].map((item) => item.textContent!.replace(/\s+/g, " ").match(/^(›?).*?(\d \w+)/)!.slice(1).join(""))).toEqual([
      "1 Strategy",
      "›2 Backtests",
      "›3 Paper",
      "›4 Live",
    ]);
  });

  it("says the run's failing checks' next steps even once Paper was reached (#963 review)", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run]);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true });
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([STOPPED]);
    const verdict = { kind: "gate_failed" as const, text: "Not approved." };
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <StageBar irId="s1" current="paper" paper={{ verdict, next: "Run a new backtest of this version; every new run states its trading costs." }} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("stage-paper")).toHaveAttribute("data-status", "reached"));
    expect(screen.getByTestId("stage-next")).toHaveTextContent("Next: Run a new backtest of this version; every new run states its trading costs.");
  });

  it("a next step said elsewhere on the page (null) leaves no Next line, whatever stage was reached (#999)", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run]);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: false, code: "validator_accept_missing" });
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([STOPPED]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <StageBar irId="s1" current="paper" paper={{ verdict: { kind: "gate_failed", text: "Not approved." }, next: null }} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("stage-paper")).toHaveAttribute("data-status", "reached"));
    expect(screen.queryByTestId("stage-next")).toBeNull();
  });

  it("the Backtests chip leads to this strategy's runs (#949 point 3)", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run]);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true });
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <StageBar irId="s1" current="strategy" runsHref="/en/backtests?ir_id=s1" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByTestId("stage-backtests"));
    expect(await screen.findByTestId("stage-backtests-runs")).toHaveAttribute("href", "/en/backtests?ir_id=s1");
  });
});

describe("what comes next for an approved run (#1602)", () => {
  type Gate = Awaited<ReturnType<typeof live.fetchPromotionGate>>;
  const AT_CLOSE_TEXT = "This strategy trades at the close. Paper trading at the close isn't available yet; backtests work.";
  const CAN_DEPLOY = { kind: "can_deploy" as const, text: "This strategy trades at the open. You can run it on a simulated account." };

  function renderBar(
    bar: Partial<Parameters<typeof StageBar>[0]>,
    { runs = [run], gate = async () => ({ ok: true }), deployments = async () => [] }: { runs?: BacktestRunSummary[]; gate?: () => Promise<Gate>; deployments?: () => Promise<paper.PaperDeployment[]> } = {},
  ) {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue(runs);
    jest.mocked(live.fetchPromotionGate).mockImplementation(gate);
    jest.mocked(paper.fetchPaperDeployments).mockImplementation(deployments);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <StageBar irId="s1" current="strategy" {...bar} />
      </QueryClientProvider>,
    );
    return client;
  }
  const paperState = (state: string) => waitFor(() => expect(screen.getByTestId("stage-paper-state").textContent).toBe(state));
  const next = () => screen.getByTestId("stage-next").textContent;
  const toGoOn = async () => {
    fireEvent.click(screen.getByTestId("stage-backtests"));
    await screen.findByTestId("stage-backtests-details");
    return screen.getByText("To go on:").parentElement!.textContent;
  };

  it.each([
    ["the editor", {}, "Approved", STRATEGY_APPROVED],
    ["the run page", { current: "backtests", paper: { verdict: CAN_DEPLOY } }, "Can deploy", "This run is approved for paper. A person starts it on Deploy."],
    ["Deploy", { current: "paper", paper: { verdict: CAN_DEPLOY } }, "Can deploy", "This run is approved for paper. A person starts it below."],
  ] as const)("says on %s that a person starts it, on the Next line and in the Backtests chip", async (_place, bar, state, text) => {
    renderBar(bar);
    await paperState(state);
    await waitFor(() => expect(screen.getByTestId("stage-backtests-state").textContent).toBe("1 run"));
    await waitFor(() => expect(next()).toBe(`Next: ${text}`));
    expect(await toGoOn()).toBe(`To go on: ${text}`);
  });

  it("keeps an unapproved run's own steps when another run of the strategy is approved", async () => {
    const steps = "Run a new backtest of this version; every new run states its trading costs.";
    const otherRunsGate = jest.fn(async () => ({ ok: true }));
    renderBar({ current: "backtests", paper: { verdict: { kind: "gate_failed", text: "Not approved." }, next: steps } }, { gate: otherRunsGate });
    await waitFor(() => expect(otherRunsGate).toHaveBeenCalledTimes(1));
    await paperState("Not approved");
    // The chip marks Paper open once the other run's approval is read.
    await waitFor(() => expect(screen.getByTestId("stage-paper")).toHaveAttribute("data-status", "open"));
    expect(next()).toBe(`Next: ${steps}`);
    expect(await toGoOn()).toBe(`To go on: ${REQUIREMENT}`);
  });

  it.each([
    ["no run is approved", async () => ({ ok: false, code: "validator_accept_missing" }), "Not approved"],
    ["the check is running", () => new Promise<Gate>(() => undefined), "Checking…"],
    ["the check failed", async () => { throw new Error("down"); }, "Couldn't check"],
  ])("keeps the requirement in the editor while %s", async (_case, gate, state) => {
    renderBar({}, { gate });
    await waitFor(() => expect(screen.getByTestId("stage-backtests-state").textContent).toBe("1 run"));
    await paperState(state);
    expect(next()).toBe(`Next: ${REQUIREMENT}`);
    expect(await toGoOn()).toBe(`To go on: ${REQUIREMENT}`);
  });

  it("keeps the sentence about the close when every run trades at the close", async () => {
    renderBar({}, { runs: [{ ...run, schedule: { decide: "at_close", title: "Trade at the close" } }] });
    await paperState("Not at the close");
    expect(next()).toBe(`Next: ${AT_CLOSE_TEXT}`);
    expect(await toGoOn()).toBe(`To go on: ${AT_CLOSE_TEXT}`);
  });

  it.each([
    ["the editor", {}],
    ["the run page", { current: "backtests", paper: { verdict: CAN_DEPLOY } }],
  ] as const)("keeps today's Next line on %s once the strategy had a deployment", async (_place, bar) => {
    renderBar(bar, { deployments: async () => [STOPPED] });
    await paperState("Stopped");
    expect(next()).toBe("Next: Live trading isn't built yet.");
    expect(await toGoOn()).toBe(`To go on: ${REQUIREMENT}`);
  });

  // Whether the strategy was ever deployed isn't known, so it isn't told to start (review of #1604).
  it.each([
    ["are loading", () => new Promise<paper.PaperDeployment[]>(() => undefined), "pending"],
    ["couldn't be read", async () => { throw new Error("down"); }, "error"],
    ["fill the list without this strategy's", async () => Array.from({ length: 50 }, (_, i) => ({ ...STOPPED, deployment_id: `o${i}`, ir_id: "other" })), "success"],
  ] as const)("keeps today's Next line for an approved run while the deployments %s", async (_case, deployments, status) => {
    const client = renderBar({ current: "paper", paper: { verdict: CAN_DEPLOY } }, { deployments });
    await waitFor(() => expect(screen.getByTestId("stage-backtests-state").textContent).toBe("1 run"));
    await waitFor(() => expect(client.getQueryState(["paper-deployments"])?.status).toBe(status));
    expect(next()).toBe(`Next: ${REQUIREMENT}`);
    expect(await toGoOn()).toBe(`To go on: ${REQUIREMENT}`);
  });
});

describe("the Paper stage while the runs or the deployments aren't known (#1606)", () => {
  type Deployments = () => Promise<paper.PaperDeployment[]>;
  const approvedRun = async () => [run];
  const none: Deployments = async () => [];
  const loading = () => new Promise<never>(() => undefined);
  const down = async () => { throw new Error("down"); };
  const othersOnly: Deployments = async () => Array.from({ length: 50 }, (_, i) => ({ ...STOPPED, deployment_id: `o${i}`, ir_id: "other" }));

  it.each<[string, () => Promise<BacktestRunSummary[]>, Deployments, string, string, string]>([
    ["the runs are loading", loading, none, "pending", "success", "Checking…"],
    ["the deployments are loading and it has no run", async () => [], loading, "success", "pending", "Checking…"],
    ["the deployments are loading and a run is approved", approvedRun, loading, "success", "pending", "Checking…"],
    ["the runs couldn't be read", down, none, "error", "success", "Couldn't check"],
    ["the deployments couldn't be read and it has no run", async () => [], down, "success", "error", "Couldn't check"],
    ["the deployments couldn't be read and a run is approved", approvedRun, down, "success", "error", "Couldn't check"],
    ["the list is full without this strategy's and it has no run", async () => [], othersOnly, "success", "success", "Couldn't check"],
    ["both were read and it has neither", async () => [], none, "success", "success", "Not deployed"],
    ["the runs are loading but a deployment was read", loading, async () => [STOPPED], "pending", "success", "Stopped"],
  ])("when %s", async (_case, runs, deployments, runsStatus, deploymentsStatus, state) => {
    jest.mocked(backtests.fetchBacktestRuns).mockImplementation(runs);
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true });
    jest.mocked(paper.fetchPaperDeployments).mockImplementation(deployments);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <StageBar irId="s1" current="strategy" />
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(client.getQueryState(["backtest-runs", "stages", "s1"])?.status).toBe(runsStatus);
      expect(client.getQueryState(["paper-deployments"])?.status).toBe(deploymentsStatus);
      // The approval was read too, so "Checking…" isn't only the moment before its answer.
      expect(client.getQueryState(["promotion-gate", "r1", "s1"])?.status).toBe(runs === approvedRun ? "success" : undefined);
    });
    await waitFor(() => expect(screen.getByTestId("stage-paper-state").textContent).toBe(state));
  });
});
