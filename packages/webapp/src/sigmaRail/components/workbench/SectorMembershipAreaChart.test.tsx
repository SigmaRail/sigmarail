import { render, screen } from "@testing-library/react";

import { SectorMembershipAreaChart } from "./SectorMembershipAreaChart";

describe("Membership chart: the run line on the query line's sessions (#881)", () => {
  it("draws the run's count only on the sessions the query line shows", () => {
    // A sampled window: the query line shows three of five sessions; the run has all five.
    const dates = ["2026-01-02", "2026-01-06", "2026-01-08"];
    const sectorCounts = dates.map((date) => ({ date, sector: "Technology", count: 10 }));
    const counts = new Map([
      ["2026-01-02", 10],
      ["2026-01-05", 3],
      ["2026-01-06", 10],
      ["2026-01-07", 3],
      ["2026-01-08", 10],
    ]);
    render(
      <SectorMembershipAreaChart
        dates={dates}
        memberCounts={[10, 10, 10]}
        sectorCounts={sectorCounts}
        afterRules={{ counts, label: "Members after rules", outsideLabel: "outside" }}
      />,
    );
    const points = screen.getByTestId("sector-chart-after-rules").getAttribute("points")!.trim().split(" ");
    expect(points).toHaveLength(3);
  });
});
