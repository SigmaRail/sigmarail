import { highlightWords } from "./reportWords";

describe("report highlights in words (#536)", () => {
  it("names the strategy ID in plain words and leaves other highlights alone", () => {
    expect(highlightWords("Model ir_id: liquid-rs-leaders")).toBe("Strategy ID: liquid-rs-leaders");
    expect(highlightWords("Sharpe: 1.20")).toBe("Sharpe: 1.20");
  });
});
