import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import runnerAlerts from "../api/runnerAlerts.fixture.json";
import { ApiError } from "../api/httpErrors";
import * as marketData from "../api/marketData";
import { DashboardView, EXAMPLE_LEAD } from "./DashboardView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/marketData", () => ({
  ...jest.requireActual("../api/marketData"),
  fetchMarketContextDays: jest.fn(),
  fetchSp500BreadthDays: jest.fn(),
}));
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
}));

let lastClient: QueryClient;

const DAYS = [
  { date: "2026-12-22", values: { spy_close: 700, spy_sma50d: 710, spy_sma200d: 690 } },
  { date: "2026-12-23", values: { spy_close: 714, spy_sma50d: 710, spy_sma200d: 690 } },
];

function renderMonitor(
  deployments: unknown[] | (() => Promise<never>),
  onModeChange = jest.fn(),
  onOpenMarket = jest.fn(),
  detail?: unknown,
) {
  if (typeof deployments === "function") jest.mocked(paper.fetchPaperDeployments).mockImplementation(deployments);
  else jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments as never);
  // The single deployment's record: the one given, else the list's own row.
  jest.mocked(paper.fetchPaperDeployment).mockImplementation((async (id: string) =>
    detail ?? (Array.isArray(deployments) ? deployments : []).find((d) => (d as { deployment_id: string }).deployment_id === id) ?? running) as never);
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([{ run_id: "r1", ir_id: "s1", spec_title: "RS leaders", status: "done" } as never]);
  if (!jest.mocked(backtests.fetchBacktestSpecDetail).getMockImplementation()) jest.mocked(backtests.fetchBacktestSpecDetail).mockResolvedValue({ spec: {}, title: "RS leaders", ir_content_hash: "another" } as never);
  jest.mocked(marketData.fetchMarketContextDays).mockResolvedValue(DAYS as never);
  jest.mocked(marketData.fetchSp500BreadthDays).mockResolvedValue([] as never);
  if (!jest.mocked(live.fetchPromotionGate).getMockImplementation()) jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  window.sessionStorage.clear();
  lastClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={lastClient}>
      <DashboardView asOf="2026-12-23" availableDates={["2026-12-23", "2026-12-22"]} onSelectDate={jest.fn()} onModeChange={onModeChange} onOpenMarket={onOpenMarket} />
    </QueryClientProvider>,
  );
  return onModeChange;
}

const running = {
  deployment_id: "dep-1", ir_id: "s1", approval_run_id: "r1", status: "registered",
  requested_action: "start", requested_at: new Date(Date.now() - 120_000).toISOString(),
  runner_status: "running", container_name: "sigmarail-live-dep1", heartbeat_at: new Date().toISOString(),
  created_at: null, stopped_at: null, strategy_content_hash: "abcdef0123456789",
};

describe("Dashboard with nothing deployed (#869)", () => {
  it("while the gate is checked, says so and doesn't send the person to Deploy (#923 review)", async () => {
    jest.mocked(live.fetchPromotionGate).mockImplementation(() => new Promise(() => undefined));
    renderMonitor([]);
    expect(await screen.findByTestId("paper-checking")).toHaveTextContent("Checking whether any run can go to paper…");
    expect(screen.queryByRole("button", { name: "Go to Deploy" })).toBeNull();
    jest.mocked(live.fetchPromotionGate).mockReset();
  });

  it("a failed check says Studio couldn't check (#923 review)", async () => {
    jest.mocked(live.fetchPromotionGate).mockRejectedValue(new ApiError("Unauthorized", 401, null));
    renderMonitor([]);
    expect(await screen.findByTestId("paper-closed")).toHaveTextContent(/^Studio couldn't check/);
    jest.mocked(live.fetchPromotionGate).mockReset();
  });

  it("while no run can be approved, says why instead of sending the person to Deploy (#923)", async () => {
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: false, code: "validator_accept_missing" } as never);
    renderMonitor([]);
    // No run list here: say so plainly and lead to Deploy's (#949 point 2).
    expect(await screen.findByTestId("paper-closed")).toHaveTextContent(/^None of the latest finished runs is approved for paper yet\.$/);
    expect(screen.queryByRole("button", { name: "Go to Deploy" })).toBeNull();
    expect(screen.getByRole("button", { name: "Choose a run on Deploy" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /settings/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Open Deploy" })).toBeTruthy();
    jest.mocked(live.fetchPromotionGate).mockReset();
  });

  it("says Nothing deployed yet, not a server error", async () => {
    renderMonitor([]);
    expect((await screen.findAllByText("Nothing deployed yet.")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Runtime status is unavailable")).toBeNull();
  });

  it("reads only the paper runner's deployments, never the older local launcher (#932)", async () => {
    renderMonitor([running]);
    await screen.findByTestId("dashboard-deployments");
    expect(live.fetchLocalLiveRuntime).not.toHaveBeenCalled();
    expect(screen.queryByText(/Runtime performance|older local launcher/)).toBeNull();
  });
});

describe("Dashboard agrees with Deploy's paper deployments (#896)", () => {
  it("lists each paper deployment with the runner's status in Deploy's words", async () => {
    renderMonitor([running]);
    const list = await screen.findByTestId("dashboard-deployments");
    expect(list).toHaveTextContent("RS leaders");
    expect(list).toHaveTextContent("Running");
    expect(list).toHaveTextContent("heard from just now");
    expect(list.textContent).not.toMatch(/sigmarail-live|registered/);
  });
});

const SECOND = { ...running, deployment_id: "dep-2", runner_status: "stopped", holds_slot: false, ended: true };

describe("Dashboard: every deployment, and the selected one (issue 1654)", () => {
  it("opens the only deployment, with its last and next session and its alerts on the row", async () => {
    renderMonitor([{ ...running, holds_slot: true }], jest.fn(), jest.fn(), {
      ...running,
      holds_slot: true,
      sessions: [{ session: "2026-12-23", skipped: false, reason: null, record: null }, { session: "2026-12-22", skipped: false, reason: null, record: null }],
      next_session: "2026-12-24",
      open_positions: 3,
      alerts: [
        { at: null, source: "engine", kind: "order", message: "One.", ticker: null, session: "2026-12-23" },
        { at: null, source: "engine", kind: "order", message: "Two.", ticker: null, session: "2026-12-23" },
      ],
    });
    expect(await screen.findByTestId("dashboard-selected")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("deployment-facts")).toHaveTextContent(/^Last session 23 Dec 2026 · Next session 24 Dec 2026 · 2 alerts$/));
    expect(screen.getByTestId("dashboard-holdings")).toHaveTextContent("The engine reports 3 open positions. This deployment's holdings, their gain and their stops are not available yet.");
    expect(screen.getByTestId("dashboard-orders")).toHaveTextContent("The next session is 24 Dec 2026. The next session's orders are not available yet.");
    expect(screen.getByTestId("dashboard-account")).toHaveTextContent("This deployment's account value over time is not available yet.");
  });

  it("never shows example figures once a deployment exists", async () => {
    renderMonitor([running]);
    await screen.findByTestId("dashboard-deployments");
    expect(screen.queryByTestId("example-label")).toBeNull();
    expect(screen.queryByText(EXAMPLE_LEAD)).toBeNull();
  });

  it("with several and none running, asks which, and a row selects it", async () => {
    renderMonitor([SECOND, { ...SECOND, deployment_id: "dep-3" }]);
    await screen.findByTestId("dashboard-deployments");
    expect(screen.getByText("Select a deployment.")).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: /RS leaders/ })[1]);
    expect(await screen.findByTestId("dashboard-selected")).toBeInTheDocument();
    expect(window.sessionStorage.getItem("sigmarail.dashboard.deployment")).toBe("dep-3");
  });

  it("marks the measures the deployment's version reads, and opens one on Market", async () => {
    const onOpenMarket = jest.fn();
    jest.mocked(backtests.fetchBacktestSpecDetail).mockResolvedValue({
      spec: { risk: { when: { field: "sigmarail.field.market_context_daily.spy_sma50d.spy_sma50d" } } },
      title: "RS leaders",
      ir_content_hash: "abcdef0123456789",
    } as never);
    renderMonitor([running], jest.fn(), onOpenMarket);
    const read = await screen.findByTestId("rules-read");
    expect(read).toHaveTextContent("SPY against its 50-day average");
    expect(read).toHaveTextContent("Moved above its 50-day average since the session before.");
    expect(screen.getByTestId("dashboard-rules")).toHaveTextContent("Whether each rule holds is not available yet.");
    fireEvent.click(within(read).getByRole("button", { name: "Open on Market" }));
    expect(onOpenMarket).toHaveBeenCalledWith("spy-50d");
    jest.mocked(backtests.fetchBacktestSpecDetail).mockReset();
  });

  it("says why when the saved strategy is no longer the deployed version", async () => {
    renderMonitor([running]);
    expect(await screen.findByTestId("dashboard-rules")).toHaveTextContent(
      "The strategy has been saved again since this deployment started, so Studio can't tell which measures its rules read.",
    );
  });
});

describe("Dashboard with no deployment: example figures (issue 1654)", () => {
  it("labels every example part, and shows the example's hand-worked figures", async () => {
    renderMonitor([]);
    expect(await screen.findByTestId("example-lead")).toHaveTextContent(EXAMPLE_LEAD);
    for (const part of ["example-account", "example-holdings", "example-orders", "example-rules"]) {
      expect(within(screen.getByTestId(part)).getByTestId("example-label")).toHaveTextContent(/^Example figures$/);
    }
    const holdings = screen.getByTestId("example-holdings");
    // AAAA: 96.75 against 84.20 is +14.9%; its stop 89.50 is 7.5% under 96.75.
    expect(holdings).toHaveTextContent("+14.9%");
    expect(holdings).toHaveTextContent("7.5% above its stop");
    // CCCC closed at 131.60 under its stop of 132.50: 0.7% below.
    expect(holdings).toHaveTextContent("0.7% below its stop");
    expect(holdings).toHaveTextContent("No stop");
    expect(screen.getByTestId("example-orders")).toHaveTextContent("Sell 75 shares");
    expect(screen.getByTestId("example-rules")).toHaveTextContent("Does not hold");
    expect(screen.getByTestId("strip-deployment")).toHaveTextContent("No deployment is running.");
  });

  it("an example rule opens its measure on Market", async () => {
    const onOpenMarket = jest.fn();
    renderMonitor([], jest.fn(), onOpenMarket);
    const rules = await screen.findByTestId("example-rules");
    fireEvent.click(within(rules).getAllByRole("button", { name: "Open on Market" })[1]);
    expect(onOpenMarket).toHaveBeenCalledWith("sp500-20d");
  });
});

describe("Dashboard: a version check that fails after a start (#942 point 2)", () => {
  it("says what changed after the start, that it keeps running and a new start will be refused, from version_check's code", async () => {
    renderMonitor([{ ...running, version_check: { code: "validator_rejected", message: "Not approved for paper: the Validator review rejected this version." } }]);
    // On the row and on the selected deployment.
    expect((await screen.findAllByTestId("approval-lapsed"))[0]).toHaveTextContent(
      "Since this deployment started, the Validator review rejected this version. It keeps running until you stop it. A new start will be refused until this is resolved.",
    );
  });
});

describe("Dashboard: a sale that couldn't run (#942 point 1)", () => {
  it("says nothing was sold and to sell at the broker, and shows the runner's alert", async () => {
    const failed = { ...running, requested_action: "stop_and_liquidate", runner_status: "liquidation_failed", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_failed;
    renderMonitor([failed], jest.fn(), jest.fn(), { ...failed, alerts: [{ at: new Date().toISOString(), source: "runner", kind: "liquidation_failed", message, ticker: null, session: null }] });
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("dashboard-deployments")).toHaveTextContent("Stopped, but the sale failed and nothing was sold. Sell the positions at the broker.");
  });

  it("shows the runner's alert, and claims nothing about the sale, when its outcome isn't known", async () => {
    const unknown = { ...running, requested_action: "stop_and_liquidate", runner_status: "liquidation_unknown", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_unknown;
    renderMonitor([unknown], jest.fn(), jest.fn(), { ...unknown, alerts: [{ at: new Date().toISOString(), source: "runner", kind: "liquidation_unknown", message, ticker: null, session: null }] });
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("dashboard-deployments")).toHaveTextContent("Stopped, but the sale isn't confirmed. Check the account at the broker before you sell anything.");
  });
});

describe("Dashboard's deployments in the shared states (#1000 step 7)", () => {
  const TIMEOUT = new ApiError("Gateway Timeout", 504, null);

  it("says it is loading your paper deployments", async () => {
    renderMonitor(() => new Promise(() => undefined));
    expect(await screen.findByTestId("dashboard-deployments-state")).toHaveTextContent(/^Loading your paper deployments…$/);
  });

  it("a failed load says Couldn't load with Try again", async () => {
    let calls = 0;
    renderMonitor(() => (++calls === 1 ? Promise.reject(TIMEOUT) : Promise.resolve([running] as never)));
    await screen.findByText(/^Couldn't load your paper deployments\./);
    const failed = screen.getByTestId("dashboard-deployments-state");
    expect(failed).toHaveTextContent(/^Couldn't load your paper deployments\. The server took too long to answer\.Try again$/);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
  });

  it("a failed refetch keeps the rows on screen (Architect on ea3c0518)", async () => {
    renderMonitor([running]);
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    jest.mocked(paper.fetchPaperDeployments).mockRejectedValue(TIMEOUT);
    await act(async () => {
      await lastClient.refetchQueries({ queryKey: ["paper-deployments"] });
    });
    expect(lastClient.getQueryState(["paper-deployments"])?.status).toBe("error");
    // React Query tells the page on a zero-length timer: wait until the error has been drawn.
    await waitFor(() => expect(screen.queryByTestId("dashboard-deployments")).toBeInTheDocument());
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(screen.getByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-deployments-state")).toBeNull();
  });
});

