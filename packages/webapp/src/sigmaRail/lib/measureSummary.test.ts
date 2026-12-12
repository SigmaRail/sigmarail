import { summarizeMeasureExpression } from "./measureSummary";
import type { ScreenField } from "../types";

const FIELDS = [
  { name: "rs_rating", label: "Relative strength rating (percentile 0-100)" },
  { name: "arq_eps_growth", label: "arq_eps_growth" },
] as ScreenField[];

describe("a measure's expression in words names fields by their served titles (#1004)", () => {
  it("reads a titled field by its title and marks one with no title, never inventing words", () => {
    expect(summarizeMeasureExpression({ type: "ref", field: "rs_rating" }, FIELDS)).toBe("Relative strength rating (percentile 0-100)");
    expect(summarizeMeasureExpression({ type: "ref", field: "arq_eps_growth" }, FIELDS)).toBe("arq_eps_growth (no plain name yet)");
  });
});
