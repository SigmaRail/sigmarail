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
function show(accounts: Account[] = [ALPHA, BETA, GAMMA, DELTA], other: Read = {}) {
  jest.mocked(read.useAccounts).mockReturnValue({ state: "ready", accounts, refusal: null, snapshot_at: "2026-12-29T19:45:02", priced_on: "2026-12-28", retry, ...other });
  render(
    <MemoryRouter initialEntries={["/accounts"]}>
      <AccountsPanel onOpen={onOpen} />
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
    show();
    expect(screen.getAllByRole("columnheader").map((head) => within(head).getAllByRole("button")[0].getAttribute("aria-label"))).toEqual(
      ["Account", "Total", "Holdings", "Invested", "Last session", "Yield", "Return", "SPY"].map((label) => `Sort by ${label}`),
    );
    expect(header("Total")).toHaveAttribute("aria-sort", "descending");
    expect(header("Last session")).toHaveAttribute("aria-sort", "none");
    // One row an account, and nothing under it: no deployment and no "Held by hand".
    expect(rows()).toEqual(["BetaSouth", "AlphaNorth", "GammaPaper", "DeltaNorth"]);
    expect(screen.queryByRole("button", { name: "Sort by Deployments" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/deployment|held by hand|Trend/i);
  });

  it("shows each account's hand-worked figures, and Unknown for one it doesn't have", () => {
    show();
    const [beta, alpha, gamma, delta] = [...document.querySelectorAll("tbody tr")];
    // Beta was last valued on 2 Dec, a day before the newest session in the table, so its figure carries that date.
    expect(cells(beta)).toEqual(["BetaSouth", "$2,100", "1", "50.0%", "+5.0% · 2 Dec", "1.0%", "+5.0%", "+10.0%"]);
    // 1,000 against 900 is +11.1%; one holding's dividends are not known, so the yield is not either.
    expect(cells(alpha)).toEqual(["AlphaNorth", "$1,000", "2", "60.0%", "+11.1%", "Unknown", "+25.0%", "+10.0%"]);
    // The paper account's last session is 2 Dec too.
    expect(cells(gamma)).toEqual(["GammaPaper", "$450", "0", "0.0%", "−10.0% · 2 Dec", "0.0%", "−10.0%", "+10.0%"]);
    expect(cells(delta)).toEqual(["DeltaNorth", "Unknown", "0", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown"]);
  });

  it("a header sorts, a second press reverses it, and Unknown stays last both ways", () => {
    show();
    const accounts = () => [...screen.getAllByTestId("account-row")].map((row) => row.querySelector("td")!.textContent);
    fireEvent.click(screen.getByRole("button", { name: "Sort by Last session" }));
    expect(header("Last session")).toHaveAttribute("aria-sort", "descending");
    expect(header("Total")).toHaveAttribute("aria-sort", "none");
    expect(accounts()).toEqual(["AlphaNorth", "BetaSouth", "GammaPaper", "DeltaNorth"]);
    fireEvent.click(screen.getByRole("button", { name: "Sort by Last session" }));
    expect(header("Last session")).toHaveAttribute("aria-sort", "ascending");
    expect(accounts()).toEqual(["GammaPaper", "BetaSouth", "AlphaNorth", "DeltaNorth"]);
  });

  it("each column explains itself behind its question mark", () => {
    show();
    expect(screen.queryByRole("button", { name: "About Account" })).toBeNull();
    const about: Record<string, string> = {
      Total: "The account's value: its positions plus its cash.",
      Holdings: "How many stocks and funds the account holds.",
      Invested: "The value of all positions, long plus short, as a share of Total. Above 100% means the account is borrowing.",
      "Last session": "The change in value on the latest session stored for the account, in percent, not counting deposits and withdrawals.",
      Yield: "A year of dividends at each holding's current rate, as a share of Total.",
      Return: "Return since the account's first session here, or since the date shown when earlier daily values don't match the account's records. Deposits and withdrawals are not counted. It reads Unknown while the latest daily value can't be confirmed from the account's records.",
      SPY: "SPY's return over the same dates.",
    };
    for (const [label, text] of Object.entries(about)) {
      fireEvent.click(screen.getByRole("button", { name: `About ${label}` }));
      expect(screen.getByTestId("about-text").textContent).toBe(text);
    }
    fireEvent.click(screen.getByRole("button", { name: "About SPY" }));
    expect(screen.queryByTestId("about-text")).toBeNull();
  });

  it("a pinned account is first under every sort and is still pinned after a reload", () => {
    show();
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
    show();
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
    show();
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

  it("selecting a row, or its name, opens that account", () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Alpha" }));
    expect(onOpen.mock.calls).toEqual([["a"]]);
    fireEvent.click(screen.getByRole("button", { name: "Beta" }).closest("tr")!);
    expect(onOpen.mock.calls).toEqual([["a"], ["b"]]);
  });

  it("says how accounts are added, with no button to add one", () => {
    show();
    expect(screen.getByTestId("accounts-added").textContent).toBe("Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.");
    expect(screen.queryByRole("button", { name: /new account/i })).toBeNull();
    expect(screen.queryByTestId("example-label")).toBeNull();
  });

  it("with no account stored, says so once and shows no table", () => {
    show([]);
    expect(screen.getByTestId("accounts-none").textContent).toBe(
      "No account is connected yet. Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.",
    );
    expect(screen.queryByTestId("accounts-added")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("a failed read says so with the shared button, and never that there is no account", () => {
    show([], { state: "failed" });
    expect(screen.getByTestId("accounts-failed")).toHaveTextContent("Your accounts couldn't be loaded.");
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("while the accounts load, says so with no table, no account and no example", () => {
    show([], { state: "loading" });
    expect(screen.getByTestId("accounts-loading")).toHaveTextContent("Loading your accounts");
    expect(screen.queryByTestId("accounts-none")).toBeNull();
    expect(screen.queryByTestId("accounts-failed")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    expect(document.body.textContent).not.toMatch(/Example/);
  });

  it("a refusal shows the server's sentence, and no count or table", () => {
    const refusal = "Only the owner of the workspace that these accounts belong to can see them.";
    show([], { state: "refused", refusal });
    expect(screen.getByTestId("accounts-refused").textContent).toBe(refusal);
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("says when the accounts were last synced and which close values the holdings, and nothing of a total", () => {
    show();
    // The stored time has no zone, so it reads as it is written.
    expect(screen.getByTestId("accounts-synced").textContent).toBe("Last synced 29 Dec 2026, 19:45. Holdings are valued at the close on 28 Dec 2026.");
    expect(document.body.textContent).not.toMatch(/Today/);
  });

  it("an unknown sync time says so, and a missing close date is left out", () => {
    show([ALPHA], { snapshot_at: null, priced_on: null });
    expect(screen.getByTestId("accounts-synced").textContent).toBe("The time of the last sync is unknown.");
  });
});

describe("the accounts table with Private on", () => {
  it("reads Share for Total: an account's share of the real accounts", () => {
    show([ALPHA, BETA, GAMMA]);
    act(() => setPrivate(true));
    expect(screen.queryByRole("button", { name: "Sort by Total" })).toBeNull();
    // Sorting by Share is the Total order.
    expect(header("Share")).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(screen.getByRole("button", { name: "About Share" }));
    expect(screen.getByTestId("about-text").textContent).toBe("The account's value as a share of all your real-money accounts. A paper account reads Paper.");
    // 2,100 and 1,000 of 3,100; the paper account is no share of the real ones.
    const table = [...document.querySelectorAll("tbody tr")].map((row) => cells(row).slice(0, 2));
    expect(table).toEqual([["BetaSouth", "67.7%"], ["AlphaNorth", "32.3%"], ["GammaPaper", "Paper"]]);
    // The other figures stay as they were.
    expect(cells(document.querySelectorAll("tbody tr")[1]).slice(2)).toEqual(["2", "60.0%", "+11.1%", "Unknown", "+25.0%", "+10.0%"]);
  });
  it("carries no amount in a cell, a title or an accessible name, and a search for an amount finds nothing", () => {
    setPrivate(true);
    show([ALPHA, BETA, GAMMA]);
    expect(document.body.innerHTML).not.toMatch(/\$|2,?100|1,?000|1,?050|3,?100|\b450\b|\b700\b|\b300\b/);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "2100" } });
    expect(screen.getByTestId("accounts-count").textContent).toBe("0 of 3 accounts");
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
    show([BETA]);
    expect(cells(screen.getByTestId("account-row"))[4]).toBe("+5.0%");
  });
  it("an account with a value and no share to stand for it reads Hidden; only a value that isn't stored reads Unknown", () => {
    setPrivate(true);
    // Delta has no value, so the real accounts' total is not known and Alpha's 1,000 is no share of it.
    show([ALPHA, DELTA]);
    expect(screen.getAllByTestId("account-row").map((row) => cells(row).slice(0, 2))).toEqual([["AlphaNorth", "Hidden"], ["DeltaNorth", "Unknown"]]);
    expect(document.body.innerHTML).not.toMatch(/\$|1,?000/);
  });
});
