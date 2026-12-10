import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import { PromotePanel } from "./PromotePanel";

jest.mock("../api/live");
jest.mock("../api/backtests");

const RUN = {
  run_id: "ce1f55b4-04d0-4afa-b796-186cdb201edc",
  ir_id: "strat-mxgs5djb-6iza",
  spec_title: "RS leaders",
  status: "done",
  total_return: 0.12,
  sharpe_ratio: 1.1,
  max_drawdown: -0.08,
};

function renderPanel(run: Record<string, unknown>, enabled: boolean) {
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run as never]);
  jest.mocked(live.fetchLiveDeployments).mockResolvedValue([]);
  jest.mocked(live.fetchLiveAccountProfiles).mockResolvedValue([]);
  jest.mocked(live.fetchLiveBrokerages).mockResolvedValue({ brokerages: [], data_providers: [] } as never);
  jest.mocked(live.fetchLocalLiveRuntime).mockResolvedValue({ enabled, deployments: [], active_count: 0, max_concurrent: 2 } as never);
  jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PromotePanel />
    </QueryClientProvider>,
  );
}

describe("Deploy says first whether a run can be deployed (#869)", () => {
  it("names the run by strategy, timing and result, and shows no raw field or table names", async () => {
    renderPanel({ ...RUN, schedule: { decide: "at_close", title: "Trade at the close" } }, false);
    expect(await screen.findByTestId("deploy-verdict")).toHaveTextContent("This strategy trades at the close.");
    const selected = screen.getByTestId("deploy-selected-run");
    expect(selected).toHaveTextContent("RS leaders");
    expect(selected).toHaveTextContent("Trade at the close");
    const text = document.body.textContent ?? "";
    for (const raw of ["run_id", "ir_id", "live_deployments", "ClickHouse", "ADR", "VERA_", "strat-mxgs5djb-6iza"]) {
      expect(text).not.toContain(raw);
    }
    // No account fields and no start button for a run that can't be deployed.
    expect(screen.queryByText("Brokerage account")).toBeNull();
    expect(screen.queryByRole("button", { name: /Start paper/ })).toBeNull();
  });

  it("stacks the runs in one list and dates each, so same-named runs tell apart (#869 review)", async () => {
    renderPanel({ ...RUN, run_timestamp: "2026-12-09 23:58:00" }, false);
    const list = await screen.findByTestId("deploy-runs");
    expect(list.className).not.toMatch(/overflow-x-auto/);
    await waitFor(() => expect(list).toHaveTextContent(/ran 2026-12-(09|10) \d\d:58/));
    await waitFor(() => expect(screen.getByTestId("deploy-verdict").className).toMatch(/text-warn/));
  });

  it("with the runtime controls off, says paper deployment isn't turned on and asks for no account", async () => {
    renderPanel({ ...RUN, schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" } }, false);
    expect(await screen.findByText("Paper deployment isn't turned on for this server. Backtests work as usual.")).toBeTruthy();
    expect(screen.queryByText("Brokerage account")).toBeNull();
  });

  it("shows the account and the start button only when the run can be deployed", async () => {
    renderPanel({ ...RUN, schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" } }, true);
    expect(await screen.findByText("This strategy trades at the open. You can run it on a paper account.")).toBeTruthy();
    expect(screen.getByText("Brokerage account")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Start paper/ })).toBeTruthy();
  });
});
