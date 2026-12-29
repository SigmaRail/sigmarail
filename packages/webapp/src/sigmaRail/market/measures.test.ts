import { crossingWords, industryMoves, MEASURES, measureReading, measuresRead, type MarketDay } from "./measures";

const day = (date: string, values: Record<string, number | null>): MarketDay => ({ date, values });
const measure = (id: string) => MEASURES.find((m) => m.id === id)!;

const DAYS: MarketDay[] = [
  day("2026-12-21", { spy_close: 100, spy_sma50d: 101, sp500_pct_above_sma20d: 0.48 }),
  day("2026-12-22", { spy_close: 102, spy_sma50d: 101.5, sp500_pct_above_sma20d: 0.52 }),
  day("2026-12-23", { spy_close: 103, spy_sma50d: null, sp500_pct_above_sma20d: 0.47 }),
  day("2026-12-24", { spy_close: 104, spy_sma50d: 102, sp500_pct_above_sma20d: 0.46 }),
];

describe("a measure's reading on a session", () => {
  it("says SPY moved above its 50-day average when the session before closed under it", () => {
    const reading = measureReading(measure("spy-50d"), DAYS, "2026-12-22");
    expect(reading).toMatchObject({ date: "2026-12-22", value: 102, line: 101.5, side: "above", crossing: "above" });
    expect(reading.spark).toEqual([100, 102]);
  });

  it("says the share of S&P 500 stocks moved below 50%", () => {
    expect(measureReading(measure("sp500-20d"), DAYS, "2026-12-23")).toMatchObject({ value: 0.47, line: 0.5, side: "below", crossing: "below" });
  });

  it("says it stayed on its side when nothing was crossed", () => {
    expect(measureReading(measure("sp500-20d"), DAYS, "2026-12-24")).toMatchObject({ value: 0.46, side: "below", crossing: "none" });
  });

  it("reads unknown, never a number, when the line is missing on the session or the one before", () => {
    expect(measureReading(measure("spy-50d"), DAYS, "2026-12-23")).toMatchObject({ value: 103, line: null, side: "unknown", crossing: "unknown" });
    expect(measureReading(measure("spy-50d"), DAYS, "2026-12-24")).toMatchObject({ value: 104, line: 102, side: "above", crossing: "unknown" });
  });

  it("reads the latest stored session on or before the chosen date", () => {
    expect(measureReading(measure("spy-50d"), DAYS, "2026-12-27")).toMatchObject({ date: "2026-12-24", value: 104 });
    expect(measureReading(measure("spy-50d"), DAYS, "2026-12-01")).toMatchObject({ date: null, value: null, crossing: "unknown" });
  });
});

describe("industries whose strength percentile moved most", () => {
  const now = [
    { group_name: "Semiconductors", member_count: 40, group_rank: 90 },
    { group_name: "Airlines", member_count: 12, group_rank: 20 },
    { group_name: "Shell Companies", member_count: 3, group_rank: 100 },
    { group_name: "Banks", member_count: 60, group_rank: 55 },
    { group_name: "New Group", member_count: 9, group_rank: 70 },
  ];
  const before = [
    { group_name: "Semiconductors", member_count: 40, group_rank: 60 },
    { group_name: "Airlines", member_count: 12, group_rank: 65 },
    { group_name: "Shell Companies", member_count: 3, group_rank: 0 },
    { group_name: "Banks", member_count: 60, group_rank: 55 },
  ];

  it("lists the largest rises and falls, leaving out groups of fewer than five stocks and groups with one figure missing", () => {
    const moves = industryMoves(now, before, 5);
    expect(moves.rose).toEqual([{ name: "Semiconductors", members: 40, before: 60, now: 90, change: 30 }]);
    expect(moves.fell).toEqual([{ name: "Airlines", members: 12, before: 65, now: 20, change: -45 }]);
  });
});

describe("the measures a strategy's rules read", () => {
  it("finds the stored market fields named anywhere in the strategy document", () => {
    const spec = {
      risk: { rules: [{ when: { left: { field_id: "sigmarail.field.market_context_daily.spy_sma50d.spy_sma50d" } } }] },
      alpha: [{ field_id: "sigmarail.field.broad_market_breadth.pct_above_sma20d.pct_above_sma20d" }, { field_id: "sigmarail.field.market_context_daily.ftd.ftd" }],
    };
    const read = measuresRead(spec);
    expect([...read.measures].sort()).toEqual(["broad-20d", "sp500-20d", "spy-50d"]);
    expect(read.others).toBe(1);
  });

  it("finds none in a document that names no market field", () => {
    expect(measuresRead({ alpha: { field_id: "sigmarail.field.sep.close.close" } })).toEqual({ measures: new Set(), others: 0 });
  });
});

describe("the sentence for a crossing", () => {
  const words = (id: string, date: string) => crossingWords(measure(id), measureReading(measure(id), DAYS, date));
  it("names the line and the direction", () => {
    expect(words("spy-50d", "2026-12-22")).toBe("Moved above its 50-day average since the session before.");
    expect(words("sp500-20d", "2026-12-23")).toBe("Moved below 50% since the session before.");
    expect(words("sp500-20d", "2026-12-24")).toBe("Below 50%, as in the session before.");
  });
  it("says what is unknown and why", () => {
    expect(words("spy-50d", "2026-12-23")).toBe("Unknown: a figure is not stored for this session.");
    expect(words("spy-50d", "2026-12-24")).toBe("Above its 50-day average. Whether it crossed is unknown: a figure is not stored for the session before.");
  });
});

describe("a measure's one-line status", () => {
  it("is the first words of the sentence, and Unknown when a figure is missing", () => {
    const { crossingShort } = jest.requireActual("./measures") as typeof import("./measures");
    expect(crossingShort({ side: "above", crossing: "above" })).toBe("Moved above");
    expect(crossingShort({ side: "below", crossing: "below" })).toBe("Moved below");
    expect(crossingShort({ side: "above", crossing: "none" })).toBe("Above");
    expect(crossingShort({ side: "below", crossing: "unknown" })).toBe("Below");
    expect(crossingShort({ side: "on", crossing: "none" })).toBe("On");
    // On the line after a session above it: nothing is said about the session before.
    expect(crossingWords(measure("sp500-20d"), { side: "on", crossing: "none" })).toBe("On 50%.");
    expect(crossingShort({ side: "unknown", crossing: "unknown" })).toBe("Unknown");
  });
});
