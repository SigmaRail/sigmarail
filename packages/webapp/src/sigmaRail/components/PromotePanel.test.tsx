import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import type { PaperDeployment } from "../api/paperDeployments";
import { PromotePanel } from "./PromotePanel";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
  requestDeployment: jest.fn(),
}));

const RUN = {
  run_id: "ce1f55b4-04d0-4afa-b796-186cdb201edc",
  ir_id: "strat-mxgs5djb-6iza",
  spec_title: "RS leaders",
  status: "done",
  total_return: 0.12,
  sharpe_ratio: 1.1,
  max_drawdown: -0.08,
};
const AT_OPEN = { decide: "before_open", minutes: 30, title: "Trade at the open" };
const PAPER = { id: "acct-1", provider: "alpaca", data_provider: "alpaca", environment: "paper", display_name: "Alpaca paper", account_identifier: "", active: true };
const LIVE_ACCOUNT = { ...PAPER, id: "acct-live", environment: "live", display_name: "Real money" };

function deployment(over: Partial<PaperDeployment> = {}): PaperDeployment {
  return {
    deployment_id: "d1d1d1d1-0000-4000-8000-000000000001",
    ir_id: RUN.ir_id,
    approval_run_id: RUN.run_id,
    status: "registered",
    requested_action: "start",
    requested_at: "2026-12-10T14:00:00+00:00",
    runner_status: "running",
    container_name: "sigmarail-live-d1d1d1d1",
    heartbeat_at: "2026-12-10T14:05:00+00:00",
    created_at: "2026-12-10T14:00:00+00:00",
    stopped_at: null,
    ...over,
  };
}

function renderPanel({
  run = { ...RUN, schedule: AT_OPEN } as Record<string, unknown>,
  accounts = [PAPER] as unknown[],
  deployments = [] as PaperDeployment[],
} = {}) {
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run as never]);
  jest.mocked(live.fetchLiveAccountProfiles).mockResolvedValue(accounts as never);
  jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments);
  jest.mocked(paper.fetchPaperDeployment).mockImplementation(async (id) => deployments.find((d) => d.deployment_id === id) ?? deployment({ deployment_id: id }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PromotePanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  jest.spyOn(window, "confirm").mockReturnValue(true);
});

describe("Deploy says first whether a run can be deployed (#869)", () => {
  it("names the run by strategy, timing and result, and shows no raw field or table names", async () => {
    renderPanel({ run: { ...RUN, schedule: { decide: "at_close", title: "Trade at the close" } } });
    expect(await screen.findByTestId("deploy-verdict")).toHaveTextContent("This strategy trades at the close.");
    const selected = screen.getByTestId("deploy-selected-run");
    expect(selected).toHaveTextContent("RS leaders");
    expect(selected).toHaveTextContent("Trade at the close");
    const text = document.body.textContent ?? "";
    for (const raw of ["run_id", "ir_id", "live_deployments", "ClickHouse", "ADR", "VERA_", "strat-mxgs5djb-6iza"]) {
      expect(text).not.toContain(raw);
    }
    // No deploy control for a run that can't be deployed.
    expect(screen.queryByTestId("deploy-paper")).toBeNull();
  });

  it("stacks the runs in one list and dates each, so same-named runs tell apart (#869 review)", async () => {
    renderPanel({ run: { ...RUN, schedule: { decide: "at_close", title: "Trade at the close" }, run_timestamp: "2026-12-09 23:58:00" } });
    const list = await screen.findByTestId("deploy-runs");
    expect(list.className).not.toMatch(/overflow-x-auto/);
    await waitFor(() => expect(list).toHaveTextContent(/ran 2026-12-(09|10) \d\d:58/));
    await waitFor(() => expect(screen.getByTestId("deploy-verdict").className).toMatch(/text-warn/));
  });
});

describe("Deploy to paper (#883)", () => {
  it("offers paper accounts only, never a live account or a key field", async () => {
    renderPanel({ accounts: [PAPER, LIVE_ACCOUNT] });
    const card = await screen.findByTestId("deploy-paper");
    expect(card).toHaveTextContent("Alpaca paper");
    expect(card).not.toHaveTextContent("Real money");
    expect(document.querySelector('input[type="password"]')).toBeNull();
    expect(document.body.textContent).not.toMatch(/credential|API key|secret/i);
    expect(within(card).getByTestId("deploy-slots")).toHaveTextContent("0 of 2 paper deployments running.");
  });

  it("deploys the run's strategy through the request mutation and selects the new deployment", async () => {
    const started = deployment({ runner_status: null });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: started });
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Deploy to paper" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({
        action: "start", irId: RUN.ir_id, approvalRunId: RUN.run_id, accountProfileId: "acct-1",
      }),
    );
    expect(await screen.findByTestId("deploy-outcome")).toHaveTextContent("Deployment requested.");
  });

  it("says a gate or cap refusal in plain words, never the code", async () => {
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: false, code: "run_snapshot_mismatch", message: "hash differs" });
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Deploy to paper" }));
    const outcome = await screen.findByTestId("deploy-outcome");
    expect(outcome).toHaveTextContent("The strategy this run ran differs from the copy saved with it.");
    expect(outcome.textContent).not.toMatch(/run_snapshot_mismatch|hash differs/);
  });

  it("with 2 deployments running, says the cap and won't deploy a third", async () => {
    renderPanel({
      deployments: [
        deployment(),
        deployment({ deployment_id: "d2d2d2d2-0000-4000-8000-000000000002", runner_status: "waiting_slot" }),
        deployment({ deployment_id: "d3d3d3d3-0000-4000-8000-000000000003", requested_action: "stop", runner_status: "stopped" }),
      ],
    });
    await waitFor(() =>
      expect(screen.getByTestId("deploy-slots")).toHaveTextContent("2 of 2 paper deployments are running, the most this server runs at once."),
    );
    expect(screen.getByRole("button", { name: "Deploy to paper" })).toBeDisabled();
  });

  it("with no active paper account, says so and offers no deploy", async () => {
    renderPanel({ accounts: [LIVE_ACCOUNT] });
    expect(await screen.findByTestId("no-paper-account")).toHaveTextContent("never asks for broker keys");
    expect(screen.getByRole("button", { name: "Deploy to paper" })).toBeDisabled();
  });
});

describe("Monitor and stop a paper deployment (#883)", () => {
  it("shows the runner's status and when it last reported, and says alerts aren't reported yet", async () => {
    renderPanel({ deployments: [deployment({ runner_status: "clock_alert" })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    expect(within(monitor).getByTestId("runner-status")).toHaveTextContent("clock is more than 2 seconds off the broker's");
    expect(within(monitor).getByTestId("runner-heartbeat")).toHaveTextContent(/2026-12-(10) \d\d:05/);
    expect(within(monitor).getByTestId("monitor-not-reported")).toBeTruthy();
    expect(monitor.textContent).not.toMatch(/clock_alert|sigmarail-live/);
  });

  it("lists alerts and skipped sessions once the record carries them", async () => {
    renderPanel({
      deployments: [
        deployment({
          alerts: [{ at: "2026-12-10T13:00:00+00:00", kind: "correction", message: "A table was loaded again after 2026-12-09's file was written." }],
          skipped_sessions: [{ session: "2026-12-09", reason: "its data file was missing" }],
        }),
      ],
    });
    const monitor = await screen.findByTestId("deployment-monitor");
    expect(within(monitor).getByTestId("deployment-alerts")).toHaveTextContent("A table was loaded again");
    expect(within(monitor).getByTestId("deployment-skipped")).toHaveTextContent("2026-12-09: its data file was missing");
    expect(within(monitor).queryByTestId("monitor-not-reported")).toBeNull();
  });

  it("stops a running deployment, or stops and closes its positions, through the same mutation", async () => {
    const running = deployment();
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: { ...running, requested_action: "stop" } });
    renderPanel({ deployments: [running] });
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "stop", deploymentId: running.deployment_id }),
    );
    expect(await screen.findByTestId("stop-outcome")).toHaveTextContent("positions and orders stay at the broker");
    fireEvent.click(screen.getByRole("button", { name: "Stop and close positions" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "stop_and_liquidate", deploymentId: running.deployment_id }),
    );
  });

  it("offers no stop for a deployment that has stopped", async () => {
    renderPanel({ deployments: [deployment({ requested_action: "stop", runner_status: "stopped" })] });
    expect(await screen.findByTestId("deployment-monitor")).toHaveTextContent("Stopped");
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });
});
