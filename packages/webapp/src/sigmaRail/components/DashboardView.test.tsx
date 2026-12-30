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
import { EXAMPLE_BOOK } from "../dashboard/exampleDeployment";
import { DashboardView, PAPER_EXAMPLE_LEAD } from "./DashboardView";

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
const unknownHolding = { price_source: null, price_date: null, ret_1d: null, cost: null, bought_on: null, spy_close_at_buy: null, yearly_dividends: null };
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
  jest.mocked(backtests.fetchBacktestRuns).mockResolvedValue([{ run_id: "r1", ir_id: "s1", spec_title: "RS leaders", status: "done" } as never]);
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

  it("says No paper deployment yet, not a server error", async () => {
    renderMonitor([]);
    expect((await screen.findAllByText("No paper deployment yet.")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Runtime status is unavailable")).toBeNull();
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
    expect(list).toHaveTextContent("heard from just now");
    expect(list.textContent).not.toMatch(/sigmarail-live|registered/);
  });
});

const SECOND = { ...running, deployment_id: "dep-2", runner_status: "stopped", holds_slot: false, ended: true };
const alert = (kind: string, message = "") => ({ at: new Date().toISOString(), source: "runner", kind, message, ticker: null, session: null });
const openRow = async (name = "RS leaders") => fireEvent.click((await screen.findAllByRole("button", { name: new RegExp(name) }))[0]);

describe("Dashboard: paper deployments, one row each (issue 1654)", () => {
  it("opens on the list, and a real row says each performance figure is not available yet", async () => {
    renderMonitor([running]);
    const list = await screen.findByTestId("dashboard-deployments");
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
    // Value, today, return, SPY and the worst drop: five figures no service returns yet.
    expect(within(list).getAllByText("Not available yet")).toHaveLength(5);
    expect(within(list).queryByTestId("example-label")).toBeNull();
    expect(list.textContent).not.toMatch(/\$|%/);
  });

  it("a row opens that deployment's detail, and the way back returns to the list", async () => {
    renderMonitor([running]);
    await openRow();
    expect(await screen.findByTestId("dashboard-selected")).toHaveTextContent("RS leaders");
    for (const part of ["dashboard-account", "dashboard-holdings", "dashboard-orders", "dashboard-rules"]) expect(screen.getByTestId(part)).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-deployments")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All deployments" }));
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-selected")).toBeNull();
  });

  it("a stopped deployment sits in its own, second list", async () => {
    renderMonitor([running, SECOND]);
    expect(within(await screen.findByTestId("dashboard-deployments")).getAllByRole("button", { name: /RS leaders/ })).toHaveLength(1);
    expect(within(screen.getByTestId("dashboard-stopped")).getAllByRole("button", { name: /RS leaders/ })).toHaveLength(1);
  });

  it("the row counts only the alerts that need a person, with its last and next session", async () => {
    // A data correction needs a person; an order that never filled does not.
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction"), alert("never_filled")], sessions: [{ session: "2026-12-22" }], next_session: "2026-12-23" });
    const facts = await screen.findByTestId("deployment-facts");
    await waitFor(() => expect(facts).toHaveTextContent("1 needs you"));
    expect(facts).toHaveTextContent("Last session 22 Dec 2026 · Next session 23 Dec 2026");
  });

  it("a row whose record can't be read says so and how to try again", async () => {
    renderMonitor([running], jest.fn(), () => Promise.reject(new ApiError("Gateway Timeout", 504, null)));
    const facts = await screen.findByTestId("deployment-facts");
    await waitFor(() => expect(facts.textContent).toBe("Its sessions and alerts couldn't be loaded. Reload the page to try again."));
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
  it("lists the alerts that need a person across the deployments, and opens the deployment", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction"), alert("never_filled")] });
    // The line that says it is checking becomes the list once the alerts are read.
    const needs = (await screen.findByText(/A data correction/)).closest<HTMLElement>('[data-testid="dashboard-needs-you"]')!;
    expect(within(needs).getAllByRole("listitem")).toHaveLength(1);
    expect(needs).toHaveTextContent("RS leaders: A data correction: a table was loaded again after a day's members file was written.");
    fireEvent.click(within(needs).getByRole("button", { name: "Open" }));
    expect(await screen.findByTestId("dashboard-selected")).toBeInTheDocument();
  });

  it("says no alert needs you when no alert does", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("never_filled")] });
    expect(await within(await screen.findByTestId("dashboard-needs-you")).findByText("No alert needs you.")).toBeInTheDocument();
  });
});

describe("Dashboard: the deployed strategies and no account (issue 1659)", () => {
  const ACCOUNT_PARTS = ["accounts", "total", "accounts-table", "account-row", "accounts-synced", "accounts-added", "accounts-loading", "accounts-none", "account-holdings"];

  it("with no deployment, the paper rows are labelled examples and no account, total or sync line is on the page", async () => {
    renderMonitor([]);
    expect(await screen.findByTestId("paper-example-lead")).toHaveTextContent(PAPER_EXAMPLE_LEAD);
    for (const part of ["example-paper", "example-stopped"]) {
      expect(within(screen.getByTestId(part)).getByTestId("example-label")).toHaveTextContent("Example figures");
    }
    // Two running example rows and one stopped.
    expect(within(screen.getByTestId("example-paper")).getAllByRole("button")).toHaveLength(2);
    expect(within(screen.getByTestId("example-stopped")).getAllByRole("button")).toHaveLength(1);
    for (const part of ACCOUNT_PARTS) expect(screen.queryByTestId(part)).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Alpha|Beta|Gamma|All accounts|Last synced/);
  });

  it("with a deployment running it lists the deployments only, and never reads the accounts", async () => {
    renderMonitor([running, SECOND]);
    await screen.findByTestId("dashboard-deployments");
    await screen.findByTestId("dashboard-stopped");
    // What needs a person, the running deployments, then the stopped ones: the whole page, in that order.
    expect([...document.querySelectorAll("h2, h3")].map((heading) => heading.textContent)).toEqual(["Needs you", "Paper deployments", "Stopped paper deployments"]);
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

  it("says what a paper deployment is, with nothing of a total", async () => {
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("dashboard-deployments-part")).getByRole("button", { name: "About Paper deployments" }));
    expect(screen.getByTestId("about-text").textContent).toBe("Paper deployments trade no real money.");
  });

  it("an example deployment opens its labelled example detail", async () => {
    renderMonitor([]);
    fireEvent.click(within(await screen.findByTestId("example-paper")).getByRole("button", { name: /Example breakout strategy/ }));
    for (const part of ["example-account", "example-holdings", "example-orders", "example-rules"]) {
      expect(within(screen.getByTestId(part)).getByTestId("example-label")).toBeInTheDocument();
    }
    expect(screen.getByTestId("example-lead")).toHaveTextContent("Example breakout strategy is an example, so every figure below is an example.");
    expect(screen.getByTestId("example-holdings")).toHaveTextContent("7.5% above its stop");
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
    expect(within(accounts).getAllByRole("button", { name: /^Sort by / }).map((button) => button.getAttribute("aria-label"))).toEqual(["Account", "Total", "Holdings", "Invested", "Last session", "Yield", "Return", "SPY"].map((label) => `Sort by ${label}`));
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
    expect(within(holdings).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Symbol", "Value", "Share of the account", "Last session, 28 Dec 2026", "Gain since bought", "SPY since the same date"]);
    const link = within(holdings).getByRole("link", { name: "CCC" });
    expect(link.getAttribute("href")).toMatch(/CCC/);
    // 1,050 of 2,100; bought for 1,000, so +5.0%; no purchase date is stored, so no SPY comparison.
    expect(cellsOf(link.closest("tr")!)).toEqual(["CCC", "$1,050", "50.0%", "+2.0%", "+5.0%", "Unknown"]);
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
      ["DDD", "$500", "45.5%", "+2.0%", "+25.0%", "Unknown"],
      ["Unknown", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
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
  it("Needs you is not shown while no deployment exists, and example rows say their alerts are examples", async () => {
    renderMonitor([]);
    const paperRows = await screen.findByTestId("example-paper");
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    expect(screen.queryByText("Needs you")).toBeNull();
    // The pullback example has two alerts, the breakout example none.
    expect(within(paperRows).getByRole("button", { name: /Example pullback strategy/ }).closest("tr")).toHaveTextContent("2 example alerts");
    expect(within(paperRows).getByRole("button", { name: /Example breakout strategy/ }).closest("tr")).toHaveTextContent("None");
    expect(document.body.textContent).not.toMatch(/needs you|need you|invented/i);
  });

  it("Needs you lists a real deployment's alert only, never an example's", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction")] });
    // The line that says it is checking becomes the list once the alerts are read.
    const needs = (await screen.findByText(/A data correction/)).closest<HTMLElement>('[data-testid="dashboard-needs-you"]')!;
    expect(within(needs).getAllByRole("listitem")).toHaveLength(1);
    expect(needs.textContent).not.toMatch(/Example/);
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
    expect(await screen.findByTestId("dashboard-selected")).toHaveTextContent("RS leaders");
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
    expect([...holdings.querySelectorAll("tbody tr td")].map((cell) => cell.textContent)).toEqual(["CCC", "50.0%", "+2.0%", "+5.0%", "Unknown"]);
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
      ["DDD", "$500", "Unknown", "+2.0%", "+25.0%", "Unknown"],
      ["Unknown", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
    ]);
    act(() => setPrivate(true));
    await screen.findByTestId("account-holdings");
    expect(rows()).toEqual([
      ["DDD", "Hidden", "+2.0%", "+25.0%", "Unknown"],
      ["Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "Unknown", "Unknown", "Unknown", "Unknown"],
    ]);
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/500|400/);
  });

  it("on the Dashboard it hides the amounts of a deployment's detail and keeps the market's prices", async () => {
    renderMonitor([]);
    fireEvent.click(within(await screen.findByTestId("example-paper")).getByRole("button", { name: /Example breakout strategy/ }));
    await screen.findByTestId("example-orders");
    // Open, the page has the share counts: 120 of the first example holding, and an order to sell 75.
    expect(within(screen.getByTestId("example-holdings")).getByRole("columnheader", { name: "Shares" })).toBeInTheDocument();
    expect(screen.getByTestId("example-holdings").innerHTML).toMatch(/>120</);
    expect(screen.getByTestId("example-orders").textContent).toMatch(/Sell 75 shares/);
    act(() => setPrivate(true));
    await screen.findByTestId("example-orders");
    // The example holdings' entry, last and stop prices are stock prices, and stay.
    const prices = EXAMPLE_BOOK.holdings.flatMap((h) => [h.entry_price, h.last_price, h.stop_price]).filter((p) => p !== null).map((p) => `>$${p!.toFixed(2)}<`);
    expect(prices).toHaveLength(11);
    for (const price of prices) expect(document.body.innerHTML).toContain(price);
    noAmounts(document.body.innerHTML, prices);
    // The holdings' 120, 310, 75 and 200 shares and the orders' 75, 200 and 160: no count is in the page.
    expect(within(screen.getByTestId("example-holdings")).queryByRole("columnheader", { name: "Shares" })).toBeNull();
    expect(within(screen.getByTestId("example-holdings")).queryByText("Hidden")).toBeNull();
    expect(screen.getByTestId("example-holdings").innerHTML).not.toMatch(/>(120|310|75|200)</);
    expect(within(screen.getByTestId("example-orders")).getAllByText(/^(Buy|Sell)$/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("example-orders").textContent).not.toMatch(/shares|Hidden|\b(75|200|160)\b/);
    fireEvent.click(screen.getByRole("button", { name: "All deployments" }));
    await screen.findByTestId("example-paper");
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
    renderMonitor([]);
    await screen.findByTestId("example-paper");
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

  it("says it is loading your paper deployments", async () => {
    renderMonitor(() => new Promise(() => undefined));
    expect(await screen.findByTestId("dashboard-deployments-state")).toHaveTextContent(/^Loading your paper deployments…$/);
  });

  it("a failed load says Couldn't load with Try again", async () => {
    let calls = 0;
    renderMonitor(() => (++calls === 1 ? Promise.reject(TIMEOUT) : Promise.resolve([running] as never)));
    await screen.findByText(/^Couldn't load your paper deployments\./);
    const failed = screen.getByTestId("dashboard-deployments-state");
    expect(failed).toHaveTextContent(/^Couldn't load your paper deployments\. The server took too long to answer\.Try again$/);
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

