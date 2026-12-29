import { alertCountWords, holdingGain, returnsSinceStart, stopDistance, type Holding } from "./deploymentBook";
import { EXAMPLE_BOOK } from "./exampleDeployment";
import { measureById } from "../market/measures";

const holding = (over: Partial<Holding>): Holding => ({ symbol: "AAA", quantity: 10, entry_price: 50, last_price: 56, stop_price: 49, exit_due: null, ...over });

describe("a holding's figures", () => {
  it("gain is the last price against the entry price", () => {
    expect(holdingGain(holding({}))).toBeCloseTo(0.12, 10);
    expect(holdingGain(holding({ last_price: 45 }))).toBeCloseTo(-0.1, 10);
  });
  it("gain is unknown without a price, never 0", () => {
    expect(holdingGain(holding({ last_price: null }))).toBeNull();
    expect(holdingGain(holding({ entry_price: 0 }))).toBeNull();
  });
  it("distance to the stop is how far the last price is above it, as a share of the last price", () => {
    expect(stopDistance(holding({}))).toBeCloseTo(0.125, 10);
    expect(stopDistance(holding({ last_price: 48, stop_price: 49 }))).toBeCloseTo(-1 / 48, 10);
  });
  it("distance is unknown without a stop or a price", () => {
    expect(stopDistance(holding({ stop_price: null }))).toBeNull();
    expect(stopDistance(holding({ last_price: null }))).toBeNull();
  });
});

describe("account value against SPY since the start", () => {
  it("each is its return since the first session", () => {
    const rows = returnsSinceStart([
      { date: "2026-12-01", account_value: 100000, spy_close: 500 },
      { date: "2026-12-02", account_value: 103000, spy_close: 510 },
      { date: "2026-12-03", account_value: 99000, spy_close: null },
    ]);
    expect(rows.map((r) => r.date)).toEqual(["2026-12-01", "2026-12-02", "2026-12-03"]);
    expect(rows[0]).toEqual({ date: "2026-12-01", account: 0, spy: 0 });
    expect(rows[1].account).toBeCloseTo(0.03, 10);
    expect(rows[1].spy).toBeCloseTo(0.02, 10);
    expect(rows[2].account).toBeCloseTo(-0.01, 10);
    expect(rows[2].spy).toBeNull();
  });
  it("has nothing to say without a first value", () => {
    expect(returnsSinceStart([])).toEqual([]);
  });
});

describe("how many alerts", () => {
  it("counts in words", () => {
    expect(alertCountWords(0)).toBe("No alerts");
    expect(alertCountWords(1)).toBe("1 alert");
    expect(alertCountWords(3)).toBe("3 alerts");
    expect(alertCountWords(undefined)).toBe("Alerts unknown");
  });
});

describe("the example", () => {
  it("names only measures that Market shows", () => {
    expect(EXAMPLE_BOOK.market_rules.map((rule) => measureById(rule.measure)?.id)).toEqual(EXAMPLE_BOOK.market_rules.map((rule) => rule.measure));
    expect(EXAMPLE_BOOK.account).toHaveLength(30);
    expect(EXAMPLE_BOOK.account[0]).toEqual({ date: "2026-11-02", account_value: 100000, spy_close: 700 });
  });
});
