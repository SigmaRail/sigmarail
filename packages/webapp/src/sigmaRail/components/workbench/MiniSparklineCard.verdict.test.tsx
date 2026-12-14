import { fireEvent, render, screen } from "@testing-library/react";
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
    expect(screen.getByTestId("card-body").className).not.toMatch(/opacity-/);
  });

  it("says Excluded and dims only the body: the header and its chip stay at full strength", () => {
    card(false);
    const chip = screen.getByTestId("card-verdict");
    expect(chip).toHaveTextContent(/^Excluded$/);
    expect(chip.className.split(/\s+/)).toEqual(expect.arrayContaining(["bg-surface-sunk", "text-ink"]));
    const root = screen.getByTestId("screen-card");
    expect(root).toHaveAttribute("data-verdict", "excluded");
    // The price line and the KPI row are in the dimmed body.
    const body = screen.getByTestId("card-body");
    expect(body.className.split(/\s+/)).toContain("opacity-50");
    expect(body).toHaveTextContent("$131.26");
    expect(body.querySelector("svg polyline")).not.toBeNull();
    // Nothing between the card and the header's ticker, name or chip is dimmed.
    for (const el of [chip, screen.getByText("NVDA"), screen.getByText("NVIDIA Corp")]) {
      expect(body.contains(el)).toBe(false);
      for (let node: HTMLElement | null = el; node && node !== root.parentElement; node = node.parentElement) {
        expect(node.className).not.toMatch(/opacity-/);
      }
    }
  });

  it.each([undefined, null])("shows no mark and no dimming without a verdict (%p), as the Screener's grid does", (verdict) => {
    card(verdict);
    expect(screen.queryByTestId("card-verdict")).toBeNull();
    expect(screen.queryByText(/Included|Excluded/)).toBeNull();
    const root = screen.getByTestId("screen-card");
    expect(root).not.toHaveAttribute("data-verdict");
    expect(root.className).not.toMatch(/opacity-/);
    expect(screen.getByTestId("card-body").className).not.toMatch(/opacity-/);
    // The rest of the card reads as before: rank, ticker, rating badge and price.
    expect(root).toHaveTextContent("3");
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(screen.getByText("94")).toBeInTheDocument();
    expect(screen.getByText("$131.26")).toBeInTheDocument();
  });
});

describe("a screen card's selection and empty slots (#1197)", () => {
  it("marks the card last opened in the quick look", () => {
    render(<MiniSparklineCard row={ROW} rank={1} sparkline={SPARK} onClick={() => undefined} selected />);
    const root = screen.getByTestId("screen-card");
    expect(root).toHaveAttribute("data-selected", "true");
    expect(root).toHaveAttribute("aria-current", "true");
  });

  it("shows an empty slot's hint on a tap or on focus, without opening the card", () => {
    const onClick = jest.fn();
    const hint = "Add the Close price column in the list view to show it here.";
    render(<MiniSparklineCard row={ROW} rank={1} sparkline={SPARK} onClick={onClick} absent={{ price: hint, rating: null }} />);
    expect(screen.queryByTestId("card-absent-hint")).toBeNull();
    const slot = screen.getByRole("button", { name: hint });
    fireEvent.click(slot);
    expect(screen.getByTestId("card-absent-hint")).toHaveTextContent(/^Add the Close price column in the list view to show it here\.$/);
    expect(onClick).not.toHaveBeenCalled();
    fireEvent.blur(slot);
    expect(screen.queryByTestId("card-absent-hint")).toBeNull();
    fireEvent.focus(slot);
    expect(screen.getByTestId("card-absent-hint")).toHaveTextContent(hint);
  });
});
