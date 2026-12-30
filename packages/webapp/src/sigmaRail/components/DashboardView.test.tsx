import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import * as accountsApi from "../api/accounts";
import type { Account } from "../dashboard/accountBook";
import { ALPHA, BETA, GAMMA } from "../dashboard/accounts.fixture";
import runnerAlerts from "../api/runnerAlerts.fixture.json";
import { ApiError } from "../api/httpErrors";
import { setAccountsView } from "../dashboard/accountsView";
import { setPrivate } from "../lib/privacy";
import { DashboardView } from "./DashboardView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
}));

jest.mock("../api/accounts");

const STORED: accountsApi.StoredAccounts = {
  refusal: null,
  snapshot_at: "2026-12-29T19:45:02",
  priced_on: "2026-12-28",
  // Beta's one holding was bought for 1,000 and rose 2.0% on its last session.
  accounts: [ALPHA, { ...BETA, holdings: [{ ...BETA.holdings[0], cost: 1000, ret_1d: 0.02 }] }, GAMMA],
};
const SYNCED = "Last synced 29 Dec 2026, 19:45. Holdings are valued at the close on 28 Dec 2026.";
const unknownHolding = { price_source: null, price_date: null, ret_1d: null, cost: null };
/** 1,100 after 1,000, with the last session's deposits not known; one holding has no symbol and two have no value. */
const EPSILON: Account = {
  account_id: "e",
  name: "Epsilon",
  institution_name: "South",
  paper: false,
  cash_outside_holdings: null,
  sessions: [
    { date: "2026-12-01", total_equity: 1000, net_deposits: 0, spy_close: 100, supported: true },
    { date: "2026-12-02", total_equity: 1100, net_deposits: null, spy_close: 110, supported: true },
  ],
  holdings: [
    { ...unknownHolding, symbol: "DDD", value: 500, cost: 400, price_source: "closeunadj", price_date: "2026-12-02", ret_1d: 0.02 },
    { ...unknownHolding, symbol: null, value: null },
    { ...unknownHolding, symbol: "OPT", value: null },
  ],
};
const serveAccounts = (stored: accountsApi.StoredAccounts) => jest.mocked(accountsApi.fetchAccounts).mockImplementation(async () => stored);
beforeEach(() => {
  jest.mocked(accountsApi.fetchAccounts).mockClear();
  serveAccounts(STORED);
});

let lastClient: QueryClient;
// The backtest jobs the server lists, or the failure it answers with.
// The name the finished run gives the strategy.
let title = "RS leaders";
let jobs: unknown[] | (() => Promise<never>) = [];
// How many of all the account's jobs the server says finished today; null when it gives no count.
let finished: number | null = 0;
afterEach(() => {
  jobs = [];
  finished = 0;
  title = "RS leaders";
});
// Where the page is, and the router's own navigate for Back.
let address = "";
let go: NavigateFunction;
function Where() {
  const location = useLocation();
  address = `${location.pathname}${location.search}`;
  go = useNavigate();
  return null;
}

function renderMonitor(
  deployments: unknown[] | (() => Promise<never>),
  onModeChange = jest.fn(),
  detail?: unknown,
  at = "/dashboard",
) {
  if (typeof deployments === "function") jest.mocked(paper.fetchPaperDeployments).mockImplementation(deployments);
  else jest.mocked(paper.fetchPaperDeployments).mockResolvedValue(deployments as never);
  // The single deployment's record: the one given, else the list's own row.
  jest.mocked(paper.fetchPaperDeployment).mockImplementation((async (id: string) =>
    (typeof detail === "function" ? (detail as () => unknown)() : detail) ?? (Array.isArray(deployments) ? deployments : []).find((d) => (d as { deployment_id: string }).deployment_id === id) ?? RUNNING) as never);
  jest.mocked(backtests.fetchBacktestJobsAndFinished).mockImplementation((async () => (typeof jobs === "function" ? jobs() : { jobs, finishedSince: finished })) as never);
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([{ run_id: "r1", ir_id: "s1", spec_title: title, status: "done" } as never]);
  if (!jest.mocked(backtests.fetchBacktestSpecDetail).getMockImplementation()) jest.mocked(backtests.fetchBacktestSpecDetail).mockResolvedValue({ spec: {}, title: "RS leaders", ir_content_hash: "another" } as never);
  if (!jest.mocked(live.fetchPromotionGate).getMockImplementation()) jest.mocked(live.fetchPromotionGate).mockResolvedValue({ ok: true } as never);
  lastClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter initialEntries={[at]}>
      <QueryClientProvider client={lastClient}>
        <Where />
        <DashboardView asOf="2026-12-23" onModeChange={onModeChange} />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  return onModeChange;
}

const RUNNING = {
  deployment_id: "dep-1", ir_id: "s1", approval_run_id: "r1", status: "registered",
  requested_action: "start", requested_at: new Date(Date.now() - 120_000).toISOString(),
  runner_status: "running", container_name: "sigmarail-live-dep1", heartbeat_at: new Date().toISOString(),
  created_at: null, stopped_at: null, strategy_content_hash: "abcdef0123456789", holds_slot: true,
};

const running = RUNNING;
afterEach(() => setPrivate(false));

/** The Accounts page, which reads no deployment. */
function renderAccounts(at = "/accounts") {
  jest.mocked(paper.fetchPaperDeployments).mockReset();
  jest.mocked(paper.fetchPaperDeployment).mockReset();
  render(
    <MemoryRouter initialEntries={[at]}>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Where />
        <DashboardView asOf="2026-12-23" onModeChange={jest.fn()} page="accounts" />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}
const cellsOf = (row: Element) => [...row.querySelectorAll("td")].map((cell) => cell.textContent);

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
    // "Open Deploy" is gone, and the page no longer announces its own tab (issue 1654).
    expect(screen.queryByRole("button", { name: "Open Deploy" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Dashboard" })).toBeNull();
    jest.mocked(live.fetchPromotionGate).mockReset();
  });

  it("with nothing deployed and no backtest, the page is two lines: no table, no example and the way to Deploy", async () => {
    const onModeChange = renderMonitor([]);
    const deployed = await screen.findByTestId("dashboard-deployments-part");
    // The title, the "?" that explains it, the sentence and the button.
    await waitFor(() => expect(deployed.textContent).toBe("Deployed strategies?No strategy is deployed.Go to Deploy"));
    await waitFor(() => expect(screen.getByTestId("dashboard-backtests").textContent).toBe("BacktestsNo backtest is running or waiting.Runs"));
    expect(screen.queryByRole("table")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Example|Not available yet/);
    expect(document.querySelector('[data-testid^="example"]')).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Go to Deploy" }));
    expect(onModeChange).toHaveBeenCalledWith("deploy");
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
    expect(list).toHaveTextContent("· last heard from just now");
    expect(list.textContent).not.toMatch(/sigmarail-live|registered/);
  });
});

const SECOND = { ...running, deployment_id: "dep-2", runner_status: "stopped", holds_slot: false, ended: true };
const alert = (kind: string, message = "") => ({ at: new Date().toISOString(), source: "runner", kind, message, ticker: null, session: null });
const openRow = async (name = "RS leaders") => fireEvent.click((await screen.findAllByRole("button", { name: new RegExp(name) }))[0]);

const cellsIn = (testId: string, n = 0) => cellsOf(within(screen.getByTestId(testId)).getAllByRole("row")[n + 1]).slice(1);
const headersIn = (testId: string) => within(screen.getByTestId(testId)).getAllByRole("columnheader").map((header) => header.textContent);
const STARTED = { ...running, created_at: new Date(2026, 11, 1, 10, 0).toISOString(), starting_cash: 25000 };

describe("Dashboard: deployed strategies, one row each (issue 1654)", () => {
  it("a row has the stored facts in the agreed columns, and no column for a figure that is not stored", async () => {
    // A data correction needs a person; an order that never filled does not.
    renderMonitor([STARTED], jest.fn(), { ...STARTED, alerts: [alert("correction"), alert("never_filled")], sessions: [{ session: "2026-12-22" }, { session: "2026-12-21" }], open_positions: 3, next_session: "2026-12-23" });
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "$25,000", "22 Dec 2026", "3", "2, 1 needs you"]));
    // "Starting cash" carries its "?" before its name.
    expect(headersIn("dashboard-deployments")).toEqual(["Strategy", "Started", "?Starting cash", "Last session", "Positions", "Alerts"]);
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
    expect(screen.queryByTestId("deployment-facts")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Not available yet|Example|%/);
  });

  it("the Alerts cell counts the alerts the opened view lists, and a skipped last session says so", async () => {
    // The session was skipped and its alert asks nothing of the person: the list still counts it.
    const skipped = { ...alert("session_skipped", "session 2026-12-22 skipped, capture/2026-12-21.json is missing; not tried again today"), session: "2026-12-22" };
    renderMonitor([STARTED], jest.fn(), { ...STARTED, paper_record: "available", alerts: [skipped], sessions: [{ session: "2026-12-22", skipped: true, reason: "capture/2026-12-21.json is missing", record: null }], open_positions: 0 });
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "$25,000", "22 Dec 2026, skipped", "0", "1, nothing to do"]));
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    await openRow();
    await waitFor(() => expect(screen.getAllByTestId("deployment-alert")).toHaveLength(1));
    // The alert and the session's line say the same sentence.
    expect(screen.getByTestId("deployment-alert")).toHaveTextContent("22 Dec 2026 was skipped: that day's members file was missing.");
    expect(screen.getByTestId("session-line").textContent).toBe("22 Dec 2026 was skipped: that day's members file was missing.");
    // It holds no position, so its holdings are known.
    expect(screen.getByTestId("dashboard-holdings").textContent).toBe("HoldingsThis strategy holds nothing.");
  });

  it("what is not stored reads Unknown, and a record with no session says there is none yet", async () => {
    // Nothing stated at the start, and a record that couldn't be read.
    renderMonitor([running], jest.fn(), { ...running, paper_record: "unavailable", alerts: [], sessions: [], open_positions: null });
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["Unknown", "Unknown", "Unknown", "Unknown", "Unknown"]));
    cleanup();
    // A record that was read: no session yet, no position and no alert.
    renderMonitor([running], jest.fn(), { ...running, paper_record: "available", alerts: [], sessions: [], open_positions: 0 });
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["Unknown", "Unknown", "No session yet", "0", "None"]));
  });

  it("a row opens that deployment's detail, which says what is not available, and the way back returns to the list", async () => {
    renderMonitor([running]);
    await openRow();
    // The page's heading names the strategy; the card under it has no heading of its own.
    const card = await screen.findByTestId("dashboard-selected");
    expect(screen.getByTestId("opened-heading").textContent).toBe("RS leaders");
    expect(card.textContent).not.toMatch(/RS leaders/);
    expect(screen.getByTestId("dashboard-account").textContent).toBe("Return against SPYThis strategy's value over time is not available yet.");
    expect(screen.getByTestId("dashboard-holdings").textContent).toBe("HoldingsThis strategy's holdings are not available yet.");
    expect(screen.getByTestId("dashboard-orders").textContent).toBe("Orders for the next sessionThe next session's orders are not available yet.");
    expect(screen.getByTestId("dashboard-rules")).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-deployments")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All deployments" }));
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
  });

  it("a press anywhere on the row opens it, once", async () => {
    renderMonitor([running], jest.fn(), { ...running, sessions: [{ session: "2026-12-22" }] });
    fireEvent.click(await screen.findByText("22 Dec 2026"));
    expect(await screen.findByTestId("dashboard-selected")).toBeInTheDocument();
    expect(address).toBe("/dashboard?deployment=dep-1");
    // One entry in the history: Back is the list, not the same deployment again.
    act(() => void go(-1));
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    cleanup();
    renderMonitor([running]);
    await openRow();
    await screen.findByTestId("dashboard-selected");
    act(() => void go(-1));
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
  });

  it("a stopped deployment sits under the running ones, quieter, with the day it stopped", async () => {
    const stoppedRow = { ...SECOND, created_at: STARTED.created_at, stopped_at: new Date(2026, 11, 20, 10, 0).toISOString() };
    renderMonitor([stoppedRow, running]);
    expect(within(await screen.findByTestId("dashboard-deployments")).getAllByRole("button", { name: /RS leaders/ })).toHaveLength(1);
    const stopped = screen.getByTestId("dashboard-stopped");
    expect(within(stopped).getAllByRole("button", { name: /RS leaders/ })).toHaveLength(1);
    expect(within(stopped).getByRole("heading").textContent).toBe("Stopped");
    expect(headersIn("dashboard-stopped")).toEqual(["Strategy", "Stopped", "?Starting cash", "Last session", "Positions", "Alerts"]);
    await waitFor(() => expect(cellsIn("dashboard-stopped")).toEqual(["20 Dec 2026", "Unknown", "No session yet", "Unknown", "None"]));
    expect(stopped.className).toMatch(/opacity-70/);
    expect(screen.getByTestId("dashboard-deployments-part").className).not.toMatch(/opacity/);
    // Running first, whatever order the server lists them in.
    expect(screen.getByTestId("dashboard-deployments-part").compareDocumentPosition(stopped) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("with stopped strategies only, it says none is running", async () => {
    renderMonitor([SECOND]);
    await screen.findByTestId("dashboard-stopped");
    expect(screen.getByTestId("dashboard-deployments-part").textContent).toBe("Deployed strategies?No strategy is running.");
    expect(screen.queryByRole("button", { name: "Go to Deploy" })).toBeNull();
  });

  it("while a row's record is read it says so, with its cells empty", async () => {
    renderMonitor([STARTED], jest.fn(), () => new Promise(() => undefined));
    expect((await screen.findByTestId("deployment-facts")).textContent).toBe("Checking its sessions and alerts…");
    expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "$25,000", "", "", ""]);
  });

  it("a row whose record can't be read says so and how to try again, and its facts read Unknown", async () => {
    renderMonitor([STARTED], jest.fn(), () => Promise.reject(new ApiError("Gateway Timeout", 504, null)));
    const facts = await screen.findByTestId("deployment-facts");
    await waitFor(() => expect(facts.textContent).toBe("Its sessions and alerts couldn't be loaded. Reload the page to try again."));
    expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "$25,000", "Unknown", "Unknown", "Unknown"]);
  });

  it("a long name is shown whole on the row: it wraps in its column, and is never cut short", async () => {
    const long = "A strategy whose name runs to sixty characters, written out.";
    expect(long).toHaveLength(60);
    title = long;
    renderMonitor([running]);
    const name = await screen.findByText(long);
    expect(name).toHaveAttribute("title", long);
    expect(name.className.split(" ")).toEqual(expect.arrayContaining(["whitespace-normal", "break-words"]));
    expect(name.className.split(" ")).not.toContain("truncate");
    // No width is measured here, so the column keeps its fixed width and the name wraps in it.
    expect(name.closest("[data-open-key]")!.className).toBe("w-36 min-w-0 font-sans sm:w-64");
  });

  it("names a strategy by the title its deployment serves, with no finished run to match it through", async () => {
    renderMonitor([{ ...running, ir_id: "no-finished-run", strategy_title: "Quality at a discount" }, { ...running, deployment_id: "dep-untitled", ir_id: "no-finished-run", strategy_title: null }]);
    const list = await screen.findByTestId("dashboard-deployments");
    expect(within(list).getByText("Quality at a discount")).toHaveAttribute("title", "Quality at a discount");
    expect(within(list).getAllByText("Strategy not recorded")).toHaveLength(1);
  });

  it("has nothing of Market: no session strip, no market reading and no way to Market", async () => {
    renderMonitor([running]);
    await openRow();
    await screen.findByTestId("dashboard-selected");
    expect(screen.queryByTestId("deployment-strip")).toBeNull();
    expect(screen.queryByRole("button", { name: /Market/ })).toBeNull();
    expect(screen.queryByLabelText(/session/i)).toBeNull();
  });

  it("says why when the saved strategy is no longer the deployed version", async () => {
    renderMonitor([running]);
    await openRow();
    expect(await screen.findByTestId("dashboard-rules")).toHaveTextContent("The strategy has been saved again since this deployment started, so Studio can't tell which measures its rules read.");
  });
});

describe("Dashboard: needs you (issue 1654)", () => {
  it("reads a running strategy's record again every 2.5 seconds, so a new alert shows on an open page", async () => {
    let alerts: unknown[] = [];
    renderMonitor([running], jest.fn(), () => ({ ...running, alerts }));
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments").at(-1)).toBe("None"));
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    alerts = [alert("gave_up")];
    await screen.findByTestId("dashboard-needs-you", undefined, { timeout: 4000 });
    expect(cellsIn("dashboard-deployments").at(-1)).toBe("1 needs you");
  });

  it("lists the alerts that need a person across the deployments, and opens the deployment", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction"), alert("never_filled")] });
    // The line that says it is checking becomes the list once the alerts are read.
    const needs = (await screen.findByText(/A data correction/)).closest<HTMLElement>('[data-testid="dashboard-needs-you"]')!;
    expect(within(needs).getAllByRole("listitem")).toHaveLength(1);
    expect(needs).toHaveTextContent("RS leaders: A data correction: a table was loaded again after a day's members file was written.");
    fireEvent.click(within(needs).getByRole("button", { name: "Open" }));
    expect(await screen.findByTestId("dashboard-selected")).toBeInTheDocument();
  });

  it("is not drawn when no alert needs the person", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("never_filled")] });
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")[4]).toBe("1, nothing to do"));
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Needs you|No alert needs you|Checking your deployments/);
  });
});

describe("Dashboard: the deployed strategies and no account (issue 1659)", () => {
  const ACCOUNT_PARTS = ["accounts", "total", "accounts-table", "account-row", "accounts-synced", "accounts-added", "accounts-loading", "accounts-none", "account-holdings"];

  it("with no deployment there is no example and no account, total or sync line on the page", async () => {
    renderMonitor([]);
    await screen.findByText("No strategy is deployed.");
    for (const part of ACCOUNT_PARTS) expect(screen.queryByTestId(part)).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Alpha|Beta|Gamma|All accounts|Last synced|Example/);
    expect(accountsApi.fetchAccounts).toHaveBeenCalledTimes(0);
  });

  it("with a deployment running it lists the deployments only, and never reads the accounts", async () => {
    renderMonitor([running, SECOND]);
    await screen.findByTestId("dashboard-deployments");
    await screen.findByTestId("dashboard-stopped");
    // The running strategies, the stopped ones, then the backtests: the whole page, in that order.
    const headings = () => [...document.querySelectorAll("h2, h3")].map((heading) => heading.textContent);
    await waitFor(() => expect(headings()).toEqual(["Deployed strategies", "Stopped", "Backtests"]));
    cleanup();
    // What needs the person comes first, and only when something does.
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction")] });
    await waitFor(() => expect(headings()).toEqual(["Needs you", "Deployed strategies", "Backtests"]));
    for (const part of ACCOUNT_PARTS) expect(screen.queryByTestId(part)).toBeNull();
    expect(document.body.textContent).not.toMatch(/Alpha|Beta|Gamma|All accounts|Last synced|\$\d/);
    expect(accountsApi.fetchAccounts).toHaveBeenCalledTimes(0);
  });

  it("an account named in the address opens nothing on the Dashboard", async () => {
    renderMonitor([running], jest.fn(), undefined, "/dashboard?account=b");
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByTestId("account-holdings")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Beta" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^All / })).toBeNull();
    expect(accountsApi.fetchAccounts).toHaveBeenCalledTimes(0);
  });

  it("says that every deployed strategy trades on paper, and what the starting cash is", async () => {
    renderMonitor([running]);
    await screen.findByTestId("dashboard-deployments");
    const part = screen.getByTestId("dashboard-deployments-part");
    fireEvent.click(within(part).getByRole("button", { name: "About Deployed strategies" }));
    expect(screen.getByTestId("about-text").textContent).toBe("Every deployed strategy trades on paper, with no real money.");
    fireEvent.click(within(part).getByRole("button", { name: "About Deployed strategies" }));
    fireEvent.click(within(part).getByRole("button", { name: "About Starting cash" }));
    expect(screen.getByTestId("about-text").textContent).toBe("The cash stated when the strategy was deployed, not what it holds now.");
    // The "?" is not the row: nothing opened.
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
  });
});

const at = (hour: number, minute = 0) => new Date(2026, 11, 29, hour, minute).toISOString();
const job = (id: string, more: Record<string, unknown>) => ({ job_id: id, run_id: `run-${id}`, ir_id: "s1", strategy_title: "RS leaders", start_date: "2025-12-04", end_date: "2026-12-04", submitted_at: at(9), started_at: null, completed_at: null, progress_pct: null, estimated_remaining_seconds: null, ...more });
// The part is a line until a run is listed, then a card: read it once its table is drawn.
const backtestsTable = async () => (await screen.findByText("Time left")).closest<HTMLElement>('[data-testid="dashboard-backtests"]')!;
const SIMULATING = job("a", { status: "running", started_at: at(10, 5), submitted_at: at(10), phase: { code: "simulating", title: "Simulating" }, sessions: { date: "2026-03-14", done: 70, total: 280 }, estimated_remaining_seconds: 230 });

describe("Dashboard: backtests that are running or waiting (issue 1654)", () => {
  it("lists the running run, then the waiting ones oldest first, with where each is; a finished run is one line", async () => {
    jobs = [job("late", { status: "pending", submitted_at: at(11), ir_id: "unsaved", strategy_title: null }), SIMULATING, job("early", { status: "pending", submitted_at: at(9, 30) }), job("done", { status: "done", completed_at: new Date().toISOString() }), job("old", { status: "done", completed_at: "2026-11-02T10:00:00Z" }), job("bad", { status: "failed", completed_at: new Date().toISOString() })];
    finished = 1;
    renderMonitor([]);
    const part = await backtestsTable();
    expect(headersIn("dashboard-backtests")).toEqual(["Strategy", "Status", "Progress", "Period", "Started", "Time left"]);
    const rows = within(part).getAllByRole("row").slice(1).map(cellsOf);
    expect(rows).toEqual([
      // 230 seconds is 3.8 minutes.
      ["RS leaders", "Running", "Simulating 2026-03-14, session 70 of 280", "4 Dec 2025 → 4 Dec 2026", "29 Dec 2026, 10:05", "about 4 min"],
      // A queued run has not started: no time and no estimate is given for it.
      ["RS leaders", "Queued", "Waiting to start", "4 Dec 2025 → 4 Dec 2026", "Not started", "Not started"],
      ["Strategy not recorded", "Queued", "Waiting to start", "4 Dec 2025 → 4 Dec 2026", "Not started", "Not started"],
    ]);
    // 70 of 280 sessions: a quarter of the bar. A waiting run has no bar.
    const bars = within(part).getAllByRole("progressbar");
    expect(bars).toHaveLength(1);
    expect(bars[0]).toHaveAttribute("aria-valuenow", "25");
    expect(within(part).getByTestId("backtests-finished-today").textContent).toBe("1 finished today");
    expect(within(part).getByTestId("backtests-finished-today")).toHaveAttribute("href", "/en/backtests");
    expect(within(part).queryByRole("button")).toBeNull();
  });

  it("a row opens its run on Runs, by its name or anywhere on the row", async () => {
    jobs = [SIMULATING];
    renderMonitor([]);
    const name = within(await backtestsTable()).getByRole("link", { name: "RS leaders" });
    expect(name).toHaveAttribute("href", "/en/backtests/run-a/overview");
    expect(name).toHaveAttribute("title", "RS leaders");
    fireEvent.click(screen.getByText("about 4 min"));
    expect(address).toBe("/en/backtests/run-a/overview");
  });

  it("with none running or waiting it says so, with the way to Runs and what finished today", async () => {
    jobs = [job("done", { status: "done", completed_at: new Date().toISOString() }), job("done2", { status: "done", completed_at: new Date().toISOString() })];
    finished = 2;
    renderMonitor([]);
    const part = await screen.findByTestId("dashboard-backtests");
    await waitFor(() => expect(part.textContent).toBe("BacktestsNo backtest is running or waiting.Runs2 finished today"));
    expect(within(part).getByRole("link", { name: "Runs" })).toHaveAttribute("href", "/en/backtests");
    fireEvent.click(within(part).getByRole("link", { name: "Runs" }));
    expect(address).toBe("/en/backtests");
  });

  it("says the server's count of what finished today, for an account with more jobs than the page lists", async () => {
    // A full page of 50 newer jobs, none of them today's two finished runs: the count is the server's, over every job.
    jobs = Array.from({ length: 50 }, (_, i) => job(`failed-${i}`, { status: "failed", completed_at: new Date().toISOString() }));
    finished = 2;
    renderMonitor([]);
    expect(await screen.findByTestId("backtests-finished-today")).toHaveTextContent(/^2 finished today$/);
    expect(screen.getByTestId("dashboard-backtests").textContent).toBe("BacktestsNo backtest is running or waiting.Runs2 finished today");
    // Asked for from the start of the viewer's day, so the server counts the day the person is in.
    const now = new Date();
    expect(jest.mocked(backtests.fetchBacktestJobsAndFinished)).toHaveBeenLastCalledWith(50, new Date(now.getFullYear(), now.getMonth(), now.getDate()));
  });

  it("says no count when the server gives none, and none when nothing finished today", async () => {
    jobs = [job("done", { status: "done", completed_at: new Date().toISOString() })];
    finished = null;
    renderMonitor([]);
    await screen.findByText("No backtest is running or waiting.");
    expect(screen.getByTestId("dashboard-backtests").textContent).toBe("BacktestsNo backtest is running or waiting.Runs");
    cleanup();
    finished = 0;
    renderMonitor([]);
    await screen.findByText("No backtest is running or waiting.");
    expect(screen.queryByTestId("backtests-finished-today")).toBeNull();
  });

  it("names a backtest's strategy by the title its job serves alone: a strategy the person can't use has no name here", async () => {
    // "s1" has a finished run titled "RS leaders" in the runs list; a job served no title is not named through it.
    jobs = [{ ...SIMULATING, strategy_title: "Quality at a discount" }, job("waiting", { status: "pending", submitted_at: at(9), ir_id: "no-finished-run", strategy_title: "Low volatility" }), job("not-mine", { status: "pending", submitted_at: at(9, 30), ir_id: "s1", strategy_title: null })];
    renderMonitor([]);
    const part = await backtestsTable();
    expect(within(part).getAllByRole("link").map((link) => link.textContent)).toEqual(["Quality at a discount", "Low volatility", "Strategy not recorded"]);
  });

  it("asks for the jobs again every 2.5 seconds while one is live, so its row moves and leaves when it finishes", async () => {
    jobs = [SIMULATING];
    renderMonitor([]);
    const part = await backtestsTable();
    expect(within(part).getByText("Simulating 2026-03-14, session 70 of 280")).toBeInTheDocument();
    jobs = [{ ...SIMULATING, sessions: { date: "2026-09-01", done: 210, total: 280 } }];
    await within(part).findByText("Simulating 2026-09-01, session 210 of 280", undefined, { timeout: 4000 });
    expect(within(part).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "75");
    jobs = [{ ...SIMULATING, status: "done", completed_at: new Date().toISOString() }];
    finished = 1;
    await screen.findByText("No backtest is running or waiting.", undefined, { timeout: 4000 });
    expect(screen.getByTestId("dashboard-backtests").textContent).toBe("BacktestsNo backtest is running or waiting.Runs1 finished today");
    expect(screen.queryByRole("table")).toBeNull();
  }, 12000);

  it("when the backtests can't be loaded it says so with Try again, and the deployed strategies stay", async () => {
    let calls = 0;
    jobs = () => (++calls === 1 ? Promise.reject(new ApiError("Gateway Timeout", 504, null)) : (Promise.resolve({ jobs: [SIMULATING], finishedSince: 0 }) as Promise<never>));
    renderMonitor([running]);
    await screen.findByText(/^Couldn't load your backtests\./);
    const failed = screen.getByTestId("dashboard-backtests-state");
    expect(failed).toHaveTextContent(/^Couldn't load your backtests\. The server took too long to answer\.Try again$/);
    expect(screen.getByTestId("dashboard-deployments")).toHaveTextContent("RS leaders");
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await backtestsTable()).toHaveTextContent("RS leaders");
  });

  it("when the deployed strategies can't be loaded, the backtests stay", async () => {
    jobs = [SIMULATING];
    renderMonitor(() => Promise.reject(new ApiError("Gateway Timeout", 504, null)));
    await screen.findByText(/^Couldn't load your deployed strategies\./);
    expect(screen.getByTestId("dashboard-deployments-state")).toHaveTextContent(/^Couldn't load your deployed strategies\. The server took too long to answer\.Try again$/);
    expect(await backtestsTable()).toHaveTextContent("RS leaders");
  });
});

describe("the Accounts page: the stored accounts and their holdings, and no deployment (issue 1659)", () => {
  afterEach(() => act(() => setAccountsView({ search: "", sort: { field: "total", direction: "desc" } })));

  it("lists the stored accounts and when they were synced, with no deployment, alert, total or example", async () => {
    renderAccounts();
    const accounts = await screen.findByTestId("accounts");
    expect(within(accounts).getByTestId("accounts-count").textContent).toBe("");
    // 2,100, then 1,000, then the paper account's 450.
    expect(within(accounts).getAllByTestId("account-row").map((row) => cellsOf(row).slice(0, 2))).toEqual([["BetaSouth", "$2,100"], ["AlphaNorth", "$1,000"], ["GammaPaper", "$450"]]);
    expect(within(accounts).getAllByRole("button", { name: /^Sort by / }).map((button) => button.getAttribute("aria-label"))).toEqual(["Account", "Total", "Holdings", "Invested", "Last session", "Return", "SPY"].map((label) => `Sort by ${label}`));
    expect(within(accounts).getByTestId("accounts-synced").textContent).toBe(SYNCED);
    for (const part of ["total", "account-part-row", "example-paper", "example-stopped", "example-label", "paper-example-lead", "dashboard-deployments-part", "dashboard-deployments", "dashboard-stopped", "dashboard-needs-you", "paper-closed", "paper-checking"]) {
      expect(screen.queryByTestId(part)).toBeNull();
    }
    expect(document.body.textContent).not.toMatch(/deployment|strateg|Example|Held by|Needs you/i);
    // The page reads the accounts and nothing of a deployment.
    expect(paper.fetchPaperDeployments).toHaveBeenCalledTimes(0);
    expect(paper.fetchPaperDeployment).toHaveBeenCalledTimes(0);
  });

  it("a row opens the account's view, and Back returns to the page with the search and the sort as they were", async () => {
    renderAccounts();
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "ccc" } });
    fireEvent.click(screen.getByRole("button", { name: "Sort by Last session" }));
    expect(screen.getByTestId("accounts-count").textContent).toBe("1 of 3 accounts");
    fireEvent.click(screen.getByRole("button", { name: "Beta" }));
    expect(address).toBe("/accounts?account=b");
    expect(await screen.findByRole("heading", { name: "Beta" })).toBeInTheDocument();
    act(() => go(-1));
    expect(await screen.findByRole("searchbox")).toHaveValue("ccc");
    expect(address).toBe("/accounts");
    expect(screen.getByTestId("accounts-count").textContent).toBe("1 of 3 accounts");
    expect(screen.getByRole("button", { name: "Sort by Last session" }).closest("th")).toHaveAttribute("aria-sort", "descending");
  });

  it("the way back is named for the accounts, and returns to them", async () => {
    renderAccounts();
    fireEvent.click(await screen.findByRole("button", { name: "Beta" }));
    await screen.findByTestId("account-holdings");
    expect(screen.queryByTestId("accounts")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All accounts" }));
    expect(await screen.findByTestId("accounts")).toBeInTheDocument();
    expect(address).toBe("/accounts");
  });

  it("an account opens all its holdings with the figures that are stored, and nothing of who holds them", async () => {
    renderAccounts();
    fireEvent.click(await screen.findByRole("button", { name: "Beta" }));
    const holdings = await screen.findByTestId("account-holdings");
    expect(within(holdings).queryByTestId("example-label")).toBeNull();
    expect(within(holdings).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Symbol", "Value", "Share of the account", "Last session, 28 Dec 2026", "Gain since bought"]);
    const link = within(holdings).getByRole("link", { name: "CCC" });
    expect(link.getAttribute("href")).toMatch(/CCC/);
    // 1,050 of 2,100; bought for 1,000, so +5.0%.
    expect(cellsOf(link.closest("tr")!)).toEqual(["CCC", "$1,050", "50.0%", "+2.0%", "+5.0%"]);
    expect(within(holdings).getByTestId("account-cash").textContent).toBe("Cash is $1,050, 50.0% of the account.");
    expect(within(holdings).getByTestId("account-synced").textContent).toBe(SYNCED);
    expect(holdings.textContent).not.toMatch(/buy|sell|deployment|held by|by hand/i);
  });

  it("a holding with no symbol or no value reads Unknown, with no link and no 0", async () => {
    serveAccounts({ ...STORED, accounts: [EPSILON] });
    renderAccounts();
    fireEvent.click(await screen.findByRole("button", { name: "Epsilon" }));
    const holdings = await screen.findByTestId("account-holdings");
    const rows = [...holdings.querySelectorAll("tbody tr")].map(cellsOf);
    // 500 of 1,100 is 45.5%; bought for 400, so +25.0%.
    expect(rows).toEqual([
      ["DDD", "$500", "45.5%", "+2.0%", "+25.0%"],
      ["Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown", "Unknown"],
    ]);
    expect(within(holdings).getAllByRole("link").map((link) => link.textContent)).toEqual(["DDD", "OPT"]);
    expect(within(holdings).getByTestId("account-cash").textContent).toBe("Cash is unknown.");
  });

  it("an account named in the address waits for the accounts, then opens; a name not stored, or a deployment, opens nothing", async () => {
    renderAccounts("/accounts?account=b");
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(await screen.findByRole("heading", { name: "Beta" })).toBeInTheDocument();
    for (const at of ["/accounts?account=example-brokerage", "/accounts?deployment=dep-1", "/accounts?deployment=example-breakout"]) {
      cleanup();
      renderAccounts(at);
      expect(await screen.findByTestId("accounts")).toBeInTheDocument();
      expect(screen.queryByTestId("account-holdings")).toBeNull();
      expect(screen.queryByTestId("dashboard-selected")).toBeNull();
      expect(screen.queryByRole("button", { name: /^All / })).toBeNull();
    }
  });

  it("the opened account is in the address: Back returns to the list, with the focus on the heading and then on the row", async () => {
    renderAccounts();
    await screen.findByTestId("accounts");
    expect(address).toBe("/accounts");
    fireEvent.click(screen.getByRole("button", { name: "Beta" }));
    expect(address).toBe("/accounts?account=b");
    await waitFor(() => expect(screen.getByRole("heading", { name: "Beta" })).toHaveFocus());
    act(() => void go(-1));
    const accounts = await screen.findByTestId("accounts");
    expect(address).toBe("/accounts");
    await waitFor(() => expect(within(accounts).getByRole("button", { name: "Beta" })).toHaveFocus());
  });

  it("while the accounts load it says so; a failed read says so and a retry reads them", async () => {
    let fail = true;
    jest.mocked(accountsApi.fetchAccounts).mockImplementation(async () => {
      if (fail) throw new Error("no answer");
      return STORED;
    });
    renderAccounts();
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(await screen.findByTestId("accounts-failed")).toHaveTextContent("Your accounts couldn't be loaded.");
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    fail = false;
    fireEvent.click(within(screen.getByTestId("accounts-failed")).getByRole("button", { name: "Try again" }));
    expect(within(await screen.findByTestId("accounts")).getAllByTestId("account-row")).toHaveLength(3);
  });

  it("with no account stored it says so, with no example account", async () => {
    serveAccounts({ ...STORED, accounts: [] });
    renderAccounts();
    expect(await screen.findByTestId("accounts-none")).toHaveTextContent("No account is connected yet.");
    expect(screen.queryByTestId("accounts")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Example/);
  });

  it("a refusal shows the server's sentence and no account", async () => {
    serveAccounts({ refusal: "Only the owner of the workspace that these accounts belong to can see them.", snapshot_at: null, priced_on: null, accounts: [] });
    renderAccounts();
    expect((await screen.findByTestId("accounts-refused")).textContent).toBe("Only the owner of the workspace that these accounts belong to can see them.");
    expect(screen.queryByTestId("accounts")).toBeNull();
  });
});

describe("Dashboard: the designer's findings (issue 1654)", () => {
  it("Needs you is not shown while no deployment exists", async () => {
    renderMonitor([]);
    await screen.findByText("No strategy is deployed.");
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    expect(document.body.textContent).not.toMatch(/needs you|need you/i);
  });

  it("an opened paper deployment says its state on paper, with no account to link to", async () => {
    renderMonitor([running]);
    await openRow();
    const heading = await screen.findByTestId("deployment-heading");
    expect(within(heading).getByRole("heading", { name: "RS leaders" })).toBeInTheDocument();
    expect(heading).toHaveTextContent("Running on paper");
    expect(within(heading).queryByRole("button")).toBeNull();
  });

  it("the opened deployment is in the address: Back returns to the list, with the focus on the heading and then on the row", async () => {
    renderMonitor([running]);
    await screen.findByTestId("dashboard-deployments");
    expect(address).toBe("/dashboard");
    await openRow();
    expect(address).toBe("/dashboard?deployment=dep-1");
    await waitFor(() => expect(screen.getByTestId("opened-heading")).toHaveFocus());
    act(() => void go(-1));
    const list = await screen.findByTestId("dashboard-deployments");
    expect(address).toBe("/dashboard");
    await waitFor(() => expect(within(list).getAllByRole("button", { name: /RS leaders/ })[0]).toHaveFocus());
  });

  it("a reload keeps what was open: a real deployment, and nothing for a name it doesn't know", async () => {
    renderMonitor([running], jest.fn(), undefined, "/dashboard?deployment=dep-1");
    await screen.findByTestId("dashboard-selected");
    expect(screen.getByTestId("opened-heading").textContent).toBe("RS leaders");
    expect(screen.queryByTestId("dashboard-deployments")).toBeNull();
    await waitFor(() => expect(screen.getByTestId("opened-heading")).toHaveFocus());
    expect(screen.getByTestId("opened-heading")).toHaveTextContent(/^RS leaders$/);
    cleanup();
    renderMonitor([running], jest.fn(), undefined, "/dashboard?deployment=gone");
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "All deployments" })).toBeNull();
  });
});

describe("Private on the Dashboard and on Accounts (issue 1654)", () => {
  // No dollar amount and no share count of the person's own: a stock's price may stay.
  // `prices` are the stock prices the page may show: they are taken out before the check, so any
  // other dollar figure, of any size and with or without cents, fails it.
  const noAmounts = (text: string | null, prices: string[] = []) => {
    const own = prices.reduce((rest, price) => rest.split(price).join(""), text ?? "");
    expect(own).not.toMatch(/\$\s?\d/);
    expect(own).not.toMatch(/\d[\d,.]*\s+shares?\b/);
    // A count the engine writes without the word: "for the other 6", "instead of 10".
    expect(own).not.toMatch(/\b(the other|instead of|holds) \d/);
  };

  it("the check itself catches a small amount, cents, and a share count written without the word", () => {
    for (const leak of ["worth $950 now", "$12.34 was added", "a new stop for the other 6, usually", "sold 1 share late", "holds 20 shares instead of 10."]) {
      expect(() => noAmounts(leak)).toThrow();
    }
    expect(() => noAmounts("sold a hidden number of shares late, at $41.00 (stop $45.00)")).toThrow();
    noAmounts("sold a hidden number of shares late, at $41.00 (stop $45.00)", ["$41.00", "$45.00"]);
  });

  it("an alert's sentence carries no share count on the list or on the opened deployment", async () => {
    setPrivate(true);
    const message = "AAA: after a restart, SigmaRail couldn't place the order to sell 5 shares for 2025-06-04 again, so it won't be filled.";
    renderMonitor([running], jest.fn(), { ...running, alerts: [{ ...alert("not_placed_again", message), ticker: "AAA", session: "2025-06-04" }] });
    expect(await screen.findByText(/AAA: the order to sell a hidden number of shares for 4 Jun 2025 couldn't be placed again after a restart/)).toBeInTheDocument();
    noAmounts(document.body.innerHTML);
  });

  it("on Accounts the setting hides every stored amount on the list, in the page and in its names", async () => {
    renderAccounts();
    await screen.findByTestId("accounts");
    expect(document.body.innerHTML).toMatch(/\$2,100/);
    expect(document.body.innerHTML).toMatch(/\$1,000/);
    // The control is in Studio's top bar; the page follows the one setting.
    expect(screen.queryByRole("button", { name: /^Private/ })).toBeNull();
    act(() => setPrivate(true));
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/3,100|2,100|1,050|1,000|\b450\b|\b[12]00\b/);
    // 2,100 and 1,000 of 3,100; the paper account is no share of the real ones.
    expect(screen.getAllByTestId("account-row").map((row) => cellsOf(row).slice(0, 2))).toEqual([["BetaSouth", "67.7%"], ["AlphaNorth", "32.3%"], ["GammaPaper", "Paper"]]);
    expect(screen.getByRole("button", { name: "Sort by Share" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sort by Total" })).toBeNull();
    // The sync line has a time and a date, never an amount.
    expect(screen.getByTestId("accounts-synced").textContent).toBe(SYNCED);
  });

  it("on Accounts it hides the amounts of an account's holdings and its cash", async () => {
    setPrivate(true);
    renderAccounts();
    fireEvent.click(await screen.findByRole("button", { name: "Beta" }));
    const holdings = await screen.findByTestId("account-holdings");
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/1,050|2,100|1,000/);
    expect(within(holdings).queryByRole("columnheader", { name: "Value" })).toBeNull();
    expect(within(holdings).getByRole("columnheader", { name: "Share of the account" })).toBeInTheDocument();
    expect([...holdings.querySelectorAll("tbody tr td")].map((cell) => cell.textContent)).toEqual(["CCC", "50.0%", "+2.0%", "+5.0%"]);
    expect(within(holdings).getByTestId("account-cash").textContent).toBe("Cash is 50.0% of the account.");
  });

  it("on Accounts, cash with no account value to be a share of reads hidden, never its amount, 0 or Unknown", async () => {
    // 750 in cash and no daily value stored: there is no share to stand for the amount.
    const zeta: Account = { ...EPSILON, account_id: "z", name: "Zeta", cash_outside_holdings: 750, sessions: [], holdings: [] };
    serveAccounts({ ...STORED, accounts: [zeta] });
    renderAccounts("/accounts?account=z");
    expect((await screen.findByTestId("account-cash")).textContent).toBe("Cash is $750.");
    act(() => setPrivate(true));
    expect((await screen.findByTestId("account-cash")).textContent).toBe("Cash is hidden.");
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/750/);
  });

  it("on Accounts, a holding with a stored value and no share reads Hidden; one with no value reads Unknown", async () => {
    // No daily value is stored, so the 500 of DDD is no share of the account; the other two holdings have no value at all.
    const zeta: Account = { ...EPSILON, account_id: "z", name: "Zeta", sessions: [] };
    serveAccounts({ ...STORED, accounts: [zeta] });
    renderAccounts("/accounts?account=z");
    const rows = () => [...screen.getByTestId("account-holdings").querySelectorAll("tbody tr")].map(cellsOf);
    await screen.findByTestId("account-holdings");
    // Bought for 400, so +25.0%.
    expect(rows()).toEqual([
      ["DDD", "$500", "Unknown", "+2.0%", "+25.0%"],
      ["Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown", "Unknown"],
    ]);
    act(() => setPrivate(true));
    await screen.findByTestId("account-holdings");
    expect(rows()).toEqual([
      ["DDD", "Hidden", "+2.0%", "+25.0%"],
      ["Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown"],
    ]);
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/500|400/);
  });

  it("on the Dashboard the starting cash reads Hidden in its column, and the positions stay", async () => {
    const detail = { ...STARTED, alerts: [], sessions: [{ session: "2026-12-22" }], open_positions: 3 };
    renderMonitor([STARTED], jest.fn(), detail);
    await screen.findByTestId("dashboard-deployments");
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "$25,000", "22 Dec 2026", "3", "None"]));
    act(() => setPrivate(true));
    await screen.findByTestId("dashboard-deployments");
    // The column stays, as the opened view's line does, and what is not money stays.
    await waitFor(() => expect(cellsIn("dashboard-deployments")).toEqual(["1 Dec 2026", "Hidden", "22 Dec 2026", "3", "None"]));
    expect(headersIn("dashboard-deployments")).toEqual(["Strategy", "Started", "?Starting cash", "Last session", "Positions", "Alerts"]);
    expect(document.body.innerHTML).not.toMatch(/25,000|25000/);
    noAmounts(document.body.innerHTML);
  });

  it("hides a real deployment's stated starting cash, and the choice is still on when the page is opened again", async () => {
    setPrivate(true);
    renderMonitor([{ ...running, starting_cash: 25000 }]);
    await openRow();
    await screen.findByTestId("dashboard-selected");
    expect(document.body.innerHTML).not.toMatch(/25,000|25000/);
    cleanup();
    expect(window.localStorage.getItem("sigmarail.dashboard.private")).toBe("1");
    renderMonitor([{ ...running, starting_cash: 25000 }]);
    await screen.findByTestId("dashboard-deployments");
    noAmounts(document.body.innerHTML);
  });
});


describe("Dashboard: a version check that fails after a start (#942 point 2)", () => {
  it("says what changed after the start, that it keeps running and a new start will be refused, from version_check's code", async () => {
    renderMonitor([{ ...running, version_check: { code: "validator_rejected", message: "Not approved for paper: the Validator review rejected this version." } }]);
    // On the row and on the opened deployment.
    expect((await screen.findAllByTestId("approval-lapsed"))[0]).toHaveTextContent(
      "Since this deployment started, the Validator review rejected this version. It keeps running until you stop it. A new start will be refused until this is resolved.",
    );
  });
});

describe("Dashboard: a sale that couldn't run (#942 point 1)", () => {
  it("says nothing was sold and to sell at the broker, and shows the runner's alert", async () => {
    const failed = { ...running, holds_slot: false, requested_action: "stop_and_liquidate", runner_status: "liquidation_failed", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_failed;
    renderMonitor([failed], jest.fn(), { ...failed, alerts: [alert("liquidation_failed", message)] });
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("dashboard-stopped")).toHaveTextContent("Stopped, but the sale failed and nothing was sold. Its alert says what to do.");
  });

  it("shows the runner's alert, and claims nothing about the sale, when its outcome isn't known", async () => {
    const unknown = { ...running, holds_slot: false, requested_action: "stop_and_liquidate", runner_status: "liquidation_unknown", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_unknown;
    renderMonitor([unknown], jest.fn(), { ...unknown, alerts: [alert("liquidation_unknown", message)] });
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("dashboard-stopped")).toHaveTextContent("Stopped, but the sale isn't confirmed. Its alert says what to check first.");
  });
});

describe("Dashboard's deployments in the shared states (#1000 step 7)", () => {
  const TIMEOUT = new ApiError("Gateway Timeout", 504, null);

  it("says it is loading your deployed strategies", async () => {
    renderMonitor(() => new Promise(() => undefined));
    expect(await screen.findByTestId("dashboard-deployments-state")).toHaveTextContent(/^Loading your deployed strategies…$/);
  });

  it("a failed load says Couldn't load with Try again", async () => {
    let calls = 0;
    renderMonitor(() => (++calls === 1 ? Promise.reject(TIMEOUT) : Promise.resolve([running] as never)));
    await screen.findByText(/^Couldn't load your deployed strategies\./);
    const failed = screen.getByTestId("dashboard-deployments-state");
    expect(failed).toHaveTextContent(/^Couldn't load your deployed strategies\. The server took too long to answer\.Try again$/);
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

