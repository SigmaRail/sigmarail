import type { ScreenField } from "../types";
import { validateFilterExpression } from "./formulaParser";
import {
  FILTER_FORMULA_EXAMPLE,
  FILTER_FORMULA_START,
  hasCondition,
  PRESET_FORMULA_EXAMPLE,
  savedScreenNotice,
  screenCanRun,
} from "./screenStart";

// Field-browser names the examples use (the catalog serves these by name).
const FIELDS = [
  { name: "close", label: "Price", category: "price" },
  { name: "sma50d", label: "SMA 50", category: "trend" },
  { name: "rs_rating", label: "RS Rating", category: "momentum" },
] as ScreenField[];

const gte = { type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 80 } };

describe("starting a screen (#554)", () => {
  it("knows when a screen has a filter, at any depth", () => {
    expect(hasCondition(null)).toBe(false);
    expect(hasCondition({ type: "all", items: [] })).toBe(false);
    expect(hasCondition({ type: "all", items: [{ type: "any", items: [] }] })).toBe(false);
    expect(hasCondition({ type: "all", items: [{ type: "any", items: [gte] }] })).toBe(true);
    expect(hasCondition({ type: "not", item: gte })).toBe(true);
  });

  it("runs only with a filter or a loaded screen", () => {
    expect(screenCanRun({ type: "all", items: [] }, false)).toBe(false);
    expect(screenCanRun({ type: "all", items: [gte] }, false)).toBe(true);
    expect(screenCanRun({ type: "all", items: [] }, true)).toBe(true);
  });

  it.each([FILTER_FORMULA_EXAMPLE, FILTER_FORMULA_START, PRESET_FORMULA_EXAMPLE])(
    "example %s is accepted by the editor as typed, with field-browser names",
    (example) => {
      const typed = example.replace(/^e\.g\. /, "");
      expect(validateFilterExpression(typed, FIELDS)).toMatchObject({ valid: true });
      expect(typed).not.toMatch(/\b(px|rt|st|fd)\.|\[-?\d+\]/);
    },
  );

  it("confirms where a saved screen is found again", () => {
    expect(savedScreenNotice("Momentum")).toBe("Saved “Momentum”. Find it again under Actions → Load screen → Saved.");
  });
});
