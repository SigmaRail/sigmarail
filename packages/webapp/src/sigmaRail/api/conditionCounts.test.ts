import { membershipFromCounts, type ConditionCounts, type CountStat } from "./conditionCounts";

const stat = (values: (number | null)[]): CountStat => ({ mean: values, least: values, most: values });

/** Three weekly points; the second has no counted session. */
const COUNTS: ConditionCounts = {
  start: "2026-11-02",
  end: "2026-11-20",
  bucket: "week",
  limit: 50,
  summary: {
    sessions: 15,
    counted: 10,
    not_counted: 5,
    query: {
      scanned: { mean: 5000, least: 4990, most: 5010 },
      matched: { mean: 400, least: 380, most: 420 },
      members: { mean: 47.5, least: 44, most: 50 },
      cut: { mean: 352.5, least: 330, most: 370 },
    },
  },
  series: {
    bucket: "week",
    start: ["2026-11-02", "2026-11-09", "2026-11-16"],
    end: ["2026-11-06", "2026-11-13", "2026-11-20"],
    sessions: [5, 5, 5],
    counted: [5, 0, 5],
    query: { scanned: stat([5000, null, 5000]), matched: stat([400, null, 400]), members: stat([45.2, null, 49.8]), cut: stat([354.8, null, 350.2]) },
    lines: [],
    sectors: [
      { sector: "Technology", matched: stat([300, null, 310]), members: stat([30.2, null, 0]) },
      { sector: null, matched: stat([100, null, 90]), members: stat([15, null, 49.8]) },
    ],
  },
};

describe("membershipFromCounts", () => {
  test("each counted point's members at its last session; a point with no counted session is left out, never 0", () => {
    const history = membershipFromCounts(COUNTS);
    expect(history.dates).toEqual(["2026-11-06", "2026-11-20"]);
    expect(history.member_counts).toEqual([45.2, 49.8]);
    expect(history.start_date).toBe("2026-11-02");
    expect(history.end_date).toBe("2026-11-20");
  });

  test("members per sector on the same points; a sector with none is not drawn; no sector reads Unknown", () => {
    expect(membershipFromCounts(COUNTS).sector_counts).toEqual([
      { date: "2026-11-06", sector: "Technology", count: 30.2 },
      { date: "2026-11-06", sector: "Unknown", count: 15 },
      { date: "2026-11-20", sector: "Unknown", count: 49.8 },
    ]);
  });

  test("the summary is the reader's, over every session, nothing sampled", () => {
    expect(membershipFromCounts(COUNTS).summary).toEqual({
      trading_days: 15,
      avg_members_per_day: 47.5,
      min_members_per_day: 44,
      max_members_per_day: 50,
      points: 2,
      sampled: false,
    });
  });

  test("with no session counted, the summary reads unknown, not 0", () => {
    const none = { ...COUNTS, summary: { ...COUNTS.summary, counted: 0, query: { ...COUNTS.summary.query, members: { mean: null, least: null, most: null } } } };
    const { summary } = membershipFromCounts(none);
    expect([summary.avg_members_per_day, summary.min_members_per_day, summary.max_members_per_day]).toEqual([null, null, null]);
  });

  test("without groupBy there are no sector counts", () => {
    const { sectors: _, ...series } = COUNTS.series;
    expect(membershipFromCounts({ ...COUNTS, series }).sector_counts).toBeUndefined();
  });
});
