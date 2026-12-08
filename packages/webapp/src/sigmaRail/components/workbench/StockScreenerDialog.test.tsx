import { formatCellValue } from "./StockScreenerDialog";

describe("formatCellValue market cap", () => {
  // The screener's marketcap is in USD millions (screener_price_tech_daily), #573.
  it("shows an AAPL-sized cap in trillions", () => {
    expect(formatCellValue("marketcap", 5026245.8)).toBe("$5.03T");
  });

  it("shows mid and small caps in billions and millions", () => {
    expect(formatCellValue("marketcap", 5294.6)).toBe("$5.3B");
    expect(formatCellValue("market_cap", 312.4)).toBe("$312M");
  });

  it("shows a cap under a million in whole dollars", () => {
    expect(formatCellValue("marketcap", 0.75)).toBe("$750000");
  });

  it("leaves a missing or non-numeric cap as it is", () => {
    expect(formatCellValue("marketcap", null)).toBe("—");
    expect(formatCellValue("marketcap", "n/a")).toBe("n/a");
  });
});
