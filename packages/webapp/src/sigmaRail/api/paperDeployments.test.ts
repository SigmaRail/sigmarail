import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import {
  fetchPaperDeployments,
  holdsSlot,
  refusalWords,
  requestDeployment,
  runnerWords,
  type PaperDeployment,
} from "./paperDeployments";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
const fetchMock = jest.mocked(authenticatedFetch);

function reply(data: unknown): Response {
  return new Response(JSON.stringify({ data }), { status: 200, headers: { "Content-Type": "application/json" } });
}

const base: PaperDeployment = {
  deployment_id: "d1", ir_id: "s1", approval_run_id: "r1", status: "registered",
  requested_action: "start", requested_at: null, runner_status: null, container_name: null,
  heartbeat_at: null, created_at: null, stopped_at: null,
};

describe("paper deployments client (#883)", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    setActiveTenantId("tenant-1");
  });

  it("asks for a start through sigmarailRequestDeployment with the workspace", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: true, deployment: base } }));
    const result = await requestDeployment({ action: "start", irId: "s1", approvalRunId: "r1", accountProfileId: "a1" });
    expect(result).toEqual({ ok: true, deployment: base });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.query).toContain("sigmarailRequestDeployment(");
    expect(body.variables).toEqual({
      tenantId: "tenant-1", action: "start", deploymentId: null, irId: "s1", approvalRunId: "r1", accountProfileId: "a1",
    });
  });

  it("returns a refusal's code, and its words never show the code", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: false, code: "deployment_limit", message: "At most 2" } }));
    const result = await requestDeployment({ action: "start", deploymentId: "d1" });
    expect(result).toEqual({ ok: false, code: "deployment_limit", message: "At most 2" });
    expect(refusalWords("deployment_limit")).toBe("At most 2 paper deployments run at once. Stop one first.");
    expect(refusalWords("something_new")).not.toMatch(/something_new/);
  });

  it("reads the deployment list", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailLiveDeployments: { deployments: [base], count: 1 } }));
    expect(await fetchPaperDeployments()).toEqual([base]);
  });

  it("counts a slot as the backend does: a start the runner hasn't ended", () => {
    expect(holdsSlot(base)).toBe(true);
    expect(holdsSlot({ ...base, runner_status: "running" })).toBe(true);
    expect(holdsSlot({ ...base, runner_status: "failed" })).toBe(false);
    expect(holdsSlot({ ...base, requested_action: "stop", runner_status: "running" })).toBe(false);
  });

  it("says each runner status in plain words", () => {
    expect(runnerWords(base).text).toBe("Waiting for the paper runner to pick it up");
    expect(runnerWords({ ...base, runner_status: "running" }).text).toBe("Running");
    expect(runnerWords({ ...base, runner_status: "waiting_slot" }).text).toMatch(/^Waiting for a free slot/);
    expect(runnerWords({ ...base, requested_action: "stop", runner_status: "running" }).text).toBe("Stopping…");
    expect(runnerWords({ ...base, requested_action: "stop_and_liquidate", runner_status: "stopped" }).text).toBe("Stopped, positions closed");
    for (const status of ["starting", "clock_alert", "clock_skew", "start_failed", "failed", "stopped"]) {
      expect(runnerWords({ ...base, runner_status: status }).text).not.toContain("_");
    }
  });
});
