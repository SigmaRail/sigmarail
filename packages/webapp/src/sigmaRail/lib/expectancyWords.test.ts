import { EXPECTANCY_LABEL, expectancyDefinition, expectancyWords } from "./expectancyWords";

describe("expectancy says its unit and its own sign (#866)", () => {
  it("reads in units of the average loss", () => {
    expect(EXPECTANCY_LABEL).toBe("Expectancy per closing fill");
    expect(expectancyWords(0.026)).toBe("+0.026 × average loss");
    expect(expectancyDefinition(0.026)).toBe(
      "On average, each closing fill earned 0.026 times what an average losing fill lost, after fees.",
    );
  });

  it("takes the sign from the value: a negative never reads +-", () => {
    expect(expectancyWords(-0.05)).toBe("−0.050 × average loss");
    expect(expectancyWords(-0.05)).not.toContain("+");
  });
});
