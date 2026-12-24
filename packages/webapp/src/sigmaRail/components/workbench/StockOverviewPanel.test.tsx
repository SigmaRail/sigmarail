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

describe("percentages read in their served unit, never guessed from their size (#1465)", () => {
  /** The text beside a label, with these figures in the payload. */
  function shown(label: string, kpis: Record<string, unknown>): string {
    const { unmount } = render(<StockOverviewPanel data={{ as_of_kpis: kpis } as unknown as StockIntrospectionData} />);
    const row = screen.getByText(label).parentElement!.textContent!;
    unmount();
    return row.slice(label.length);
  }

  it.each([
    [0.171, "0.2%"],
    [0.17, "0.2%"],
    [1.5, "1.5%"],
    [3.2, "3.2%"],
    [0, "0.0%"],
    [null, "—"],
    [undefined, "—"],
  ])("ATR of %s, a percent, reads %s", (value, text) => {
    expect(shown("ATR", { atr_14_pct: value })).toBe(text);
  });

  it.each([
    [99.2, 100, "−0.8%"],
    [80, 100, "−20.0%"],
    [100, 100, "0.0%"],
    [100.5, 100, "+0.5%"],
    [null, 100, "—"],
    [99.2, null, "—"],
    [undefined, undefined, "—"],
  ])("a close of %s against a 52-week high of %s reads %s", (close, high, text) => {
    expect(shown("From 52-week high", { close, high_52w: high })).toBe(text);
  });

  it.each([
    [0.034, "+3.4%"],
    [1.6, "+160.0%"],
    [-0.012, "−1.2%"],
    [0, "0.0%"],
    [null, "—"],
    [undefined, "—"],
  ])("a 5-day change of %s, a fraction, reads %s", (value, text) => {
    expect(shown("5-day change", { perf_5d: value })).toBe(text);
  });

  describe.each([
    ["ROE", "mrt_roe"],
    ["ROIC", "mrt_roic"],
    ["Net margin", "mrt_netmargin"],
    ["Gross margin", "mrt_grossmargin"],
  ])("%s, a fraction", (label, field) => {
    it.each([
      [0.21, "21.0%"],
      [1.6, "160.0%"],
      [1.8, "180.0%"],
      [-0.05, "−5.0%"],
      [-2.4, "−240.0%"],
      [0, "0.0%"],
      [null, "—"],
      [undefined, "—"],
    ])("of %s reads %s", (value, text) => {
      expect(shown(label, { [field]: value })).toBe(text);
    });
  });

  it.each([
    [0.012, 1.2, "+1.2%"],
    [2.0, 2.0, "+200.0%"],
    [-0.012, -1.2, "−1.2%"],
    [-3.1, -3.1, "−310.0%"],
    [0, 0, "0.0%"],
    [null, 1.2, "—"],
    [undefined, 1.2, "—"],
  ])("an EPS surprise of %s, a fraction, reads the same with or without a display copy of %s: %s", (value, copy, text) => {
    expect(shown("EPS surprise", { eps_last_surprise_pct: value })).toBe(text);
    expect(shown("EPS surprise", { eps_last_surprise_pct: value, eps_last_surprise_pct_display: copy })).toBe(text);
  });
});
