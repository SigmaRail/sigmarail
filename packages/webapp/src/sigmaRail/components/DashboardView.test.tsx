import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate, type NavigateFunction } from "react-router-dom";
import * as live from "../api/live";
import * as backtests from "../api/backtests";
import * as paper from "../api/paperDeployments";
import runnerAlerts from "../api/runnerAlerts.fixture.json";
import { ApiError } from "../api/httpErrors";
import { setAccountsView } from "../dashboard/accountsView";
import { setPrivate } from "../lib/privacy";
import { EXAMPLE_BOOK } from "../dashboard/exampleDeployment";
import { ACCOUNTS_EXAMPLE_LEAD, DashboardView, PAPER_EXAMPLE_LEAD } from "./DashboardView";

jest.mock("../api/live");
jest.mock("../api/backtests");
jest.mock("../api/paperDeployments", () => ({
  ...jest.requireActual("../api/paperDeployments"),
  fetchPaperDeployments: jest.fn(),
  fetchPaperDeployment: jest.fn(),
}));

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

describe("Dashboard: each section decides on its own whether it is an example (issue 1654)", () => {
  it("with no deployment, the total, the accounts and the paper rows are each labelled examples", async () => {
    renderMonitor([]);
    expect(await screen.findByTestId("paper-example-lead")).toHaveTextContent(PAPER_EXAMPLE_LEAD);
    expect(screen.getByTestId("accounts-example-lead")).toHaveTextContent(ACCOUNTS_EXAMPLE_LEAD);
    for (const part of ["example-total", "example-accounts", "example-paper", "example-stopped"]) {
      expect(within(screen.getByTestId(part)).getByTestId("example-label")).toHaveTextContent("Example figures");
    }
    // Two running example rows and one stopped.
    expect(within(screen.getByTestId("example-paper")).getAllByRole("button")).toHaveLength(2);
    expect(within(screen.getByTestId("example-stopped")).getAllByRole("button")).toHaveLength(1);
    expect(within(screen.getByTestId("dashboard-deployments-part")).queryByTestId("example-label")).toBeNull();
  });

  it("once a deployment exists, no example paper row shows; the accounts are still a labelled example", async () => {
    renderMonitor([running]);
    await screen.findByTestId("dashboard-deployments");
    expect(screen.queryByTestId("example-paper")).toBeNull();
    expect(screen.queryByTestId("example-stopped")).toBeNull();
    expect(screen.queryByTestId("paper-example-lead")).toBeNull();
    expect(within(screen.getByTestId("example-accounts")).getByTestId("example-label")).toBeInTheDocument();
    expect(within(screen.getByTestId("example-total")).getByTestId("example-label")).toBeInTheDocument();
  });

  it("an account's deployments and what is held by hand are rows under it, with the example's hand-worked figures", async () => {
    renderMonitor([running]);
    const accounts = await screen.findByTestId("example-accounts");
    expect(within(accounts).getAllByText("Held by hand")).toHaveLength(3);
    expect(within(accounts).getByRole("button", { name: "Example brokerage account" })).toBeInTheDocument();
    // 100,000 to 110,200, the last session from 109,300; SPY 700 to 728.7. Three holdings are 95% of it:
    // 38,570 pays nothing, 33,060 pays 1.2% and 33,060 pays 0.5%, so 397 + 165 a year is 0.5%.
    const row = within(accounts).getByRole("button", { name: /Example momentum strategy/ }).closest("tr")!;
    expect([...row.querySelectorAll("td")].map((cell) => cell.textContent)).toEqual(["Example momentum strategyRunning, 1 example alert", "$110,200", "3", "95.0%", "+0.8%", "0.5%", "+10.2%", "+4.1%"]);
    // One example account has a holding whose dividends are not known.
    expect(within(accounts).getByRole("button", { name: "Example savings account" }).closest("tr")).toHaveTextContent("Unknown");
    expect(within(accounts).getByRole("link", { name: "Accounts (3)" })).toHaveAttribute("href", "/accounts");
    expect(accounts).toHaveTextContent("Paper accounts are not in the totals.");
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

  it("lists the accounts with their deployments counted, and no total, alerts or paper rows", async () => {
    renderAccounts();
    const accounts = await screen.findByTestId("example-accounts");
    expect(screen.getByTestId("accounts-example-lead")).toHaveTextContent(ACCOUNTS_EXAMPLE_LEAD);
    expect(within(accounts).getByTestId("example-label")).toBeInTheDocument();
    expect(within(accounts).getByTestId("accounts-count").textContent).toBe("");
    // Two deployments run in the first example account, one in the second, none in the third.
    expect(within(accounts).getAllByTestId("account-row").map((row) => row.querySelector("td:last-child")!.textContent)).toEqual(["2", "1", "0"]);
    for (const part of ["example-total", "example-paper", "example-stopped"]) expect(screen.queryByTestId(part)).toBeNull();
  });

  it("a row opens the account's view, and Back returns to the page with the search and the sort as they were", async () => {
    renderAccounts();
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "xom" } });
    fireEvent.click(screen.getByRole("button", { name: "Sort by Today" }));
    expect(screen.getByTestId("accounts-count").textContent).toBe("1 of 3 accounts");
    fireEvent.click(screen.getByRole("button", { name: "Example savings account" }));
    expect(address).toBe("/accounts?account=example-savings");
    expect(await screen.findByRole("heading", { name: "Example savings account" })).toBeInTheDocument();
    act(() => go(-1));
    expect(await screen.findByRole("searchbox")).toHaveValue("xom");
    expect(address).toBe("/accounts");
    expect(screen.getByTestId("accounts-count").textContent).toBe("1 of 3 accounts");
    expect(screen.getByRole("button", { name: "Sort by Today" }).closest("th")).toHaveAttribute("aria-sort", "descending");
  });
});

describe("Dashboard: every holding in an account (issue 1654)", () => {
  it("an account opens all its holdings; a symbol held both ways is two rows", async () => {
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("example-accounts")).getByRole("button", { name: "Example brokerage account" }));
    const holdings = await screen.findByTestId("example-account-holdings");
    expect(within(holdings).getByTestId("example-label")).toBeInTheDocument();
    const apple = within(holdings).getAllByRole("link", { name: "AAPL" });
    expect(apple).toHaveLength(2);
    expect(apple[0].closest("tr")).toHaveTextContent("Example momentum strategy");
    expect(apple[1].closest("tr")).toHaveTextContent("By hand");
    expect(apple[0].getAttribute("href")).toMatch(/AAPL/);
    for (const label of ["Symbol", "Value", "Share of the account", "Today", "Gain since bought", "SPY since the same date", "Held by"]) {
      expect(within(holdings).getByRole("columnheader", { name: label })).toBeInTheDocument();
    }
  });

  it("a missing buy date or cost reads Unknown, and so does the SPY comparison that depends on it", async () => {
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("example-accounts")).getByRole("button", { name: "Example brokerage account" }));
    const row = within(await screen.findByTestId("example-account-holdings")).getByRole("link", { name: "KO" }).closest("tr")!;
    expect(within(row).getAllByText("Unknown")).toHaveLength(2);
    expect(row.textContent).not.toMatch(/buy|sell/i);
  });

  it("Held by hand opens the same table with only those holdings", async () => {
    renderMonitor([running]);
    fireEvent.click(within(await screen.findByTestId("example-accounts")).getAllByRole("button", { name: /Held by hand/ })[0]);
    const holdings = await screen.findByTestId("example-account-holdings");
    expect(within(holdings).getAllByRole("link", { name: "AAPL" })).toHaveLength(1);
    expect(within(holdings).queryByRole("link", { name: "NVDA" })).toBeNull();
    expect(holdings.textContent).not.toMatch(/Example momentum strategy/);
  });
});

describe("Dashboard: the designer's findings (issue 1654)", () => {
  const openAccount = async () => fireEvent.click(within(await screen.findByTestId("example-accounts")).getByRole("button", { name: "Example brokerage account" }));

  it("Needs you is not shown while no deployment exists, and example rows say their alerts are examples", async () => {
    renderMonitor([]);
    const paperRows = await screen.findByTestId("example-paper");
    expect(screen.queryByTestId("dashboard-needs-you")).toBeNull();
    expect(screen.queryByText("Needs you")).toBeNull();
    // The pullback example has two alerts, the momentum example one, the breakout example none.
    expect(within(paperRows).getByRole("button", { name: /Example pullback strategy/ }).closest("tr")).toHaveTextContent("2 example alerts");
    expect(within(paperRows).getByRole("button", { name: /Example breakout strategy/ }).closest("tr")).toHaveTextContent("None");
    expect(within(screen.getByTestId("example-accounts")).getByRole("button", { name: /Example momentum strategy/ }).closest("tr")).toHaveTextContent("1 example alert");
    expect(document.body.textContent).not.toMatch(/needs you|need you|invented/i);
  });

  it("Needs you lists a real deployment's alert only, never an example's", async () => {
    renderMonitor([running], jest.fn(), { ...running, alerts: [alert("correction")] });
    // The line that says it is checking becomes the list once the alerts are read.
    const needs = (await screen.findByText(/A data correction/)).closest<HTMLElement>('[data-testid="dashboard-needs-you"]')!;
    expect(within(needs).getAllByRole("listitem")).toHaveLength(1);
    expect(needs.textContent).not.toMatch(/Example/);
  });

  it("Held by is the second column and opens the deployment, which names itself and links to its account", async () => {
    renderMonitor([running]);
    await openAccount();
    const holdings = await screen.findByTestId("example-account-holdings");
    expect(screen.getByTestId("accounts-example-lead")).toHaveTextContent(ACCOUNTS_EXAMPLE_LEAD);
    expect(within(holdings).getAllByRole("columnheader").slice(0, 2).map((cell) => cell.textContent)).toEqual(["Symbol", "Held by"]);
    fireEvent.click(within(holdings).getAllByRole("button", { name: "Example momentum strategy" })[0]);
    const heading = await screen.findByTestId("deployment-heading");
    expect(within(heading).getByRole("heading", { name: "Example momentum strategy" })).toBeInTheDocument();
    expect(address).toBe("/dashboard?deployment=example-momentum");
    fireEvent.click(within(heading).getByRole("button", { name: "Running in Example brokerage account" }));
    expect(await screen.findByRole("heading", { name: "Example brokerage account" })).toBeInTheDocument();
    expect(address).toBe("/dashboard?account=example-brokerage");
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
    await screen.findByTestId("example-accounts");
    expect(address).toBe("/dashboard");
    await openAccount();
    expect(address).toBe("/dashboard?account=example-brokerage");
    await waitFor(() => expect(screen.getByRole("heading", { name: "Example brokerage account" })).toHaveFocus());
    act(() => void go(-1));
    const accounts = await screen.findByTestId("example-accounts");
    expect(address).toBe("/dashboard");
    await waitFor(() => expect(within(accounts).getByRole("button", { name: "Example brokerage account" })).toHaveFocus());
    fireEvent.click(within(accounts).getAllByRole("button", { name: "Held by hand" })[0]);
    expect(address).toBe("/dashboard?account=example-brokerage&held=by-hand");
    expect(await screen.findByRole("heading", { name: "Example brokerage account: held by hand" })).toBeInTheDocument();
  });

  it("a reload keeps what was open: a real deployment, an account, and nothing for a name it doesn't know", async () => {
    renderMonitor([running], jest.fn(), undefined, "/dashboard?deployment=dep-1");
    expect(await screen.findByTestId("dashboard-selected")).toHaveTextContent("RS leaders");
    expect(screen.queryByTestId("dashboard-deployments")).toBeNull();
    await waitFor(() => expect(screen.getByTestId("opened-heading")).toHaveFocus());
    expect(screen.getByTestId("opened-heading")).toHaveTextContent(/^RS leaders$/);
    cleanup();
    renderMonitor([running], jest.fn(), undefined, "/dashboard?account=example-retirement");
    expect(await screen.findByRole("heading", { name: "Example retirement account" })).toBeInTheDocument();
    cleanup();
    renderMonitor([running], jest.fn(), undefined, "/dashboard?deployment=gone");
    expect(await screen.findByTestId("dashboard-deployments")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "All accounts and deployments" })).toBeNull();
  });

  it("with Private on, the address, the heading and the account link carry no amount", async () => {
    setPrivate(true);
    renderMonitor([running]);
    await openAccount();
    fireEvent.click(within(await screen.findByTestId("example-account-holdings")).getAllByRole("button", { name: "Example momentum strategy" })[0]);
    const heading = await screen.findByTestId("deployment-heading");
    expect(address).toBe("/dashboard?deployment=example-momentum");
    expect(heading.textContent).toBe("Example momentum strategyRunning in Example brokerage account");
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

  it("the button shows its state and hides every amount on the list, in the page and in its names", async () => {
    renderMonitor([]);
    await screen.findByTestId("example-paper");
    expect(document.body.innerHTML).toMatch(/\$400,\d{3}|\$110,200/);
    // The control is in Studio's top bar now; the page follows the one setting.
    expect(screen.queryByRole("button", { name: /^Private/ })).toBeNull();
    act(() => setPrivate(true));
    noAmounts(document.body.innerHTML);
    expect(document.body.innerHTML).not.toMatch(/110,200|110200/);
    // The total has no percentage to stand for it; an account shows its share of the total.
    expect(within(screen.getByTestId("example-total")).getByText("Hidden")).toBeInTheDocument();
    expect(screen.getByTestId("example-accounts")).toHaveTextContent(/Share/);
    expect(screen.getByTestId("example-accounts").textContent).toMatch(/\d\d\.\d%/);
  });

  it("hides the amounts of an account's holdings and of a deployment's detail", async () => {
    setPrivate(true);
    renderMonitor([]);
    fireEvent.click(within(await screen.findByTestId("example-accounts")).getByRole("button", { name: "Example brokerage account" }));
    const holdings = await screen.findByTestId("example-account-holdings");
    noAmounts(document.body.innerHTML);
    expect(within(holdings).queryByRole("columnheader", { name: "Value" })).toBeNull();
    expect(within(holdings).getByRole("columnheader", { name: "Share of the account" })).toBeInTheDocument();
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

