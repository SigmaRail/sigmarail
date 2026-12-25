import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import type { ClosedTradeItem } from "../types";
import { ClosedTradesTable } from "./ClosedTradesTable";

const NO_CLOSE = "The run's last session recorded no close for this symbol.";
const NO_SESSION_RECORDS = "This run has no session records, so its open lots can't be priced.";
const CLOSE_BEFORE_SPLIT = "The run's last close for EEE is from before its split on 20 Mar 2026, so this lot can't be priced.";
const NO_SPLIT_RECORD = "This run has no record of splits, so its open lots can't be priced.";
const SHARES_NOT_MATCHED = "The shares in this run's orders can't be matched to the shares it recorded holding, so this lot can't be priced.";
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
const SPLIT = lot("split", "EEE", { current_price: null, current_price_reason: CLOSE_BEFORE_SPLIT });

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

  it.each([NO_CLOSE, NO_SESSION_RECORDS, CLOSE_BEFORE_SPLIT, NO_SPLIT_RECORD, SHARES_NOT_MATCHED])(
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

describe("an open lot held through a split is shown in the shares it is now (#1499)", () => {
  const SPLIT_DAY = "2026-03-20";
  const SECOND_SPLIT = "2026-04-17";
  // 100 bought at $40.00 are 200 at $20.00 after a 2-for-1; at $22.50 that is +$500.00 (+12.5%).
  const RESTATED = lot("restated", "GGG", {
    quantity: 200, entry_price: 20, current_price: 22.5, profit_loss: 500, return_pct: 0.125, is_win: true,
    restated_from: { quantity: 100, entry_price: 40, splits: [SPLIT_DAY], paid_out: [] },
  });
  const underlined = (cell: HTMLElement) => cell.querySelector("span.underline.decoration-dotted");

  it("underlines its shares and entry price, and says on hover what it was bought as", async () => {
    await openLots([RESTATED]);
    const [sharesCell, entry] = cellsOf("GGG").slice(3, 5);
    const words = "Bought as 100 shares at $40.00. The split on 20 Mar 2026 made that $20.00 a share, and 200 shares of this lot are still held.";
    expect([sharesCell!.textContent, entry!.textContent]).toEqual(["200", "$20.00"]);
    for (const cell of [sharesCell!, entry!]) expect(underlined(cell)).toHaveAttribute("title", words);
    expect(cellsOf("GGG").slice(5, 8).map((c) => c.textContent)).toEqual(["$22.50", "+$500.00", "+12.5%"]);
  });

  it("gives the whole purchase and every split for a lot partly sold since", async () => {
    // 100 at $40.00 through a 2-for-1 and a 3-for-2 are 300 at $13.33; 100 sold leaves 200.
    await openLots([lot("sold", "LLL", { quantity: 200, entry_price: 40 / 3, restated_from: { quantity: 100, entry_price: 40, splits: [SPLIT_DAY, SECOND_SPLIT], paid_out: [] } })]);
    const [sharesCell, entry] = cellsOf("LLL").slice(3, 5);
    expect([sharesCell!.textContent, entry!.textContent]).toEqual(["200", "$13.33"]);
    expect(underlined(sharesCell!)).toHaveAttribute(
      "title",
      "Bought as 100 shares at $40.00. The splits on 20 Mar 2026 and 17 Apr 2026 made that $13.33 a share, and 200 shares of this lot are still held.",
    );
  });

  it("adds the part of a share the split paid out of the lot in cash, whatever was sold later", async () => {
    // 105 at $1.00 through a 1-for-10 are 10.5 at $10.00; the run held 10 and sold 4.
    await openLots([
      lot("part", "HHH", { quantity: 6, entry_price: 10, restated_from: { quantity: 105, entry_price: 1, splits: [SPLIT_DAY], paid_out: [{ session: SPLIT_DAY, shares: 0.5 }] } }),
    ]);
    const [sharesCell, entry] = cellsOf("HHH").slice(3, 5);
    expect([sharesCell!.textContent, entry!.textContent]).toEqual(["6", "$10.00"]);
    expect(underlined(sharesCell!)).toHaveAttribute(
      "title",
      "Bought as 105 shares at $1.00. The split on 20 Mar 2026 made that $10.00 a share, and 6 shares of this lot are still held. The split on 20 Mar 2026 paid out 0.5 of a share of this lot in cash.",
    );
  });

  it("has one sentence for each split that paid a part share, in that split's own shares", async () => {
    // 5 at $30.00: a 3-for-2 holding 7, then a second holding 10. Each paid out half a share.
    await openLots([
      lot("twice", "MMM", {
        quantity: 10, entry_price: 150 / 11.25,
        restated_from: { quantity: 5, entry_price: 30, splits: [SPLIT_DAY, SECOND_SPLIT], paid_out: [{ session: SPLIT_DAY, shares: 0.5 }, { session: SECOND_SPLIT, shares: 0.5 }] },
      }),
    ]);
    expect(underlined(cellsOf("MMM")[3]!)).toHaveAttribute(
      "title",
      "Bought as 5 shares at $30.00. The splits on 20 Mar 2026 and 17 Apr 2026 made that $13.33 a share, and 10 shares of this lot are still held. The split on 20 Mar 2026 paid out 0.5 of a share of this lot in cash. The split on 17 Apr 2026 paid out 0.5 of a share of this lot in cash.",
    );
  });

  it("lists three splits with a comma and an and", async () => {
    // 10 at $80.00 through three 2-for-1 splits are 80 at $10.00.
    await openLots([lot("three", "NNN", { quantity: 80, entry_price: 10, restated_from: { quantity: 10, entry_price: 80, splits: [SPLIT_DAY, SECOND_SPLIT, "2026-05-15"], paid_out: [] } })]);
    expect(underlined(cellsOf("NNN")[3]!)).toHaveAttribute(
      "title",
      "Bought as 10 shares at $80.00. The splits on 20 Mar 2026, 17 Apr 2026 and 15 May 2026 made that $10.00 a share, and 80 shares of this lot are still held.",
    );
  });

  it("fits the words to one share, to part of a share and to a count with a fraction", async () => {
    await openLots([
      // 1 at $40.00 held through a 1-for-1 exchange of shares: still 1 at $40.00.
      lot("one", "OOO", { quantity: 1, entry_price: 40, restated_from: { quantity: 1, entry_price: 40, splits: [SPLIT_DAY], paid_out: [] } }),
      // 5 at $2.00 through a 1-for-10 are 0.5 at $20.00, which the run kept.
      lot("half", "PPP", { quantity: 0.5, entry_price: 20, restated_from: { quantity: 5, entry_price: 2, splits: [SPLIT_DAY], paid_out: [] } }),
      // 3 at $40.00 through a 3-for-2 are 4.5 at $26.67.
      lot("frac", "QQQ", { quantity: 4.5, entry_price: 80 / 3, restated_from: { quantity: 3, entry_price: 40, splits: [SPLIT_DAY], paid_out: [] } }),
    ]);
    const hover = (symbol: string) => underlined(cellsOf(symbol)[3]!)!.getAttribute("title");
    expect(hover("OOO")).toBe("Bought as 1 share at $40.00. The split on 20 Mar 2026 made that $40.00 a share, and 1 share of this lot is still held.");
    expect(hover("PPP")).toBe("Bought as 5 shares at $2.00. The split on 20 Mar 2026 made that $20.00 a share, and 0.5 of a share of this lot is still held.");
    expect(hover("QQQ")).toBe("Bought as 3 shares at $40.00. The split on 20 Mar 2026 made that $26.67 a share, and 4.5 shares of this lot are still held.");
  });

  it("says a whole share paid out as 1 share", async () => {
    await openLots([
      lot("whole", "III", { quantity: 113, entry_price: 10, restated_from: { quantity: 3, entry_price: 380, splits: [SPLIT_DAY], paid_out: [{ session: SPLIT_DAY, shares: 1 }] } }),
    ]);
    expect(underlined(cellsOf("III")[3]!)).toHaveAttribute(
      "title",
      "Bought as 3 shares at $380.00. The split on 20 Mar 2026 made that $10.00 a share, and 113 shares of this lot are still held. The split on 20 Mar 2026 paid out 1 share of this lot in cash.",
    );
  });

  it("prints a part share a lot keeps, and leaves a lot no split touched as it is", async () => {
    await openLots([
      lot("kept", "JJJ", { quantity: 4.5, entry_price: 80 / 3, restated_from: { quantity: 3, entry_price: 40, splits: [SPLIT_DAY], paid_out: [] } }),
      lot("plain", "KKK", { restated_from: null }),
    ]);
    expect(cellsOf("JJJ")[3]).toHaveTextContent(/^4\.5$/);
    const plain = cellsOf("KKK").slice(3, 5);
    expect(plain.map((c) => c.textContent)).toEqual(["100", "$10.00"]);
    for (const cell of plain) expect(underlined(cell)).toBeNull();
  });
});
