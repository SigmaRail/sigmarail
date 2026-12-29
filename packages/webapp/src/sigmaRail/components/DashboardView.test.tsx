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
import { DashboardView, notCountedWords, PAPER_EXAMPLE_LEAD } from "./DashboardView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
}));

jest.mock("../api/accounts");

// Stored accounts are linked to no deployment: no part under an account, every holding by hand.
const byHand = (account: Account): Account => ({ ...account, parts: [], holdings: account.holdings.map((holding) => ({ ...holding, deployment_id: null })) });
const STORED: accountsApi.StoredAccounts = {
  refusal: null,
  synced_at: "2026-12-29T19:45:02",
  priced_on: "2026-12-28",
  // Beta's one holding was bought for 1,000 and rose 2.0% on its last session.
  accounts: [byHand(ALPHA), byHand({ ...BETA, holdings: [{ ...BETA.holdings[0], cost: 1000, today: 0.02 }] }), byHand(GAMMA)],
};
const SYNCED = "Paper accounts are not in the totals. Last synced 29 Dec 2026, 19:45. Holdings are valued at the close on 28 Dec 2026.";
const unknownHolding = { today: null, cost: null, bought_on: null, spy_close_at_buy: null, yearly_dividends: null, deployment_id: null };
/** 1,100 after 1,000, with the last session's deposits not known; one holding has no symbol and two have no value. */
const EPSILON: Account = {
  account_id: "e",
  name: "Epsilon",
  broker: "South",
  paper: false,
  cash: null,
  sessions: [
    { date: "2026-12-01", value: 1000, net_deposits: 0, spy_close: 100, supported: true },
    { date: "2026-12-02", value: 1100, net_deposits: null, spy_close: 110, supported: true },
  ],
  parts: [],
  holdings: [
    { ...unknownHolding, symbol: "DDD", value: 500, cost: 400, today: 0.02 },
    { ...unknownHolding, symbol: null, value: null },
    { ...unknownHolding, symbol: "OPT", value: null },
  ],
};
const serveAccounts = (stored: accountsApi.StoredAccounts) => jest.mocked(accountsApi.fetchAccounts).mockImplementation(async () => stored);
beforeEach(() => serveAccounts(STORED));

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
    detail ?? (Array.isArray(deployments) ? deployments : []).find((d) => (d as { deployment_id: string }).deployment_id === id) ?? RUNNING) as never);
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
    fireEvent.click(screen.getByRole("button", { name: "All accounts and deployments" }));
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

describe("Dashboard: accounts are the stored ones, never examples (issue 1659)", () => {
  it("with no deployment, only the paper rows are labelled examples; the total and the accounts are the stored figures", async () => {
    renderMonitor([]);
    expect(await screen.findByTestId("paper-example-lead")).toHaveTextContent(PAPER_EXAMPLE_LEAD);
    for (const part of ["example-paper", "example-stopped"]) {
      expect(within(screen.getByTestId(part)).getByTestId("example-label")).toHaveTextContent("Example figures");
    }
    // Two running example rows and one stopped.
    expect(within(screen.getByTestId("example-paper")).getAllByRole("button")).toHaveLength(2);
    expect(within(screen.getByTestId("example-stopped")).getAllByRole("button")).toHaveLength(1);
    const accounts = await screen.findByTestId("accounts");
    for (const part of [accounts, screen.getByTestId("total"), screen.getByTestId("dashboard-deployments-part")]) {
      expect(within(part).queryByTestId("example-label")).toBeNull();
    }
    expect(screen.queryByTestId("accounts-example-lead")).toBeNull();
    expect(accounts.textContent).not.toMatch(/Example/);
  });

  it("the total's return starts after a daily value the account's records don't support, and says so", async () => {
    // Alpha's 800 on 1 Dec is not supported: the return is 3,100 over the 3,000 of 2 Dec, not over 2,800.
    const alpha = { ...ALPHA, sessions: ALPHA.sessions.map((point, i) => ({ ...point, supported: i > 0 })) };
    serveAccounts({ ...STORED, accounts: [alpha, BETA] });
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    const figures = [...total.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures.slice(0, 3)).toEqual([["Total value", "$3,100"], ["Last session, 3 Dec 2026", "+3.3%"], ["Return since 2 Dec 2026", "+3.3%"]]);
    expect(within(total).getByTestId("total-left-out").textContent).toBe("Returns leave out earlier days whose daily value doesn't match the account's own records.");
    // Every latest session is supported, so no return reads Unknown for that reason.
    expect(within(total).queryByTestId("total-unconfirmed")).toBeNull();
    // Alpha's own row starts on 2 Dec too: 1,000 over 900.
    // The figure and its date stay on one line.
    expect(within(screen.getByTestId("accounts")).getByText("+11.1% · since 2 Dec").closest("td")!.className).toContain("whitespace-nowrap");
  });

  it("the total has no return when an account's latest daily value is not supported, and still has its value", async () => {
    const alpha = { ...ALPHA, sessions: ALPHA.sessions.map((point, i) => ({ ...point, supported: i < 2 })) };
    serveAccounts({ ...STORED, accounts: [alpha, BETA] });
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    const figures = [...total.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures.slice(0, 3)).toEqual([["Total value", "$3,100"], ["Last session, 3 Dec 2026", "Unknown"], ["Return", "Unknown"]]);
    expect(within(total).getByTestId("total-unconfirmed").textContent).toBe("A return reads Unknown while the latest daily value can't be confirmed from the account's records and closing prices.");
    // Alpha has no return at all, so nothing of it was left out.
    expect(within(total).queryByTestId("total-left-out")).toBeNull();
  });

  it("both sentences show when one account's return starts later and another's latest daily value is not supported", async () => {
    const alpha = { ...ALPHA, sessions: ALPHA.sessions.map((point, i) => ({ ...point, supported: i > 0 })) };
    const beta = { ...BETA, sessions: BETA.sessions.map((point, i) => ({ ...point, supported: i < BETA.sessions.length - 1 })) };
    serveAccounts({ ...STORED, accounts: [alpha, beta] });
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    expect([...total.querySelectorAll("p[data-testid]")].map((line) => line.getAttribute("data-testid"))).toEqual(expect.arrayContaining(["total-unconfirmed", "total-left-out"]));
    expect(within(total).getByTestId("total-unconfirmed").textContent).toBe("A return reads Unknown while the latest daily value can't be confirmed from the account's records and closing prices.");
    expect(within(total).getByTestId("total-left-out").textContent).toBe("Returns leave out earlier days whose daily value doesn't match the account's own records.");
  });

  it("the total is the real accounts on every session any of them has, says how old an older value is, and names its latest session by its date, never today", async () => {
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    // 800 + 2,000 = 2,800, then 900 + 2,100 = 3,000, then 1,000 with Beta still at its 2,100 of 2 Dec: +3.3% on the day and +10.7% in all.
    // The paper account is in no total.
    const figures = [...total.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures.slice(0, 3)).toEqual([["Total value", "$3,100"], ["Last session, 3 Dec 2026", "+3.3%"], ["Return since 1 Dec 2026", "+10.7%"]]);
    expect(within(total).getByTestId("total-older").textContent).toBe("1 account is counted at an older value, from 2 Dec 2026.");
    // Every real account has a value, so nothing is said to be left out.
    expect(within(total).queryByTestId("total-missing")).toBeNull();
    expect(within(total).queryByTestId("total-left-out")).toBeNull();
    expect(within(total).queryByTestId("total-unconfirmed")).toBeNull();
    fireEvent.click(within(total).getByRole("button", { name: "About All accounts" }));
    expect(screen.getByTestId("about-text").textContent).toBe(
      "Paper deployments are not part of this total. Last session: +$100, not counting deposits and withdrawals. SPY returned +10.0% over the same dates. Returns leave out deposits and withdrawals.",
    );
    for (const part of [total, screen.getByTestId("accounts")]) expect(part.textContent).not.toMatch(/Today/);
  });

  it("says how many real accounts have no stored value and names the total as the part it is", async () => {
    const empty: Account = { ...EPSILON, account_id: "z", name: "Zeta", sessions: [], holdings: [] };
    serveAccounts({ ...STORED, accounts: [...STORED.accounts, empty] });
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    const figures = [...total.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    // Alpha's 1,000 and Beta's 2,100; Zeta has no value to add. The paper account is not one of the three.
    expect(figures[0]).toEqual(["Total value, 2 of 3 accounts", "$3,100"]);
    expect(within(total).getByTestId("total-missing").textContent).toBe("1 account has no value yet and is left out.");
    expect(within(total).getByTestId("total-older").textContent).toBe("1 account is counted at an older value, from 2 Dec 2026.");
    expect(notCountedWords(2, 5)).toBe("2 accounts have no value yet and are left out.");
    expect(notCountedWords(3, 3)).toBe("No account has a value yet.");
  });

  it("with one account and no value the total reads Unknown and says so, with no count of accounts", async () => {
    const empty: Account = { ...EPSILON, account_id: "z", name: "Zeta", sessions: [], holdings: [] };
    serveAccounts({ ...STORED, accounts: [empty] });
    renderMonitor([running]);
    const total = await screen.findByTestId("total");
    const figures = [...total.querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures[0]).toEqual(["Total value", "Unknown"]);
    expect(within(total).getByTestId("total-missing").textContent).toBe("This account has no value yet.");
    expect(within(total).queryByTestId("total-older")).toBeNull();
    expect(total.textContent).not.toMatch(/1 of 1/);
  });

  it("an account whose deposits are not known on a session makes its returns, and the total's since the start, Unknown, never 0", async () => {
    serveAccounts({ ...STORED, accounts: [...STORED.accounts, EPSILON] });
    renderMonitor([running]);
    const accounts = await screen.findByTestId("accounts");
    // 1,100 after 1,000 with the deposits of the last session not known. Three holdings, two of them with no value.
    const row = within(accounts).getByRole("button", { name: "Epsilon" }).closest("tr")!;
    expect([...row.querySelectorAll("td")].map((cell) => cell.textContent)).toEqual(["EpsilonSouth", "$1,100", "3", "Unknown", "Unknown · 2 Dec", "Unknown", "Unknown", "+10.0%"]);
    // 2,800 + 1,000 = 3,800, then 3,000 + 1,100 = 4,100 with deposits not known, then 4,200 with only Alpha moving: +2.4% on the day.
    const figures = [...screen.getByTestId("total").querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures.slice(0, 3)).toEqual([["Total value", "$4,200"], ["Last session, 3 Dec 2026", "+2.4%"], ["Return since 1 Dec 2026", "Unknown"]]);
    expect(screen.getByTestId("total-older").textContent).toBe("2 accounts are counted at older values; each row shows its date.");
    fireEvent.click(within(screen.getByTestId("total")).getByRole("button", { name: "About All accounts" }));
    expect(screen.getByTestId("about-text").textContent).toBe(
      "Paper deployments are not part of this total. Last session: +$100, not counting deposits and withdrawals. SPY returned +10.0% over the same dates. Returns leave out deposits and withdrawals.",
    );
  });

  it("no stored account has a row under it, and the list says when it was synced", async () => {
    renderMonitor([running]);
    const accounts = await screen.findByTestId("accounts");
    expect(within(accounts).getAllByTestId("account-row").map((row) => row.querySelector("td")!.textContent)).toEqual(["BetaSouth", "AlphaNorth", "GammaPaper"]);
    expect(within(accounts).queryByTestId("account-part-row")).toBeNull();
    expect(within(accounts).getByRole("link", { name: "Accounts (3)" })).toHaveAttribute("href", "/accounts");
    expect(within(accounts).getByTestId("accounts-synced").textContent).toBe(SYNCED);
  });

  it("while the accounts load there is no total; a failed read says so and a retry reads them", async () => {
    let fail = true;
    jest.mocked(accountsApi.fetchAccounts).mockImplementation(async () => {
      if (fail) throw new Error("no answer");
      return STORED;
    });
    renderMonitor([running]);
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(screen.queryByTestId("total")).toBeNull();
    expect(await screen.findByTestId("accounts-failed")).toHaveTextContent("Your accounts couldn't be loaded.");
    expect(screen.queryByTestId("total")).toBeNull();
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    fail = false;
    fireEvent.click(within(screen.getByTestId("accounts-failed")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("accounts")).toBeInTheDocument();
    expect(screen.getByTestId("total")).toBeInTheDocument();
  });

  it("with no account stored it says so, with no total and no example account", async () => {
    serveAccounts({ ...STORED, accounts: [] });
    renderMonitor([running]);
    expect(await screen.findByTestId("accounts-none")).toHaveTextContent("No account is connected yet.");
    expect(screen.queryByTestId("total")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Example/);
  });

  it("a refusal shows the server's sentence, with no total, no count and no account", async () => {
    serveAccounts({ refusal: "Only the owner of the workspace that these accounts belong to can see them.", synced_at: null, priced_on: null, accounts: [] });
    renderMonitor([running]);
    expect((await screen.findByTestId("accounts-refused")).textContent).toBe("Only the owner of the workspace that these accounts belong to can see them.");
    expect(screen.queryByTestId("total")).toBeNull();
    expect(screen.queryByTestId("accounts")).toBeNull();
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

describe("the Accounts page (issue 1654)", () => {
  const renderAccounts = () => {
    jest.mocked(paper.fetchPaperDeployments).mockResolvedValue([] as never);
    render(
      <MemoryRouter initialEntries={["/accounts"]}>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Where />
          <DashboardView asOf="2026-12-23" onModeChange={jest.fn()} page="accounts" />
        </QueryClientProvider>
      </MemoryRouter>,
    );
  };
  afterEach(() => act(() => setAccountsView({ search: "", sort: { field: "total", direction: "desc" } })));

  it("lists the stored accounts with their deployments counted, and no total, alerts or paper rows", async () => {
    renderAccounts();
    const accounts = await screen.findByTestId("accounts");
    expect(within(accounts).queryByTestId("example-label")).toBeNull();
    expect(within(accounts).getByTestId("accounts-count").textContent).toBe("");
    // No stored account is linked to a deployment.
    expect(within(accounts).getAllByTestId("account-row").map((row) => row.querySelector("td:last-child")!.textContent)).toEqual(["0", "0", "0"]);
    expect(within(accounts).getByTestId("accounts-synced").textContent).toBe(SYNCED);
    for (const part of ["total", "example-paper", "example-stopped"]) expect(screen.queryByTestId(part)).toBeNull();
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
});

describe("Dashboard: every holding in an account (issue 1654)", () => {
  const cellsOf = (row: Element) => [...row.querySelectorAll("td")].map((cell) => cell.textContent);

  it("an account opens all its holdings, each held by hand, with the figures that are stored", async () => {
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("accounts")).getByRole("button", { name: "Beta" }));
    const holdings = await screen.findByTestId("account-holdings");
    expect(within(holdings).queryByTestId("example-label")).toBeNull();
    expect(within(holdings).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Symbol", "Held by", "Value", "Share of the account", "Last session, 28 Dec 2026", "Gain since bought", "SPY since the same date"]);
    const link = within(holdings).getByRole("link", { name: "CCC" });
    expect(link.getAttribute("href")).toMatch(/CCC/);
    // 1,050 of 2,100; bought for 1,000, so +5.0%; no purchase date is stored, so no SPY comparison.
    expect(cellsOf(link.closest("tr")!)).toEqual(["CCC", "By hand", "$1,050", "50.0%", "+2.0%", "+5.0%", "Unknown"]);
    expect(holdings).toHaveTextContent("Cash is $1,050, 50.0% of the account.");
    expect(within(holdings).getByTestId("account-synced").textContent).toBe(SYNCED.replace("Paper accounts are not in the totals. ", ""));
    expect(link.closest("tr")!.textContent).not.toMatch(/buy|sell/i);
  });

  it("a holding with no symbol or no value reads Unknown, with no link and no 0", async () => {
    serveAccounts({ ...STORED, accounts: [EPSILON] });
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("accounts")).getByRole("button", { name: "Epsilon" }));
    const holdings = await screen.findByTestId("account-holdings");
    const rows = [...holdings.querySelectorAll("tbody tr")].map(cellsOf);
    // 500 of 1,100 is 45.5%; bought for 400, so +25.0%.
    expect(rows).toEqual([
      ["DDD", "By hand", "$500", "45.5%", "+2.0%", "+25.0%", "Unknown"],
      ["Unknown", "By hand", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
      ["OPT", "By hand", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"],
    ]);
    expect(within(holdings).getAllByRole("link").map((link) => link.textContent)).toEqual(["DDD", "OPT"]);
    expect(holdings).toHaveTextContent("Cash is unknown.");
  });

  it("an account named in the address waits for the accounts, then opens; a name not stored opens nothing", async () => {
    renderMonitor([running], jest.fn(), undefined, "/dashboard?account=b");
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(await screen.findByRole("heading", { name: "Beta" })).toBeInTheDocument();
    cleanup();
    renderMonitor([running], jest.fn(), undefined, "/dashboard?account=example-brokerage");
    expect(await screen.findByTestId("accounts")).toBeInTheDocument();
    expect(screen.queryByTestId("account-holdings")).toBeNull();
  });
});

describe("Dashboard: the designer's findings (issue 1654)", () => {
  const openAccount = async () => fireEvent.click(within(await screen.findByTestId("accounts")).getByRole("button", { name: "Beta" }));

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

  it("the opened view is in the address: Back returns to the list, with the focus on the heading and then on the row", async () => {
    renderMonitor([running]);
    await screen.findByTestId("accounts");
    expect(address).toBe("/dashboard");
    await openAccount();
    expect(address).toBe("/dashboard?account=b");
    await waitFor(() => expect(screen.getByRole("heading", { name: "Beta" })).toHaveFocus());
    act(() => void go(-1));
    const accounts = await screen.findByTestId("accounts");
    expect(address).toBe("/dashboard");
    await waitFor(() => expect(within(accounts).getByRole("button", { name: "Beta" })).toHaveFocus());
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
    expect(screen.queryByRole("button", { name: "All accounts and deployments" })).toBeNull();
  });
});

describe("Dashboard: Private (issue 1654)", () => {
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

  it("the setting hides every stored amount on the list, in the page and in its names", async () => {
    renderMonitor([]);
    await screen.findByTestId("accounts");
    expect(document.body.innerHTML).toMatch(/\$3,100/);
    expect(document.body.innerHTML).toMatch(/\$2,100/);
    // The control is in Studio's top bar now; the page follows the one setting.
    expect(screen.queryByRole("button", { name: /^Private/ })).toBeNull();
    act(() => setPrivate(true));
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/3,100|3,000|2,100|1,050|1,000|\b[12]00\b/);
    // The total has no percentage to stand for it; an account shows its share of the total.
    const figures = [...screen.getByTestId("total").querySelectorAll("dt")].map((label) => [label.textContent, label.nextElementSibling!.textContent]);
    expect(figures.slice(0, 2)).toEqual([["Total value", "Hidden"], ["Last session, 3 Dec 2026", "+3.3%"]]);
    // 2,100 and 1,000 of 3,100; the paper account is in no total.
    expect(screen.getAllByTestId("account-row").map((row) => [...row.querySelectorAll("td")].slice(0, 2).map((cell) => cell.textContent))).toEqual([["BetaSouth", "67.7%"], ["AlphaNorth", "32.3%"], ["GammaPaper", "Paper"]]);
    // The sync line has a time and a date, never an amount.
    expect(screen.getByTestId("accounts-synced").textContent).toBe(SYNCED);
  });

  it("hides the amounts of a stored account's holdings and of a deployment's detail", async () => {
    setPrivate(true);
    renderMonitor([]);
    fireEvent.click(within(await screen.findByTestId("accounts")).getByRole("button", { name: "Beta" }));
    const holdings = await screen.findByTestId("account-holdings");
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/1,050|2,100|1,000/);
    expect(within(holdings).queryByRole("columnheader", { name: "Value" })).toBeNull();
    expect(within(holdings).getByRole("columnheader", { name: "Share of the account" })).toBeInTheDocument();
    expect([...holdings.querySelectorAll("tbody tr td")].map((cell) => cell.textContent)).toEqual(["CCC", "By hand", "50.0%", "+2.0%", "+5.0%", "Unknown"]);
    expect(holdings).toHaveTextContent("Cash is 50.0% of the account.");
    fireEvent.click(screen.getByRole("button", { name: "All accounts and deployments" }));
    fireEvent.click(within(await screen.findByTestId("example-paper")).getByRole("button", { name: /Example breakout strategy/ }));
    await screen.findByTestId("example-orders");
    // The example holdings' entry, last and stop prices are stock prices, and stay.
    const prices = EXAMPLE_BOOK.holdings.flatMap((h) => [h.entry_price, h.last_price, h.stop_price]).filter((p) => p !== null).map((p) => `>$${p!.toFixed(2)}<`);
    expect(prices).toHaveLength(11);
    noAmounts(document.body.innerHTML, prices);
    // 40 shares of the first example holding, and an order for 25: neither count is in the page.
    expect(within(screen.getByTestId("example-holdings")).queryByRole("columnheader", { name: "Shares" })).toBeNull();
    expect(within(screen.getByTestId("example-holdings")).queryByText("Hidden")).toBeNull();
    expect(screen.getByTestId("example-holdings").innerHTML).not.toMatch(/>40</);
    expect(within(screen.getByTestId("example-orders")).getAllByText(/^(Buy|Sell)$/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("example-orders").textContent).not.toMatch(/shares|Hidden/);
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
    expect(screen.getByTestId("dashboard-stopped")).toHaveTextContent("Stopped, but the sale failed and nothing was sold. Sell the positions at the broker.");
  });

  it("shows the runner's alert, and claims nothing about the sale, when its outcome isn't known", async () => {
    const unknown = { ...running, holds_slot: false, requested_action: "stop_and_liquidate", runner_status: "liquidation_unknown", requested_at: new Date(Date.now() - 300_000).toISOString() };
    const message = runnerAlerts.liquidation_unknown;
    renderMonitor([unknown], jest.fn(), { ...unknown, alerts: [alert("liquidation_unknown", message)] });
    expect(await screen.findByTestId("sale-failed-alert")).toHaveTextContent(`The runner said: ${message}`);
    expect(screen.getByTestId("dashboard-stopped")).toHaveTextContent("Stopped, but the sale isn't confirmed. Check the account at the broker before you sell anything.");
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

