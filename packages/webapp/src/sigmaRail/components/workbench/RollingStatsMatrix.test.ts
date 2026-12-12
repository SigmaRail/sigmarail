import { rollingCell } from "./RollingStatsMatrix";

describe("rolling statistics cells (#1003 step 7)", () => {
  it("writes a served ratio with two decimals and a true minus, keeps a served percent, marks a gap", () => {
    expect(rollingCell({ "1M": "-3" }, "1M")).toBe("−3.00");
    expect(rollingCell({ "1M": 0.35 }, "1M")).toBe("0.35");
    expect(rollingCell({ "1M": "28.6%" }, "1M")).toBe("28.6%");
    expect(rollingCell({ "1M": "-4.2%" }, "1M")).toBe("−4.2%");
    expect(rollingCell({ "1M": "—" }, "1M")).toBe("not recorded");
    expect(rollingCell(null, "1M")).toBe("not recorded");
  });
});
