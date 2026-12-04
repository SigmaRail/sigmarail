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


test("membership outside the price series' dates is clipped (#255)", () => {
  const { clipSummary } = jest.requireActual("./MembershipPriceChart");
  const summary = {
    dates: ["1998-01-02", "2010-06-01", "2026-11-26", "2026-11-27"],
    member_counts: [40, 30, 2, 4],
    sector_counts: [
      { date: "1998-01-02", sector: "Energy", count: 40 },
      { date: "2026-11-27", sector: "Technology", count: 4 },
    ],
  };
  expect(clipSummary(summary, "2026-01-02", "2026-11-27")).toEqual({
    dates: ["2026-11-26", "2026-11-27"],
    member_counts: [2, 4],
    sector_counts: [{ date: "2026-11-27", sector: "Technology", count: 4 }],
  });
  expect(clipSummary(summary, null, null)).toBe(summary);  // no prices yet: nothing to clip to
});
