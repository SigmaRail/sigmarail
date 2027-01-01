import {
  axisTicks, chartRange, chartScale, layoutChart, nearestSpot, nearLine, positionBetween, weeksInZone, zoneAt, zoneMoves, zoneOf, type RotationItem,
} from "./rotation";

const item = (key: string, points: Array<[number | null, number | null]>): RotationItem => ({
  key, label: key, ticker: null, name: key, sector: null, industry: null, strength: points.map((p) => p[0]), change: points.map((p) => p[1]),
});

describe("the zone a group is in", () => {
  it.each([
    [0, 0, "Leading"],
    [0, -0.01, "Weakening"],
    [-0.01, 0, "Improving"],
    [-0.01, -0.01, "Lagging"],
  ])("strength %p and change %p is %s", (strength, change, zone) => {
    expect(zoneOf({ strength, change })).toBe(zone);
  });
  it("is unknown when either figure is missing, or the week isn't stored", () => {
    const some = item("A", [[1, null], [null, 1]]);
    expect([0, 1, 2].map((week) => zoneAt(some, week))).toEqual([null, null, null]);
  });
  it("is close to the line under 0.3 on either figure, and not at 0.3", () => {
    expect([{ strength: 5, change: -0.29 }, { strength: 0.29, change: 5 }, { strength: 0.3, change: -0.3 }, null].map(nearLine)).toEqual([true, true, false, false]);
  });
});

it("moves in a straight line between two weeks, and stays put before a missing week", () => {
  const a = item("A", [[2, -4], [4, 0], [null, null]]);
  expect(positionBetween(a, 0.25)).toEqual({ strength: 2.5, change: -3 });
  expect(positionBetween(a, 1.5)).toEqual({ strength: 4, change: 0 });
  expect(positionBetween(a, 2)).toBeNull();
});

it("lists what changed zone, the furthest from the center first, and never from an unknown week", () => {
  const items = [
    item("Near", [[-1, 1], [1, 1]]),
    item("Far", [[3, 4], [3, -4]]),
    item("Same", [[9, 9], [9, 8]]),
    item("New", [[null, null], [9, 9]]),
  ];
  expect(zoneMoves(items, 1).map((m) => [m.item.key, m.from, m.to])).toEqual([["Far", "Leading", "Weakening"], ["Near", "Improving", "Leading"]]);
  expect(zoneMoves(items, 0)).toEqual([]);
});

it("counts the weeks in a zone, and says when the stored weeks begin inside the run", () => {
  const a = item("A", [[1, 1], [1, 1], [1, -1], [1, -2]]);
  expect(weeksInZone(a, 3)).toEqual({ weeks: 2, atLeast: false });
  expect(weeksInZone(a, 1)).toEqual({ weeks: 2, atLeast: true });
  expect(weeksInZone(item("B", [[1, 1], [null, 1]]), 1)).toBeNull();
});

describe("the chart's range", () => {
  it("is 12% past the largest sector figure, at least 3, and takes in the picked path", () => {
    const sectors = [item("A", [[10, 1]]), item("B", [[-2, -1]])];
    expect(chartRange(sectors, "sector", null).strength).toBeCloseTo(11.2);
    expect(chartRange(sectors, "sector", null).change).toBe(3);
    expect(chartRange(sectors, "sector", item("C", [[-20, 1]])).strength).toBeCloseTo(23);
  });
  it("leaves out an industry beyond the 96th percentile", () => {
    const many = Array.from({ length: 100 }, (_, i) => item(`I${i}`, [[i < 97 ? 5 : 90, 0]]));
    expect(chartRange(many, "industry", null).strength).toBeCloseTo(5.6);
  });
  it("marks round values, at most three each side", () => {
    expect(axisTicks(3)).toEqual([-2, -1, 0, 1, 2]);
    expect(axisTicks(11.2)).toEqual([-10, -5, 0, 5, 10]);
    expect(axisTicks(400)).toEqual([-300, -150, 0, 150, 300]);
  });
});

describe("where things are drawn", () => {
  const size = { width: 400, height: 400 };
  const range = { strength: 10, change: 10 };

  it("puts zero in the center and holds a point past the range just inside the edge", () => {
    const scale = chartScale(size, range);
    // 34 left, 10 right: 356 wide, so the center is 212 across; 10 top, 32 bottom: 189 down.
    expect([scale.x(0), scale.y(0)]).toEqual([212, 189]);
    expect(scale.x(5)).toBe(301);
    expect(scale.x(500)).toBeCloseTo(212 + 178 * 0.985);
    expect([scale.beyond({ strength: 9.84, change: 0 }), scale.beyond({ strength: 0, change: -9.86 })]).toEqual([false, true]);
  });

  const items = [item("Energy", [[0, 0], [2, 2], [4, 4]]), item("Utilities", [[-1, -1], [null, null], [-4, -4]]), item("Gone", [[1, 1], [1, 1], [null, null]])];
  const at = (over: Partial<Parameters<typeof layoutChart>[0]> = {}) =>
    layoutChart({ items, level: "sector", week: 2, range, size, trail: 5, picked: null, hovered: null, ...over });

  it("leaves out an item with no figures that week, and skips a missing week in a path", () => {
    const layout = at();
    expect(layout.spots.map((s) => s.item.key)).toEqual(["Energy", "Utilities"]);
    expect(layout.trails.map((t) => t.points.length)).toEqual([3, 2]);
    expect(layout.labels.map((l) => l.text).sort()).toEqual(["Energy", "Utilities"]);
    expect(at({ trail: 0 }).trails).toEqual([]);
  });

  it("draws the picked one last, and only its path below sector level", () => {
    const layout = at({ level: "industry", picked: "Energy" });
    expect(layout.spots.map((s) => s.item.key)).toEqual(["Utilities", "Energy"]);
    expect(layout.trails).toHaveLength(1);
    expect(layout.trails[0].active).toBe(true);
  });

  it("names at most 5 stocks on a phone and 10 on a wide chart, and always the picked one", () => {
    const crowd = Array.from({ length: 60 }, (_, i) => item(`S${i}`, [[(i % 10) * 1.8 - 8, Math.floor(i / 10) * 3 - 8]]));
    const named = (width: number) => layoutChart({ items: crowd, level: "stock", week: 0, range, size: { width, height: 560 }, trail: 0, picked: "S34", hovered: null }).labels;
    expect(named(400)).toHaveLength(5);
    expect(named(760)).toHaveLength(10);
    expect(named(400)[0]).toMatchObject({ text: "S34", active: true });
  });

  it("finds the nearest point within 22 pixels", () => {
    const { spots } = at();
    const energy = spots[0];
    expect(nearestSpot(spots, energy.x + 21, energy.y)?.item.key).toBe("Energy");
    expect(nearestSpot(spots, energy.x + 22, energy.y)).toBeNull();
  });
});
