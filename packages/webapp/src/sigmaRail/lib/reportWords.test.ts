import { BACKTEST_SECTIONS } from "../routes";
import { developerWarning, highlightWords, provenanceName, provenanceValue, RESULT_SECTIONS, SECTION_NAMES, SLOT_SECTIONS } from "./reportWords";

describe("report highlights in words (#536, #552)", () => {
  it("names the strategy by its title, not its internal id", () => {
    expect(highlightWords("Model ir_id: 3f9c-uuid", "Liquid RS leaders")).toBe("Strategy: Liquid RS leaders");
  });

  it("leaves the id line out when the title isn't known, and other highlights alone", () => {
    expect(highlightWords("Model ir_id: 3f9c-uuid", null)).toBeNull();
    expect(highlightWords("Model ir_id: 3f9c-uuid", "  ")).toBeNull();
    expect(highlightWords("Model ir_id: 3f9c-uuid", "3f9c-uuid")).toBeNull();
    expect(highlightWords("Turnover: high")).toBe("Turnover: high");
  });

  it("leaves out a line that repeats a measure the Metrics grid shows (#1003, designer on 02a97916)", () => {
    // The served lines write these values in their own form ("-2.80%"); the grid one card up
    // already shows each in the measures table's form ("−2.8%").
    expect(highlightWords("Total return: -2.80%")).toBeNull();
    expect(highlightWords("Sharpe: -0.39")).toBeNull();
    expect(highlightWords("Max drawdown: 18.50%")).toBeNull();
    expect(highlightWords("Orders: 36")).toBeNull();
  });
});

describe("technical details in plain words (#552)", () => {
  it("names provenance keys plainly", () => {
    expect(provenanceName("ir_content_hash")).toBe("Strategy revision");
    expect(provenanceName("git_commit")).toBe("Code commit");
    expect(provenanceName("some_new_key")).toBe("Some new key");
  });

  it("never prints [object Object]", () => {
    const lineage = { parent: "abc", version: 2 };
    expect(provenanceValue(lineage)).not.toContain("[object Object]");
    expect(JSON.parse(provenanceValue(lineage))).toEqual(lineage);
    expect(provenanceValue("main")).toBe("main");
    expect(provenanceValue(3)).toBe("3");
  });
});

describe("report sections, grouped (#552)", () => {
  it("puts results first, then the five slots in pipeline order, and names every section", () => {
    expect(SLOT_SECTIONS).toEqual(["universe", "alpha", "portfolio", "risk", "execution"]);
    expect([...RESULT_SECTIONS, ...SLOT_SECTIONS].sort()).toEqual([...BACKTEST_SECTIONS].sort());
    for (const section of BACKTEST_SECTIONS) expect(SECTION_NAMES[section]).toMatch(/^[A-Z][a-z ]+$/);
  });
});

describe("developer warnings move to Technical details (#548)", () => {
  it("turns the local-checkout line into a sentence for Technical details", () => {
    expect(developerWarning("git_commit is local — MCP path did not record repo SHA")).toBe(
      "The code version this run used wasn't recorded, so the run can't be tied to an exact build.",
    );
  });

  it("leaves every other warning in Warnings", () => {
    expect(developerWarning("Benchmark data ends before the run's last session.")).toBeNull();
  });
});
