import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import type { ClosedTradeItem } from "../types";
import { closedWinRateWords, ClosedTradesTable } from "./ClosedTradesTable";

const TRADE: ClosedTradeItem = {
  id: "t1",
  symbol: "AAA",
  entry_time: "2026-09-02T15:59:00",
  exit_time: "2026-09-08T15:59:00",
  entry_price: 41.25,
  exit_price: 39.5,
  direction: "Buy",
  quantity: 1200,
  profit_loss: -2100,
  return_pct: -0.04242,
  mae: 2400.5,
  mfe: 310,
  duration: "5.19:12:00",
  is_win: false,
};

describe("the trade log writes values with the shared helper (#1003 step 4)", () => {
  it("writes a closed trade's row: its date, size, prices, result, return and how long it was held", () => {
    render(
      <MemoryRouter>
        <ClosedTradesTable trades={[TRADE]} />
      </MemoryRouter>,
    );
    const row = screen.getAllByRole("row").find((r) => within(r).queryByText("AAA"))!;
    const cells = within(row)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    expect(cells).toEqual(["8 Sep 2026", "AAA", "LONG", "1,200", "$41.25", "$39.50", "−$2,100.00", "−4.2%", "−$2,400.50", "+$310.00", "5.8 days", "Chart"]);
    const card = screen.getByTestId("trade-card-t1");
    expect(card).toHaveTextContent("8 Sep 2026");
    expect(card).toHaveTextContent("Exit price$39.50Shares1,200Profit/loss−$2,100.00Return−4.2%Worst / best while open−$2,400.50 / +$310.00");
  });

  it("names the columns in words, as the cards above them do (designer, #1003)", () => {
    render(
      <MemoryRouter>
        <ClosedTradesTable trades={[TRADE]} />
      </MemoryRouter>,
    );
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent?.replace(/[▲▼]/g, "").trim());
    expect(headers).toEqual(["Exit date", "Symbol", "Side", "Shares", "Entry price", "Exit price", "Profit/loss", "Return", "Worst while open", "Best while open", "Held", "Chart"]);
    // Both are measured at the price the engine sees each step: on daily data, each day's close.
    expect(screen.getByRole("columnheader", { name: "Worst while open" })).toHaveAttribute("title", expect.stringContaining("at each day's close"));
  });

  it("counts closed trades with thousands separators and the right noun", () => {
    expect(closedWinRateWords(1, 1)).toBe("1 of 1 closed trade made money before fees (100%)");
    expect(closedWinRateWords(520, 1200, 1500)).toBe("520 of 1,200 loaded of 1,500 closed trades made money before fees (43%)");
  });
});

describe("a closed-trade count the run didn't record is unknown, not 0 (#1486)", () => {
  const NOT_RECORDED = "Closed trades weren't recorded for this run, so their count isn't known.";
  const OPEN_LOT: ClosedTradeItem = { ...TRADE, id: "open_1", symbol: "BBB", exit_time: null, status: "OPEN" };
  const renderTable = (props: Partial<Parameters<typeof ClosedTradesTable>[0]>) =>
    render(
      <MemoryRouter>
        <ClosedTradesTable trades={[]} {...props} />
      </MemoryRouter>,
    );

  it("says why in place of the closed-trades table, and still shows the open lots", () => {
    renderTable({ openTrades: [OPEN_LOT], total: null, totalReason: NOT_RECORDED, openTotal: 1 });
    expect(screen.getByTestId("closed-trades-not-recorded")).toHaveTextContent(NOT_RECORDED);
    const count = screen.getByTestId("closed-trades-count");
    expect(count).toHaveTextContent(/^—$/);
    expect(count).toHaveAttribute("title", "Not recorded for this run");
    // No "All (0) / Wins (0) / Losses (0)" and no "No trades match" beside an unknown count.
    expect(screen.queryByRole("button", { name: "All (0)" })).toBeNull();
    expect(screen.queryByText("No trades match this filter.")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: /Exit date/ })).toBeNull();
    expect(screen.getByRole("tab", { name: /Open lots\s*1/ })).toBeInTheDocument();
  });

  it("shows the sentence when the run has no open lot either", () => {
    renderTable({ total: null, totalReason: NOT_RECORDED });
    expect(screen.getByTestId("closed-trades-not-recorded")).toHaveTextContent(NOT_RECORDED);
  });

  it("reads 0 when no trade closed", () => {
    renderTable({ openTrades: [OPEN_LOT], total: 0, totalReason: null, openTotal: 1 });
    expect(screen.getByTestId("closed-trades-count")).toHaveTextContent(/^0$/);
    expect(screen.queryByTestId("closed-trades-not-recorded")).toBeNull();
    expect(screen.getByRole("button", { name: "All (0)" })).toBeInTheDocument();
  });
});
