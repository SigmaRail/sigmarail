import { render, screen, within } from "@testing-library/react";

import type { MonthlyReturnsResponse } from "../types";
import { MonthlyReturnsHeatmap } from "./MonthlyReturnsHeatmap";

const DATA: MonthlyReturnsResponse = {
  run_id: "run-1",
  years: [2026],
  matrix: { "2026": { "9": 0.01234, "10": -0.0502, "11": 0, YTD: -0.0387 } },
  total_months: 3,
  win_months: 1,
  win_rate_months: 1 / 3,
};

describe("the monthly returns write values with the shared helper (#1003 step 4)", () => {
  it("writes each month's return to one decimal, signed, with a true minus and zero unsigned", () => {
    render(<MonthlyReturnsHeatmap data={DATA} />);
    const row = screen.getByRole("row", { name: /^2026/ });
    const cells = within(row)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    // Months outside the run are left empty (designer, #1003).
    expect(cells).toEqual(["2026", "", "", "", "", "", "", "", "", "+1.2%", "−5.0%", "0.0%", "", "−3.9%"]);
    expect(within(row).getByText("−3.9%")).toHaveAttribute("title", "2026 total: −3.9%");
    expect(within(row).getByText("+1.2%")).toHaveAttribute("title", "Sep 2026: +1.2%");
  });

  it("a year with no total reads — and keeps the months it has (#1459)", () => {
    render(<MonthlyReturnsHeatmap data={{ ...DATA, matrix: { "2026": { "9": 0.01234, "11": 0 } } }} />);
    const cells = within(screen.getByRole("row", { name: /^2026/ })).getAllByRole("cell");
    expect(cells.map((c) => c.textContent)).toEqual(["2026", "", "", "", "", "", "", "", "", "+1.2%", "", "0.0%", "", "—"]);
    expect(cells[13]).toHaveAttribute("title", "2026 total: —");
  });

  it("names its heading and total in words and counts profitable months as a whole percent", () => {
    render(<MonthlyReturnsHeatmap data={DATA} />);
    expect(screen.getByRole("heading", { name: "Monthly returns" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Total" })).toBeTruthy();
    expect(screen.getByText(/^Profitable months:/).parentElement).toHaveTextContent("Profitable months: 1 of 3 (33%)");
  });
});
