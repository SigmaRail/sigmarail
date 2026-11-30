import { readFileSync } from "fs";
import { join } from "path";
import {
  blankAction,
  blankV3Document,
  diagnosticsUnder,
  documentForSave,
  isV3Document,
  moveItem,
  nextRuleId,
  slotRules,
  withSlotRules,
  type V3Document,
} from "./v3Document";

const SPY = join(__dirname, "../../../../../sigmarail-spec/examples/v3/spy-buy-and-hold.json");

describe("version 3 document helpers", () => {
  it("round-trips the SPY reference document without loss (ADR 0004)", () => {
    const original = JSON.parse(readFileSync(SPY, "utf-8")) as V3Document;
    expect(isV3Document(original)).toBe(true);
    // The editor adds an empty `where` placeholder; saving removes it again.
    const editable: V3Document = {
      ...original,
      universe: { ...original.universe, query: { where: null, ...original.universe.query } },
    };
    expect(documentForSave(editable)).toEqual(original);
  });

  it("starts a new document with every slot present and empty", () => {
    const doc = blankV3Document("New");
    expect(doc.kind).toBe("sigmarail.strategy");
    expect(doc.version).toBe(3);
    for (const slot of ["universe", "alpha", "portfolio", "execution"] as const) {
      expect(slotRules(doc, slot)).toEqual([]);
    }
    expect(doc.risk).toEqual({ mode: "none" });
    expect(documentForSave(doc).universe.query).not.toHaveProperty("where");
  });

  it("switches Risk between none and rules", () => {
    const doc = withSlotRules(blankV3Document("x"), "risk", []);
    expect(doc.risk).toEqual({ rules: [] });
    expect(slotRules(blankV3Document("x"), "risk")).toBeNull();
  });

  it("names rules by slot and skips used ids", () => {
    expect(nextRuleId([], "alpha")).toBe("a1");
    expect(nextRuleId([{ id: "p2", label: "", when: null, then: [] }], "portfolio")).toBe("p3");
  });

  it("fills required enums and leaves expressions for the author", () => {
    const action = blankAction({
      type: "order",
      terminal: false,
      doc: null,
      fields: [
        { name: "order_type", required: true, kind: "enum", values: ["market", "limit"] },
        { name: "session", required: true, kind: "enum", values: ["open", "close"] },
        { name: "limit", required: false, kind: "expr" },
      ],
    });
    expect(action).toEqual({ type: "order", order_type: "market", session: "open" });
  });

  it("finds diagnostics under a path", () => {
    const diags = [
      { code: "empty_slot", path: "alpha.rules", message: "" },
      { code: "x", path: "alpha.rules[0].when", message: "" },
      { code: "y", path: "alphabet", message: "" },
    ];
    expect(diagnosticsUnder(diags, "alpha").map((d) => d.code)).toEqual(["empty_slot", "x"]);
  });

  it("moves items within bounds", () => {
    expect(moveItem([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moveItem([1, 2, 3], 0, -1)).toEqual([1, 2, 3]);
  });
});
