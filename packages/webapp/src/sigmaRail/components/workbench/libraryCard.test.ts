import { readdirSync, readFileSync } from "fs";
import { join } from "path";
import type { BacktestSpecSummary } from "../../types";
import { describeSaved, describeTrades } from "./libraryCard";

const EXAMPLES = join(__dirname, "../../../../../sigmarail-spec/examples/v3");

describe("describeTrades (issue #471)", () => {
  it.each(readdirSync(EXAMPLES).filter((f) => f.endsWith(".json") && f !== "manifest.json"))("says what %s trades in plain words", (file) => {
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

describe("describeSaved (#1003 step 6)", () => {
  it("writes the saved date as every Studio page writes dates, and names an agent's save", () => {
    expect(describeSaved({ last_saved: { at: "2026-12-07", source: "mcp" } } as unknown as BacktestSpecSummary)).toBe(
      "Saved 7 Dec 2026 by a SigmaRail MCP agent",
    );
    expect(describeSaved({ updated_at: "2026-01-04T09:30:00" } as unknown as BacktestSpecSummary)).toBe("Saved 4 Jan 2026");
  });
});
