import { placeList } from "./placeList";

describe("placeList", () => {
  it.each([
    // Below: 900 - 136 - 14 = 750, limited to 480.
    [
      { top: 100, bottom: 136 },
      { width: 1440, height: 900 },
      { kind: "beside", side: "bottom", width: 440, height: 480 },
    ],
    // Below: 900 - 836 - 14 = 50; above: 800 - 14 = 786, limited to 480.
    [
      { top: 800, bottom: 836 },
      { width: 1440, height: 900 },
      { kind: "beside", side: "top", width: 440, height: 480 },
    ],
    // Both short: below 500 - 236 - 14 = 250 beats above 200 - 14 = 186.
    [
      { top: 200, bottom: 236 },
      { width: 1024, height: 500 },
      { kind: "beside", side: "bottom", width: 440, height: 250 },
    ],
    [
      { top: 100, bottom: 136 },
      { width: 640, height: 900 },
      { kind: "beside", side: "bottom", width: 440, height: 480 },
    ],
    // 80% of 600.
    [
      { top: 100, bottom: 144 },
      { width: 639, height: 600 },
      { kind: "sheet", height: 480 },
    ],
    [
      { top: 100, bottom: 144 },
      { width: 390, height: 844 },
      { kind: "sheet", height: 560 },
    ],
  ])("puts a field at %j in a window of %j", (field, view, expected) => {
    expect(placeList(field, view)).toEqual(expected);
  });
});
