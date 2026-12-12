import { render, screen } from "@testing-library/react";
import { FieldDetailCard, fieldDefinition, mayBeBlank } from "./FieldDetailCard";
import { FieldRowTitle } from "./FieldBrowserModal";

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
  type: "Nullable(Float32)",
};

describe("a field's details card (#1004)", () => {
  it("heads the card with the served title and keeps database names behind Details", () => {
    render(<FieldDetailCard field={FIELD} />);
    const heading = screen.getByRole("heading", { level: 4 });
    expect(heading).toHaveTextContent(/^Relative strength rating \(percentile 0-100\)$/);
    expect(heading).toHaveAttribute("title", "Exact name: rs_rating");
    const details = screen.getByTestId("field-details") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(details).toHaveTextContent("Exact namers_ratingTypeNullable(Float32)Tablescreener_rs_daily");
    // Outside Details, no table name.
    const outside = Array.from(document.body.querySelectorAll("*"))
      .filter((el) => !details.contains(el) && el.children.length === 0)
      .map((el) => el.textContent)
      .join(" ");
    expect(outside).not.toMatch(/screener_|rs_daily|Nullable|Float32/);
    expect(screen.getByText("may be blank")).toBeInTheDocument();
  });

  it("marks a field the list sends without a title", () => {
    render(<FieldDetailCard field={{ ...FIELD, name: "build_id", label: "build_id", description: undefined }} />);
    expect(screen.getByRole("heading", { level: 4 })).toHaveTextContent(/^build_id \(no plain name yet\)$/);
  });

  it("reads a comment that only names the table as no definition", () => {
    expect(fieldDefinition({ description: "From technical_ratings" })).toBeNull();
    expect(fieldDefinition({ description: "From the year's high, in percent." })).toBe("From the year's high, in percent.");
    expect(fieldDefinition({ description: "Where it ranks." })).toBe("Where it ranks.");
    expect(mayBeBlank("Nullable(Float32)")).toBe(true);
    expect(mayBeBlank("Float32")).toBe(false);
  });

  it("names a browser row by its title alone, the exact name in the hover", () => {
    render(<FieldRowTitle field={{ ...FIELD, name: "art_capex_yoy_growth", label: "Capital spending growth", description: "CapEx YoY ART" }} selected={false} />);
    const row = screen.getByTestId("field-row-title");
    expect(row).toHaveTextContent(/^Capital spending growth$/);
    expect(row).toHaveAttribute("title", "Exact name: art_capex_yoy_growth");
  });
});
