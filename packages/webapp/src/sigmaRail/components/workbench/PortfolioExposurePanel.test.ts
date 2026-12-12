import { exposurePercent } from "./PortfolioExposurePanel";

describe("the exposure readout writes shares of equity by the shared rule (#1003 step 7)", () => {
  it("writes a percent-unit share to one decimal, and a missing one as a dash", () => {
    expect(exposurePercent(85.34)).toBe("85.3%");
    expect(exposurePercent(0)).toBe("0.0%");
    expect(exposurePercent(null)).toBe("—");
  });
});
