import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import * as live from "../api/live";
import { ApiError } from "../api/httpErrors";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import * as strategyV3 from "../api/strategyV3";
import type { PaperDeployment } from "../api/paperDeployments";
import { PromotePanel } from "./PromotePanel";
import { setPrivate } from "../lib/privacy";
import { LearnProvider } from "../learn/LearnProvider";
import { learnContentFromSpec } from "../learn/specContent";
import { DEPLOY_TOPICS, DEPLOY_TOUR_ID, deployTours } from "../learn/tours";

jest.mock("../api/live");
jest.mock("../api/strategyV3");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
  requestDeployment: jest.fn(),
  fetchPaperSession: jest.fn(),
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
const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

function deployment(over: Partial<PaperDeployment> = {}): PaperDeployment {
  return {
    deployment_id: "d1d1d1d1-0000-4000-8000-000000000001",
    ir_id: RUN.ir_id,
    approval_run_id: RUN.run_id,
    status: "registered",
    requested_action: "start",
    requested_at: ago(3),
    runner_status: "running",
    container_name: "sigmarail-live-d1d1d1d1",
    heartbeat_at: ago(0),
    created_at: ago(3),
    strategy_content_hash: "abcdef0123456789",
    stopped_at: null,
    starting_cash: 100000,
    account_type: "cash",
    // A running deployment's served states; each test sets those of its own case (ADR 0103 rule 2).
    holds_slot: true,
    ended: false,
    holds_account: false,
    sale_pending: false,
    can_start: true,
    can_sell: true,
    sell_refused: null,
    ...over,
  };
}

function renderPanel({
  run = { ...RUN, schedule: AT_OPEN } as Record<string, unknown>,
  deployments = [] as PaperDeployment[],
  learn = null as ReturnType<typeof learnContentFromSpec> | null,
  gate = { ok: true } as Record<string, unknown>,
  // Every caller's request for the list or a deployment answers this way (StageBar asks too).
  deploymentsAnswer = null as null | (() => Promise<PaperDeployment[]>),
} = {}) {
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([run as never]);
  jest.mocked(live.fetchPromotionGate).mockResolvedValue(gate as never);
  jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments);
  jest.mocked(paper.fetchPaperDeployment).mockImplementation(async (id) => deployments.find((d) => d.deployment_id === id) ?? deployment({ deployment_id: id }));
  if (deploymentsAnswer) jest.mocked(paper.fetchPaperDeployments).mockImplementation(deploymentsAnswer);
  const panel = <PromotePanel />;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      {learn ? <LearnProvider content={learn} storage={null}>{panel}</LearnProvider> : panel}
    </QueryClientProvider>,
  );
  return client;
}

it("Private leaves the form alone: the typed starting cash stays readable, and switching Private keeps what was typed (#1654)", async () => {
  setPrivate(true);
  try {
    renderPanel();
    await stateAccount("100000", "Cash");
    expect(cashField()).toHaveValue("100000");
    // Turning Private off and on again clears nothing.
    act(() => setPrivate(false));
    expect(cashField()).toHaveValue("100000");
    expect(typeField()).toHaveTextContent("Cash");
    act(() => setPrivate(true));
    expect(cashField()).toHaveValue("100000");
    fireEvent.click(screen.getByRole("button", { name: "Deploy to paper" }));
    // The person is confirming the amount they typed, so the review shows it.
    expect(within(screen.getByTestId("deploy-review")).getByText("Starting cash").nextElementSibling!.textContent).toBe("$100,000");
  } finally {
    setPrivate(false);
  }
});

const cashField = () => screen.getByLabelText("Starting cash (US dollars)");
const typeField = () => screen.getByLabelText("Account type");

/** Picks from the account type list, which jsdom needs the pointer and scroll stand-ins for. */
function chooseAccountType(name: string) {
  fireEvent.keyDown(typeField(), { key: "Enter" });
  fireEvent.keyDown(screen.getByRole("option", { name }), { key: "Enter" });
}

/** States the simulated account a start needs, once the form shows. */
async function stateAccount(cash = "100000", type = "Cash") {
  await screen.findByTestId("deploy-paper");
  fireEvent.change(cashField(), { target: { value: cash } });
  chooseAccountType(type);
}

const scrollIntoView = Element.prototype.scrollIntoView;
beforeAll(() => {
  Element.prototype.scrollIntoView = () => undefined; // jsdom has none
});
afterAll(() => {
  Element.prototype.scrollIntoView = scrollIntoView;
});

beforeEach(() => {
  jest.clearAllMocks();
  jest.spyOn(window, "confirm").mockReturnValue(true);
});

describe("the chosen run's decision timeline, above Start (ADR 0101, #946)", () => {
  const spec = JSON.parse(
    readFileSync(join(__dirname, "../../../../sigmarail-spec/src/sigmarail_spec/data/strategy/decision-timeline.json"), "utf-8"),
  ) as { timelines: Record<string, { title: string }> };
  it("shows the timeline for the run's timing in the chosen run's card, whether or not it can deploy", async () => {
    jest.mocked(strategyV3.fetchV3Authoring).mockResolvedValueOnce({ decision_timeline: spec.timelines } as never);
    renderPanel({ run: { ...RUN, schedule: { decide: "at_close", title: "Trade at the close" } }, gate: { ok: false, code: "validator_accept_missing" } });
    const selected = await screen.findByTestId("deploy-selected-run");
    const timeline = await within(selected).findByTestId("decision-timeline");
    expect(timeline).toHaveTextContent(`Decision timeline: ${spec.timelines.at_close.title}`);
    expect(within(timeline).getByTestId("timeline-paper-unavailable")).toBeInTheDocument();
  });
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
    await waitFor(() => expect(list).toHaveTextContent(/ran (9|10) Dec 2026, \d\d:58/));
    await waitFor(() => expect(screen.getByTestId("deploy-verdict").className).toMatch(/border-warn bg-surface-sunk text-ink/));
  });
});

describe("Deploy to paper (#883)", () => {
  it("says the chosen approved run is started below, on the Next line (#1602)", async () => {
    renderPanel();
    const selected = await screen.findByTestId("deploy-selected-run");
    await waitFor(() => expect(within(selected).getByTestId("stage-paper-state").textContent).toBe("Can deploy"));
    await waitFor(() => expect(within(selected).getByTestId("stage-next").textContent).toBe("Next: This run is approved for paper. A person starts it below."));
  });

  it("asks for the simulated account's cash and type, fills in neither, and never asks for a broker account or a key (#1576)", async () => {
    renderPanel();
    const card = await screen.findByTestId("deploy-paper");
    expect(card).toHaveTextContent("It runs the strategy this run saved, unchanged, in a simulated account: no real money.");
    expect(cashField()).toHaveValue("");
    expect(cashField()).toHaveAccessibleDescription("The cash the simulated account holds when the deployment first starts.");
    expect(typeField()).toHaveTextContent(/^Choose an account type$/);
    expect(typeField()).toHaveAccessibleDescription(
      "Neither type borrows to buy stock. They differ in when money from a sale can be spent: in a cash account, the next trading day; in a margin account, at once. A backtest always spends it at once, so a cash account may refuse a purchase that the backtest made.",
    );
    fireEvent.keyDown(typeField(), { key: "Enter" });
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["Cash", "Margin"]);
    expect(screen.queryByLabelText("Paper account")).toBeNull();
    expect(document.querySelector('input[type="password"]')).toBeNull();
    expect(document.body.textContent).not.toMatch(/credential|API key|secret|broker account/i);
    expect(within(card).getByTestId("deploy-slots")).toHaveTextContent("0 of 2 paper deployments running.");
  });

  it("can't go on until both the cash and the type are stated, and says which it needs (#1576)", async () => {
    renderPanel();
    await screen.findByTestId("deploy-paper");
    const deploy = screen.getByRole("button", { name: "Deploy to paper" });
    const needed = "Enter the starting cash and choose an account type to go on.";
    expect(deploy).toBeDisabled();
    expect(screen.getByTestId("deploy-account-needed")).toHaveTextContent(needed);
    fireEvent.change(cashField(), { target: { value: "25000" } });
    expect(deploy).toBeDisabled();
    chooseAccountType("Margin");
    expect(deploy).toBeEnabled();
    expect(screen.queryByTestId("deploy-account-needed")).toBeNull();
    fireEvent.change(cashField(), { target: { value: "  " } });
    expect(deploy).toBeDisabled();
    expect(screen.getByTestId("deploy-account-needed")).toHaveTextContent(needed);
  });

  it("sends the cash as typed and shows the server's own refusal of it (#1576)", async () => {
    const message = "Served sentence about the cash.";
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: false, code: "cash_not_positive", message });
    renderPanel();
    await stateAccount(" -5 ", "Margin");
    fireEvent.click(screen.getByRole("button", { name: "Deploy to paper" }));
    fireEvent.click(screen.getByRole("button", { name: "Start on paper" }));
    expect((await screen.findByTestId("deploy-outcome")).textContent).toBe(message);
    expect(paper.requestDeployment).toHaveBeenCalledWith({
      action: "start", irId: RUN.ir_id, approvalRunId: RUN.run_id, startingCash: "-5", accountType: "margin",
    });
  });

  it("reviews the start in one step, then asks through the request mutation", async () => {
    const started = deployment({ runner_status: null, heartbeat_at: null });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: started });
    renderPanel({
      run: {
        ...RUN,
        schedule: AT_OPEN,
        ir_content_hash: "0123456789abcdef",
        ir_content_saved_at: new Date(2026, 11, 9, 18, 5).toISOString(),
        run_timestamp: new Date(2026, 11, 9, 19, 17).toISOString(),
      },
    });
    await stateAccount("100000", "Cash");
    fireEvent.click(screen.getByRole("button", { name: "Deploy to paper" }));
    const review = screen.getByTestId("deploy-review");
    for (const words of ["RS leaders", "version saved 9 Dec 2026, 18:05", "Trade at the open", "The next trading session, after that day's data loads"]) {
      expect(review).toHaveTextContent(words);
    }
    expect(within(review).getByText("Starting cash").nextElementSibling!.textContent).toBe("$100,000");
    expect(within(review).getByText("Account type").nextElementSibling!.textContent).toBe("Cash, no real money");
    // The run doesn't approve anything; the Validator does (#1574).
    const backtest = within(review).getByText("Backtest");
    expect(backtest.nextElementSibling!.textContent).toBe("the run of 9 Dec 2026, 19:17");
    expect(review).not.toHaveTextContent("Approved by");
    expect(paper.requestDeployment).not.toHaveBeenCalled();
    fireEvent.click(within(review).getByRole("button", { name: "Start on paper" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({
        action: "start", irId: RUN.ir_id, approvalRunId: RUN.run_id, startingCash: "100000", accountType: "cash",
      }),
    );
    expect(await screen.findByTestId("deploy-outcome")).toHaveTextContent("Requested.");
    expect(screen.queryByTestId("deploy-review")).toBeNull();
  });

  it("writes an approved run's figures as the run report does, under the same names (#1003 step 5)", async () => {
    renderPanel({ gate: { ok: true, run_summary: { total_return: -0.062, sharpe_ratio: -1.104, max_drawdown: -0.0812, annual_return: -0.0456 } } });
    const figures = await screen.findByTestId("gate-metrics");
    expect(within(figures).getAllByTestId("gate-metric").map((m) => m.textContent)).toEqual([
      "Total return−6.2%",
      "Sharpe−1.10",
      "Max drawdown8.1%",
      "Annual return−4.6%",
    ]);
  });

  it("says a gate or cap refusal in the server's words, never the code", async () => {
    jest.mocked(paper.requestDeployment).mockResolvedValue({
      ok: false, code: "run_snapshot_mismatch",
      message: "The strategy this run ran differs from the copy saved with it. Run a new backtest and deploy that run.",
    });
    renderPanel();
    await stateAccount();
    fireEvent.click(screen.getByRole("button", { name: "Deploy to paper" }));
    fireEvent.click(screen.getByRole("button", { name: "Start on paper" }));
    const outcome = await screen.findByTestId("deploy-outcome");
    expect(outcome).toHaveTextContent("The strategy this run ran differs from the copy saved with it.");
    expect(outcome.textContent).not.toMatch(/run_snapshot_mismatch|hash differs/);
  });

  it("with 2 deployments running, names them, offers to show each to stop it, and won't deploy a third", async () => {
    renderPanel({
      deployments: [
        deployment(),
        deployment({ deployment_id: "d2d2d2d2-0000-4000-8000-000000000002", runner_status: "waiting_slot" }),
        deployment({ deployment_id: "d3d3d3d3-0000-4000-8000-000000000003", requested_action: "stop", runner_status: "stopped", holds_slot: false, ended: true }),
      ],
    });
    await waitFor(() =>
      expect(screen.getByTestId("deploy-slots")).toHaveTextContent("2 of 2 paper deployments are running, the most this server runs at once."),
    );
    await stateAccount();
    expect(within(screen.getByTestId("deploy-slots")).getAllByRole("button", { name: "Show RS leaders to stop it" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Deploy to paper" })).toBeDisabled();
  });
});

describe("Monitor and stop a paper deployment (#883)", () => {
  it("names the deployment's version by when it was saved, its id in the Version badge (#1035)", async () => {
    renderPanel({ deployments: [deployment({ strategy_content_saved_at: new Date(2026, 11, 10, 23, 26).toISOString() })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    expect(within(monitor).getByTestId("deployment-version")).toHaveTextContent(/^version saved 10 Dec 2026, 23:26$/);
    expect(within(monitor).getByTestId("id-badge-version")).toHaveTextContent(/^Versionabcdef01Copy$/);
    // The ids are for support: they sit at the card's end, after everything a person reads.
    expect(within(monitor).getByTestId("deployment-support").textContent).toMatch(/^For supportVersionabcdef01CopyDeployment/);
    expect(monitor.lastElementChild).toBe(within(monitor).getByTestId("deployment-support"));
    expect(monitor.textContent).not.toMatch(/version #/);
  });

  it("shows the runner's status, how long since it reported, and the account it started with (#1576)", async () => {
    renderPanel({ deployments: [deployment({ runner_status: "clock_alert", starting_cash: 25000.5, account_type: "margin" })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    await waitFor(() => expect(within(monitor).getByTestId("runner-status")).toHaveTextContent("Running, but this server's clock couldn't be checked, or is more than 2 seconds off"));
    expect(within(monitor).getByTestId("runner-heartbeat")).toHaveTextContent("just now");
    expect(within(monitor).getByTestId("starting-cash").textContent).toBe("$25,000.50");
    expect(within(monitor).getByTestId("account-type").textContent).toBe("Margin, no real money");
    expect(monitor.textContent).not.toMatch(/clock_alert|sigmarail-live/);
  });

  it("says Not recorded, never a guess, for a deployment without its cash or account type on record (#1576)", async () => {
    renderPanel({ deployments: [deployment({ starting_cash: null, account_type: null })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    expect(within(monitor).getByTestId("starting-cash").textContent).toBe("Not recorded");
    expect(within(monitor).getByTestId("account-type").textContent).toBe("Not recorded");
  });

  it("says Requested, waiting for the runner until the runner answers, never Running", async () => {
    renderPanel({ deployments: [deployment({ runner_status: "stopped", requested_at: ago(0), heartbeat_at: ago(30), holds_slot: false, ended: true })] });
    const status = await screen.findAllByTestId("runner-status");
    expect(status[0]).toHaveTextContent("Requested, waiting for the runner");
  });

  it("says when the runner has gone quiet instead of keeping an old status", async () => {
    renderPanel({ deployments: [deployment({ requested_at: ago(60), heartbeat_at: ago(20) })] });
    const status = await screen.findAllByTestId("runner-status");
    expect(status[0]).toHaveTextContent(/^No word from the runner since \d\d:\d\d$/);
  });

  it("lists alerts in plain words with what was done and whether to act, and the skipped sessions", async () => {
    renderPanel({
      deployments: [
        deployment({
          paper_record: "available",
          alerts: [
            { at: ago(5), source: "engine", kind: "session_skipped", ticker: null, session: "2026-12-11",
              message: "session 2026-12-11 skipped, capture/2026-12-10.json is missing; not tried again today (ADR 0099 rule 3)" },
            { at: ago(9), source: "runner", kind: "correction", ticker: null, session: null, message: "fp changed for 2026-12-09" },
          ],
          skipped_sessions: [{ session: "2026-12-11", reason: "capture/2026-12-10.json is missing" }],
          sessions: [{ session: "2026-12-11", skipped: true, reason: "capture/2026-12-10.json is missing", record: null }],
        }),
      ],
    });
    const monitor = await screen.findByTestId("deployment-monitor");
    await waitFor(() => expect(within(monitor).getAllByTestId("deployment-alert")).toHaveLength(2));
    const [skip, correction] = within(monitor).getAllByTestId("deployment-alert");
    expect(skip).toHaveTextContent("11 Dec 2026 was skipped: that day's members file was missing.");
    expect(skip).toHaveTextContent("No new orders that session; protective stops kept.");
    expect(skip).toHaveTextContent("Nothing to do.");
    expect(correction).toHaveTextContent("A person should look at this.");
    // One list of sessions: the skipped one is a line in it, and what a skip leaves in place is behind its "?".
    expect(within(monitor).queryByTestId("deployment-skipped")).toBeNull();
    expect(monitor.textContent).not.toMatch(/Skipped sessions/);
    const sessions = within(monitor).getByTestId("deployment-sessions");
    expect(within(sessions).getByTestId("session-line").textContent).toBe("11 Dec 2026 was skipped: that day's members file was missing.");
    expect(within(sessions).queryByTestId("about-text")).toBeNull();
    fireEvent.click(within(sessions).getByRole("button", { name: "About skipped sessions" }));
    expect(within(sessions).getByTestId("about-text").textContent).toBe("A skipped session places no new orders. Protective stops stay in place and can sell while the deployment is running.");
    expect(monitor.textContent).not.toMatch(/ADR|session_skipped|capture\//);
  });

  it("says when the record can't be read, or hasn't started, rather than 'no alerts'", async () => {
    renderPanel({ deployments: [deployment({ paper_record: "unavailable", alerts: [], skipped_sessions: [] })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    await waitFor(() => expect(within(monitor).getByTestId("paper-record-unavailable")).toHaveTextContent("can't read this deployment's record"));
    expect(within(monitor).queryByText("No alerts.")).toBeNull();
  });

  it("Stop and Stop and sell each ask on their own before the request", async () => {
    const running = deployment({ open_positions: 3, can_sell: true });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: { ...running, requested_action: "stop" } });
    renderPanel({ deployments: [running] });
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent(
      "Stop this deployment? Nothing is sold, and its cash, positions and open orders are saved. While it is stopped nothing fills, so its stops don't sell either.",
    );
    expect(paper.requestDeployment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, stop it" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "stop", deploymentId: running.deployment_id }),
    );
    expect(await screen.findByTestId("stop-outcome")).toHaveTextContent("Stop requested. The runner stops it, and nothing is sold.");
    fireEvent.click(screen.getByRole("button", { name: "Stop and sell" }));
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent("sell every position in this paper account at market");
    // The backend refuses a second deployment on one account (#917 review 2), so none is named.
    expect(screen.getByTestId("stop-confirm")).not.toHaveTextContent("any other deployment");
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent("This deployment last reported 3 positions of its own. The sale also sells any other position in the account.");
    fireEvent.click(screen.getByRole("button", { name: "Yes, stop and sell" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "stop_and_liquidate", deploymentId: running.deployment_id }),
    );
  });

  it("shows Stopped at the time the runner reported, and offers no stop", async () => {
    renderPanel({ deployments: [deployment({ requested_action: "stop", requested_at: ago(10), runner_status: "stopped", heartbeat_at: ago(2), holds_slot: false, ended: true })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    await waitFor(() => expect(within(monitor).getByTestId("runner-status")).toHaveTextContent(/^Stopped at \d\d:\d\d$/));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("an ended deployment offers Sell its positions and Start again, each behind its own confirm (#896 review 1, 7)", async () => {
    const failed = deployment({ can_sell: true, runner_status: "failed", open_positions: 2, holds_slot: false, ended: true });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: failed });
    renderPanel({ deployments: [failed] });
    const controls = await screen.findByTestId("deployment-controls");
    expect(within(controls).queryByRole("button", { name: "Stop" })).toBeNull();
    fireEvent.click(within(controls).getByRole("button", { name: "Sell its positions" }));
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent(
      "Cancel every open order and sell every position in this paper account at market? This can't be undone. This deployment last reported 2 positions of its own. The sale also sells any other position in the account.",
    );
    expect(paper.requestDeployment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, sell everything" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "stop_and_liquidate", deploymentId: failed.deployment_id }),
    );
    expect(await screen.findByTestId("stop-outcome")).toHaveTextContent("Sale requested");
    fireEvent.click(within(controls).getByRole("button", { name: "Start again" }));
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent(
      "Start this deployment again, with the same strategy, run and saved account? An open order whose time passed while it was stopped expires. It takes one of the 2 slots for deployments running at once.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Yes, start it again" }));
    await waitFor(() => expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "start", deploymentId: failed.deployment_id }));
  });

  it("while a stop is being carried out, keeps selling on offer but offers no Start again (PR #970 review 1)", async () => {
    // The runner last reported running, before the stop was asked for.
    const stopping = deployment({ can_sell: true, requested_action: "stop", requested_at: ago(1), runner_status: "running", heartbeat_at: ago(2), holds_slot: false });
    renderPanel({ deployments: [stopping] });
    const controls = await screen.findByTestId("deployment-controls");
    expect(within(controls).getByRole("button", { name: "Sell its positions" })).toBeTruthy();
    expect(within(controls).queryByRole("button", { name: "Start again" })).toBeNull();
  });

  it("offers no Start again when the server says a start would be refused (can_start)", async () => {
    renderPanel({ deployments: [deployment({ runner_status: "failed", holds_slot: false, ended: true, can_start: false, can_sell: true })] });
    const controls = await screen.findByTestId("deployment-controls");
    expect(within(controls).getByRole("button", { name: "Sell its positions" })).toBeTruthy();
    expect(within(controls).queryByRole("button", { name: "Start again" })).toBeNull();
  });

  it("offers no sale while a sale is already asked for", async () => {
    renderPanel({
      deployments: [deployment({ requested_action: "stop_and_liquidate", requested_at: ago(1), runner_status: "running", holds_slot: false, sale_pending: true, can_sell: true })],
    });
    await screen.findByTestId("deployment-monitor");
    expect(screen.queryByRole("button", { name: /^(Stop and sell|Sell)/ })).toBeNull();
  });

  it("offers no sale the server doesn't serve, running or ended, and says the served reason under the buttons (#1576, #1665)", async () => {
    const refused = (code: string, message: string) => ({ can_sell: false, sell_refused: { code, message } });
    const notAllowed = "Stop sells nothing. Only someone who may run this strategy can stop and sell its deployment.";
    const alreadySold = "This deployment's positions were already sold. Stop sells nothing.";
    const ended = deployment({ deployment_id: "dep-ended", runner_status: "liquidated", holds_slot: false, ended: true, ...refused("already_sold", alreadySold) });
    renderPanel({ deployments: [deployment({ open_positions: 3, ...refused("not_allowed", notAllowed) }), ended] });
    const controls = await screen.findByTestId("deployment-controls");
    expect(within(controls).getAllByRole("button").map((button) => button.textContent)).toEqual(["Stop"]);
    expect(screen.getByTestId("deployment-controls-note").textContent).toBe(notAllowed);
    cleanup();
    renderPanel({ deployments: [ended] });
    expect(within(await screen.findByTestId("deployment-controls")).getAllByRole("button").map((button) => button.textContent)).toEqual(["Start again"]);
    expect(screen.getByTestId("deployment-controls-note").textContent).toBe(alreadySold);
  });

  it("with no positions of its own, the sale confirm still says it sells every position in the account (#909)", async () => {
    renderPanel({ deployments: [deployment({ open_positions: 0, can_sell: true })] });
    fireEvent.click(await screen.findByRole("button", { name: "Stop and sell" }));
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent(
      "This deployment last reported no positions of its own. The sale still sells every position in the account.",
    );
    expect(screen.getByTestId("stop-confirm")).not.toHaveTextContent("those");
  });

  it("Start again says it cancels a sale still waiting to run (#909 finding 3)", async () => {
    const pending = deployment({ requested_action: "stop_and_liquidate", requested_at: ago(1), runner_status: "stopped", holds_slot: false, ended: true, sale_pending: true });
    renderPanel({ deployments: [pending] });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: true, deployment: { ...pending, requested_action: "start" }, cancelledSale: true });
    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    expect(screen.getByTestId("deployment-controls-note")).toHaveTextContent("The sale you asked for is with the runner; Start again cancels the sale.");
    expect(screen.getByTestId("stop-confirm")).toHaveTextContent("Starting again cancels the stop and sell you asked for. Anything already sold stays sold; every other position and order stays in the account.");
    fireEvent.click(screen.getByRole("button", { name: "Yes, start it again" }));
    await waitFor(() =>
      expect(paper.requestDeployment).toHaveBeenCalledWith({ action: "start", deploymentId: pending.deployment_id, cancelPendingSale: true }),
    );
    expect(await screen.findByTestId("stop-outcome")).toHaveTextContent("The sale that was waiting is cancelled; nothing was sold.");
  });

  it("Start again after a finished sale says nothing about cancelling one", async () => {
    renderPanel({ deployments: [deployment({ requested_action: "stop_and_liquidate", runner_status: "liquidated", holds_slot: false, ended: true })] });
    fireEvent.click(await screen.findByRole("button", { name: "Start again" }));
    expect(screen.getByTestId("stop-confirm")).not.toHaveTextContent("cancels the sale");
  });

  it("shows the refusal's own sentence, as for a sale without access to the strategy", async () => {
    const failed = deployment({ runner_status: "failed", holds_slot: false, ended: true, can_sell: true });
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: false, code: "strategy_not_found", message: "You don't have access to this deployment's strategy, so you can't sell its positions." });
    renderPanel({ deployments: [failed] });
    fireEvent.click(await screen.findByRole("button", { name: "Sell its positions" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, sell everything" }));
    expect(await screen.findByTestId("stop-outcome")).toHaveTextContent("You don't have access to this deployment's strategy, so you can't sell its positions.");
  });

  it("with no deployments, says so and points to Deploy", async () => {
    renderPanel();
    expect(await screen.findByTestId("no-deployments")).toHaveTextContent("Choose a finished run and deploy it to paper.");
  });

  it("while no run can be approved, says so at the top and the empty list doesn't invite a deployment (#923)", async () => {
    renderPanel({ gate: { ok: false, code: "validator_accept_missing" } });
    expect(await screen.findByTestId("no-deployments")).toHaveTextContent("None can start until a run is approved for paper.");
    expect(await screen.findByTestId("paper-closed")).toHaveTextContent(/^None of the latest finished runs is approved for paper yet/);
    expect(screen.getByTestId("no-deployments")).not.toHaveTextContent("deploy it to paper");
  });
});

describe("while the gate is checked or can't be (#923 review)", () => {
  it("invites no deployment while checking", async () => {
    jest.mocked(live.fetchPromotionGate).mockImplementation(() => new Promise(() => undefined));
    renderPanel();
    jest.mocked(live.fetchPromotionGate).mockImplementation(() => new Promise(() => undefined));
    expect(await screen.findByTestId("paper-checking")).toHaveTextContent("Checking whether any run can go to paper…");
    // The empty list holds its sentence until the check answers, so it reads once (designer on 7e58d8fc).
    // Wait until the deployments list has loaded and drawn: its loading state is gone.
    expect(await screen.findByTestId("deployments-state")).toHaveTextContent(/^Loading your paper deployments…$/);
    await waitFor(() => expect(screen.queryByTestId("deployments-state")).toBeNull());
    expect(screen.queryByTestId("no-deployments")).toBeNull();
  });

  it("a failed check says Studio couldn't check, not that the run failed the check", async () => {
    renderPanel();
    jest.mocked(live.fetchPromotionGate).mockRejectedValue(new ApiError("Unauthorized", 401, null));
    expect(await screen.findByTestId("deploy-verdict")).toHaveTextContent("Studio couldn't check whether this run can go to paper just now.");
    expect(screen.getByTestId("deploy-verdict")).not.toHaveTextContent("Run a new backtest");
  });
});

describe("what a run still needs for paper: the gate's served checks (#904, ADR 0103 rule 3)", () => {
  const CHECKS = [
    { area: "validator", title: "Validator review", passed: false, code: "validator_rejected", message: "The Validator review rejected this version.",
      next: "Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and decisions.",
      actor: "you", recorded: { at: "2026-12-10T15:00:00Z", by: "Pat's review" } },
    { area: "costs", title: "Trading costs", passed: true, code: null, message: "This run's trading costs are stated.", next: null, actor: null, recorded: null },
  ];

  it("lists each area under the gate's sentence, in its order and words, and says every next step once", async () => {
    renderPanel({ gate: { ok: false, code: "validator_rejected", message: `Not approved for paper: the Validator review rejected this version. ${CHECKS[0].next}`, checks: CHECKS } });
    // The first failing check says the gate's sentence, so the verdict leads the list instead.
    expect(await screen.findByTestId("deploy-verdict")).toHaveTextContent("Not approved for paper yet. What's done and what's missing:");
    const list = await screen.findByTestId("approval-checklist");
    expect(within(list).getAllByRole("listitem").map((item) => item.getAttribute("data-testid"))).toEqual(["approval-validator", "approval-costs"]);
    expect(within(list).getByTestId("approval-validator")).toHaveAttribute("data-met", "false");
    expect(within(list).getByTestId("approval-validator")).toHaveTextContent(
      `Missing: Validator review The Validator review rejected this version. ${CHECKS[0].next}Recorded 10 Dec 2026 by Pat's review`,
    );
    expect(within(list).getByTestId("approval-costs")).toHaveTextContent(/Done: Trading costs This run's trading costs are stated\.$/);
    // The next step is said once, in the checklist, so the stage bar has no Next line (#999).
    expect(screen.queryByTestId("stage-next")).toBeNull();
    expect(screen.getByTestId("deploy-selected-run").textContent!.split(CHECKS[0].next!)).toHaveLength(2);
    expect(document.body.textContent).not.toMatch(/Risk|validator_rejected/);
  });

  it("shows no checklist when a check on the run itself refused first (no checks)", async () => {
    renderPanel({ gate: { ok: false, code: "job_not_done", message: "Only a finished backtest can go to paper, and this run isn't one. Choose a finished run of this strategy, or run a new backtest.", checks: [] } });
    await waitFor(() => expect(screen.getByTestId("deploy-verdict")).toHaveTextContent("Only a finished backtest can go to paper, and this run isn't one. Choose a finished run of this strategy, or run a new backtest."));
    expect(screen.queryByTestId("approval-checklist")).toBeNull();
    // With no checklist, the stage bar keeps its Next line (#999).
    expect(screen.getByTestId("stage-next")).toHaveTextContent(/^Next: Only a finished backtest can go to paper/);
  });

  it("shows no checklist when the approval records couldn't be read (not_promoted), and says so once", async () => {
    const unread = CHECKS.map((check) => ({ ...check, passed: false, code: "not_promoted", message: "unread", next: "Try again in a minute." }));
    renderPanel({ gate: { ok: false, code: "not_promoted", checks: unread } });
    await screen.findByTestId("deploy-verdict");
    await waitFor(() => expect(screen.getByTestId("deploy-verdict")).toHaveTextContent("Studio couldn't check whether this run can go to paper"));
    // The top line's "couldn't check" would only repeat it (#923 review).
    expect(screen.queryByTestId("paper-closed")).toBeNull();
    expect(screen.queryByTestId("approval-checklist")).toBeNull();
  });
});

describe("Deploy's notes and Learn topics (#896 review)", () => {
  it("says an unpromoted run isn't approved, in the gate's sentence, and offers no deploy", async () => {
    const message = "Not approved for paper yet: this version has no Validator review. Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.";
    renderPanel({ gate: { ok: false, code: "validator_accept_missing", message } });
    await waitFor(() => expect(screen.getByTestId("deploy-verdict")).toHaveTextContent(message));
    expect(screen.queryByTestId("deploy-paper")).toBeNull();
    expect(document.body.textContent).not.toContain("You can run it on a simulated account");
  });

  it("hides the empty right pane when there is no deployment to select", async () => {
    renderPanel();
    await screen.findByTestId("no-deployments");
    expect(screen.queryByText("Select a deployment.")).toBeNull();
  });

  it("marks the page's parts as Learn targets once the Spec serves their topics, and offers the Deploy tour", async () => {
    const learn = learnContentFromSpec({
      glossary: [
        { id: "promotion", term: "Promotion", definition: "Only a promoted version can be deployed.", records: [] },
        { id: "deployment_slots", term: "Two deployments at most", definition: "At most two run at once.", records: [] },
      ],
    });
    renderPanel({ learn });
    expect(await screen.findByTestId("deploy-verdict")).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("deploy-verdict").getAttribute("data-learn")).toBe(DEPLOY_TOPICS.promotion));
    expect(screen.getByTestId("deploy-slots").getAttribute("data-learn")).toBe(DEPLOY_TOPICS.slots);
    // A topic the Spec doesn't serve makes no target.
    expect(document.querySelector(`[data-learn="${DEPLOY_TOPICS.paperTrading}"]`)).toBeNull();
    const [tour] = deployTours("/en/deploy", learn, true);
    expect(tour.id).toBe(DEPLOY_TOUR_ID);
    expect(tour.steps.map((step) => step.target)).toEqual(["deploy:verdict", "deploy:slots"]);
    expect(deployTours("/en/deploy", { topics: {} }, true)).toEqual([]);
  });
});

describe("The engine's report and each session's record (#883)", () => {
  it("shows open positions and the next decision, or says they aren't reported yet", async () => {
    renderPanel({ deployments: [deployment({ open_positions: 2, next_session: "2026-12-11" })] });
    const monitor = await screen.findByTestId("deployment-monitor");
    await waitFor(() => expect(within(monitor).getByTestId("open-positions")).toHaveTextContent("2"));
    expect(within(monitor).getByTestId("next-session")).toHaveTextContent("11 Dec 2026, 09:00 ET, on the data of the session before");
  });

  it("says unknown, not zero, when the engine hasn't reported", async () => {
    renderPanel({ deployments: [deployment()] });
    const monitor = await screen.findByTestId("deployment-monitor");
    expect(within(monitor).getByTestId("open-positions")).toHaveTextContent("Not reported yet");
  });

  it("lists sessions and opens a decided one's members and orders", async () => {
    jest.mocked(paper.fetchPaperSession).mockResolvedValue({
      members: ["AAPL"],
      orders: [{ symbol: "AAPL", quantity: 120, order_type: "moo", fill_quantity: 0, status: "submitted" }],
      unreadable: ["The record of 2026-12-09 can't be read: missing"],
    });
    renderPanel({
      deployments: [
        deployment({
          paper_record: "available", alerts: [], skipped_sessions: [{ session: "2026-12-10", reason: "data not loaded" }],
          sessions: [
            { session: "2026-12-11", skipped: false, reason: null, record: { run: `paper:${deployment().deployment_id}`, from: "2026-12-11", to: "2026-12-11" } },
            { session: "2026-12-10", skipped: true, reason: "no completed 2026-12-09 bar for any symbol: data not loaded", record: null },
          ],
        }),
      ],
    });
    const sessions = await screen.findByTestId("deployment-sessions");
    expect(sessions).toHaveTextContent("Sessions, newest first (2)");
    const [decided, skipped] = within(sessions).getAllByTestId("session-line");
    expect(skipped.textContent).toBe("10 Dec 2026 was skipped: that day's market data hadn't loaded.");
    fireEvent.click(within(decided).getByRole("button", { name: "Stocks chosen and orders" }));
    const record = await within(decided).findByTestId("session-record");
    expect(record).toHaveTextContent("Stocks chosen (1): AAPL");
    expect(within(record).getByTestId("session-unreadable")).toHaveTextContent("The record of 2026-12-09 can't be read: missing");
    expect(record).toHaveTextContent("Orders placed (1)Buy 120 AAPL, at the open, submitted");
    expect(paper.fetchPaperSession).toHaveBeenCalledWith({ run: `paper:${deployment().deployment_id}`, from: "2026-12-11", to: "2026-12-11" });
  });

  it("says a session's record can't be opened yet while runFacts doesn't serve it, and drops the link", async () => {
    jest.mocked(paper.fetchPaperSession).mockRejectedValue(new Error("not_found"));
    renderPanel({
      deployments: [deployment({ paper_record: "available", alerts: [], skipped_sessions: [],
        sessions: [{ session: "2026-12-11", skipped: false, reason: null, record: { run: "paper:x", from: "2026-12-11", to: "2026-12-11" } }] })],
    });
    const line = await screen.findByTestId("session-line");
    fireEvent.click(within(line).getByRole("button", { name: "Stocks chosen and orders" }));
    expect(await within(line).findByText("This session's record can't be opened yet.")).toBeTruthy();
    expect(within(line).queryByRole("button")).toBeNull();
  });

  it("shows the server's refusal sentence", async () => {
    jest.mocked(paper.requestDeployment).mockResolvedValue({ ok: false, code: "deployment_limit", message: "At most 2 paper deployments run at once. Stop one first." });
    renderPanel();
    await stateAccount();
    fireEvent.click(screen.getByRole("button", { name: "Deploy to paper" }));
    fireEvent.click(screen.getByRole("button", { name: "Start on paper" }));
    expect(await screen.findByTestId("deploy-outcome")).toHaveTextContent("At most 2 paper deployments run at once. Stop one first.");
  });

  it("selects the deployment named in the address, as Monitor's rows link it", async () => {
    window.history.pushState({}, "", "/en/deploy?deployment=dep-second");
    try {
      renderPanel({ deployments: [deployment(), deployment({ deployment_id: "dep-second", open_positions: 7 })] });
      const monitor = await screen.findByTestId("deployment-monitor");
      await waitFor(() => expect(within(monitor).getByTestId("open-positions")).toHaveTextContent("7"));
    } finally {
      window.history.pushState({}, "", "/");
    }
  });
});

describe("Deploy's lists in the shared states (#1000 step 6)", () => {
  const TIMEOUT = new ApiError("Gateway Timeout", 504, null);
  const FAILED = (what: string) => new RegExp(`^Couldn't load ${what}\\. The server took too long to answer\\.Try again$`);

  it("a failed list of finished runs says so with Try again, never No completed runs", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockRejectedValueOnce(TIMEOUT);
    renderPanel();
    await screen.findByText(/^Couldn't load the finished runs\./);
    const failed = screen.getByTestId("deploy-runs-state");
    expect(failed).toHaveTextContent(FAILED("the finished runs"));
    expect(screen.queryByText(/No completed runs/)).toBeNull();
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("deploy-selected-run")).toBeInTheDocument();
  });

  it("says it is loading the finished runs, and with none, says to run a backtest first", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockReturnValueOnce(new Promise(() => undefined));
    renderPanel();
    expect(await screen.findByTestId("deploy-runs-state")).toHaveTextContent(/^Loading the finished runs…$/);
  });

  it("with no finished runs, says to run a backtest first", async () => {
    jest.mocked(backtests.fetchBacktestRuns).mockResolvedValueOnce([]);
    renderPanel();
    await screen.findByText(/^No finished runs yet\./);
    expect(screen.getByTestId("deploy-runs-state")).toHaveTextContent(/^No finished runs yet\. Run a backtest from a strategy first\.$/);
  });

  it("a failed list of deployments says so with Try again", async () => {
    renderPanel({ deploymentsAnswer: () => Promise.reject(TIMEOUT) });
    await screen.findByText(/^Couldn't load your paper deployments\./);
    expect(screen.getByTestId("deployments-state")).toHaveTextContent(FAILED("your paper deployments"));
  });

  it("says it is loading your paper deployments", async () => {
    renderPanel({ deploymentsAnswer: () => new Promise(() => undefined) });
    expect(await screen.findByTestId("deployments-state")).toHaveTextContent(/^Loading your paper deployments…$/);
  });

  it("a failed refetch keeps the runs and what was stated on screen (Architect on 7e58d8fc)", async () => {
    const client = renderPanel();
    expect(await screen.findByTestId("deploy-selected-run")).toBeInTheDocument();
    await stateAccount("25000", "Margin");
    jest.mocked(backtests.fetchBacktestRuns).mockRejectedValue(TIMEOUT);
    await act(async () => {
      await client.refetchQueries({ queryKey: ["backtest-runs", "deploy"] });
    });
    // React Query tells the page on a zero-length timer: let it draw the failed refetch.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(client.getQueryState(["backtest-runs", "deploy"])?.status).toBe("error");
    expect(within(screen.getByTestId("deploy-runs")).getByText("RS leaders")).toBeInTheDocument();
    expect(cashField()).toHaveValue("25000");
    expect(typeField()).toHaveTextContent(/^Margin$/);
    expect(screen.queryByTestId("deploy-runs-state")).toBeNull();
  });
});


describe("Deploy's run rows never cut off a measure (#1003 step 2)", () => {
  it("puts the three measures first, each whole, then the schedule and time", async () => {
    renderPanel({ run: { ...RUN, schedule: AT_OPEN, run_timestamp: "2026-12-10T22:58:00+00:00" } });
    const list = await screen.findByTestId("deploy-runs");
    const measures = await within(list).findAllByTestId("deploy-run-measure");
    expect(measures.map((m) => m.textContent)).toEqual(["Total return +12.0%", "Sharpe 1.10", "Max drawdown 8.0%"]);
    const after = within(list).getByTestId("deploy-run-after");
    // The time first, on a line of its own: it alone tells same-named runs apart (designer on c2b3f1a7).
    expect(after).toHaveTextContent(/^ran (10|11) Dec 2026, \d\d:58 · Trade at the open$/);
    expect(after).toHaveClass("basis-full");
    expect(measures[2]!.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
