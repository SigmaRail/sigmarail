import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { REFUSAL_FALLBACK } from "./httpErrors";
import {
  fetchPaperDeployments,
  requestDeployment,
  alertWords,
  skipReasonOf,
  skippedWords,
  accountTypeWords,
  canRestart,
  startingCashWords,
  saleRetryWaiting,
  clockSkew,
  orderWords,
  refusalSentence,
  sessionMembers,
  unreadableWords,
  runnerWords,
  type PaperDeployment,
} from "./paperDeployments";
import { setPrivate } from "../lib/privacy";
import runnerAlerts from "./runnerAlerts.fixture.json";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
const fetchMock = jest.mocked(authenticatedFetch);

function reply(data: unknown): Response {
  return new Response(JSON.stringify({ data }), { status: 200, headers: { "Content-Type": "application/json" } });
}

const base: PaperDeployment = {
  deployment_id: "d1", ir_id: "s1", approval_run_id: "r1", status: "registered",
  requested_action: "start", requested_at: null, runner_status: null, container_name: null,
  heartbeat_at: null, created_at: null, stopped_at: null,
  holds_slot: true, ended: false, holds_account: false, sale_pending: false, can_start: true, can_sell: true, sell_refused: null,
  starting_cash: 100000, account_type: "cash",
};

describe("paper deployments client (#883)", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    setActiveTenantId("tenant-1");
  });

  it("asks for a start through sigmarailRequestDeployment with the workspace", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: true, deployment: base } }));
    const result = await requestDeployment({ action: "start", irId: "s1", approvalRunId: "r1", startingCash: "100000", accountType: "cash" });
    expect(result).toEqual({ ok: true, deployment: base });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.query).toContain("sigmarailRequestDeployment(");
    expect(body.variables).toEqual({
      tenantId: "tenant-1", action: "start", deploymentId: null, irId: "s1", approvalRunId: "r1",
      startingCash: "100000", accountType: "cash",
    });
  });

  it("sends no cash or account type nobody stated: null, never a stand-in (#1576)", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: false, code: "cash_missing", message: "m" } }));
    await requestDeployment({ action: "start", irId: "s1", approvalRunId: "r1" });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.variables).toEqual({
      tenantId: "tenant-1", action: "start", deploymentId: null, irId: "s1", approvalRunId: "r1", startingCash: null, accountType: null,
    });
  });

  it("writes the stated cash in dollars and the account type in words, and what isn't on record as such (#1576)", () => {
    expect([100000, 25000.5, "2500", null, undefined, ""].map(startingCashWords))
      .toEqual(["$100,000", "$25,000.50", "$2,500", "Not recorded", "Not recorded", "Not recorded"]);
    expect(startingCashWords("ten")).toBe("ten");
    expect(["cash", "margin", null, "other"].map(accountTypeWords))
      .toEqual(["Cash, no real money", "Margin, no real money", "Not recorded", "Not recorded"]);
  });

  it("a start over a pending sale sends cancelPendingSale and reads cancelled_sale (#909)", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: true, deployment: base, cancelled_sale: true } }));
    const result = await requestDeployment({ action: "start", deploymentId: "d1", cancelPendingSale: true });
    expect(result).toEqual({ ok: true, deployment: base, cancelledSale: true });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body.query).toContain("cancelPendingSale: $cancelPendingSale");
    expect(body.variables.cancelPendingSale).toBe(true);
  });

  it("returns a refusal's code and the server's sentence", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailRequestDeployment: { ok: false, code: "deployment_limit", message: "At most 2" } }));
    const result = await requestDeployment({ action: "start", deploymentId: "d1" });
    expect(result).toEqual({ ok: false, code: "deployment_limit", message: "At most 2" });
  });

  it("reads the deployment list", async () => {
    fetchMock.mockResolvedValue(reply({ sigmarailLiveDeployments: { deployments: [base], count: 1 } }));
    expect(await fetchPaperDeployments()).toEqual([base]);
  });

  it("says each runner status in plain words, from the runner's answer to the latest request", () => {
    const now = new Date("2026-12-10T15:00:00Z");
    const asked = { ...base, requested_at: "2026-12-10T14:58:00Z" };
    const heard = { ...asked, heartbeat_at: "2026-12-10T14:59:30Z" };
    expect(runnerWords(asked, now).text).toBe("Requested, waiting for the runner");
    expect(runnerWords({ ...heard, runner_status: "partially_liquidated" }, now).text)
      .toMatch(/some positions weren't sold\. Sell can be asked for again\.$/);
    expect(runnerWords({ ...heard, requested_action: "stop_and_liquidate", runner_status: "liquidation_failed" }, now))
      .toEqual({ tone: "warn", text: "Stopped, but the sale failed and nothing was sold. Its alert says what to do." });
    // The broker may have taken the sale, so nothing here says whether it sold (#1578).
    expect(runnerWords({ ...heard, requested_action: "stop_and_liquidate", runner_status: "liquidation_unknown" }, now))
      .toEqual({ tone: "warn", text: "Stopped, but the sale isn't confirmed. Its alert says what to check first." });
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
    expect(canRestart({ ...d, runner_status: "liquidated", holds_slot: false, ended: true })).toBe(true);
    const retry = alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: "The sale failed: account restricted. The runner tries again in 15 minutes." });
    expect(retry.what).toBe("The sale failed: account restricted. The runner tries again in 15 minutes.");
    expect(alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: runnerAlerts.liquidate_unanswered }).what).toBe(runnerAlerts.liquidate_unanswered);
    expect(retry.did).toBe("If it keeps failing, the runner stops trying and says so here.");
    expect(alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: "" }).did).toBe("The runner tries it again after a wait, and stops trying if it keeps failing.");
    expect(alertWords({ at: "", source: "runner", kind: "liquidated", message: "" }).what).toBe("The stop and sell is done");
    // The runner's alerts from #932 and #909 finding 3, each in its own words, never the default.
    const gap = alertWords({ at: "", source: "runner", kind: "capture_gap", message: "no capture file for 2026-12-08, 2026-12-09: the capture index skips past it" });
    expect(gap.what).toMatch(/^No members file for 8 Dec 2026, 9 Dec 2026/);
    expect(gap.act).toBe(true);
    expect(alertWords({ at: "", source: "runner", kind: "capture_repaired", message: "torn" }).did).toMatch(/Nothing is lost/);
    expect(alertWords({ at: "", source: "runner", kind: "request_changed", message: "…: the sale stands, and the new request is carried out at the next pass" }).did)
      .toBe("The sale stands. The new request is carried out next.");
    expect(alertWords({ at: "", source: "runner", kind: "request_changed", message: "…; the new request is carried out at the next pass" }).did)
      .toBe("The new request is carried out next.");
  });

  it("says each split and dividend alert in the agreed words, and asks for action only when there is some (#1581)", () => {
    const words = (kind: string, message = "", session = "2025-06-04") =>
      alertWords({ at: "", source: "engine", kind, ticker: kind === "splits_unread" ? null : "AAA", session, message });
    expect(words("splits_unread", runnerAlerts.splits_unread)).toEqual({
      what: "Nothing trades on 4 Jun 2025: that morning's list of stock splits couldn't be read",
      did: "No order fills that day, and no protective stop sells, even if its price is reached. The cash and positions are kept. SigmaRail asks again before the next session, for every day it still needs. If this happens again, tell whoever runs the server.",
      act: true,
    });
    expect(words("far_open", runnerAlerts.far_open_held)).toEqual({
      what: "AAA: doesn't trade on 4 Jun 2025, because it opened far from its last close with no split listed",
      did: "If it has a protective stop, the stop doesn't act that day. Check whether the stock split. If it did, tell whoever runs the server before the next session. If it didn't, you don't need to do anything.",
      act: true,
    });
    expect(words("far_open", runnerAlerts.far_open_not_held)).toEqual({
      what: "AAA: doesn't trade on 4 Jun 2025, because it opened far from its last close with no split listed",
      did: "The strategy holds none of it. You don't need to do anything.",
      act: false,
    });
    expect(words("split_applied", runnerAlerts.split_applied)).toEqual({
      what: "AAA: a 2-for-1 split was applied on 4 Jun 2025",
      did: "The strategy now holds 20 shares instead of 10. Its protective stop is now $22.50 instead of $45.00. Nothing was bought or sold.",
      act: false,
    });
    expect(words("split_applied", runnerAlerts.split_applied_no_stop).did).toBe("The strategy now holds 2 shares instead of 1. Nothing was bought or sold.");
    expect(words("split_applied", runnerAlerts.split_applied_no_shares)).toEqual({
      what: "AAA: a 1-for-20 split was applied on 4 Jun 2025, and no shares are left",
      did: "The strategy's 10 shares came to less than one new share. $25.00 was added to its cash instead. No order was placed.",
      act: false,
    });
    expect(words("split_applied", runnerAlerts.split_applied_no_shares_no_price).did).toBe(
      "The strategy's 10 shares came to less than one new share. No cash was added, because SigmaRail has no price for AAA. No order was placed.");
    expect(words("split_not_applied")).toEqual({
      what: "AAA: trading stopped, because a split listed for 4 Jun 2025 hasn't been applied",
      did: "The strategy's share count for it may be wrong. For the rest of this run, no order in it fills, and any protective stop no longer sells, even if its price is reached. Tell whoever runs the server.",
      act: true,
    });
    expect(words("split_unreadable", runnerAlerts.split_unreadable_held, "2025-06-05")).toEqual({
      what: "AAA: doesn't trade on 5 Jun 2025, because its split couldn't be read",
      did: "Its share count doesn't include the split. No order in it fills that day, and any protective stop doesn't sell, even if its price is reached. Other stocks aren't affected. Tell whoever runs the server before the next session.",
      act: true,
    });
    expect(words("split_unreadable", runnerAlerts.split_unreadable_not_held, "2025-06-05")).toEqual({
      what: "AAA: doesn't trade on 5 Jun 2025, because its split couldn't be read",
      did: "The strategy holds none of it, and its order doesn't fill that day. Other stocks aren't affected. You don't need to do anything.",
      act: false,
    });
    expect(words("split_unreadable", runnerAlerts.split_unreadable_no_date_held, "2025-06-05")).toEqual({
      what: "AAA: doesn't trade on 5 Jun 2025, because a split or stock dividend is listed for it with a date that can't be read",
      did: "Its share count doesn't include it. No order in it fills that day, and any protective stop doesn't sell, even if its price is reached. Other stocks aren't affected. Tell whoever runs the server before the next session.",
      act: true,
    });
    expect(words("split_unreadable", runnerAlerts.split_unreadable_no_date_not_held, "2025-06-05")).toEqual({
      what: "AAA: doesn't trade on 5 Jun 2025, because a split or stock dividend is listed for it with a date that can't be read",
      did: "The strategy holds none of it, and its order doesn't fill that day. Other stocks aren't affected. You don't need to do anything.",
      act: false,
    });
    expect(words("action_not_applied", runnerAlerts.action_not_applied_held)).toEqual({
      what: "AAA: trading stopped for the rest of this run, because of a stock dividend listed for 4 Jun 2025",
      did: "A paper run doesn't apply one, so the share count may be wrong. No order in it fills, and any protective stop no longer sells, even if its price is reached. The shares stay in the account. To trade it again, start a new paper run.",
      act: true,
    });
    expect(words("action_not_applied", runnerAlerts.action_not_applied_not_held)).toEqual({
      what: "AAA: trading stopped for the rest of this run, because of a unit split listed for 4 Jun 2025",
      did: "A paper run doesn't apply one. The strategy holds none of it, and its order doesn't fill. You don't need to do anything.",
      act: false,
    });
    expect(words("dividend_no_amount", runnerAlerts.dividend_no_amount)).toEqual({
      what: "AAA: a dividend for 4 Jun 2025 has no amount, so no cash was added",
      did: "If the amount arrives later, another alert says so, but it isn't added to this run's cash. You don't need to do anything now.",
      act: false,
    });
    expect(words("late_dividend")).toEqual({
      what: "AAA: a dividend for 4 Jun 2025 arrived too late to be counted",
      did: "That day's data file isn't changed, so the dividend isn't added to the strategy's cash. Using the corrected data means starting a new paper run.",
      act: true,
    });
    expect(words("late_split")).toEqual({
      what: "AAA: a split for 4 Jun 2025 arrived after that day's data file was written",
      did: "The file isn't changed. Using the corrected data means starting a new paper run.",
      act: true,
    });
    expect(words("no_price")).toEqual({
      what: "AAA: the strategy holds it, but there is no price for 4 Jun 2025",
      did: "It is valued at its last close, so the account's value may be out of date. Check whether the stock was renamed or stopped trading. If it was, tell whoever runs the server.",
      act: true,
    });
  });

  it("says a refused sale waiting to be tried again from the runner's liquidate_failed alert, by its kind (#958)", () => {
    const now = new Date("2026-12-10T15:00:00Z");
    const pending = {
      ...base, requested_action: "stop_and_liquidate" as const, runner_status: "stopped", holds_slot: false, ended: true, sale_pending: true,
      requested_at: "2026-12-10T14:50:00Z", heartbeat_at: "2026-12-10T14:59:00Z",
    };
    const refused = { at: "2026-12-10T14:55:00Z", source: "runner" as const, kind: "liquidate_failed", message: "anything", ticker: null, session: null };
    expect(runnerWords(pending, now)).toEqual({ tone: "wait", text: "Stopped; selling everything" });
    expect(runnerWords({ ...pending, alerts: [refused] }, now))
      .toEqual({ tone: "warn", text: "Stopped; the sale isn't confirmed, and the runner will try it again" });
    // An alert from before this request is about an earlier sale; an engine alert isn't the runner's.
    expect(saleRetryWaiting({ ...pending, alerts: [{ ...refused, at: "2026-12-10T14:40:00Z" }] })).toBe(false);
    expect(saleRetryWaiting({ ...pending, alerts: [{ ...refused, source: "engine" }] })).toBe(false);
    // Once the sale is no longer pending, no retry is waiting.
    expect(saleRetryWaiting({ ...pending, sale_pending: false, alerts: [refused] })).toBe(false);
  });

  it("reads starting again from the served states (ADR 0103 rule 2)", () => {
    const ended = {
      ...base, requested_action: "stop" as const, runner_status: "stopped", holds_slot: false, ended: true,
      requested_at: "2026-12-10T14:50:00Z", heartbeat_at: "2026-12-10T14:51:00Z",
    };
    expect(canRestart(ended)).toBe(true);
    expect(canRestart({ ...ended, can_start: false })).toBe(false);
    expect(canRestart(base)).toBe(false);
    // A stop the runner hasn't carried out yet: its last report is from before the request (PR #970 review 1).
    const stopping = { ...ended, ended: false, runner_status: "running", heartbeat_at: "2026-12-10T14:49:00Z" };
    expect(canRestart(stopping)).toBe(false);
    expect(canRestart({ ...stopping, requested_action: "stop_and_liquidate" as const })).toBe(false);
    // A start the runner ended (failed, or a sale's result) no longer holds its slot.
    expect(canRestart({ ...base, runner_status: "failed", holds_slot: false, ended: true })).toBe(true);
  });

  it("says each sale's ending in the alert's own sentences, and marks it as needing the person (#1582)", () => {
    const ended = (kind: string, message: string) => alertWords({ at: "", source: "runner", kind, ticker: null, session: null, message });
    expect(ended("partially_liquidated", runnerAlerts.sell_partly)).toEqual({ what: runnerAlerts.sell_partly, did: "", act: true });
    expect(ended("partially_liquidated", runnerAlerts.sell_engine_partly)).toEqual({ what: runnerAlerts.sell_engine_partly, did: "", act: true });
    expect(ended("liquidation_failed", runnerAlerts.sell_engine_failed)).toEqual({ what: runnerAlerts.sell_engine_failed, did: "", act: true });
    expect(ended("liquidation_failed", runnerAlerts.sell_setup_failed)).toEqual({ what: runnerAlerts.sell_setup_failed, did: "", act: true });
    expect(ended("liquidation_failed", runnerAlerts.liquidation_failed)).toEqual({ what: runnerAlerts.liquidation_failed, did: "", act: true });
    expect(ended("liquidation_unknown", runnerAlerts.sell_unknown)).toEqual({ what: runnerAlerts.sell_unknown, did: "", act: true });
    // Private: the share counts in the alert's sentences are the person's own (#1654).
    setPrivate(true);
    expect(ended("partially_liquidated", "Still held: AAA (6 shares, no protective stop), ZZZ (1 share, protective stop still in place).").what)
      .toBe("Still held: AAA (a hidden number of shares, no protective stop), ZZZ (a hidden number of shares, protective stop still in place).");
    setPrivate(false);
    // An alert kept without its text claims nothing about the sale.
    expect(ended("liquidation_unknown", " ")).toEqual({
      what: "the paper runner raised an alert", did: "Its full text is kept in the deployment's record.", act: true });
    expect(ended("liquidated", runnerAlerts.sell_done)).toEqual({
      what: "The stop and sell is done",
      did: "Its waiting orders and protective stops were cancelled and everything it held was sold. The strategy is stopped.",
      act: false,
    });
  });

  it("reads how far off the clock is from the runner's numeric check", () => {
    const skewed = { ...base, requested_at: null, heartbeat_at: new Date().toISOString(), runner_status: "clock_skew", clock_skew_seconds: -3.42 };
    expect(clockSkew(skewed)).toBe("3.42 seconds");
    // Rounded up: a refused clock never reads as at the 2-second limit (#1578).
    expect([2.001, -2.004, 2.01, 3].map((off) => clockSkew({ ...skewed, clock_skew_seconds: off })))
      .toEqual(["2.01 seconds", "2.01 seconds", "2.01 seconds", "3.00 seconds"]);
    expect(runnerWords(skewed).text).toBe("Waiting to start: this server's clock is 3.42 seconds off the correct time. The runner tries again each minute.");
    expect(runnerWords({ ...skewed, clock_skew_seconds: null }).text)
      .toBe("Waiting to start: this server's clock couldn't be checked, or is more than 2 seconds off. The runner tries again each minute.");
    const running = { ...skewed, runner_status: "clock_alert" };
    expect(runnerWords(running).text).toBe("Running, but this server's clock is 3.42 seconds off the correct time");
    expect(runnerWords({ ...running, clock_skew_seconds: null }).text)
      .toBe("Running, but this server's clock couldn't be checked, or is more than 2 seconds off");
  });

  it("tells a clock that couldn't be checked from one that is off, by the runner's own sentences (#1578)", () => {
    const clock = (message: string) => alertWords({ at: null, source: "runner", kind: "clock", ticker: null, session: null, message });
    expect(clock(runnerAlerts.clock_unread)).toEqual({
      what: "This server's clock couldn't be checked",
      did: "No deployment starts until the check passes; one already running keeps running. The runner checks again each minute.",
      act: true,
    });
    expect(clock(runnerAlerts.clock_skewed)).toEqual({
      what: "This server's clock was more than 2 seconds off the correct time",
      did: "No deployment starts until the clock is corrected; one already running keeps running. Tell whoever runs the server.",
      act: true,
    });
  });

  it("says what to do when it couldn't be set up, and when what the account holds isn't known (#1578)", () => {
    const words = (kind: string) => alertWords({ at: null, source: "runner", kind, ticker: null, session: null, message: "x" });
    expect(words("setup_failed")).toEqual({
      what: "The runner couldn't set it up from what was saved when it was deployed",
      did: "It wasn't started and its slot is free. Deploy the strategy again from a finished backtest, with its starting cash and account type.",
      act: true,
    });
    expect(words("held_unknown")).toEqual({
      what: "The strategy can't make new decisions: the runner can't tell which stocks its account holds",
      did: "It skips each session, but any protective stops it has keep working. Leaving it running doesn't fix this; stopping it sells nothing.",
      act: true,
    });
  });

  it("shows the server's refusal sentence, the MCP's too, and one fallback when none came", () => {
    expect(refusalSentence({ message: "At most 2 paper deployments run at once. A stop and sell that is waiting for another stop and sell to finish counts as one of the 2. Stop a deployment, or wait for the stop and sell to end, then start this one." }))
      .toBe("At most 2 paper deployments run at once. A stop and sell that is waiting for another stop and sell to finish counts as one of the 2. Stop a deployment, or wait for the stop and sell to end, then start this one.");
    expect(refusalSentence({ message: "  " })).toBe(REFUSAL_FALLBACK);
  });

  it("writes an order's shares with separators and its fill price in dollars (#1003 step 5)", () => {
    expect(orderWords({ symbol: "AAPL", quantity: -1500, order_type: "moc", fill_quantity: -1500, fill_price: 1234.5 }))
      .toBe("Sell 1,500 AAPL, at the close, filled 1,500 at $1,234.50");
  });

  it("says a recorded order in words and lists a session's members", () => {
    expect(orderWords({ symbol: "AAPL", quantity: 120, order_type: "moo", fill_quantity: 120, fill_price: 101.25 }))
      .toBe("Buy 120 AAPL, at the open, filled 120 at $101.25");
    expect(orderWords({ symbol: "MSFT", quantity: -40, order_type: "protective_stop", status: "submitted", fill_quantity: 0 }))
      .toBe("Sell 40 MSFT, protective stop, submitted");
    expect(orderWords({ symbol: "AAPL", quantity: 5, order_type: "moo", status: "pending", fill_quantity: 0 }))
      .toBe("Buy 5 AAPL, at the open, placed");
    expect(orderWords({ symbol: "AAPL", quantity: 5, order_type: "moo", status: "rejected", fill_quantity: 0 }))
      .toBe("Buy 5 AAPL, at the open, rejected");
    expect(unreadableWords([
      { session: "2026-12-10", reason: "it doesn't match its sha256 in the index" },
      { session: "2026-12-10", reason: "it doesn't match its sha256 in the index" },
      { line: 4, reason: "not JSON" },
    ])).toEqual(["The record of 10 Dec 2026 can't be read: it doesn't match its sha256 in the index", "A line of the session index can't be read"]);
    expect(sessionMembers([{ session: "2026-12-11", traces: [{ symbol: "A", included: true }, { symbol: "B", included: false }] }])).toEqual(["A"]);
  });

  it("says when an order at the open never got a price, and when live prices stopped, without the engine's message (#1579)", () => {
    const words = (kind: string, ticker: string | null, session: string | null) =>
      alertWords({ at: null, source: "engine", kind, ticker, session, message: "the engine's own words" });
    expect(words("never_filled", "AAA", "2025-06-04")).toEqual({
      what: "AAA: an order at the open on 4 Jun 2025 was never filled",
      did: "No live price came for it that session, so it expired at the close. If it was a sale, the shares are still held, and a protective stop cancelled or reduced for it is placed again. The strategy's next decision decides whether to place a new order.",
      act: false,
    });
    expect(words("never_filled_failing", "AAA", "2025-06-04")).toEqual({
      what: "AAA: an order at the open on 4 Jun 2025 was never filled",
      did: "No live price came for it that session, and the price source was failing for at least part of it, so it expired at the close. If it was a sale, the shares are still held, and a protective stop cancelled or reduced for it is placed again. The strategy's next decision decides whether to place a new order. Check that live prices are working before the next session.",
      act: true,
    });
    expect(words("price_source", null, null)).toEqual({
      what: "Live prices stopped arriving for some or all of this strategy's stocks",
      did: "Until they come back, orders and protective stops for those stocks can't fill, and a stop price reached in the meantime can be missed. SigmaRail keeps asking each minute. Check that the server is online, that the price provider has no outage, and that the key for market prices still works. If you don't run the server, tell whoever does.",
      act: true,
    });
  });

  it("asks a person to look when a decision started too late, in Studio's words only (#1579)", () => {
    // The engine's whole alert, as tests/test_v3_lean_late_decision.py pins it.
    const message = "The strategy made no decision for 2025-06-04. The decision started at 09:40 ET, and it must start before 09:25 ET to trade at the open. No new orders were placed, and protective stops already in place were left as they were. If the engine wasn't running after the open, a stop price reached in that time may have been missed. The strategy decides again before the next session. Check whether the server was asleep, paused or overloaded that morning. If you don't run the server, tell whoever does.";
    expect(alertWords({ at: null, source: "engine", kind: "session_skipped", ticker: null, session: "2025-06-04", message })).toEqual({
      what: "4 Jun 2025 was skipped: the decision didn't start before 09:25 ET, the limit for trading at the open.",
      did: "No new orders that session; protective stops kept. If the engine wasn't running after the open, a stop price reached in that time may have been missed. Check whether the server was asleep, paused or overloaded that morning. If you don't run the server, tell whoever does.",
      act: true,
    });
  });

  it("tells an engine that wasn't running from a deployment that started after the decision (#1580)", () => {
    // The engine's whole alerts: tests/test_v3_lean_paper_account.py reads the same file.
    const skipped = (message: string) => alertWords({ at: null, source: "engine", kind: "session_skipped", ticker: null, session: "2025-06-04", message });
    expect(skipped(runnerAlerts.missed)).toEqual({
      what: "4 Jun 2025 was skipped: the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision.",
      did: "No new orders that session. The cash and positions are kept. Protective stops work again now, but none could sell while the engine wasn't running. If you didn't stop it, check whether the server was off, asleep or paused that morning, or its disk was full. If you don't run the server, tell whoever does.",
      act: true,
    });
    expect(skipped(runnerAlerts.missed_first_start)).toEqual({
      what: "4 Jun 2025 was skipped: the strategy was deployed after 09:00 ET, when the day's decision is made.",
      did: "No orders were placed. The strategy makes its first decision before the next session.",
      act: false,
    });
  });

  it("gives a skipped session one reason: its alert's, which alone says the deployment had just started", () => {
    // The engine records every missed decision on the session with these words; only the alert tells a first start.
    const recorded = "the engine wasn't running at 09:00 ET, when the decision is made, and a missed decision isn't made later";
    const alert = (session: string, message: string) => ({ at: null, source: "engine", kind: "session_skipped", ticker: null, session, message });
    const alerts = [alert("2025-06-03", runnerAlerts.missed), alert("2025-06-04", runnerAlerts.missed_first_start)];
    const line = skippedWords("4 Jun 2025", skipReasonOf("2025-06-04", recorded, alerts));
    expect(line).toBe("4 Jun 2025 was skipped: the strategy was deployed after 09:00 ET, when the day's decision is made.");
    expect(line).toBe(alertWords(alerts[1]!).what);
    expect(skippedWords("3 Jun 2025", skipReasonOf("2025-06-03", recorded, alerts))).toBe("3 Jun 2025 was skipped: the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision.");
    // A session with no alert of its own keeps its recorded reason.
    expect(skipReasonOf("2025-06-05", recorded, alerts)).toBe(recorded);
    expect(skipReasonOf("2025-06-05", null, undefined)).toBeNull();
    expect(skippedWords(null, null)).toBe("A session was skipped: no reason was recorded.");
  });

  it("says a session a stop and sell waited through was not decided because of the sale (#1582)", () => {
    // The engine's whole alert: tests/test_v3_lean_paper_account.py reads the same file.
    expect(alertWords({ at: null, source: "engine", kind: "session_skipped", ticker: null, session: "2025-06-04", message: runnerAlerts.sale_waiting_session })).toEqual({
      what: "4 Jun 2025 was skipped: a stop and sell was waiting, so the strategy made no decision.",
      did: "No new orders were placed for that session. Another alert says when the stop and sell ends and what it sold.",
      act: false,
    });
    expect(alertWords({ at: null, source: "runner", kind: "sale_waiting", ticker: null, session: null, message: runnerAlerts.sell_waits })).toEqual({
      what: "The stop and sell is waiting to begin, and nothing has been sold yet",
      did: "Its engine has to be started for the sale, and the one extra engine a stop and sell may use is busy with another deployment's stop and sell. This one begins when that sale ends.",
      act: false,
    });
  });

  const afterRestart = (kind: string, message: string, ticker: string | null = "AAA") =>
    alertWords({ at: null, source: "engine", kind, ticker, session: "2025-06-04", message });

  it("gives an ended order's side and shares, and a late stop's prices, from the engine's alert (#1580)", () => {
    expect(afterRestart("expired_while_down", runnerAlerts.expired_while_down, "BBB")).toEqual({
      what: "BBB: the order to sell 5 shares for 4 Jun 2025 expired",
      did: "Its time passed while the engine wasn't running, and it won't be filled later. The shares it didn't sell are still held. The strategy's next decision decides whether to place a new one.",
      act: false,
    });
    expect(afterRestart("not_placed_again", runnerAlerts.not_placed_again)).toEqual({
      what: "AAA: the order to sell 5 shares for 4 Jun 2025 couldn't be placed again after a restart",
      did: "It won't be filled. The shares are still held. The strategy's next decision decides whether to place a new one. Tell whoever runs the server: this shouldn't happen.",
      act: true,
    });
    expect(afterRestart("late_stop", runnerAlerts.late_stop)).toEqual({
      what: "AAA: a protective stop sold 10 shares late, at $41.00 (stop $45.00)",
      did: "The market was open while the engine wasn't running, and the first price after the restart was already at or below the stop. Count this against the engine being down, not the strategy.",
      act: false,
    });
  });

  it("says a decision the engine stopped in, and one it hadn't fully recorded, aren't made again (#1580)", () => {
    expect(afterRestart("session_skipped", runnerAlerts.unfinished_decision, null)).toEqual({
      what: "4 Jun 2025 was skipped: the engine stopped while the strategy was deciding.",
      did: "An unfinished decision isn't made again. No new orders that session. The cash and positions are kept. Protective stops work again now, but none could sell while the engine wasn't running. If someone pressed Stop at that time, you don't need to do anything. If not, tell whoever runs the server, because the next decision may stop the same way.",
      act: true,
    });
    expect(afterRestart("session_record", runnerAlerts.interrupted_decision, null)).toEqual({
      what: "4 Jun 2025: the engine stopped after the strategy decided, before the decision was fully recorded",
      did: "The decision isn't made again, and some or all of its orders may not have been placed. An order that was saved is placed again, unless its time has passed or SigmaRail can't place it; either then has its own alert. The cash and positions are kept. If this happens again, tell whoever runs the server.",
      act: true,
    });
    expect(afterRestart("session_record", "sessions/2025-06-04.json had no index line; added", null)).toEqual({
      what: "4 Jun 2025: a session's record was found incomplete after a restart",
      did: "The first record is kept, and the session isn't decided again.",
      act: false,
    });
  });

  it("says a protective stop that couldn't be placed again is replaced (#1580)", () => {
    const replaced = (sold: string) => ({
      what: "AAA: a protective stop couldn't be placed again after a restart",
      did: `It had sold ${sold}. SigmaRail places a new stop for the other 6, usually within a minute, and the new stop can sell in the same session. If it can't be placed either, another alert says what happened.`,
      act: false,
    });
    expect(afterRestart("not_placed_again", runnerAlerts.stop_not_placed_again)).toEqual(replaced("4 shares"));
    expect(afterRestart("not_placed_again", runnerAlerts.stop_not_placed_again.replace("4 shares", "1 share"))).toEqual(replaced("1 share"));
  });

  it("says no shares are held for a buy, and names no size when the alert gives none (#1580)", () => {
    const buy = (message: string) => message.replace("to sell 5 shares", "to buy 1 share");
    expect(afterRestart("expired_while_down", buy(runnerAlerts.expired_while_down))).toMatchObject({
      what: "AAA: the order to buy 1 share for 4 Jun 2025 expired",
      did: "Its time passed while the engine wasn't running, and it won't be filled later. The strategy's next decision decides whether to place a new one.",
    });
    expect(afterRestart("not_placed_again", buy(runnerAlerts.not_placed_again)).did).toBe(
      "It won't be filled. The strategy's next decision decides whether to place a new one. Tell whoever runs the server: this shouldn't happen.");
    expect(afterRestart("expired_while_down", "other words").what).toBe("AAA: the order for 4 Jun 2025 expired");
    expect(afterRestart("late_stop", "other words").what).toBe("AAA: a protective stop sold late");
  });

  it("says what the runner did about a stopped engine and an account it can't use (#1580)", () => {
    expect(afterRestart("restarted", runnerAlerts.restarted, null)).toEqual({
      what: "The engine stopped unexpectedly",
      did: "The runner starts it again from the saved account. Nothing fills until it is running, so its stops don't sell either. An open order whose time passes expires. If this keeps happening, tell whoever runs the server.",
      act: false,
    });
    expect(afterRestart("account_unusable", runnerAlerts.account_unusable, null)).toEqual({
      what: "It wasn't started, because its saved account can't be used",
      did: "SigmaRail doesn't start it as an empty account, and nothing was sold. Nothing fills and its stops don't sell. Ask whoever runs the server to restore the file, then start the deployment again. If it can't be restored, start a new deployment, with its own starting cash and no positions.",
      act: true,
    });
  });

  it("says each alert kind in plain words, with what was done and whether to act", () => {
    const skip = alertWords({ at: null, source: "engine", kind: "session_skipped", ticker: null, session: "2026-12-11",
      message: "session 2026-12-11 skipped, no completed 2026-12-10 bar for any symbol: data not loaded; not tried again today (ADR 0099 rule 3)" });
    expect(skip).toEqual({ what: "11 Dec 2026 was skipped: that day's market data hadn't loaded.", did: "No new orders that session; protective stops kept.", act: false });
    for (const kind of ["correction", "clock", "protection", "halt", "order", "setup_failed", "start_failed", "gave_up", "capture_failed", "session_record", "split_history", "held_unknown", "restarted", "account_unusable", "expired_while_down", "not_placed_again", "late_stop", "new_kind"]) {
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
    expect(failingVersionCheck({ ...d, version_check: { code: "validator_rejected", message: "x" } })?.code).toBe("validator_rejected");
    // A code Studio has no words for still shows the served sentence (Architect, #947); with none, nothing.
    expect(failingVersionCheck({ ...d, version_check: { code: "new_code" as never, message: "Not approved for paper: something new." } })?.message)
      .toBe("Not approved for paper: something new.");
    expect(failingVersionCheck({ ...d, version_check: { code: "new_code" as never, message: "" } })).toBeNull();
    const tail = " It keeps running until you stop it. A new start will be refused until this is resolved.";
    expect(versionCheckWords({ code: "validator_rejected", message: "x" })).toBe(`Since this deployment started, the Validator review rejected this version.${tail}`);
    // It may predate the accept rule, so no "since it started".
    const accept = versionCheckWords({ code: "validator_accept_missing", message: "x" });
    expect(accept).toBe(`This version has no accepted Validator review, which paper now needs.${tail}`);
    expect(accept).not.toMatch(/since/i);
    // A code Studio has no words for: the gate's served sentence, with the same ending.
    expect(versionCheckWords({ code: "new_code" as never, message: "Not approved for paper: something new." })).toBe(`Not approved for paper: something new.${tail}`);

    // The stage bar's Next line per code (Architect, #942).
    const { versionCheckNext } = jest.requireActual("./paperDeployments") as typeof import("./paperDeployments");
    expect(versionCheckNext({ code: "validator_rejected", message: "x" })).toBe("Stop it on Deploy, or have the workspace's owner override the rejection. It keeps running until you stop it.");
    expect(versionCheckNext({ code: "validator_accept_missing", message: "x" })).toBe("Stop it on Deploy, or have this version accepted in a Validator review. It keeps running until you stop it.");
    expect(versionCheckNext({ code: "new_code" as never, message: "Served." })).toBe(`Served.${tail}`);
  });

  it("has a chip for the Validator's two codes only: paper doesn't need Risk's sign-off (ADR 0149)", () => {
    const { VERSION_CHECK_CHIP } = jest.requireActual("./paperDeployments") as typeof import("./paperDeployments");
    expect(VERSION_CHECK_CHIP).toEqual({ validator_rejected: "rejected in Validator review", validator_accept_missing: "no Validator review" });
  });
});

describe("Private in an alert's sentence (#1654)", () => {
  const said = (kind: string, message: string) => {
    const words = alertWords({ at: "", source: "engine", kind, ticker: "AAA", session: "2025-06-04", message });
    return `${words.what} | ${words.did}`;
  };
  beforeEach(() => setPrivate(true));
  afterEach(() => setPrivate(false));

  it("says an order with no size at all, and keeps the market's fill price", () => {
    expect(orderWords({ symbol: "AAPL", quantity: 120, order_type: "moo", fill_quantity: 120, fill_price: 101.25 })).toBe("Buy AAPL, at the open, filled at $101.25");
    expect(orderWords({ symbol: "AAPL", quantity: -1500, order_type: "moc", fill_quantity: -1500 })).toBe("Sell AAPL, at the close, filled");
    expect(orderWords({ symbol: "MSFT", quantity: -40, order_type: "protective_stop", status: "submitted", fill_quantity: 0 })).toBe("Sell MSFT, protective stop, submitted");
  });

  it("says what a part sale sold and what is still held with no share count", () => {
    const { what } = alertWords({ at: "", source: "runner", kind: "partially_liquidated", ticker: null, session: null, message: runnerAlerts.sell_engine_partly });
    expect(runnerAlerts.sell_engine_partly).toContain("Sold: SATS (4 shares). The account still holds AAA (10 shares, protective stop still in place).");
    expect(what).toContain("Sold: SATS (a hidden number of shares). The account still holds AAA (a hidden number of shares, protective stop still in place).");
    expect(what).not.toMatch(/\d shares?/);
    // The number of tries is the runner's own, not the person's, so it stays.
    expect(what).toContain("in 3 tries.");
  });

  it("says a failed sale in a fixed sentence, never the broker's own words, which can carry an amount", () => {
    const words = alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: "The sale failed: buying power is $1,250.00 short for 300 shares. The runner tries again in 15 minutes." });
    expect(words).toEqual({ what: "The sale failed. The reason is hidden while Private is on.", did: "If it keeps failing, the runner stops trying and says so here.", act: true });
    // With no message there is nothing of the broker's to hide.
    expect(alertWords({ at: "", source: "runner", kind: "liquidate_failed", message: "" }).what).toBe("The sale failed");
  });

  it("leaves out every share count, also one written without the word shares", () => {
    expect(said("not_placed_again", runnerAlerts.stop_not_placed_again)).toBe(
      "AAA: a protective stop couldn't be placed again after a restart | It had sold a hidden number of shares. SigmaRail places a new stop for the rest, usually within a minute, and the new stop can sell in the same session. If it can't be placed either, another alert says what happened.",
    );
    expect(said("split_applied", runnerAlerts.split_applied)).toBe(
      "AAA: a 2-for-1 split was applied on 4 Jun 2025 | The strategy now holds a different number of shares. Its protective stop is now $22.50 instead of $45.00. Nothing was bought or sold.",
    );
    expect(said("expired_while_down", runnerAlerts.expired_while_down).split(" | ")[0]).toBe(
      "AAA: the order to sell a hidden number of shares for 4 Jun 2025 expired",
    );
  });

  it("keeps a stock's price and hides the person's cash", () => {
    expect(said("late_stop", runnerAlerts.late_stop).split(" | ")[0]).toBe(
      "AAA: a protective stop sold a hidden number of shares late, at $41.00 (stop $45.00)",
    );
    expect(said("split_applied", runnerAlerts.split_applied_no_shares).split(" | ")[1]).toBe(
      "The strategy's shares came to less than one new share. An amount was added to its cash instead. No order was placed.",
    );
  });

  it("keeps the starting cash a person typed readable, and hides a deployment's", () => {
    expect(startingCashWords("25000", true)).toBe("$25,000");
    expect(startingCashWords(25000)).toBe("Hidden");
  });
});
