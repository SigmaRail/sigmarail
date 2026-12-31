import { BACKTEST_SECTIONS } from "../routes";
import { highlightWords, provenanceName, provenanceValue, RESULT_SECTIONS, SECTION_NAMES, SLOT_SECTIONS, splitWarnings } from "./reportWords";

describe("report highlights in words (#536, #552)", () => {
  it("leaves the strategy line out: the run's heading already names it (#1003, designer on c824c60e)", () => {
    expect(highlightWords("Model ir_id: 3f9c-uuid")).toBeNull();
  });

  it("leaves other highlights alone", () => {
    expect(highlightWords("Turnover: high")).toBe("Turnover: high");
  });

  it("leaves out a line that repeats a measure the Metrics grid shows (#1003, designer on 02a97916)", () => {
    // The served lines write these values in their own form ("-2.80%"); the grid one card up
    // already shows each in the measures table's form ("−2.8%").
    expect(highlightWords("Total return: -2.80%")).toBeNull();
    expect(highlightWords("Sharpe: -0.39")).toBeNull();
    expect(highlightWords("Max drawdown: 18.50%")).toBeNull();
    // The same line after #1005 renames the measure (Architect on c824c60e).
    expect(highlightWords("Worst drawdown: 18.50%")).toBeNull();
    expect(highlightWords("Orders: 36")).toBeNull();
  });
});

describe("technical details in plain words (#552)", () => {
  it("names provenance keys plainly", () => {
    expect(provenanceName("ir_content_hash")).toBe("Version id");
    expect(provenanceName("git_commit")).toBe("Code commit");
    expect(provenanceName("some_new_key")).toBe("some_new_key (no plain name yet)"); // never spaces for underscores (#1004)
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
  const COMMIT = { code: "commit_not_recorded", message: "Served commit sentence." };
  const DATA = { code: "quality_unverified", message: "Served data sentence." };

  it("finds the commit warning by its code and shows the served sentence (#1562)", () => {
    expect(splitWarnings({ warnings: [COMMIT.message, DATA.message], warning_details: [COMMIT, DATA] })).toEqual({
      reader: ["Served data sentence."],
      developer: ["Served commit sentence."],
    });
  });

  it("keeps a warning whose code wasn't served in Warnings", () => {
    expect(splitWarnings({ warnings: ["Served data sentence."] })).toEqual({
      reader: ["Served data sentence."],
      developer: [],
    });
  });

  it("shows nothing for a report without warnings", () => {
    expect(splitWarnings({})).toEqual({ reader: [], developer: [] });
  });
});
