import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import type { ClosedTradeItem } from "../types";
import { ClosedTradesTable } from "./ClosedTradesTable";

const NO_CLOSE = "The run's last session recorded no close for this symbol.";
const NO_SESSION_RECORDS = "This run has no session records, so its open lots can't be priced.";
const SPLIT_WHILE_HELD = "A split happened while this lot was held, so its entry price and the last close may not be on the same basis.";
const NO_SPLIT_RECORD = "This run has no record of splits, so its open lots can't be priced.";
const SHARES_NOT_MATCHED = "The shares in this run's orders can't be matched to the shares it held at the end, so this lot can't be priced.";
const NO_ENTRY_PRICE = "The run's orders show no entry price above $0 for this lot, so its gain and return are unknown.";
const LAST_CLOSE = "The last close the run recorded for this symbol.";

const lot = (id: string, symbol: string, over: Partial<ClosedTradeItem>): ClosedTradeItem => ({
  id,
  symbol,
  entry_time: "2026-03-02T15:59:00",
  exit_time: null,
  exit_price: null,
  entry_price: 10,
  direction: "buy",
  quantity: 100,
  profit_loss: null,
  return_pct: null,
  is_win: null,
  status: "OPEN",
  ...over,
});

// 100 shares bought at $10.00: at $14.50 that is +$450.00 (+45.0%); at $9.40, −$60.00 (−6.0%).
const GAIN = lot("gain", "AAA", { current_price: 14.5, current_price_session: "2026-06-30", current_price_on_last_session: true, profit_loss: 450, return_pct: 0.45, is_win: true });
const LOSS = lot("loss", "BBB", { current_price: 9.4, current_price_session: "2026-06-30", current_price_on_last_session: true, profit_loss: -60, return_pct: -0.06, is_win: false });
// At $13.00, the last bar the run has for it (12 Mar 2026): +$300.00 (+30.0%).
const OLDER = lot("older", "CCC", { current_price: 13, current_price_session: "2026-03-12", current_price_on_last_session: false, profit_loss: 300, return_pct: 0.3, is_win: true });
const UNPRICED = lot("unpriced", "DDD", { current_price: null, current_price_reason: NO_CLOSE });
const SPLIT = lot("split", "EEE", { current_price: null, current_price_reason: SPLIT_WHILE_HELD });

async function openLots(lots: ClosedTradeItem[]) {
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <ClosedTradesTable trades={[]} openTrades={lots} total={0} openTotal={lots.length} />
    </MemoryRouter>,
  );
  await user.click(screen.getByRole("tab", { name: /Open lots/ }));
  return user;
}

const rowOf = (symbol: string) => screen.getAllByRole("row").find((r) => within(r).queryByText(symbol))!;
const cellsOf = (symbol: string) => within(rowOf(symbol)).getAllByRole("cell");
const symbols = () =>
  screen
    .getAllByRole("row")
    .slice(1)
    .map((r) => within(r).getAllByRole("cell")[1]!.textContent);

describe("an open lot is priced at the last close the run recorded, or not at all (#1494)", () => {
  it("heads the column Last close and shows the close, the gain and the return", async () => {
    await openLots([GAIN]);
    expect(screen.getByRole("columnheader", { name: "Last close" })).toHaveAttribute("title", LAST_CLOSE);
    expect(screen.queryByText("Mark price")).toBeNull();
    const cells = cellsOf("AAA");
    expect(cells.slice(4, 8).map((c) => c.textContent)).toEqual(["$10.00", "$14.50", "+$450.00", "+45.0%"]);
    expect(cells[5]).toHaveAttribute("title", LAST_CLOSE);
  });

  it("names the date of a close older than the run's last session", async () => {
    await openLots([OLDER]);
    const cells = cellsOf("CCC");
    expect(cells[5]).toHaveTextContent(/^\$13\.00 12 Mar 2026$/);
    expect(cells[5]).toHaveAttribute("title", `${LAST_CLOSE} The run has no bar for it after 12 Mar 2026.`);
    expect(cells.slice(6, 8).map((c) => c.textContent)).toEqual(["+$300.00", "+30.0%"]);
  });

  it.each([NO_CLOSE, NO_SESSION_RECORDS, SPLIT_WHILE_HELD, NO_SPLIT_RECORD, SHARES_NOT_MATCHED])(
    "shows three dashes in the neutral colour, with the reason on hover: %s",
    async (reason) => {
      await openLots([lot("u", "DDD", { current_price: null, current_price_reason: reason, profit_loss_reason: reason })]);
      const cells = cellsOf("DDD").slice(4, 8);
      // Entry price stays; the last close is not the entry price and the gain is not $0.
      expect(cells.map((c) => c.textContent)).toEqual(["$10.00", "—", "—", "—"]);
      for (const cell of cells.slice(1)) {
        expect(cell).toHaveAttribute("title", reason);
        expect(cell.className).toContain("text-ink-muted");
        expect(cell.className).not.toMatch(/emerald|rose/);
      }
    },
  );

  it("shows the last close of a lot with no entry price, and says why its gain and return are unknown", async () => {
    await openLots([
      lot("z", "FFF", { entry_price: 0, current_price: 14.5, current_price_session: "2026-06-30", current_price_on_last_session: true, profit_loss_reason: NO_ENTRY_PRICE }),
    ]);
    const cells = cellsOf("FFF").slice(5, 8);
    expect(cells.map((c) => c.textContent)).toEqual(["$14.50", "—", "—"]);
    // The close keeps its own hover; the dashes say why there is no gain, not what a last close is.
    expect(cells[0]).toHaveAttribute("title", LAST_CLOSE);
    for (const cell of cells.slice(1)) {
      expect(cell).toHaveAttribute("title", NO_ENTRY_PRICE);
      expect(cell.className).toContain("text-ink-muted");
    }
    expect(screen.getByRole("button", { name: "Not priced (1)" })).toBeInTheDocument();
    expect(screen.getByTestId("open-lots-total")).toHaveTextContent(/^—$/);
  });

  it("counts an unpriced lot in neither In profit nor In drawdown, and leaves it out of the total", async () => {
    const user = await openLots([GAIN, LOSS, OLDER, UNPRICED, SPLIT]);
    expect(screen.getByRole("button", { name: "All lots (5)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "In profit (2)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "In drawdown (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Not priced (2)" })).toBeInTheDocument();
    // 450 − 60 + 300 = 690; the two unpriced lots add nothing.
    expect(screen.getByTestId("open-lots-total")).toHaveTextContent(/^\+\$690\.00 \(2 lots not priced\)$/);

    await user.click(screen.getByRole("button", { name: "Not priced (2)" }));
    expect(symbols().sort()).toEqual(["DDD", "EEE"]);
    await user.click(screen.getByRole("button", { name: "In profit (2)" }));
    expect(symbols().sort()).toEqual(["AAA", "CCC"]);
    await user.click(screen.getByRole("button", { name: "In drawdown (1)" }));
    expect(symbols()).toEqual(["BBB"]);
  });

  it("says one lot, not lots, in the total", async () => {
    await openLots([GAIN, UNPRICED]);
    expect(screen.getByTestId("open-lots-total")).toHaveTextContent(/^\+\$450\.00 \(1 lot not priced\)$/);
    expect(screen.getByRole("button", { name: "Not priced (1)" })).toBeInTheDocument();
  });

  it("shows no Not priced filter when every lot is priced", async () => {
    await openLots([GAIN, LOSS]);
    expect(screen.queryByRole("button", { name: /Not priced/ })).toBeNull();
    expect(screen.getByTestId("open-lots-total")).toHaveTextContent(/^\+\$390\.00$/);
  });

  it("shows a dash for the total, in the neutral colour, when no lot is priced", async () => {
    await openLots([UNPRICED, SPLIT]);
    const total = screen.getByTestId("open-lots-total");
    expect(total).toHaveTextContent(/^—$/);
    expect(total.className).toContain("text-ink-muted");
    expect(screen.getByRole("button", { name: "In profit (0)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "In drawdown (0)" })).toBeInTheDocument();
  });

  it("sorts unpriced lots last by profit/loss and by return, whichever way the column runs", async () => {
    const user = await openLots([UNPRICED, LOSS, SPLIT, GAIN, OLDER]);
    await user.click(screen.getByRole("columnheader", { name: /Unrealized profit\/loss/ }));
    expect(symbols().slice(0, 3)).toEqual(["AAA", "CCC", "BBB"]);
    expect(symbols().slice(3).sort()).toEqual(["DDD", "EEE"]);
    await user.click(screen.getByRole("columnheader", { name: /Unrealized profit\/loss/ }));
    expect(symbols().slice(0, 3)).toEqual(["BBB", "CCC", "AAA"]);
    expect(symbols().slice(3).sort()).toEqual(["DDD", "EEE"]);
    await user.click(screen.getByRole("columnheader", { name: /Return/ }));
    expect(symbols().slice(0, 3)).toEqual(["AAA", "CCC", "BBB"]);
    expect(symbols().slice(3).sort()).toEqual(["DDD", "EEE"]);
  });
});
