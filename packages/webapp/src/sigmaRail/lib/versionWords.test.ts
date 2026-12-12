import { versionCell, versionName } from "./versionWords";

describe("a version named by when it was saved (#1035, ADR 0026 rule 7)", () => {
  const at = new Date(2026, 11, 10, 23, 26);

  it("names a version by its first save, in the viewer's time zone", () => {
    expect(versionName(at.toISOString(), "24258416aa00bb11")).toBe("version saved 10 Dec 2026, 23:26");
  });

  it("says the save time isn't on record when only the hash is known, and gives nothing with neither", () => {
    expect(versionName(null, "24258416aa00bb11")).toBe("version (save time not on record)");
    expect(versionName(null, null)).toBeNull();
  });
});

describe("a version as a table value (#1035)", () => {
  it("reads by its save time, or by its short id when none is on record", () => {
    expect(versionCell(new Date(2026, 11, 10, 23, 26).toISOString(), "24258416aa00bb11")).toBe("saved 10 Dec 2026, 23:26");
    expect(versionCell(null, "24258416aa00bb11")).toBe("24258416 (save time not on record)");
    expect(versionCell(null, null)).toBe("not recorded");
  });
});
