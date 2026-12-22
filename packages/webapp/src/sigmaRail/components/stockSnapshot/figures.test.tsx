import { TooltipProvider } from "@sb/webapp-core/components/ui/tooltip";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { show, showEvRatio, showFiled, ShownFigure, showPe, type Shown } from "./figures";
import { FigureTable, missingSpan, type FigureRow } from "./FigureTable";
import type { Figure } from "./types";

const known = (value: number): Figure => ({ state: "known", value });
const UNKNOWN: Figure = { state: "unknown" };
const NOT_AVAILABLE: Figure = { state: "not_available" };
const oneDecimal = (value: number) => value.toFixed(1);

function shownText(shown: Shown) {
  render(
    <TooltipProvider>
      <ShownFigure shown={shown} format={oneDecimal} />
    </TooltipProvider>,
  );
  fireEvent.click(screen.getByRole("button"));
  return [screen.getByRole("button").textContent, screen.getByRole("tooltip").textContent];
}

const NEGATIVE_EV =
  "The company's cash is greater than its market value and debt combined, so this ratio has no useful meaning.";

test.each<[string, Shown, string, string]>([
  ["a figure SigmaRail can't show yet", show(NOT_AVAILABLE), "Not yet available", "SigmaRail cannot show this figure for any stock yet."],
  ["an unknown figure", show(UNKNOWN), "—", "This figure is not known for this stock on this date."],
  ["P/E on a loss", showPe(known(-4.7)), "Loss", "The company made a loss over the 12 months this ratio covers, so it does not show how cheap or expensive the stock is."],
  ["an unknown P/E", showPe(UNKNOWN), "—", "This figure is not known for this stock on this date."],
  ["EV/EBIT on an operating loss", showEvRatio(known(-5), known(14.5e9), "ebit_loss"), "Loss", "Earnings before interest and tax were negative over the 12 months this ratio covers, so it does not show how cheap or expensive the stock is."],
  ["EV/EBITDA on a loss", showEvRatio(known(-6.6), known(14.5e9), "ebitda_loss"), "Loss", "Earnings before interest, tax, depreciation and amortization were negative over the 12 months this ratio covers, so it does not show how cheap or expensive the stock is."],
  ["EV below zero with a loss, a positive ratio", showEvRatio(known(0.5), known(-1.5e9), "ebit_loss"), "—", NEGATIVE_EV],
  ["EV below zero with a profit, a negative ratio", showEvRatio(known(-0.5), known(-1.5e9), "ebit_loss"), "—", NEGATIVE_EV],
  ["a ratio whose EV isn't known", showEvRatio(known(12), UNKNOWN, "ebit_loss"), "—", "This figure is not known for this stock on this date."],
  ["a restated figure on an earlier date", showFiled(known(0.45), { restated: true, earlierDate: true }), "—", "This page has only the restated figure, which may not have been known on this date."],
  ["a restated figure the server holds back on an earlier date", showFiled(UNKNOWN, { restated: true, earlierDate: true }), "—", "This page has only the restated figure, which may not have been known on this date."],
  ["a restated figure SigmaRail can't show yet, on an earlier date", showFiled(NOT_AVAILABLE, { restated: true, earlierDate: true }), "Not yet available", "SigmaRail cannot show this figure for any stock yet."],
  ["an unknown restated figure on the latest session", showFiled(UNKNOWN, { restated: true, earlierDate: false }), "—", "This figure is not known for this stock on this date."],
])("%s", (_name, shown, text, explanation) => {
  expect(shownText(shown)).toEqual([text, explanation]);
});

test.each<[string, Shown]>([
  ["a P/E above zero", showPe(known(31.56))],
  ["an EV ratio with both signs positive", showEvRatio(known(31.56), known(270e9), "ebit_loss")],
  ["a restated figure on the latest session", showFiled(known(31.56), { restated: true, earlierDate: false })],
  ["a figure as first filed, on an earlier date", showFiled(known(31.56), { restated: false, earlierDate: true })],
])("%s shows its value", (_name, shown) => {
  render(<ShownFigure shown={shown} format={oneDecimal} />);
  expect(document.body.textContent).toBe("31.6");
});

const row = (label: string, stock: Figure | null, industry: Figure | null): FigureRow => ({
  label,
  cells: [stock && show(stock), industry && show(industry)],
  format: oneDecimal,
});

test("a column with no figure to show is one cell, below a fact that doesn't exist", () => {
  render(
    <TooltipProvider>
      <FigureTable
        tall={false}
        name="Returns"
        columns={["Stock", "Industry"]}
        rows={[row("5 days", known(1), null), row("1 month", known(2), NOT_AVAILABLE), row("3 months", UNKNOWN, NOT_AVAILABLE)]}
      />
    </TooltipProvider>,
  );
  const table = within(screen.getByRole("table", { name: "Returns" }));
  expect(table.getAllByRole("row").slice(1).map((line) => within(line).queryAllByRole("cell").map((cell) => cell.textContent))).toEqual([
    ["1.0", ""],
    ["2.0", "Not yet available"],
    ["—"],
  ]);
  expect(table.getByRole("cell", { name: "Not yet available" })).toHaveAttribute("rowspan", "2");
});

test("a column with one figure to show keeps a cell for each fact", () => {
  const rows = [row("P/E", known(1), NOT_AVAILABLE), row("P/S", known(2), known(4)), row("P/B", known(3), NOT_AVAILABLE)];
  expect(missingSpan(rows, 1)).toBeNull();
  expect(missingSpan(rows.slice(0, 1), 1)).toBeNull();
});

test("in a row whose label and figure both explain themselves, a tap on each opens its own", () => {
  render(
    <TooltipProvider>
      <FigureTable tall={false} name="Key facts" rows={[{ ...row("Range", UNKNOWN, null), explain: "What a range is." }]} />
    </TooltipProvider>,
  );
  fireEvent.click(screen.getByRole("rowheader"));
  expect(screen.getByRole("tooltip").textContent).toBe("What a range is.");
  fireEvent.click(screen.getAllByRole("cell")[0]);
  expect(screen.getByRole("tooltip").textContent).toBe("This figure is not known for this stock on this date.");
});
