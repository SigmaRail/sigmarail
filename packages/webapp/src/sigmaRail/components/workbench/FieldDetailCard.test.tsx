import { render, screen } from "@testing-library/react";
import { FieldDetailCard } from "./FieldDetailCard";

// The lineage request is the outside world: answer it with nothing.
jest.mock("../../api/authenticatedFetch", () => ({
  authenticatedFetch: jest.fn(() => Promise.resolve({ ok: false, json: () => Promise.resolve(null) })),
}));

const FIELD = {
  name: "rs_rating",
  label: "Relative strength rating (percentile 0-100)",
  category: "momentum",
  table: "screener_rs_daily",
  description: "Where the stock's year of price change ranks among all stocks.",
};

describe("a field's details card (#1004)", () => {
  it("heads the card with the served title and keeps database names behind Details", () => {
    render(<FieldDetailCard field={FIELD} />);
    const heading = screen.getByRole("heading", { level: 4 });
    expect(heading).toHaveTextContent(/^Relative strength rating \(percentile 0-100\)$/);
    expect(heading).toHaveAttribute("title", "Exact name: rs_rating");
    const details = screen.getByTestId("field-details") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(details).toHaveTextContent("Exact namers_ratingTablescreener_rs_daily");
    // Outside Details, no table name.
    const outside = Array.from(document.body.querySelectorAll("*"))
      .filter((el) => !details.contains(el) && el.children.length === 0)
      .map((el) => el.textContent)
      .join(" ");
    expect(outside).not.toMatch(/screener_|rs_daily/);
  });

  it("marks a field the list sends without a title", () => {
    render(<FieldDetailCard field={{ ...FIELD, name: "build_id", label: "build_id", description: undefined }} />);
    expect(screen.getByRole("heading", { level: 4 })).toHaveTextContent(/^build_id \(no plain name yet\)$/);
  });
});
