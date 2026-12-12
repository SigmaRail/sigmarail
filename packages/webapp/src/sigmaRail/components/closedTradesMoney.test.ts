import { signedMoney } from "./ClosedTradesTable";

describe("signedMoney", () => {
  it("writes a loss and a gain one way, with thousands separators (#688 review)", () => {
    expect(signedMoney(-1654.05)).toBe("−$1,654.05");
    expect(signedMoney(1234.5)).toBe("+$1,234.50");
    // Zero carries no sign (#1003).
    expect(signedMoney(0)).toBe("$0.00");
  });
});
