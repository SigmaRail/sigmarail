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

describe("the membership chart's axis reads as the page does (#1003 step 7)", () => {
  it("ticks a short window by day and a long one by month and year, never MM-DD-YY", () => {
    const short = ["2026-01-02", "2026-01-06", "2026-01-08"];
    const { container, unmount } = render(
      <SectorMembershipAreaChart dates={short} memberCounts={[1200, 1300, 1250]} sectorCounts={short.map((date, i) => ({ date, sector: "Technology", count: [1200, 1300, 1250][i]! }))} />,
    );
    const text = container.textContent ?? "";
    expect(text).toContain("2 Jan");
    expect(text).toContain("1,300");
    expect(text).not.toMatch(/01-02-26/);
    unmount();
    const long = ["2025-12-10", "2026-06-09", "2026-11-20"];
    const { container: wide } = render(
      <SectorMembershipAreaChart dates={long} memberCounts={[10, 10, 10]} sectorCounts={long.map((date) => ({ date, sector: "Technology", count: 10 }))} />,
    );
    expect(wide.textContent).toContain("Dec 2025");
  });
});
