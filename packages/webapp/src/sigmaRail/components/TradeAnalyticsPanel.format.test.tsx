import { fireEvent, render, screen } from "@testing-library/react";

import type { TradeAnalyticsResponse } from "../types";
import { TradeAnalyticsPanel } from "./TradeAnalyticsPanel";

const DATA = {
  run_id: "run-1",
  count: 2,
  trade_statistics: {
    expectancy: 0.026,
    average_profit: 1240.4,
    average_loss: -655.6,
    largest_profit: 4310.2,
    largest_loss: -2100,
    average_trade_duration: "3.19:46:36",
    max_consecutive_wins: 3,
    max_consecutive_losses: 1,
    average_mae: -812.3,
    average_mfe: 940.8,
  },
  excursions: [
    { id: "t1", symbol: "AAA", profit_loss: -2100, return_pct: -0.04242, mae: -2400.5, mfe: 310, mae_pct: -0.0485, mfe_pct: 0.0063, is_win: false, exit_time: "2026-09-08T15:59:00" },
  ],
} as unknown as TradeAnalyticsResponse;

/** A card's label and value, read together. */
const card = (label: string) => screen.getByText(label).parentElement!;

describe("the trade analytics write values with the shared helper (#1003 step 4)", () => {
  it("writes each card's money whole with a true minus, the time held in days, and its label in words", () => {
    render(<TradeAnalyticsPanel data={DATA} />);
    expect(card("Average closed-trade win / loss, before fees")).toHaveTextContent(/^Average closed-trade win \/ loss, before fees\+\$1,240 \/ −\$656$/);
    expect(card("Largest win / loss")).toHaveTextContent(/^Largest win \/ loss\+\$4,310 \/ −\$2,100$/);
    expect(card("Average time held")).toHaveTextContent(/^Average time held3\.8 days$/);
    expect(card("Average worst / best while open")).toHaveTextContent(/^Average worst \/ best while open−\$812 \/ \+\$941$/);
    expect(screen.getByText(/^For 1 closed trade:/)).toBeTruthy();
  });

  it("sizes its cards by the panel's own width, so a narrow run pane never squeezes a value (#1003)", () => {
    render(<TradeAnalyticsPanel data={DATA} />);
    expect(screen.getByTestId("trade-analytics-cards")).toHaveClass("grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))]");
  });

  it("writes a hovered trade's result, return and excursions as the trade log does", () => {
    const { container } = render(<TradeAnalyticsPanel data={DATA} />);
    fireEvent.mouseEnter(container.querySelector("circle")!);
    expect(screen.getByText("AAA").parentElement).toHaveTextContent("AAA · −$2,100.00 (−4.2%) · worst −4.9% · best +0.6%");
  });

  it("asks to pick a dot, and a tap on one shows it, so a phone with no hover can read a trade (designer, #1003)", () => {
    const { container } = render(<TradeAnalyticsPanel data={DATA} />);
    expect(screen.getByText("Pick a trade dot to see it")).toBeTruthy();
    fireEvent.click(container.querySelector("circle")!);
    expect(screen.getByText("AAA").parentElement).toHaveTextContent("AAA · −$2,100.00 (−4.2%)");
  });
});
