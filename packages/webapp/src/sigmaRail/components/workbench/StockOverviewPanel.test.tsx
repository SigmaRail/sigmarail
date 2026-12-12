import { formatMarketCap } from "./StockOverviewPanel";

describe("formatMarketCap", () => {
  // as_of_kpis.marketcap is in USD millions (daily_valuation), #568.
  it("shows an AAPL-sized cap in trillions", () => {
    expect(formatMarketCap(5026245.8)).toBe("$5.03T");
  });

  it("shows large and small caps in billions and millions", () => {
    expect(formatMarketCap(428697.8)).toBe("$428.7B");
    expect(formatMarketCap(1840)).toBe("$1.8B");
    expect(formatMarketCap(312.4)).toBe("$312M");
  });

  it("shows a cap under a million in dollars", () => {
    expect(formatMarketCap(0.75)).toBe("$750,000");
  });

  it("shows a dash only when the cap is unknown; zero is a value", () => {
    expect(formatMarketCap(null)).toBe("—");
    expect(formatMarketCap(0)).toBe("$0");
  });
});
