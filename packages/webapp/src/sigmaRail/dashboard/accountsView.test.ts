import { accountsView, nextSort, reloadAccountsView, setAccountsView } from "./accountsView";

const KEY = "sigmarail.accounts.view";

beforeEach(() => {
  window.localStorage.clear();
  reloadAccountsView();
  setAccountsView({ search: "", broker: "" });
  window.localStorage.clear();
});

describe("how the accounts table is arranged (issue 1654)", () => {
  it("opens sorted by Total, largest first, with nothing pinned", () => {
    expect(accountsView()).toEqual({ sort: { field: "total", direction: "desc" }, pinned: [], search: "", broker: "" });
  });
  it("a header's first press sorts largest first, a second reverses it, and names start A to Z", () => {
    expect(nextSort({ field: "total", direction: "desc" }, "today")).toEqual({ field: "today", direction: "desc" });
    expect(nextSort({ field: "today", direction: "desc" }, "today")).toEqual({ field: "today", direction: "asc" });
    expect(nextSort({ field: "today", direction: "asc" }, "today")).toEqual({ field: "today", direction: "desc" });
    expect(nextSort({ field: "today", direction: "asc" }, "name")).toEqual({ field: "name", direction: "asc" });
  });
  it("keeps the sort and the pins in the browser, and the search and broker only while Studio is open", () => {
    setAccountsView({ sort: { field: "invested", direction: "asc" }, pinned: ["b"], search: "AAPL", broker: "North" });
    expect(JSON.parse(window.localStorage.getItem(KEY)!)).toEqual({ sort: { field: "invested", direction: "asc" }, pinned: ["b"] });
    expect(accountsView()).toMatchObject({ search: "AAPL", broker: "North" });
    reloadAccountsView();
    expect(accountsView()).toEqual({ sort: { field: "invested", direction: "asc" }, pinned: ["b"], search: "", broker: "" });
  });
  it("a stored arrangement it can't read opens as the first one", () => {
    window.localStorage.setItem(KEY, JSON.stringify({ sort: { field: "value", direction: "up" }, pinned: "b" }));
    reloadAccountsView();
    expect(accountsView()).toMatchObject({ sort: { field: "total", direction: "desc" }, pinned: [] });
    window.localStorage.setItem(KEY, "{");
    reloadAccountsView();
    expect(accountsView()).toMatchObject({ sort: { field: "total", direction: "desc" }, pinned: [] });
  });
});
