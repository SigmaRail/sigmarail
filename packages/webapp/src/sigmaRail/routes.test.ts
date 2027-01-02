import {
  chartSearch,
  formatChartOrigin,
  MARKET_SECTIONS,
  marketPath,
  marketSectionFromPath,
  parseChartOrigin,
  stockChartPath,
  strategyRevision,
  stockFromPath,
  stockPath,
  strategyIrIdFromPath,
  strategyPath,
  movedPath,
  tabForPath,
  TAB_PATHS,
} from "./routes";

describe("strategyPath / strategyIrIdFromPath", () => {
  it("builds bare and ir_id paths", () => {
    expect(strategyPath()).toBe("/strategies");
    expect(strategyPath("")).toBe("/strategies");
    expect(strategyPath("my-spec")).toBe("/strategies/my-spec");
    expect(strategyPath("a/b")).toBe("/strategies/a%2Fb");
  });

  it("parses ir_id from path", () => {
    expect(strategyIrIdFromPath("/strategies")).toBeNull();
    expect(strategyIrIdFromPath("/strategies/")).toBeNull();
    expect(strategyIrIdFromPath("/strategies/my-spec")).toBe("my-spec");
    expect(strategyIrIdFromPath("/strategies/a%2Fb")).toBe("a/b");
  });

  it("maps strategies segment to compose tab", () => {
    expect(tabForPath("/strategies")).toBe("compose");
    expect(tabForPath("/strategies/foo")).toBe("compose");
  });
});

describe("stockPath / stockFromPath", () => {
  it("builds the canonical ticker path", () => {
    expect(stockPath("nvda")).toBe("/stock/NVDA/chart");
    expect(stockPath(" nvda ", "chart")).toBe("/stock/NVDA/chart");
    expect(stockPath("brk.b")).toBe("/stock/BRK.B/chart");
  });

  it("parses ticker + section", () => {
    expect(stockFromPath("/stock/NVDA/chart")).toEqual({ ticker: "NVDA", section: "chart" });
    expect(stockFromPath("/stock/nvda")).toEqual({ ticker: "NVDA", section: "chart" });
    expect(stockFromPath("/stock/BRK.B/chart")).toEqual({ ticker: "BRK.B", section: "chart" });
  });

  it("falls back to chart for an unknown section and null for a bare path", () => {
    expect(stockFromPath("/stock/NVDA/technical-analysis").section).toBe("chart");
    expect(stockFromPath("/stock")).toEqual({ ticker: null, section: "chart" });
    expect(stockFromPath("/stock/")).toEqual({ ticker: null, section: "chart" });
  });

  it("maps the stock segment to the charts tab (and keeps /charts working)", () => {
    expect(tabForPath("/stock/NVDA/chart")).toBe("charts");
    expect(tabForPath("/stock/NVDA")).toBe("charts");
    expect(tabForPath("/charts")).toBe("charts");
  });
});

describe("chart origins (issue #473)", () => {
  it("writes and reads from= for a strategy at one revision and for a screen", () => {
    const strategy = { kind: "strategy" as const, id: "rs-leaders", revision: "3f2a91c0b7aa" };
    expect(formatChartOrigin(strategy)).toBe("strategy:rs-leaders@3f2a91c0b7aa");
    expect(parseChartOrigin("strategy:rs-leaders@3f2a91c0b7aa")).toEqual(strategy);
    expect(parseChartOrigin("strategy:rs-leaders")).toEqual({ kind: "strategy", id: "rs-leaders", revision: null });
    expect(parseChartOrigin("screen:42")).toEqual({ kind: "screen", id: "42" });
    expect(parseChartOrigin("bogus:1")).toBeNull();
    expect(parseChartOrigin("")).toBeNull();
    expect(parseChartOrigin(null)).toBeNull();
  });

  it("builds the chart address with the date and origin", () => {
    expect(stockChartPath("nvda", { asOf: "2026-12-04", from: { kind: "strategy", id: "s1", revision: "abc" } })).toBe(
      "/stock/NVDA/chart?as_of=2026-12-04&from=strategy%3As1%40abc",
    );
    expect(stockChartPath("NVDA")).toBe("/stock/NVDA/chart");
    expect(strategyRevision("0123456789abcdef")).toBe("0123456789ab");
    expect(strategyRevision(null)).toBeNull();
  });
});

describe("chart address date (issues #473, #514)", () => {
  const today = "2026-12-07";

  it("keeps today's as_of on a link that names its origin", () => {
    expect(chartSearch("?as_of=2026-12-07&from=screen%3Aa24b4986", today, today)).toBe("as_of=2026-12-07&from=screen%3Aa24b4986");
    expect(chartSearch("?as_of=2026-12-07&from=strategy%3Ars%403f2a", today, today)).toBe("as_of=2026-12-07&from=strategy%3Ars%403f2a");
  });

  it("leaves today out of a plain chart address and keeps any other date", () => {
    expect(chartSearch("?as_of=2026-12-07", today, today)).toBe("");
    expect(chartSearch("", "2026-12-04", today)).toBe("as_of=2026-12-04");
  });

  it("drops the screener's own parameters from a chart address", () => {
    expect(chartSearch("?screen=7&view=grid&from=screen%3A7", "2026-12-04", today)).toBe("from=screen%3A7&as_of=2026-12-04");
  });

  it("drops an edited screen's query, so it doesn't follow the person to Strategies (#1142)", () => {
    expect(chartSearch("?template=high_rs&q=%7B%22type%22%3A%22query%22%7D&view=list&new=blank", today, today)).toBe("new=blank");
  });
});

describe("Dashboard took over the Monitor page", () => {
  it("has one address, and the old one is sent to it", () => {
    expect(TAB_PATHS.monitor).toBe("/dashboard");
    expect(tabForPath("/dashboard")).toBe("monitor");
    expect(tabForPath("/en/dashboard")).toBe("monitor");
    expect(movedPath("/monitor")).toBe("/dashboard");
    expect(movedPath("/en/monitor")).toBe("/dashboard");
    expect(movedPath("/dashboard")).toBeNull();
    // The Accounts page sits beside it.
    expect(TAB_PATHS.accounts).toBe("/accounts");
    expect(tabForPath("/en/accounts")).toBe("accounts");
    expect(movedPath("/accounts")).toBeNull();
    expect(movedPath("/market")).toBeNull();
  });
});

describe("the Market page's tabs", () => {
  it("gives each tab its own address, and reads the tab back from it with or without a locale", () => {
    expect(MARKET_SECTIONS.map(marketPath)).toEqual(["/market", "/market/breadth", "/market/rotation", "/market/leaders"]);
    expect(MARKET_SECTIONS.map((section) => marketSectionFromPath(marketPath(section)))).toEqual(["overview", "breadth", "rotation", "leaders"]);
    expect(marketSectionFromPath("/en/market/leaders")).toBe("leaders");
    expect(MARKET_SECTIONS.map((section) => tabForPath(marketPath(section)))).toEqual(["market", "market", "market", "market"]);
  });
  it("opens the overview for a tab that doesn't exist", () => {
    expect(marketSectionFromPath("/market/other")).toBe("overview");
  });
});
