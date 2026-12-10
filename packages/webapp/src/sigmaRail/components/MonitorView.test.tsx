import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import * as live from "../api/live";
import { ApiError } from "../api/httpErrors";
import { MonitorView } from "./MonitorView";

jest.mock("../api/live");

function renderMonitor(deployments: unknown[]) {
  jest.mocked(live.fetchLiveDeployments).mockResolvedValue(deployments as never);
  jest.mocked(live.fetchLocalLiveRuntime).mockRejectedValue(new ApiError("The server isn't available right now.", 502, null));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MonitorView onModeChange={jest.fn()} />
    </QueryClientProvider>,
  );
}

describe("Monitor with nothing deployed (#869)", () => {
  it("says Nothing deployed yet, not a server error", async () => {
    renderMonitor([]);
    expect((await screen.findAllByText("Nothing deployed yet.")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Runtime status is unavailable")).toBeNull();
  });

  it("still reports a runtime outage when something is deployed", async () => {
    renderMonitor([{ deployment_id: "dep-1", ir_id: "s1", status: "running" }]);
    expect(await screen.findByText("Runtime status is unavailable")).toBeTruthy();
  });
});
