import {
  EMPTY_STATE,
  MAX_KEPT_ALIVE,
  MAX_TABS,
  STORAGE_KEY,
  closeTab,
  describeTab,
  followAddress,
  keptAlive,
  loadTabs,
  openTab,
  saveTabs,
  selectTab,
  tabTitle,
  type StudioTabsState,
} from "./tabModel";

const NVDA = "/en/stock/NVDA/chart?as_of=2026-12-04&from=strategy%3Ars-leaders%403f2a91c0b7aa";

function three(): StudioTabsState {
  let s = openTab(EMPTY_STATE, "/en/screens", "a");
  s = openTab(s, "/en/strategies/rs-leaders", "b");
  return openTab(s, NVDA, "c");
}

describe("Studio tab model (#475)", () => {
  it("opens a tab after the active one and activates it", () => {
    let s = three();
    s = selectTab(s, "a");
    s = openTab(s, "/en/charts", "d");
    expect(s.tabs.map((t) => t.id)).toEqual(["a", "d", "b", "c"]);
    expect(s.activeId).toBe("d");
  });

  it("opens a tab behind the active one when asked, as a command-click does", () => {
    const s = openTab(three(), "/en/charts", "d", false);
    expect(s.activeId).toBe("c");
    expect(s.tabs.map((t) => t.id)).toEqual(["a", "b", "c", "d"]);
  });

  it("closes the oldest inactive tab past the limit", () => {
    let s = EMPTY_STATE;
    for (let i = 0; i < MAX_TABS + 2; i += 1) s = openTab(s, `/en/stock/T${i}/chart`, `t${i}`);
    expect(s.tabs).toHaveLength(MAX_TABS);
    expect(s.activeId).toBe(`t${MAX_TABS + 1}`);
  });

  it("closing the active tab activates its right neighbour, else its left", () => {
    let s = selectTab(three(), "b");
    s = closeTab(s, "b");
    expect(s.activeId).toBe("c");
    s = closeTab(s, "c");
    expect(s.activeId).toBe("a");
    expect(closeTab(s, "a")).toEqual({ tabs: [], activeId: null });
  });

  it("closing an inactive tab keeps the active one", () => {
    expect(closeTab(three(), "a").activeId).toBe("c");
  });

  it("the active tab follows the address", () => {
    const s = followAddress(three(), "/en/stock/AMD/chart");
    expect(s.tabs.find((t) => t.id === "c")?.path).toBe("/en/stock/AMD/chart");
    expect(s.tabs.find((t) => t.id === "a")?.path).toBe("/en/screens");
  });

  it("keeps the active tab and the most recent others rendered, up to the cap", () => {
    let s = EMPTY_STATE;
    for (let i = 0; i < 7; i += 1) s = openTab(s, `/en/stock/T${i}/chart`, `t${i}`);
    const alive = keptAlive(s, ["t6", "t2", "t0", "t5", "t1"]);
    expect(alive.size).toBe(MAX_KEPT_ALIVE);
    expect([...alive]).toEqual(["t6", "t2", "t0", "t5"]);
  });

  it("saves and restores the tabs, and ignores anything malformed", () => {
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    saveTabs(storage, three());
    expect(loadTabs(storage)).toEqual(three());
    store.set(STORAGE_KEY, JSON.stringify({ tabs: [{ id: "x", path: "https://elsewhere" }, { id: 3 }], activeId: "x" }));
    expect(loadTabs(storage)).toEqual(EMPTY_STATE);
    store.set(STORAGE_KEY, "not json");
    expect(loadTabs(storage)).toEqual(EMPTY_STATE);
  });

  it("names a tab from its address", () => {
    expect(describeTab(NVDA)).toEqual({
      section: "charts",
      name: "NVDA",
      origin: { kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" },
    });
    expect(tabTitle(describeTab(NVDA), "RS leaders")).toBe("NVDA · from RS leaders");
    expect(tabTitle(describeTab(NVDA))).toBe("NVDA · from a strategy");
    expect(tabTitle(describeTab("/en/stock/AMD/chart?from=screen%3A12"))).toBe("AMD · from a screen");
    expect(tabTitle(describeTab("/en/backtests"))).toBe("Backtests");
    expect(tabTitle(describeTab("/en/strategies/rs-leaders"))).toBe("Strategy rs-leaders");
  });
});
