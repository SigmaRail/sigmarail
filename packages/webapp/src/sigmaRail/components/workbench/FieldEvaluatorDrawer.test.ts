import { percentileWords } from "./FieldEvaluatorDrawer";

describe("percentileWords (#1003 step 7)", () => {
  it("gives a whole ordinal with the right suffix", () => {
    expect(percentileWords(62.04)).toBe("62nd percentile");
    expect(percentileWords(1)).toBe("1st percentile");
    expect(percentileWords(13)).toBe("13th percentile");
    expect(percentileWords(23.4)).toBe("23rd percentile");
    expect(percentileWords(111)).toBe("111th percentile");
  });
});
