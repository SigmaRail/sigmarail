import { DIRECTION, indexSignal, leaderSignal, mcclellanSignal, shareSignal, zoneSignal } from "./signals";

describe("an index against its averages", () => {
  it.each([
    [100.01, 100, 100, "positive"],
    [100, 100, 99, "caution"], // on the 21-day is not above it
    [100, 99, 100, "caution"], // on the 50-day is not above it
    [100, 100, 100, "negative"],
    [99, 100, 100, "negative"],
  ] as const)("close %p, 21-day %p, 50-day %p reads %s", (close, ema, sma, tone) => {
    expect(indexSignal(close, ema, sma)).toBe(tone);
  });
  it.each([[null, 1, 1], [1, null, 1], [1, 1, null]])("is unknown with a figure missing", (close, ema, sma) => {
    expect(indexSignal(close, ema, sma)).toBe("unknown");
  });
});

describe("a share of stocks", () => {
  it.each([
    [1, "positive"],
    [0.6, "positive"],
    [0.5999, "caution"],
    [0.4, "caution"],
    [0.3999, "negative"],
    [0, "negative"],
    [null, "unknown"],
    [Number.NaN, "unknown"],
  ] as const)("%p reads %s", (share, tone) => {
    expect(shareSignal(share)).toBe(tone);
  });
});

describe("the McClellan pair", () => {
  it.each([
    [0.01, 5, 4.9, "positive"],
    [0, 5, 4.9, "caution"], // at zero is not above it
    [0.01, 5, 5, "caution"], // on the average is not above it
    [0, 5, 5, "negative"],
    [-3, -10, -9, "negative"],
    [null, 5, 4, "unknown"],
    [1, null, 4, "unknown"],
    [1, 5, null, "unknown"],
  ] as const)("oscillator %p, summation %p against %p reads %s", (mco, mcsi, average, tone) => {
    expect(mcclellanSignal(mco, mcsi, average)).toBe(tone);
  });
});

it("reads each rotation zone and each leader state as the table on the issue says", () => {
  expect((["Leading", "Improving", "Weakening", "Lagging", null] as const).map(zoneSignal)).toEqual(["positive", "caution", "caution", "negative", "unknown"]);
  expect((["trending", "near_ema21d", "extended", "below_sma50d", null] as const).map(leaderSignal)).toEqual([
    "positive", "positive", "caution", "negative", "unknown",
  ]);
});

it("says what each reading favors, and nothing for an unknown one", () => {
  expect(DIRECTION).toEqual({
    positive: "Favors new buys",
    caution: "Favors holding, and being selective",
    negative: "Favors selling or waiting",
    unknown: null,
  });
});
