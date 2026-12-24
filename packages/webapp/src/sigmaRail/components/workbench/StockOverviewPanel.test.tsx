import { render, screen } from "@testing-library/react";
import type { StockIntrospectionData } from "../../types";
import { formatMarketCap, StockOverviewPanel } from "./StockOverviewPanel";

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

it("names the liabilities ratio for what it is, never as debt (#1353)", () => {
  // 41.2 of liabilities over 35 of equity is 1.177…, shown to two places.
  const data = { as_of_kpis: { mrq_de: 41.2 / 35 } } as unknown as StockIntrospectionData;
  render(<StockOverviewPanel data={data} />);

  expect(screen.getByText("Liabilities to equity").parentElement).toHaveTextContent(/^Liabilities to equity1\.18$/);
  expect(screen.queryByText("Debt / equity")).toBeNull();
});
