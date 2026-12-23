/** Where the open list goes: beside its field, or a sheet from the bottom on a phone. */
export type ListPlace =
  | { kind: "sheet"; height: number }
  | { kind: "beside"; side: "top" | "bottom"; width: number; height: number };

const SHEET_BELOW = 640;
/** The gap to the field and to the window's edge. */
const CLEAR = 14;
/** With less than this below, the list opens above if there is more room there. */
const ENOUGH_BELOW = 340;

/** Which side of its opener a panel goes, and its room there: above only when below is short and above has more. */
export function roomBeside(
  opener: { top: number; bottom: number },
  viewHeight: number,
  clear: number,
  enoughBelow: number
): { up: boolean; room: number } {
  const below = viewHeight - opener.bottom - clear;
  const above = opener.top - clear;
  const up = below < enoughBelow && above > below;
  return { up, room: up ? above : below };
}

export function placeList(field: { top: number; bottom: number }, view: { width: number; height: number }): ListPlace {
  if (view.width < SHEET_BELOW) return { kind: "sheet", height: Math.min(Math.round(view.height * 0.8), 560) };
  const { up, room } = roomBeside(field, view.height, CLEAR, ENOUGH_BELOW);
  return {
    kind: "beside",
    side: up ? "top" : "bottom",
    width: Math.min(440, view.width - 24),
    height: Math.min(480, room),
  };
}
