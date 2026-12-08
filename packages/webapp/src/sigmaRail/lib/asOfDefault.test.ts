import { asOfDefaultNote, defaultAsOfDate } from "./asOfDefault";

describe("defaultAsOfDate", () => {
  it("opens on the latest loaded session when today has none", () => {
    expect(defaultAsOfDate(["2026-12-04", "2026-12-03"], false, "2026-12-07")).toBe("2026-12-04");
  });

  it("opens on today once today is loaded", () => {
    expect(defaultAsOfDate(["2026-12-07", "2026-12-04"], false, "2026-12-07")).toBe("2026-12-07");
  });

  it("waits while the range loads, and falls back to today once it settles failed or empty", () => {
    expect(defaultAsOfDate([], false, "2026-12-07")).toBeNull();
    expect(defaultAsOfDate([], true, "2026-12-07")).toBe("2026-12-07");
  });
});

describe("asOfDefaultNote", () => {
  it("says which date is shown when today has no session", () => {
    expect(asOfDefaultNote("2026-12-04", "2026-12-04", "2026-12-07")).toBe(
      "Showing 2026-12-04, the latest loaded session. 2026-12-07 has no data loaded yet.",
    );
  });

  it("says nothing when today is shown or another date was picked", () => {
    expect(asOfDefaultNote("2026-12-07", "2026-12-07", "2026-12-07")).toBeNull();
    expect(asOfDefaultNote("2026-11-20", "2026-12-04", "2026-12-07")).toBeNull();
    expect(asOfDefaultNote("2026-12-04", null, "2026-12-07")).toBeNull();
  });
});
