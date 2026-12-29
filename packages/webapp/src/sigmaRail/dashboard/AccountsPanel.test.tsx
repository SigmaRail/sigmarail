import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { setPrivate } from "../lib/privacy";
import type { Account } from "./accountBook";
import { ALPHA, BETA, DELTA, GAMMA } from "./accounts.fixture";
import { AccountsPanel } from "./AccountsPanel";
import { olderSession, returnFrom } from "./AccountsTable";
import { accountsView, reloadAccountsView, setAccountsView } from "./accountsView";
import * as read from "./useAccounts";

jest.mock("./useAccounts");

const retry = jest.fn();
const onOpen = jest.fn();
type Read = Partial<read.AccountsRead>;
function show(page: "dashboard" | "accounts", accounts: Account[] = [ALPHA, BETA, GAMMA, DELTA], other: Read = {}) {
  jest.mocked(read.useAccounts).mockReturnValue({ state: "ready", accounts, refusal: null, synced_at: "2026-12-29T19:45:02", priced_on: "2026-12-28", retry, ...other });
  render(
    <MemoryRouter initialEntries={[`/${page}`]}>
      <AccountsPanel page={page} onOpen={onOpen} />
    </MemoryRouter>,
  );
}
const cells = (row: Element) => [...row.querySelectorAll("td")].map((cell) => cell.textContent);
const rows = () => [...document.querySelectorAll("tbody tr")].map((row) => row.querySelector("td")!.textContent);
const header = (label: string) => screen.getByRole("button", { name: `Sort by ${label}` }).closest("th")!;

beforeEach(() => {
  window.localStorage.clear();
  reloadAccountsView();
  setAccountsView({ search: "", broker: "" });
  setPrivate(false);
  retry.mockClear();
  onOpen.mockClear();
});
afterEach(cleanup);

describe("the accounts table on the Accounts page (issue 1654)", () => {
  it("has the agreed columns, each sorting by its name, and opens by Total with the largest first", () => {
    show("accounts");
    expect(screen.getAllByRole("columnheader").map((head) => within(head).getAllByRole("button")[0].getAttribute("aria-label"))).toEqual(
      ["Account", "Total", "Holdings", "Invested", "Last session", "Yield", "Return", "SPY", "Deployments"].map((label) => `Sort by ${label}`),
    );
    expect(header("Total")).toHaveAttribute("aria-sort", "descending");
    expect(header("Last session")).toHaveAttribute("aria-sort", "none");
    // Each deployment and what is held by hand stays under its own account.
    expect(rows()).toEqual(["BetaSouth", "Held by hand", "AlphaNorth", "TrendRunning, 2 need you", "Held by hand", "GammaPaper", "DeltaNorth"]);
  });

  it("shows each account's hand-worked figures, and Unknown for one it doesn't have", () => {
    show("accounts");
    const [beta, , alpha, trend, byHand, gamma, delta] = [...document.querySelectorAll("tbody tr")];
    // Beta was last valued on 2 Dec, a day before the newest session in the table, so its figure carries that date.
    expect(cells(beta)).toEqual(["BetaSouth", "$2,100", "1", "50.0%", "+5.0% · 2 Dec", "1.0%", "+5.0%", "+10.0%", "0"]);
    // 1,000 against 900 is +11.1%; one holding's dividends are not known, so the yield is not either.
    expect(cells(alpha)).toEqual(["AlphaNorth", "$1,000", "2", "60.0%", "+11.1%", "Unknown", "+25.0%", "+10.0%", "1"]);
    // The deployment holds 300 of its 300 and is paid 6 a year; held by hand is 300 of 700.
    expect(cells(trend)).toEqual(["TrendRunning, 2 need you", "$300", "1", "100.0%", "+11.1%", "2.0%", "+25.0%", "+10.0%", ""]);
    expect(cells(byHand)).toEqual(["Held by hand", "$700", "2", "42.9%", "+11.1%", "Unknown", "+25.0%", "+10.0%", ""]);
    // The paper account's last session is 2 Dec too.
    expect(cells(gamma)).toEqual(["GammaPaper", "$450", "0", "0.0%", "−10.0% · 2 Dec", "0.0%", "−10.0%", "+10.0%", "0"]);
    expect(cells(delta)).toEqual(["DeltaNorth", "Unknown", "0", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown", "0"]);
  });

  it("a header sorts, a second press reverses it, and Unknown stays last both ways", () => {
    show("accounts");
    const accounts = () => [...screen.getAllByTestId("account-row")].map((row) => row.querySelector("td")!.textContent);
    fireEvent.click(screen.getByRole("button", { name: "Sort by Last session" }));
    expect(header("Last session")).toHaveAttribute("aria-sort", "descending");
    expect(header("Total")).toHaveAttribute("aria-sort", "none");
    expect(accounts()).toEqual(["AlphaNorth", "BetaSouth", "GammaPaper", "DeltaNorth"]);
    fireEvent.click(screen.getByRole("button", { name: "Sort by Last session" }));
    expect(header("Last session")).toHaveAttribute("aria-sort", "ascending");
    expect(accounts()).toEqual(["GammaPaper", "BetaSouth", "AlphaNorth", "DeltaNorth"]);
    expect(rows()).toEqual(["GammaPaper", "BetaSouth", "Held by hand", "AlphaNorth", "TrendRunning, 2 need you", "Held by hand", "DeltaNorth"]);
  });

  it("each column explains itself behind its question mark", () => {
    show("accounts");
    expect(screen.queryByRole("button", { name: "About Account" })).toBeNull();
    const about: Record<string, string> = {
      Total: "The account's value: its positions plus its cash.",
      Holdings: "How many stocks and funds the account holds.",
      Invested: "The value of all positions, long plus short, as a share of Total. Above 100% means the account is borrowing.",
      "Last session": "The change in value on the latest session stored for the account, in percent, not counting deposits and withdrawals.",
      Yield: "A year of dividends at each holding's current rate, as a share of Total.",
      Return: "Return since the account's first session here, or since the date shown when earlier daily values don't match the account's records. Deposits and withdrawals are not counted.",
      SPY: "SPY's return over the same dates.",
      Deployments: "How many deployments are running in the account.",
    };
    for (const [label, text] of Object.entries(about)) {
      fireEvent.click(screen.getByRole("button", { name: `About ${label}` }));
      expect(screen.getByTestId("about-text").textContent).toBe(text);
    }
    fireEvent.click(screen.getByRole("button", { name: "About Deployments" }));
    expect(screen.queryByTestId("about-text")).toBeNull();
  });

  it("a pinned account is first under every sort and is still pinned after a reload", () => {
    show("accounts");
    const accounts = () => screen.getAllByTestId("account-row").map((row) => row.querySelector("td")!.textContent);
    const pin = screen.getByRole("button", { name: "Pin Alpha to the top" });
    expect(pin).toHaveAttribute("aria-pressed", "false");
    expect(pin).toHaveAttribute("title", "Pin Alpha to the top");
    fireEvent.click(pin);
    expect(screen.getByRole("button", { name: "Unpin Alpha" })).toHaveAttribute("aria-pressed", "true");
    expect(accounts()).toEqual(["AlphaNorth", "BetaSouth", "GammaPaper", "DeltaNorth"]);
    fireEvent.click(screen.getByRole("button", { name: "Sort by Total" }));
    expect(accounts()).toEqual(["AlphaNorth", "GammaPaper", "BetaSouth", "DeltaNorth"]);
    // The pin is not the row: pressing it opens nothing.
    expect(onOpen).not.toHaveBeenCalled();
    act(() => reloadAccountsView());
    expect(accountsView().pinned).toEqual(["a"]);
    expect(accounts()).toEqual(["AlphaNorth", "GammaPaper", "BetaSouth", "DeltaNorth"]);
    fireEvent.click(screen.getByRole("button", { name: "Unpin Alpha" }));
    expect(accounts()).toEqual(["GammaPaper", "AlphaNorth", "BetaSouth", "DeltaNorth"]);
  });

  it("typing narrows the rows by name or by a symbol held, and the count follows", () => {
    show("accounts");
    const search = screen.getByRole("searchbox", { name: "Search accounts by name or by a symbol held" });
    expect(search).toHaveAttribute("placeholder", "Account or symbol held");
    // The count is said only while a search or a broker narrows the rows.
    expect(screen.getByTestId("accounts-count").textContent).toBe("");
    fireEvent.change(search, { target: { value: "ccc" } });
    expect(screen.getAllByTestId("account-row").map((row) => row.querySelector("td")!.textContent)).toEqual(["BetaSouth"]);
    expect(screen.getByTestId("accounts-count").textContent).toBe("1 of 4 accounts");
    fireEvent.change(search, { target: { value: "zzz" } });
    expect(screen.getByTestId("accounts-no-match")).toHaveTextContent("No account matches “zzz”.");
    expect(screen.getByTestId("accounts-count").textContent).toBe("0 of 4 accounts");
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getAllByTestId("account-row")).toHaveLength(4);
    expect(search).toHaveValue("");
    expect(screen.getByTestId("accounts-count").textContent).toBe("");
  });

  it("the broker choice lists each broker and Paper, and narrows the rows", () => {
    window.HTMLElement.prototype.hasPointerCapture = jest.fn();
    window.HTMLElement.prototype.scrollIntoView = jest.fn();
    show("accounts");
    const broker = screen.getByRole("combobox", { name: "Broker" });
    expect(broker).toHaveTextContent("All brokers");
    fireEvent.keyDown(broker, { key: "Enter" });
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["All brokers", "North", "South", "Paper"]);
    fireEvent.click(screen.getByRole("option", { name: "North" }));
    expect(screen.getAllByTestId("account-row").map((row) => row.querySelector("td")!.textContent)).toEqual(["AlphaNorth", "DeltaNorth"]);
    expect(screen.getByTestId("accounts-count").textContent).toBe("2 of 4 accounts");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "beta" } });
    expect(screen.getByTestId("accounts-no-match")).toHaveTextContent("No North account matches “beta”.");
  });

  it("selecting a row, or its name, opens that account, its deployment or what is held by hand", () => {
    show("accounts");
    fireEvent.click(screen.getByRole("button", { name: "Alpha" }));
    expect(onOpen).toHaveBeenLastCalledWith({ kind: "account", id: "a", byHand: false });
    fireEvent.click(screen.getByRole("button", { name: "Trend" }).closest("tr")!);
    expect(onOpen).toHaveBeenLastCalledWith({ kind: "deployment", id: "d1" });
    fireEvent.click(screen.getAllByRole("button", { name: "Held by hand" })[1]);
    expect(onOpen).toHaveBeenLastCalledWith({ kind: "account", id: "a", byHand: true });
  });

  it("says how accounts are added, with no button to add one, and that paper accounts are not in the totals", () => {
    show("accounts");
    expect(screen.getByTestId("accounts-added").textContent).toBe("Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.");
    expect(screen.getByTestId("accounts-synced")).toHaveTextContent("Paper accounts are not in the totals.");
    expect(screen.queryByRole("button", { name: /new account/i })).toBeNull();
    expect(screen.queryByTestId("example-label")).toBeNull();
  });

  it("with no account stored, says so once and shows no table", () => {
    show("accounts", []);
    expect(screen.getByTestId("accounts-none").textContent).toBe(
      "No account is connected yet. Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.",
    );
    expect(screen.queryByTestId("accounts-added")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("a failed read says so with the shared button, and never that there is no account", () => {
    show("accounts", [], { state: "failed" });
    expect(screen.getByTestId("accounts-failed")).toHaveTextContent("Your accounts couldn't be loaded.");
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("while the accounts load, says so with no table, no account and no example", () => {
    show("accounts", [], { state: "loading" });
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    expect(screen.queryByTestId("accounts-failed")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Example/);
  });

  it("a refusal shows the server's sentence, and no count or table", () => {
    const refusal = "Only the owner of the workspace that these accounts belong to can see them.";
    show("dashboard", [], { state: "refused", refusal });
    expect(screen.getByTestId("accounts-refused").textContent).toBe(refusal);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("link", { name: /Accounts/ })).toBeNull();
  });

  it("says when the accounts were last synced and which close values the holdings, on both pages", () => {
    // The stored time has no zone, so it reads as it is written.
    const words = "Paper accounts are not in the totals. Last synced 29 Dec 2026, 19:45. Holdings are valued at the close on 28 Dec 2026.";
    show("accounts");
    expect(screen.getByTestId("accounts-synced").textContent).toBe(words);
    cleanup();
    show("dashboard");
    expect(screen.getByTestId("accounts-synced").textContent).toBe(words);
    expect(document.body.textContent).not.toMatch(/Today/);
  });

  it("an unknown sync time says so, and a missing close date is left out", () => {
    show("accounts", [ALPHA], { synced_at: null, priced_on: null });
    expect(screen.getByTestId("accounts-synced").textContent).toBe("Paper accounts are not in the totals. The time of the last sync is unknown.");
  });
});

describe("the accounts table with Private on", () => {
  it("reads Share for Total: an account's share of the real accounts, a row under it its share of that account", () => {
    show("accounts", [ALPHA, BETA, GAMMA]);
    act(() => setPrivate(true));
    expect(screen.queryByRole("button", { name: "Sort by Total" })).toBeNull();
    // Sorting by Share is the Total order.
    expect(header("Share")).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(screen.getByRole("button", { name: "About Share" }));
    expect(screen.getByTestId("about-text").textContent).toBe("The account's share of all real accounts. A row under it shows its share of that account.");
    // 2,100 and 1,000 of 3,100; the paper account is in no total; 300 and 700 of 1,000.
    const table = [...document.querySelectorAll("tbody tr")].map((row) => cells(row).slice(0, 2));
    expect(table).toEqual([["BetaSouth", "67.7%"], ["Held by hand", "100.0%"], ["AlphaNorth", "32.3%"], ["TrendRunning, 2 need you", "30.0%"], ["Held by hand", "70.0%"], ["GammaPaper", "Paper"]]);
    // The other figures stay as they were.
    expect(cells(document.querySelectorAll("tbody tr")[2]).slice(2)).toEqual(["2", "60.0%", "+11.1%", "Unknown", "+25.0%", "+10.0%", "1"]);
  });
  it("carries no amount in a cell, a title or an accessible name, and a search for an amount finds nothing", () => {
    setPrivate(true);
    show("accounts", [ALPHA, BETA, GAMMA]);
    expect(document.body.innerHTML).not.toMatch(/\$|2,?100|1,?000|1,?050|3,?100|\b450\b|\b700\b|\b300\b/);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "2100" } });
    expect(screen.getByTestId("accounts-count").textContent).toBe("0 of 3 accounts");
  });
  it("a deployment whose alert count isn't known says so, and one with none says nothing", () => {
    const part = (deployment_id: string, strategy: string, alerts_needing_person: number | null) => ({ ...ALPHA.parts[0], deployment_id, strategy, alerts_needing_person });
    show("accounts", [{ ...ALPHA, parts: [part("d1", "Trend", null), part("d2", "Calm", 0)] }]);
    expect(screen.getAllByTestId("account-part-row").map((row) => cells(row)[0])).toEqual(["TrendRunning, alerts unknown", "CalmRunning"]);
  });
  it("a row shows its own session's date only when that is older than the table's newest, with the year when it differs", () => {
    expect(olderSession("2026-12-02", "2026-12-03")).toBe(" · 2 Dec");
    expect(olderSession("2025-12-31", "2026-01-02")).toBe(" · 31 Dec 2025");
    expect(olderSession("2026-12-03", "2026-12-03")).toBe("");
    expect(olderSession(null, "2026-12-03")).toBe("");
    expect(olderSession("2026-12-03", null)).toBe("");
    // A return that leaves out earlier sessions says where it starts; one that leaves out none says nothing.
    expect(returnFrom("2026-10-05", "2026-12-24")).toBe(" · since 5 Oct");
    expect(returnFrom("2025-10-22", "2026-12-24")).toBe(" · since 22 Oct 2025");
    expect(returnFrom(null, "2026-12-24")).toBe("");
    // Alone in the table, Beta's 2 Dec is the newest session, so no date is added; a search doesn't change which day is newest.
    show("accounts", [BETA]);
    expect(cells(screen.getByTestId("account-row"))[4]).toBe("+5.0%");
  });
  it("a share of a total that isn't known reads Unknown", () => {
    setPrivate(true);
    show("accounts", [ALPHA, DELTA]);
    expect(screen.getAllByTestId("account-row").map((row) => cells(row)[1])).toEqual(["Unknown", "Unknown"]);
  });
});

describe("the accounts table on the Dashboard", () => {
  it("is the same table without the search, the filter and the Deployments column, under a heading that opens the Accounts page", () => {
    show("dashboard");
    expect(screen.getByRole("link", { name: "Accounts (4)" })).toHaveAttribute("href", "/accounts");
    expect(screen.getAllByRole("columnheader").map((head) => within(head).getAllByRole("button")[0].textContent)).toEqual(["Account", "Total▼", "Holdings", "Invested", "Last session", "Yield", "Return", "SPY"]);
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByTestId("accounts-added")).toBeNull();
    expect(cells(screen.getAllByTestId("account-row")[1])).toEqual(["AlphaNorth", "$1,000", "2", "60.0%", "+11.1%", "Unknown", "+25.0%", "+10.0%"]);
  });
  it("is arranged as the Accounts page left it", () => {
    setAccountsView({ sort: { field: "name", direction: "asc" }, pinned: ["d"] });
    show("dashboard");
    expect(screen.getAllByTestId("account-row").map((row) => row.querySelector("td")!.textContent)).toEqual(["DeltaNorth", "AlphaNorth", "BetaSouth", "GammaPaper"]);
    expect(header("Account")).toHaveAttribute("aria-sort", "ascending");
  });
});
