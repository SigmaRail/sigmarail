import { formatNum, moveIndex, swapIndex } from "./utils";

describe("moveIndex", () => {
  it("moves an item to a new index", () => {
    expect(moveIndex(["a", "b", "c", "d"], 1, 3)).toEqual(["a", "c", "d", "b"]);
    expect(moveIndex(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
  });

  it("is a no-op for out-of-range or same index", () => {
    expect(moveIndex(["a", "b"], 0, 0)).toEqual(["a", "b"]);
    expect(moveIndex(["a", "b"], -1, 1)).toEqual(["a", "b"]);
  });
});

describe("swapIndex", () => {
  it("swaps two indices", () => {
    expect(swapIndex(["a", "b", "c", "d"], 1, 3)).toEqual(["a", "d", "c", "b"]);
  });
});

describe("formatNum (#1003: one number format)", () => {
  it("writes a screener value with thousands separators and the true minus sign", () => {
    expect(formatNum(12345.67)).toBe("12,345.7");
    expect(formatNum(-2.814, 2)).toBe("−2.81");
    expect(formatNum("1500", 0)).toBe("1,500");
  });

  it("gives the missing mark for anything that isn't a number", () => {
    expect(formatNum(null)).toBe("—");
    expect(formatNum("")).toBe("—");
    expect(formatNum("n/a")).toBe("—");
  });
});
