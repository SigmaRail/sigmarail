import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import runnerAlerts from "../api/runnerAlerts.fixture.json";
import { ApiError } from "../api/httpErrors";
import { MonitorView } from "./MonitorView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
}));

let lastClient: QueryClient;

function renderMonitor(
  deployments: unknown[] | (() => Promise<never>),
  onModeChange = jest.fn(),
  onOpenDeployment?: jest.Mock,
) {
  if (typeof deployments === "function") jest.mocked(paper.fetchPaperDeployments).mockImplementation(deployments);
  else jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments as never);
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([{ run_id: "r1", ir_id: "s1", spec_title: "RS leaders", status: "done" } as never]);
  if (!jest.mocked(live.fetchPromotionGate).getMockImplementation()) jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  lastClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={lastClient}>
      <MonitorView onModeChange={onModeChange} onOpenDeployment={onOpenDeployment} />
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

describe("Monitor with nothing deployed (#869)", () => {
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
    await screen.findByTestId("monitor-paper-deployments");
    expect(live.fetchLocalLiveRuntime).not.toHaveBeenCalled();
    expect(screen.queryByText(/Runtime performance|older local launcher/)).toBeNull();
  });
});

describe("Monitor agrees with Deploy's paper deployments (#896)", () => {
  it("lists each paper deployment with the runner's status in Deploy's words, and opens Deploy", async () => {
    const onModeChange = renderMonitor([running]);
    const list = await screen.findByTestId("monitor-paper-deployments");
    expect(list).toHaveTextContent("RS leaders");
    expect(list).toHaveTextContent("Running");
    expect(list).toHaveTextContent("heard from just now");
    expect(list.textContent).not.toMatch(/sigmarail-live|registered/);
    fireEvent.click(screen.getByRole("button", { name: /RS leaders/ }));
    expect(onModeChange).toHaveBeenCalledWith("deploy");
  });

  it("opens Deploy on the row's own deployment", async () => {
    const open = jest.fn();
    renderMonitor([running], jest.fn(), open);
    fireEvent.click(await screen.findByRole("button", { name: /RS leaders/ }));
    expect(open).toHaveBeenCalledWith("dep-1");
  });
});

describe("Monitor: a version check that fails after a start (#942 point 2)", () => {
  it("says what changed after the start, that it keeps running and a new start will be refused, from version_check's code", async () => {
    renderMonitor([{ ...running, version_check: { code: "validator_rejected", message: "Not approved for paper: the Validator review rejected this version." } }]);
    expect(await screen.findByTestId("approval-lapsed")).toHaveTextContent(
      "Since this deployment started, the Validator review rejected this version. It keeps running until you stop it. A new start will be refused until this is resolved.",
    );
  });
});

describe("Monitor: a sale that couldn't run (#942 point 1)", () => {
  it("says nothing was sold and to sell at the broker, and shows the runner's alert", async () => {
    const failed = { ...running, requested_action: "stop_and_liquidate", runner_status: "liquidation_failed", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_failed;
    jest.mocked(paper.fetchPaperDeployment).mockResolvedValue({
      ...failed,
      alerts: [{ at: new Date().toISOString(), source: "runner", kind: "liquidation_failed", message, ticker: null, session: null }],
    } as never);
    renderMonitor([failed]);
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("monitor-paper-deployments")).toHaveTextContent("Stopped, but the sale failed and nothing was sold. Sell the positions at the broker.");
  });

  it("shows the runner's alert, and claims nothing about the sale, when its outcome isn't known", async () => {
    const unknown = { ...running, requested_action: "stop_and_liquidate", runner_status: "liquidation_unknown", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_unknown;
    jest.mocked(paper.fetchPaperDeployment).mockResolvedValue({
      ...unknown,
      alerts: [{ at: new Date().toISOString(), source: "runner", kind: "liquidation_unknown", message, ticker: null, session: null }],
    } as never);
    renderMonitor([unknown]);
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("monitor-paper-deployments")).toHaveTextContent("Stopped, but the sale isn't confirmed. Check the account at the broker before you sell anything.");
  });
});

describe("Monitor's deployments in the shared states (#1000 step 7)", () => {
  const TIMEOUT = new ApiError("Gateway Timeout", 504, null);

  it("says it is loading your paper deployments", async () => {
    renderMonitor(() => new Promise(() => undefined));
    expect(await screen.findByTestId("monitor-deployments-state")).toHaveTextContent(/^Loading your paper deployments…$/);
  });

  it("a failed load says Couldn't load with Try again", async () => {
    let calls = 0;
    renderMonitor(() => (++calls === 1 ? Promise.reject(TIMEOUT) : Promise.resolve([running] as never)));
    await screen.findByText(/^Couldn't load your paper deployments\./);
    const failed = screen.getByTestId("monitor-deployments-state");
    expect(failed).toHaveTextContent(/^Couldn't load your paper deployments\. The server took too long to answer\.Try again$/);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("monitor-paper-deployments")).toBeInTheDocument();
  });

  it("a failed refetch keeps the rows on screen (Architect on ea3c0518)", async () => {
    renderMonitor([running]);
    expect(await screen.findByTestId("monitor-paper-deployments")).toBeInTheDocument();
    jest.mocked(paper.fetchPaperDeployments).mockRejectedValue(TIMEOUT);
    await act(async () => {
      await lastClient.refetchQueries({ queryKey: ["paper-deployments"] });
    });
    expect(lastClient.getQueryState(["paper-deployments"])?.status).toBe("error");
    // React Query tells the page on a zero-length timer: wait until the error has been drawn.
    await waitFor(() => expect(screen.queryByTestId("monitor-paper-deployments")).toBeInTheDocument());
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    expect(screen.getByTestId("monitor-paper-deployments")).toBeInTheDocument();
    expect(screen.queryByTestId("monitor-deployments-state")).toBeNull();
  });
});

