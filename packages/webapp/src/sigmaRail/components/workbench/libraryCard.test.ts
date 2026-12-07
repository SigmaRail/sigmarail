import { readdirSync, readFileSync } from "fs";
import { join } from "path";
import type { BacktestSpecSummary } from "../../types";
import { describeTrades } from "./libraryCard";

const EXAMPLES = join(__dirname, "../../../../../sigmarail-spec/examples/v3");

describe("describeTrades (issue #471)", () => {
  it.each(readdirSync(EXAMPLES).filter((f) => f.endsWith(".json")))("says what %s trades in plain words", (file) => {
    const spec = JSON.parse(readFileSync(join(EXAMPLES, file), "utf-8")) as Record<string, unknown>;
    const text = describeTrades({ ir_id: "x", title: "x", schema_status: "v3", spec } as BacktestSpecSummary);
    expect(text).toMatch(/^(Trades [A-Z]|Stocks from the )/);
    expect(text).not.toMatch(/SigmaRail|Model\b|\bSpec\b|\bIR\b|\bAST\b|undefined|null/);
  });

  it("names the one ticker a Universe is pinned to", () => {
    const spec = JSON.parse(readFileSync(join(EXAMPLES, "spy-buy-and-hold.json"), "utf-8")) as Record<string, unknown>;
    expect(describeTrades({ ir_id: "x", title: "x", spec } as BacktestSpecSummary)).toBe("Trades SPY.");
  });
});
