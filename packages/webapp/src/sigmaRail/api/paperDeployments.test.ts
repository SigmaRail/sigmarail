import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import {
  fetchPaperDeployments,
  holdsSlot,
  refusalWords,
  requestDeployment,
  alertWords,
  canRestart,
  canSell,
  hasEnded,
  releasesAccount,
  salePending,
  clockSkew,
  orderWords,
  refusalSentence,
  sessionMembers,
  unreadableWords,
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
  configuration: { account_profile_id: "acct-1" },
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

  it("a start over a pending sale sends cancelPendingSale and reads cancelled_sale (#909)", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: true, deployment: base, cancelled_sale: true } }));
    const result = await requestDeployment({ action: "start", deploymentId: "d1", cancelPendingSale: true });
    expect(result).toEqual({ ok: true, deployment: base, cancelledSale: true });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.query).toContain("cancelPendingSale: $cancelPendingSale");
    expect(body.variables.cancelPendingSale).toBe(true);
    for (const code of ["nothing_to_sell", "already_sold", "sale_pending", "account_not_found"]) {
      expect(refusalWords(code)).not.toMatch(/refused this request|_/);
    }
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

  it("says each runner status in plain words, from the runner's answer to the latest request", () => {
    const now = new Date("2026-12-10T15:00:00Z");
    const asked = { ...base, requested_at: "2026-12-10T14:58:00Z" };
    const heard = { ...asked, heartbeat_at: "2026-12-10T14:59:30Z" };
    expect(runnerWords(asked, now).text).toBe("Requested, waiting for the runner");
    expect(runnerWords({ ...heard, runner_status: "partially_liquidated" }, now).text)
      .toMatch(/some positions weren't sold\. Sell can be asked for again\.$/);
    expect(runnerWords({ ...heard, requested_action: "stop_and_liquidate", runner_status: "liquidation_failed" }, now))
      .toMatchObject({ tone: "warn", text: expect.stringMatching(/nothing was sold\. The account still holds its positions.*then stop and sell again\.$/) });
    expect(runnerWords({ ...asked, runner_status: "stopped", heartbeat_at: "2026-12-09T20:00:00Z" }, now).text)
      .toBe("Requested, waiting for the runner");
    expect(runnerWords({ ...heard, runner_status: "running" }, now).text).toBe("Running");
    expect(runnerWords({ ...heard, runner_status: "waiting_slot" }, now).text).toMatch(/^Waiting for a free slot/);
    expect(runnerWords({ ...heard, runner_status: "running" }, new Date("2026-12-10T15:10:00Z")).text)
      .toMatch(/^No word from the runner since \d\d:\d\d$/);
    expect(runnerWords({ ...heard, requested_action: "stop", runner_status: "running" }, now).text).toBe("Stopping");
    expect(runnerWords({ ...heard, requested_action: "stop_and_liquidate", runner_status: "liquidated" }, now).text)
      .toMatch(/^Stopped and sold everything at \d\d:\d\d$/);
    for (const status of ["starting", "clock_alert", "clock_skew", "start_failed", "failed", "stopped"]) {
      expect(runnerWords({ ...heard, runner_status: status }, now).text).not.toContain("_");
    }
  });

  it("says a finished stop and sell, and a sale still waiting on the broker", () => {
    const d = { ...base, requested_action: "stop_and_liquidate" as const, requested_at: new Date(Date.now() - 300_000).toISOString(), heartbeat_at: new Date(Date.now() - 60_000).toISOString() };
    expect(runnerWords({ ...d, runner_status: "liquidated" }).text).toMatch(/^Stopped and sold everything at \d\d:\d\d$/);
    expect(runnerWords({ ...d, runner_status: "stopped" }).text).toBe("Stopped; selling everything");
    expect(canSell({ ...d, requested_action: "stop", runner_status: "liquidated" })).toBe(false);
    expect(canRestart({ ...d, runner_status: "liquidated" })).toBe(true);
    expect(alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: "stop and sell: rejected: account restricted" }).did)
      .toMatch(/tries again after a wait.*The broker's answer: stop and sell: rejected: account restricted$/);
    expect(alertWords({ at: "", source: "runner", kind: "liquidated", message: "" }).what).toBe("The stop and sell is done");
    // The runner's alerts from #932 and #909 finding 3, each in its own words, never the default.
    const gap = alertWords({ at: "", source: "runner", kind: "capture_gap", message: "no capture file for 2026-12-08, 2026-12-09: the capture index skips past it" });
    expect(gap.what).toMatch(/^No members file for 2026-12-08, 2026-12-09/);
    expect(gap.act).toBe(true);
    expect(alertWords({ at: "", source: "runner", kind: "capture_repaired", message: "torn" }).did).toMatch(/Nothing is lost/);
    expect(alertWords({ at: "", source: "runner", kind: "request_changed", message: "…: the sale stands, and the new request is carried out at the next pass" }).did)
      .toBe("The sale stands. The new request is carried out next.");
    expect(alertWords({ at: "", source: "runner", kind: "request_changed", message: "…; the new request is carried out at the next pass" }).did)
      .toBe("The new request is carried out next.");
    expect(refusalSentence({ code: "not_allowed", message: "" })).toMatch(/^Only someone with access/);
  });

  it("offers a sale until stopped with no positions, and a restart once ended", () => {
    const d = { ...base, requested_at: null };
    expect(canSell({ ...d, requested_action: "start", runner_status: "running" })).toBe(true);
    expect(canSell({ ...d, requested_action: "stop", runner_status: "stopped", open_positions: null })).toBe(true);
    // Only a full sale frees the account (backend 54264317): an empty stopped deployment releases it.
    expect(canSell({ ...d, requested_action: "stop", runner_status: "stopped", open_positions: 0 })).toBe(true);
    expect(releasesAccount({ ...d, requested_action: "stop", runner_status: "stopped", open_positions: 0 })).toBe(true);
    expect(releasesAccount({ ...d, requested_action: "stop", runner_status: "stopped", open_positions: 2 })).toBe(false);
    expect(canSell({ ...d, requested_action: "stop_and_liquidate", runner_status: "running" })).toBe(false);
    expect(canSell({ ...d, requested_action: "start", runner_status: "running", configuration: { account_profile_id: null } })).toBe(false);
    expect(canSell({ ...d, requested_action: "start", runner_status: "running", configuration: undefined })).toBe(false);
    // The account must be an active paper account on this server (#917 review).
    const running = { ...d, requested_action: "start" as const, runner_status: "running", configuration: { account_profile_id: "acct-1" } };
    const account = { id: "acct-1", provider: "alpaca", data_provider: "alpaca", environment: "paper" as const, display_name: "", account_identifier: "",
      active: true, credentials_configured: true, connection_verification_available: false, updated_at: "" };
    expect(canSell(running, [account])).toBe(true);
    expect(canSell(running, [{ ...account, active: false }])).toBe(false);
    expect(canSell(running, [{ ...account, environment: "live" }])).toBe(false);
    expect(canSell(running, [])).toBe(false);

    // A sale the broker refused in part ends the deployment, and another can be asked for (#917 item 1).
    const partial = { ...running, requested_action: "stop_and_liquidate" as const, runner_status: "partially_liquidated" };
    expect(canSell(partial, [account])).toBe(true);
    expect(salePending(partial)).toBe(false);
    expect(hasEnded(partial)).toBe(true);
    const words = alertWords({ at: "", source: "runner", kind: "partially_liquidated",
      message: "stop and sell: the broker's open orders canceled and AAPL closed; still held: MSFT (asset not tradable). Ask for another stop and sell to try again." });
    expect(words.what).toBe("The stop and sell finished only in part: still held MSFT (asset not tradable)");
    expect(words.act).toBe(true);
    // A sale that couldn't run ends liquidation_failed: nothing sold, another can be asked for (#942 point 1).
    const failed = { ...running, requested_action: "stop_and_liquidate" as const, runner_status: "liquidation_failed" };
    expect(canSell(failed, [account])).toBe(true);
    expect(salePending(failed)).toBe(false);
    expect(hasEnded(failed)).toBe(true);
    const failWords = alertWords({ at: "", source: "runner", kind: "liquidation_failed", ticker: null, session: null,
      message: "stop and sell: nothing was sold and the runner stopped trying: the keys file has no entry for this account." });
    expect(failWords.what).toBe("The stop and sell couldn't run, so nothing was sold");
    expect(failWords.did).toMatch(/still holds its positions.*The runner said: stop and sell: nothing was sold/);
    expect(failWords.act).toBe(true);
    expect(salePending({ ...d, requested_action: "stop_and_liquidate", runner_status: "stopped" })).toBe(true);
    expect(salePending({ ...d, requested_action: "stop_and_liquidate", runner_status: "liquidated" })).toBe(false);
    expect(salePending({ ...d, requested_action: "stop", runner_status: "stopped" })).toBe(false);
    expect(canRestart({ ...d, runner_status: "failed" })).toBe(true);
    expect(canRestart({ ...d, runner_status: "running" })).toBe(false);
  });

  it("reads how far off the clock is from the runner's numeric check", () => {
    const skewed = { ...base, requested_at: null, heartbeat_at: new Date().toISOString(), runner_status: "clock_skew", clock_skew_seconds: -3.42 };
    expect(clockSkew(skewed)).toBe("3.4 seconds");
    expect(runnerWords(skewed).text).toMatch(/^Refused for now: this server's clock is 3.4 seconds off the broker's/);
    expect(runnerWords({ ...skewed, clock_skew_seconds: null }).text).toMatch(/more than 2 seconds/);
  });

  it("shows the server's refusal sentence, the MCP's too, and its own words only when none came", () => {
    expect(refusalSentence({ code: "deployment_limit", message: "At most 2 paper deployments run at once. Stop one first." }))
      .toBe("At most 2 paper deployments run at once. Stop one first.");
    expect(refusalSentence({ code: "account_in_use", message: "" })).toMatch(/^Another paper deployment still holds this paper account/);
    expect(refusalSentence({ code: "validator_accept_missing", message: "" })).toBe(
      "Not approved for paper yet: the Validator hasn't accepted this version of the strategy.",
    );
    expect(refusalSentence({ code: "not_promoted", message: "" })).toMatch(/^Not approved for paper: this run's sign-off records couldn't be read/);
  });

  it("says a recorded order in words and lists a session's members", () => {
    expect(orderWords({ symbol: "AAPL", quantity: 120, order_type: "moo", fill_quantity: 120, fill_price: 101.25 }))
      .toBe("Buy 120 AAPL, at the open, filled 120 at 101.25");
    expect(orderWords({ symbol: "MSFT", quantity: -40, order_type: "protective_stop", status: "submitted", fill_quantity: 0 }))
      .toBe("Sell 40 MSFT, protective stop, submitted");
    expect(unreadableWords([
      { session: "2026-12-10", reason: "it doesn't match its sha256 in the index" },
      { session: "2026-12-10", reason: "it doesn't match its sha256 in the index" },
      { line: 4, reason: "not JSON" },
    ])).toEqual(["The record of 2026-12-10 can't be read: it doesn't match its sha256 in the index", "A line of the session index can't be read"]);
    expect(sessionMembers([{ session: "2026-12-11", traces: [{ symbol: "A", included: true }, { symbol: "B", included: false }] }])).toEqual(["A"]);
  });

  it("says each alert kind in plain words, with what was done and whether to act", () => {
    const skip = alertWords({ at: null, source: "engine", kind: "session_skipped", ticker: null, session: "2026-12-11",
      message: "session 2026-12-11 skipped, no completed 2026-12-10 bar for any symbol: data not loaded; not tried again today (ADR 0099 rule 3)" });
    expect(skip).toEqual({ what: "Skipped 12-11: that day's market data hadn't loaded", did: "No new orders that session; resting orders and stops kept.", act: false });
    for (const kind of ["correction", "clock", "protection", "halt", "order", "setup_failed", "start_failed", "gave_up", "capture_failed", "session_record", "split_history", "new_kind"]) {
      const words = alertWords({ at: null, source: "engine", kind, ticker: "AAPL", session: null, message: "x (ADR 0012)" });
      expect(`${words.what} ${words.did}`).not.toMatch(/_|ADR/);
    }
  });
});

describe("a version check that fails after a start (#942 point 2)", () => {
  it("says what changed in Studio's words per code, that it keeps running and a new start will be refused; the served sentence only for an unknown code", () => {
    const { failingVersionCheck, versionCheckWords } = jest.requireActual("./paperDeployments") as typeof import("./paperDeployments");
    const d = { deployment_id: "d", ir_id: "s", approval_run_id: "r", status: null, requested_action: "start", requested_at: null,
      runner_status: "running", container_name: null, heartbeat_at: null, created_at: null, stopped_at: null } as import("./paperDeployments").PaperDeployment;
    expect(failingVersionCheck(d)).toBeNull();
    expect(failingVersionCheck({ ...d, version_check: { code: "risk_sign_off_withdrawn", message: "x" } })?.code).toBe("risk_sign_off_withdrawn");
    // A code Studio has no words for still shows the served sentence (Architect, #947); with none, nothing.
    expect(failingVersionCheck({ ...d, version_check: { code: "new_code" as never, message: "Not approved for paper: something new." } })?.message)
      .toBe("Not approved for paper: something new.");
    expect(failingVersionCheck({ ...d, version_check: { code: "new_code" as never, message: "" } })).toBeNull();
    const tail = " It keeps running until you stop it. A new start will be refused until this is resolved.";
    const served = "Not approved for paper: Risk withdrew its sign-off on this run's limits.";
    expect(versionCheckWords({ code: "risk_sign_off_withdrawn", message: served })).toBe(
      `Since this deployment started, Risk withdrew its sign-off on this version.${tail}`,
    );
    expect(versionCheckWords({ code: "validator_rejected", message: "x" })).toBe(`Since this deployment started, the Validator rejected this version.${tail}`);
    // It may predate the accept rule, so no "since it started".
    const accept = versionCheckWords({ code: "validator_accept_missing", message: "x" });
    expect(accept).toBe(`This version doesn't have the Validator's accept, which paper now needs.${tail}`);
    expect(accept).not.toMatch(/since/i);
    // A code Studio has no words for: the gate's served sentence, with the same ending.
    expect(versionCheckWords({ code: "new_code" as never, message: "Not approved for paper: something new." })).toBe(`Not approved for paper: something new.${tail}`);

    // The stage bar's Next line per code (Architect, #942): a new sign-off doesn't clear a withdrawal.
    const { versionCheckNext } = jest.requireActual("./paperDeployments") as typeof import("./paperDeployments");
    expect(versionCheckNext({ code: "risk_sign_off_withdrawn", message: "x" })).toMatch(/^Stop it on Deploy\. .*a new backtest made after that\.$/);
    expect(versionCheckNext({ code: "validator_rejected", message: "x" })).toBe("Stop it on Deploy, or the owner overrides the rejection. It keeps running until then.");
    expect(versionCheckNext({ code: "validator_accept_missing", message: "x" })).toBe("Stop it on Deploy, or the Validator accepts this version. It keeps running until then.");
    expect(versionCheckNext({ code: "new_code" as never, message: "Served." })).toBe(`Served.${tail}`);
  });
});
