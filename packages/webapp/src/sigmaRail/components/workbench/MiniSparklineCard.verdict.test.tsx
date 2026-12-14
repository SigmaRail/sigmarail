import { render, screen } from "@testing-library/react";
import { MiniSparklineCard } from "./MiniSparklineCard";

const ROW = { ticker: "NVDA", company_name: "NVIDIA Corp", close: 131.26, rs_rating: 94.4 };
const SPARK = [{ date: "2025-01-03", close: 120 }, { date: "2025-01-10", close: 131.26 }];

function card(verdict?: boolean | null) {
  return render(<MiniSparklineCard row={ROW} rank={3} sparkline={SPARK} onClick={() => undefined} verdict={verdict} />);
}

describe("a screen card's backtest verdict (#1197)", () => {
  it("says Included, in the results table's word, and is not dimmed", () => {
    card(true);
    expect(screen.getByTestId("card-verdict")).toHaveTextContent(/^Included$/);
    const root = screen.getByTestId("screen-card");
    expect(root).toHaveAttribute("data-verdict", "included");
    expect(root.className).not.toMatch(/opacity-/);
  });

  it("says Excluded and dims the card", () => {
    card(false);
    expect(screen.getByTestId("card-verdict")).toHaveTextContent(/^Excluded$/);
    const root = screen.getByTestId("screen-card");
    expect(root).toHaveAttribute("data-verdict", "excluded");
    expect(root.className.split(/\s+/)).toContain("opacity-50");
  });

  it.each([undefined, null])("shows no mark and no dimming without a verdict (%p), as the Screener's grid does", (verdict) => {
    card(verdict);
    expect(screen.queryByTestId("card-verdict")).toBeNull();
    expect(screen.queryByText(/Included|Excluded/)).toBeNull();
    const root = screen.getByTestId("screen-card");
    expect(root).not.toHaveAttribute("data-verdict");
    expect(root.className).not.toMatch(/opacity-/);
    // The rest of the card reads as before: rank, ticker, rating badge and price.
    expect(root).toHaveTextContent("3");
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(screen.getByText("94")).toBeInTheDocument();
    expect(screen.getByText("$131.26")).toBeInTheDocument();
  });
});
