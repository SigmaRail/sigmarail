import { placePopover } from "./V3QueryColumns";

describe("+ Column panel placement (#889)", () => {
  const viewport = { width: 1280, height: 800 };

  it("opens below its opener when there is room, no taller than the room", () => {
    const place = placePopover({ top: 100, bottom: 120, left: 40 }, viewport);
    expect(place.top).toBe(124);
    expect(place.bottom).toBeUndefined();
    expect(place.maxHeight).toBe(800 - 120 - 4 - 8);
  });

  it("opens above an opener low on the screen, no taller than the room above", () => {
    const place = placePopover({ top: 700, bottom: 720, left: 40 }, viewport);
    expect(place.top).toBeUndefined();
    expect(place.bottom).toBe(800 - 700 + 4);
    expect(place.maxHeight).toBe(700 - 4 - 8);
  });

  it("stays on screen at the right edge and at 375 px", () => {
    expect(placePopover({ top: 100, bottom: 120, left: 1250 }, viewport).left).toBe(1280 - 288);
    expect(placePopover({ top: 100, bottom: 120, left: 300 }, { width: 375, height: 812 }).left).toBe(375 - 288);
  });
});
