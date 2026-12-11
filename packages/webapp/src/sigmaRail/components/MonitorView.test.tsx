import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import { ApiError } from "../api/httpErrors";
import { MonitorView } from "./MonitorView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
}));

function renderMonitor(deployments: unknown[], onModeChange = jest.fn(), onOpenDeployment?: jest.Mock) {
  jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments as never);
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([{ run_id: "r1", ir_id: "s1", spec_title: "RS leaders", status: "done" } as never]);
  if (!jest.mocked(live.fetchPromotionGate).getMockImplementation()) jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  jest.mocked(live.fetchLocalLiveRuntime).mockRejectedValue(new ApiError("The server isn't available right now.", 502, null));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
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
    jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: false, code: "not_promoted" } as never);
    renderMonitor([]);
    expect(await screen.findByTestId("paper-closed")).toHaveTextContent(/^Not approved for paper yet/);
    expect(screen.queryByRole("button", { name: "Go to Deploy" })).toBeNull();
    jest.mocked(live.fetchPromotionGate).mockReset();
  });

  it("says Nothing deployed yet, not a server error", async () => {
    renderMonitor([]);
    expect((await screen.findAllByText("Nothing deployed yet.")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Runtime status is unavailable")).toBeNull();
  });

  it("still reports a runtime outage when something is deployed", async () => {
    renderMonitor([running]);
    expect(await screen.findByText("Runtime status is unavailable")).toBeTruthy();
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

  it("opens Deploy on the row's own deployment, and labels the legacy launcher's card", async () => {
    const open = jest.fn();
    renderMonitor([running], jest.fn(), open);
    fireEvent.click(await screen.findByRole("button", { name: /RS leaders/ }));
    expect(open).toHaveBeenCalledWith("dep-1");
    expect(screen.getByText(/From the older local launcher, which is being retired/)).toBeTruthy();
  });
});
