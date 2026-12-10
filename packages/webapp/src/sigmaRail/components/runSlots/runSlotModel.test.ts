import { skippedReason } from "./runSlotModel";

describe("skippedReason (#871)", () => {
  it("explains a session with no captured universe in plain words", () => {
    expect(skippedReason("no captured universe for 2026-12-04")).toBe(
      "the run had no universe rows for 2026-12-04, so there was nothing to choose from. This usually means that day's data wasn't loaded when the run was set up; a run ending a day earlier avoids it",
    );
  });
  it("keeps any other reason and says when none was recorded", () => {
    expect(skippedReason(" market closed ")).toBe("market closed");
    expect(skippedReason("")).toBe("reason not recorded");
  });
});
