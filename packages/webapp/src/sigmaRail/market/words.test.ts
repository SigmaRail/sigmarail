import type { IndexDay, LeaderDay } from "../api/marketData";
import { ago, breadthLead, fromAverage, leaderChanges, leadersLead, overviewLead, rotationLead, sectorChangeWords } from "./words";

const spy = (over: Partial<IndexDay> = {}): IndexDay => ({ ticker: "SPY", date: "2026-12-30", close: 101, ema21d: 100, sma50d: 102, sma200d: 80, ...over });

it("counts sessions back from the last, and has nothing before the first", () => {
  expect([0, 2, 3].map((n) => ago(["a", "b", "c"], n))).toEqual(["c", "a", undefined]);
});

it("measures the distance from an average as a fraction of it", () => {
  expect(fromAverage(spy({ close: 110 }), "sma50d")).toBeCloseTo(8 / 102);
  expect([fromAverage(spy({ sma50d: null }), "sma50d"), fromAverage(undefined, "sma50d")]).toEqual([null, null]);
});

describe("the sentence at the top of Overview", () => {
  it("says which way breadth went from the figures, not from a fixed word", () => {
    expect(overviewLead(spy(), 0.46, 0.55)).toBe(
      "The S&P 500 is above its 21-day average and below its 50-day, while 46% of stocks are above their own 50-day, down from 55% a month ago.",
    );
    expect(overviewLead(spy({ sma50d: 100 }), 0.6, 0.55)).toBe(
      "The S&P 500 is above its 21-day average and above its 50-day, while 60% of stocks are above their own 50-day, up from 55% a month ago.",
    );
    expect(overviewLead(spy(), 0.551, 0.549)).toMatch(/the same as a month ago\.$/);
  });
  it("says what is unknown, and leaves out a month that isn't stored", () => {
    expect(overviewLead(undefined, 0.46, null)).toBe("Where the S&P 500 stands against its averages is unknown, while 46% of stocks are above their own 50-day.");
    expect(overviewLead(spy(), null, 0.5)).toMatch(/and the share of stocks above their own 50-day is unknown\.$/);
  });
  it("names the sectors that rose and the three largest falls, and leaves out a sector with a figure missing", () => {
    const sector = (name: string, now: number | null, before: number | null) => ({ name, now, before });
    expect(sectorChangeWords([sector("Energy", 0.7, 0.6), sector("A", 0.3, 0.4), sector("B", 0.2, 0.4), sector("C", 0.1, 0.4), sector("D", 0.39, 0.4), sector("E", null, 0.1)])).toBe(
      "More stocks are above their 50-day average than a month ago in 1 of 5 sectors: Energy. The largest falls are in C (−30 points), B (−20 points) and A (−10 points).",
    );
    expect(sectorChangeWords([sector("Energy", null, 0.6)])).toBe("How the sectors changed over a month is unknown.");
  });
});

it("names the chosen group and average at the top of Breadth", () => {
  expect(breadthLead(null, "sma50d", 0.456, 0.6)).toBe("46% of stocks are above their 50-day average, against 60% a month ago.");
  expect(breadthLead("Energy", "ema21d", 0, null)).toBe("0% of Energy stocks are above their 21-day average.");
  expect(breadthLead("Energy", "sma200d", null, 0.2)).toBe("The share of Energy stocks above their 200-day average is unknown.");
});

it("names the leading and the improving sectors, and those close to a line", () => {
  const sector = (name: string, strength: number | null, change: number | null) => ({ key: name, label: name, name, ticker: null, sector: name, industry: null, strength: [strength], change: [change] });
  expect(rotationLead([sector("Energy", 2, 0.2), sector("Utilities", 3, 3), sector("Materials", -2, 1), sector("Gone", null, 1)], 0)).toBe(
    "Energy (close to the line) and Utilities are leading. Materials is behind the market but gaining.",
  );
  expect(rotationLead([], 0)).toBe("No sector is leading. None is behind the market but gaining.");
});

it("says how many earlier leaders still hold, and what isn't known", () => {
  const day = (held: number | null) => ({ held }) as LeaderDay;
  expect(leadersLead(day(0.624), day(0.7))).toBe("62% of the leaders of 20 sessions ago are still above their 50-day average, against 70% two weeks ago.");
  expect(leadersLead(day(0.624), undefined)).toBe("62% of the leaders of 20 sessions ago are still above their 50-day average.");
  expect(leadersLead(day(null), day(0.7))).toBe("How many of the leaders of 20 sessions ago are still above their 50-day average is unknown.");
});

it("compares two lists of leaders", () => {
  const changes = leaderChanges(["1", "2", "3"], ["2", "9"]);
  expect([[...changes.joined], changes.left]).toEqual([["1", "3"], 1]);
});
