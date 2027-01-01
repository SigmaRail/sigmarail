/**
 * The rotation chart's logic (issue 1654): zones, zone changes, the chart's range, and where each
 * point and name goes. Nothing here draws. `strength` is in percent and `change` in percentage
 * points, as stored: 4.1 is 4.1%, not a fraction.
 */

export type Zone = "Leading" | "Weakening" | "Lagging" | "Improving";
export const ZONES: readonly Zone[] = ["Leading", "Weakening", "Lagging", "Improving"];
export const ZONE_WORDS: Record<Zone, string> = {
  Leading: "Ahead of the market, and stronger than two weeks ago",
  Weakening: "Ahead of the market, but weaker than two weeks ago",
  Lagging: "Behind the market, and weaker than two weeks ago",
  Improving: "Behind the market, but stronger than two weeks ago",
};

export type RotationLevel = "sector" | "industry" | "stock";
export type Position = { strength: number; change: number };

/** One group or stock: its figures at each week's session, oldest first; a missing one is null. */
export type RotationItem = {
  key: string;
  /** What the chart writes beside its point: a stock's ticker, a group's name. */
  label: string;
  ticker: string | null;
  name: string;
  sector: string | null;
  industry: string | null;
  strength: Array<number | null>;
  change: Array<number | null>;
};

/** Within this much of a line, in percent or points, a group is "close to the line". */
export const LINE_MARGIN = 0.3;

const known = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

export function positionAt(item: RotationItem, week: number): Position | null {
  const strength = item.strength[week];
  const change = item.change[week];
  return known(strength) && known(change) ? { strength, change } : null;
}

export function zoneOf(p: Position | null): Zone | null {
  if (!p) return null;
  if (p.strength >= 0) return p.change >= 0 ? "Leading" : "Weakening";
  return p.change >= 0 ? "Improving" : "Lagging";
}

export const zoneAt = (item: RotationItem, week: number): Zone | null => zoneOf(positionAt(item, week));

export const nearLine = (p: Position | null): boolean => p !== null && Math.min(Math.abs(p.strength), Math.abs(p.change)) < LINE_MARGIN;

/** Between two weeks, the point on the straight line from one to the next; null from a missing week. */
export function positionBetween(item: RotationItem, week: number): Position | null {
  const from = Math.floor(week);
  const part = week - from;
  const a = positionAt(item, from);
  if (!a || part === 0) return a;
  const b = positionAt(item, from + 1);
  if (!b) return a;
  return { strength: a.strength + (b.strength - a.strength) * part, change: a.change + (b.change - a.change) * part };
}

const distance = (p: Position) => Math.hypot(p.strength, p.change);

export type ZoneMove = { item: RotationItem; from: Zone; to: Zone };

/** What changed zone in the week, the furthest from the center first. An unknown zone is no change. */
export function zoneMoves(items: RotationItem[], week: number): ZoneMove[] {
  const moves: ZoneMove[] = [];
  for (const item of items) {
    const from = week > 0 ? zoneAt(item, week - 1) : null;
    const to = zoneAt(item, week);
    if (from && to && from !== to) moves.push({ item, from, to });
  }
  return moves.sort((a, b) => distance(positionAt(b.item, week)!) - distance(positionAt(a.item, week)!));
}

/** How many weeks in a row, up to `week`, the item has been in its zone; `atLeast` when the stored weeks begin inside the run. */
export function weeksInZone(item: RotationItem, week: number): { weeks: number; atLeast: boolean } | null {
  const zone = zoneAt(item, week);
  if (!zone) return null;
  let weeks = 1;
  while (week - weeks >= 0 && zoneAt(item, week - weeks) === zone) weeks += 1;
  return { weeks, atLeast: week - weeks < 0 };
}

export type Range = { strength: number; change: number };

const RANGE_WEEKS = 14;

/** How far the chart reaches from its center: nearly every point of the last 14 weeks, and the whole of the picked one's path. */
export function chartRange(items: RotationItem[], level: RotationLevel, picked: RotationItem | null): Range {
  const reach = (axis: "strength" | "change") => {
    const sizes = items
      .flatMap((item) => item[axis].slice(-RANGE_WEEKS))
      .filter(known)
      .map(Math.abs)
      .sort((a, b) => a - b);
    const most = sizes[Math.floor(sizes.length * (level === "sector" ? 0.995 : 0.96))] ?? 0;
    let range = Math.max(3, most * 1.12);
    for (const value of picked?.[axis].slice(-RANGE_WEEKS) ?? []) if (known(value)) range = Math.max(range, Math.abs(value) * 1.15);
    return range;
  };
  return { strength: reach("strength"), change: reach("change") };
}

/** Evenly spaced axis values across ±range, at most three each side of zero. */
export function axisTicks(range: number): number[] {
  const step = [1, 2, 5, 10, 20, 50].find((size) => range / size <= 3.5) ?? 50 * Math.ceil(range / 175);
  const ticks: number[] = [];
  for (let n = -Math.floor(range / step); n * step <= range; n += 1) if (Math.abs(n * step) < range * 0.95) ticks.push(n * step || 0);
  return ticks;
}

export type Size = { width: number; height: number };
export const PAD = { left: 34, top: 10, right: 10, bottom: 32 };

/** From figures to pixels. A point past the range is held just inside the edge. */
export function chartScale({ width, height }: Size, range: Range) {
  const halfWidth = (width - PAD.left - PAD.right) / 2;
  const halfHeight = (height - PAD.top - PAD.bottom) / 2;
  const centerX = PAD.left + halfWidth;
  const centerY = PAD.top + halfHeight;
  const held = (value: number, most: number) => Math.max(-most * 0.985, Math.min(most * 0.985, value));
  return {
    centerX,
    centerY,
    x: (strength: number) => centerX + (held(strength, range.strength) / range.strength) * halfWidth,
    y: (change: number) => centerY - (held(change, range.change) / range.change) * halfHeight,
    beyond: (p: Position) => Math.abs(p.strength) > range.strength * 0.985 || Math.abs(p.change) > range.change * 0.985,
  };
}

export type Spot = { item: RotationItem; at: Position; x: number; y: number; beyond: boolean; active: boolean };
export type NameLabel = { text: string; x: number; y: number; align: "left" | "right" | "center"; active: boolean };
export type Trail = { points: Array<{ x: number; y: number }>; active: boolean };
export type Layout = { spots: Spot[]; trails: Trail[]; labels: NameLabel[] };

type LayoutInput = {
  items: RotationItem[];
  level: RotationLevel;
  week: number;
  range: Range;
  size: Size;
  /** Weeks of path behind each point; 0 draws none. */
  trail: number;
  picked: string | null;
  hovered: string | null;
};

/** Under this width the chart is a phone's: fewer names, a shorter axis title. */
export const NARROW_CHART = 600;
const NAME_PLACES = [
  [10, 4, "left"], [-10, 4, "right"], [0, -11, "center"], [0, 20, "center"],
  [10, -9, "left"], [10, 17, "left"], [-10, -9, "right"], [-10, 17, "right"],
] as const;
const MANY = 40;

/** Where every point, path and name goes at one moment; `week` may lie between two weeks. */
export function layoutChart({ items, level, week, range, size, trail, picked, hovered }: LayoutInput): Layout {
  const scale = chartScale(size, range);
  const isActive = (item: RotationItem) => item.key === picked || item.key === hovered;
  const spots: Spot[] = [];
  for (const item of items) {
    const at = positionBetween(item, week);
    if (at) spots.push({ item, at, x: scale.x(at.strength), y: scale.y(at.change), beyond: scale.beyond(at), active: isActive(item) });
  }
  // The picked and hovered points are drawn last, over the others.
  spots.sort((a, b) => Number(a.active) - Number(b.active));

  const trails: Trail[] = [];
  if (trail > 0) {
    for (const spot of spots) {
      if (!spot.active && level !== "sector") continue;
      const points: Trail["points"] = [];
      for (let w = Math.max(0, Math.ceil(week) - trail); w < week; w += 1) {
        const p = positionAt(spot.item, w);
        if (p) points.push({ x: scale.x(p.strength), y: scale.y(p.change) });
      }
      points.push({ x: spot.x, y: spot.y });
      if (points.length > 1) trails.push({ points, active: spot.active });
    }
  }

  const reach = (spot: Spot) => Math.hypot(spot.at.strength / range.strength, spot.at.change / range.change);
  const order = [...spots].sort((a, b) => Number(b.active) - Number(a.active) || reach(b) - reach(a));
  const most = size.width < NARROW_CHART ? 5 : 10;
  const taken: Array<[number, number, number]> = [];
  const labels: NameLabel[] = [];
  for (const spot of order) {
    if (level !== "sector" && !spot.active && labels.length >= most) break;
    const text = spot.item.label;
    const length = text.length * 6.6 + 4;
    const place = NAME_PLACES.find(([dx, dy, align]) => {
      const left = align === "left" ? spot.x + dx : align === "right" ? spot.x + dx - length : spot.x - length / 2;
      const top = spot.y + dy - 11;
      if (left < PAD.left || left + length > size.width - PAD.right) return false;
      if (top < PAD.top + (spot.active ? 4 : 22) || (top + 14 > size.height - PAD.bottom - 20 && level !== "sector")) return false;
      if (taken.some(([x, y, w]) => left < x + w && left + length > x && top < y + 14 && top + 14 > y)) return false;
      // With few points a name also keeps off the other points.
      if (spots.length <= MANY && spots.some((s) => s !== spot && s.x > left - 5 && s.x < left + length + 5 && s.y > top - 4 && s.y < top + 17)) return false;
      taken.push([left, top, length]);
      return true;
    });
    if (place) labels.push({ text, x: spot.x + place[0], y: spot.y + place[1], align: place[2], active: spot.active });
    // The picked one is always named, even over another name.
    else if (spot.active) {
      const right = spot.x > scale.centerX;
      labels.push({ text, x: right ? spot.x - 10 : spot.x + 10, y: spot.y < PAD.top + 40 ? spot.y + 20 : spot.y - 9, align: right ? "right" : "left", active: true });
    }
  }
  return { spots, trails, labels };
}

/** The point nearest the pointer, within 22 pixels. */
export function nearestSpot(spots: Spot[], x: number, y: number): Spot | null {
  let best: Spot | null = null;
  let least = 22;
  for (const spot of spots) {
    const away = Math.hypot(spot.x - x, spot.y - y);
    if (away < least) {
      least = away;
      best = spot;
    }
  }
  return best;
}
