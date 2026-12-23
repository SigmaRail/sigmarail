import { execFileSync } from "node:child_process";
import path from "node:path";
import {
  axisSpanDays,
  formatAxisDate,
  formatCompactMoney,
  formatDate,
  formatDateRange,
  formatDateTime,
  formatDuration,
  formatMoney,
  formatNumber,
  formatPercent,
  formatPoints,
  formatVolume,
  MISSING,
  parseLeanDuration,
  plural,
} from "./format";

// #1003: one helper writes every date, percent, money amount and duration in Studio,
// by the Product designer's rules on #1003.

describe("missing values", () => {
  it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY])("%p reads as the one missing mark", (value) => {
    expect(formatNumber(value)).toBe(MISSING);
    expect(formatPercent(value)).toBe(MISSING);
    expect(formatPoints(value)).toBe(MISSING);
    expect(formatMoney(value)).toBe(MISSING);
    expect(formatDuration(value)).toBe(MISSING);
  });

  it("is an em dash", () => {
    expect(MISSING).toBe("—");
  });
});

describe("formatNumber", () => {
  it("writes counts with thousands separators", () => {
    expect(formatNumber(999)).toBe("999");
    expect(formatNumber(1000)).toBe("1,000");
    expect(formatNumber(12380)).toBe("12,380");
    expect(formatNumber(1_000_000)).toBe("1,000,000");
  });

  it("keeps the decimals it is asked for", () => {
    expect(formatNumber(1.4249, { digits: 2 })).toBe("1.42");
    expect(formatNumber(0.5, { digits: 2 })).toBe("0.50");
    expect(formatNumber(12345.67, { digits: 1 })).toBe("12,345.7");
  });

  it("writes a negative with the true minus sign", () => {
    expect(formatNumber(-2.814, { digits: 2 })).toBe("−2.81");
    expect(formatNumber(-1500)).toBe("−1,500");
  });

  it("never writes a minus or plus on a value that rounds to zero", () => {
    expect(formatNumber(-0.001, { digits: 2 })).toBe("0.00");
    expect(formatNumber(0.001, { digits: 2, sign: "always" })).toBe("0.00");
    expect(formatNumber(0, { sign: "always" })).toBe("0");
  });

  it("signs a positive only when asked", () => {
    expect(formatNumber(1.2, { digits: 1, sign: "always" })).toBe("+1.2");
    expect(formatNumber(-1.2, { digits: 1, sign: "none" })).toBe("1.2");
  });
});

describe("formatPercent", () => {
  it("writes a fraction as a percent with 1 decimal by default", () => {
    expect(formatPercent(0.157)).toBe("15.7%");
    expect(formatPercent(-0.1571)).toBe("−15.7%");
  });

  it("follows the sign rule: always, auto and none", () => {
    expect(formatPercent(0.155, { sign: "always" })).toBe("+15.5%");
    expect(formatPercent(-0.162, { sign: "always" })).toBe("−16.2%");
    expect(formatPercent(0, { sign: "always" })).toBe("0.0%");
    expect(formatPercent(-0.1571, { sign: "none" })).toBe("15.7%");
  });

  it("keeps the decimals it is asked for", () => {
    expect(formatPercent(0.4712, { digits: 0 })).toBe("47%");
    expect(formatPercent(0.0050158, { digits: 2, sign: "always" })).toBe("+0.50%");
  });

  it("puts thousands separators in a large percent", () => {
    expect(formatPercent(12.345)).toBe("1,234.5%");
  });
});

describe("formatPoints", () => {
  it("writes a difference of two rates in percentage points, signed", () => {
    expect(formatPoints(-0.0512)).toBe("−5.1 pts");
    expect(formatPoints(0.1)).toBe("+10.0 pts");
    expect(formatPoints(0)).toBe("0.0 pts");
  });
});

describe("formatMoney", () => {
  it("writes account money with no cents and thousands separators", () => {
    expect(formatMoney(100000)).toBe("$100,000");
    expect(formatMoney(131234.56)).toBe("$131,235");
    expect(formatMoney(999)).toBe("$999");
  });

  it("puts the sign before the dollar sign", () => {
    expect(formatMoney(1378, { sign: "always" })).toBe("+$1,378");
    expect(formatMoney(-52)).toBe("−$52");
    expect(formatMoney(-6842.4, { sign: "always" })).toBe("−$6,842");
  });

  it("keeps cents on prices and costs", () => {
    expect(formatMoney(60.549, { digits: 2 })).toBe("$60.55");
    expect(formatMoney(1462.6, { digits: 2 })).toBe("$1,462.60");
  });
});

describe("formatDate", () => {
  it("writes a date as day, short month and year", () => {
    expect(formatDate("2026-12-10")).toBe("10 Dec 2026");
    expect(formatDate("2026-01-04")).toBe("4 Jan 2026");
  });

  it("never moves a market session date by the viewer's time zone", () => {
    // A bare session date is a calendar day, not an instant: it reads the same in every zone. CI
    // runs in UTC, where a parse as a UTC instant would pass too, so this runs the helpers in a
    // zone behind UTC, where that parse is the evening before (#1040 review). A jest worker can't
    // change its own zone, so a child Node loads this file's module with TZ set.
    const script = `import(${JSON.stringify(path.join(__dirname, "format.ts"))}).then((m) => console.log(JSON.stringify([
      new Date("2026-12-01").getDate(),
      m.formatDate("2026-12-01"),
      m.formatDate("2026-12-31"),
      m.formatAxisDate("2026-01-01", 30),
    ])))`;
    const out = execFileSync(process.execPath, ["--experimental-strip-types", "--no-warnings", "-e", script], {
      env: { ...process.env, TZ: "America/Los_Angeles" },
      encoding: "utf8",
    });
    // The first value shows the trap is live in that zone: a UTC parse lands on 30 November.
    expect(JSON.parse(out)).toEqual([30, "1 Dec 2026", "31 Dec 2026", "1 Jan"]);
  });

  it("writes a Date as its day in the viewer's time zone", () => {
    expect(formatDate(new Date(2026, 11, 10, 23, 59))).toBe("10 Dec 2026");
  });

  it("reads a date-time string with no zone as the viewer's local time", () => {
    expect(formatDate("2026-12-10T14:49:00")).toBe("10 Dec 2026");
  });

  it("gives the missing mark for nothing or nonsense", () => {
    expect(formatDate(null)).toBe(MISSING);
    expect(formatDate("")).toBe(MISSING);
    expect(formatDate("not a date")).toBe(MISSING);
  });
});

describe("formatDateTime", () => {
  it("writes a date and a time on a 24-hour clock in the viewer's time zone", () => {
    expect(formatDateTime(new Date(2026, 11, 10, 14, 49))).toBe("10 Dec 2026, 14:49");
    expect(formatDateTime(new Date(2026, 0, 4, 9, 5))).toBe("4 Jan 2026, 09:05");
  });

  it("takes an epoch time in milliseconds", () => {
    const at = new Date(2026, 11, 10, 0, 0).getTime();
    expect(formatDateTime(at)).toBe("10 Dec 2026, 00:00");
  });

  it("gives the missing mark for nothing or nonsense", () => {
    expect(formatDateTime(undefined)).toBe(MISSING);
    expect(formatDateTime("yesterday")).toBe(MISSING);
  });
});

describe("formatDateRange", () => {
  it("joins two dates with an arrow", () => {
    expect(formatDateRange("2025-12-04", "2026-12-04")).toBe("4 Dec 2025 → 4 Dec 2026");
  });

  it("says from or to when only one end is known, as the designer asked on #1003", () => {
    expect(formatDateRange("2026-09-01", null)).toBe("from 1 Sep 2026");
    expect(formatDateRange("", "2026-11-30")).toBe("to 30 Nov 2026");
  });
});

describe("plural", () => {
  it("is singular only for exactly one", () => {
    expect(plural(1, "day")).toBe("1 day");
    expect(plural(2, "day")).toBe("2 days");
    expect(plural(0, "day")).toBe("0 days");
    expect(plural(1.5, "day")).toBe("1.5 days");
  });

  it("takes an irregular plural", () => {
    expect(plural(1, "match", "matches")).toBe("1 match");
    expect(plural(3, "match", "matches")).toBe("3 matches");
  });

  it("puts thousands separators in the count", () => {
    expect(plural(12380, "stock")).toBe("12,380 stocks");
  });
});

describe("formatDuration", () => {
  it("writes days with one decimal at most, singular when 1", () => {
    expect(formatDuration(1)).toBe("1 day");
    expect(formatDuration(3.84)).toBe("3.8 days");
    expect(formatDuration(2)).toBe("2 days");
    expect(formatDuration(1.04)).toBe("1 day");
  });

  it("writes seconds, minutes and hours for a short span", () => {
    expect(formatDuration({ seconds: 45 })).toBe("45 s");
    expect(formatDuration({ seconds: 720 })).toBe("12 min");
    expect(formatDuration({ seconds: 3600 })).toBe("1 hour");
    expect(formatDuration({ seconds: 5 * 3600 + 1800 })).toBe("5.5 hours");
    expect(formatDuration({ seconds: 3 * 86400 + 19 * 3600 })).toBe("3.8 days");
  });
});

describe("parseLeanDuration", () => {
  it("reads LEAN's day.hours:minutes:seconds string as seconds", () => {
    expect(parseLeanDuration("3.19:46:36")).toBe(3 * 86400 + 19 * 3600 + 46 * 60 + 36);
    expect(parseLeanDuration("19:46:36")).toBe(19 * 3600 + 46 * 60 + 36);
    expect(parseLeanDuration("1.00:00:00.5000000")).toBe(86400.5);
  });

  it("gives null for anything else", () => {
    expect(parseLeanDuration("3 days")).toBeNull();
    expect(parseLeanDuration(null)).toBeNull();
    expect(parseLeanDuration("")).toBeNull();
  });
});

describe("chart axis ticks (#1003 step 7)", () => {
  it("ticks by day on a short axis and by month and year on a long one", () => {
    expect(formatAxisDate("2026-09-02", 90)).toBe("2 Sep");
    expect(formatAxisDate("2026-12-10", 400)).toBe("Dec 2026");
    expect(formatAxisDate("2005-01-03", 7000)).toBe("Jan 2005");
    expect(formatAxisDate(null, 90)).toBe("");
  });

  it("measures an axis's span in days", () => {
    expect(axisSpanDays("2026-09-01", "2026-11-30")).toBe(90);
    expect(axisSpanDays(null, "2026-11-30")).toBe(0);
  });
});

describe("formatCompactMoney (#1003 step 7)", () => {
  it("shortens large sizes, writes small ones whole, and keeps zero as a value", () => {
    expect(formatCompactMoney(5.0262458e12)).toBe("$5.03T");
    expect(formatCompactMoney(4.286978e11)).toBe("$428.7B");
    expect(formatCompactMoney(3.124e8)).toBe("$312M");
    expect(formatCompactMoney(750000)).toBe("$750,000");
    expect(formatCompactMoney(-2.5e9)).toBe("−$2.5B");
    expect(formatCompactMoney(0)).toBe("$0");
    expect(formatCompactMoney(null)).toBe("—");
  });
});

describe("formatVolume (#1344)", () => {
  it.each([
    [1_234_500_000, "1,234.5M"],
    [2_500_000, "2.5M"],
    [30_000, "30k"],
    [1_499, "1k"],
    [812.4, "812"],
    [0, "0"],
    [null, "—"],
  ])("%p shares reads %p", (shares, text) => expect(formatVolume(shares)).toBe(text));

  it("never reads a few shares as none", () => {
    expect(formatVolume(0.44)).toBe("0.4");
    expect(formatVolume(0.02)).toBe("0.02");
  });
});

describe("a unit is chosen after rounding, so a figure never reads as 1,000 of a smaller unit (#1040 review)", () => {
  it("moves money up a unit at the boundary", () => {
    expect(formatCompactMoney(999_999.4)).toBe("$999,999");
    expect(formatCompactMoney(999_999.6)).toBe("$1M");
    expect(formatCompactMoney(999_499_999)).toBe("$999M");
    expect(formatCompactMoney(999_500_000)).toBe("$1.0B");
    expect(formatCompactMoney(999_949_999_999)).toBe("$999.9B");
    expect(formatCompactMoney(999_950_000_000)).toBe("$1.00T");
    expect(formatCompactMoney(-999_500_000)).toBe("−$1.0B");
  });

  it("moves a volume up a unit at the boundary", () => {
    expect(formatVolume(999.4)).toBe("999");
    expect(formatVolume(999.6)).toBe("1k");
    expect(formatVolume(999_499)).toBe("999k");
    expect(formatVolume(999_500)).toBe("1.0M");
  });

  it("moves a duration up a unit at the boundary", () => {
    expect(formatDuration({ seconds: 59.4 })).toBe("59 s");
    expect(formatDuration({ seconds: 59.6 })).toBe("1 min");
    expect(formatDuration({ seconds: 3569 })).toBe("59 min");
    expect(formatDuration({ seconds: 3570 })).toBe("1 hour");
    expect(formatDuration({ seconds: 86219 })).toBe("23.9 hours");
    expect(formatDuration({ seconds: 86220 })).toBe("1 day");
  });
});
