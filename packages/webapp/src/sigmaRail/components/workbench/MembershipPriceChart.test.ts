import { membershipPanes } from "./MembershipPriceChart";

test("members and sector mix become panes; shares stack to 100%, largest layer first", () => {
  const { panes, sectors } = membershipPanes({
    dates: ["2026-11-26", "2026-11-27"],
    member_counts: [2, 4],
    sector_counts: [
      { date: "2026-11-26", sector: "Technology", count: 2 },
      { date: "2026-11-27", sector: "Technology", count: 3 },
      { date: "2026-11-27", sector: "Energy", count: 1 },
    ],
  });

  expect(panes.map((pane) => pane.key)).toEqual(["members", "sector-mix"]);
  expect(panes[0]!.series[0]!.data).toEqual([
    { time: "2026-11-26", value: 2 },
    { time: "2026-11-27", value: 4 },
  ]);
  const layers = panes[1]!.series;
  expect(layers).toHaveLength(sectors.length);
  // Drawn largest first: the first layer is the 100% top, each later one covers the part below it.
  expect(layers[0]!.data.map((p) => p.value)).toEqual([100, 100]);
  const energyFirst = sectors[0] === "Energy";
  const bottom = layers[layers.length - 1]!.data.map((p) => p.value);
  expect(bottom).toEqual(energyFirst ? [0, 25] : [100, 75]);
  expect(layers.every((layer) => layer.range?.min === 0 && layer.range?.max === 100)).toBe(true);
});

test("without sector counts only the member pane is drawn", () => {
  const { panes, sectors } = membershipPanes({ dates: ["2026-11-27"], member_counts: [3] });
  expect(panes.map((pane) => pane.key)).toEqual(["members"]);
  expect(sectors).toEqual([]);
});

test("the readout gives members and sector shares, largest first, on the date at or before the hover (#255)", () => {
  const { membershipReadout } = jest.requireActual("./MembershipPriceChart");
  const summary = {
    dates: ["2026-11-26", "2026-11-27"],
    member_counts: [2, 4],
    sector_counts: [
      { date: "2026-11-26", sector: "Technology", count: 2 },
      { date: "2026-11-27", sector: "Technology", count: 3 },
      { date: "2026-11-27", sector: "Energy", count: 1 },
    ],
  };
  // No hover: the latest date.
  expect(membershipReadout(summary)).toEqual({
    date: "2026-11-27", members: 4,
    shares: [{ sector: "Technology", share: 75 }, { sector: "Energy", share: 25 }],
  });
  // A hovered date between samples reads the sample before it.
  expect(membershipReadout(summary, "2026-11-26T12")?.date).toBe("2026-11-26");
  expect(membershipReadout(summary, "2026-11-25")).toBeNull();
});

test("averages are rounded to the cent as the chart page's server rounds them (#1088)", () => {
  const { cents } = jest.requireActual("./MembershipPriceChart");
  // Stored just below the half cent: down, as Python's round(x, 2).
  expect(cents(228.065)).toBe(228.06);
  expect(cents(2.675)).toBe(2.67);
  // Exact binary halves go to the even cent.
  expect(cents(1.125)).toBe(1.12);
  expect(cents(1.375)).toBe(1.38);
  expect(cents(180.8361)).toBe(180.84);
  expect(cents(null)).toBeNull();
});
