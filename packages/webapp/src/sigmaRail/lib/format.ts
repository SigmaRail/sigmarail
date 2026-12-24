// Keep this module import-free: a test loads it alone in a child Node with another time zone
// (format.test.ts, "never moves a market session date"), where no other module resolves.
/**
 * The one place Studio turns a value into text (#1003): dates, percents, money, counts and
 * durations, by the Product designer's rules on #1003. The backend serves values (rates as
 * fractions, ISO dates); how a value is written is Studio's, and only here.
 *
 * - One minus sign (U+2212) and one missing mark ("—"). A value that rounds to zero has no sign.
 * - Thousands separators always; `tabular-nums` is the table's job, not the text's.
 * - Dates read "10 Dec 2026", and "10 Dec 2026, 14:49" with a time, on a 24-hour clock.
 */

export const MISSING = "—";
const MINUS = "−";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** How a number shows its sign: "auto" marks negatives only, "always" marks both, "none" neither. */
export type Sign = "auto" | "always" | "none";
export type NumberOptions = { digits?: number; sign?: Sign };

function finite(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** The digits of |value| with thousands separators, and the sign it carries once rounded. */
function parts(value: number, digits: number): { body: string; sign: -1 | 0 | 1 } {
  const body = Math.abs(value).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const rounded = Number(Math.abs(value).toFixed(digits));
  return { body, sign: rounded === 0 ? 0 : value < 0 ? -1 : 1 };
}

function signText(sign: -1 | 0 | 1, rule: Sign): string {
  if (rule === "none" || sign === 0) return "";
  if (sign < 0) return MINUS;
  return rule === "always" ? "+" : "";
}

/** A number: "12,380", "1.42", "−2.81". Default: whole, negatives marked. */
export function formatNumber(value: number | null | undefined, { digits = 0, sign = "auto" }: NumberOptions = {}): string {
  if (!finite(value)) return MISSING;
  const p = parts(value, digits);
  return `${signText(p.sign, sign)}${p.body}`;
}

/** A fraction as a percent: 0.157 → "15.7%". Default: 1 decimal, negatives marked. */
export function formatPercent(fraction: number | null | undefined, { digits = 1, sign = "auto" }: NumberOptions = {}): string {
  if (!finite(fraction)) return MISSING;
  return `${formatNumber(fraction * 100, { digits, sign })}%`;
}

/** A difference of two rates in percentage points, always signed: −0.0512 → "−5.1 pts". */
export function formatPoints(fraction: number | null | undefined, { digits = 1 }: { digits?: number } = {}): string {
  if (!finite(fraction)) return MISSING;
  return `${formatNumber(fraction * 100, { digits, sign: "always" })} pts`;
}

/** Dollars, the sign before the $: "$6,842", "+$1,378", "−$52". Default: no cents. */
export function formatMoney(value: number | null | undefined, { digits = 0, sign = "auto" }: NumberOptions = {}): string {
  if (!finite(value)) return MISSING;
  const p = parts(value, digits);
  return `${signText(p.sign, sign)}$${p.body}`;
}

/** A count and its noun, singular only for exactly one: "1 day", "2 days", "3 matches". */
/**
 * Money in a short form for large sizes: "$5.03T", "$428.7B", "$312M"; under a million it is
 * written whole, "$750,000". Zero is a value ("$0"); only a missing value is "—".
 */
export function formatCompactMoney(value: number | null | undefined): string {
  if (!finite(value)) return MISSING;
  const size = Math.abs(value);
  // The unit is chosen after rounding: 999,500,000 is "$1B", never "$1,000M" (#1040 review).
  let unit = -1;
  if (Math.round(size) >= 1e6) unit = 0;
  while (unit >= 0 && unit < COMPACT_UNITS.length - 1 && size >= COMPACT_UNITS[unit + 1]!.at) unit += 1;
  while (unit >= 0 && unit < COMPACT_UNITS.length - 1 && roundTo(size / COMPACT_UNITS[unit]!.at, COMPACT_UNITS[unit]!.digits) >= 1000) unit += 1;
  if (unit < 0) return formatMoney(value);
  const { at, suffix, digits } = COMPACT_UNITS[unit]!;
  return `${formatMoney(value / at, { digits })}${suffix}`;
}

const COMPACT_UNITS = [
  { at: 1e6, suffix: "M", digits: 0 },
  { at: 1e9, suffix: "B", digits: 1 },
  { at: 1e12, suffix: "T", digits: 2 },
] as const;

/** Shares traded: "2.5M", "30k", "812". An average under one share keeps a digit ("0.4"), so only zero reads "0". */
export function formatVolume(shares: number | null | undefined): string {
  if (!finite(shares)) return MISSING;
  // The unit is chosen after rounding: 999,500 is "1.0M", never "1000k".
  if (Math.round(shares / 1e3) >= 1000) return `${formatNumber(shares / 1e6, { digits: 1 })}M`;
  if (Math.round(shares) >= 1000) return `${formatNumber(shares / 1e3)}k`;
  if (shares > 0 && Math.round(shares) === 0) return shares.toLocaleString("en-US", { maximumSignificantDigits: 1 });
  return formatNumber(shares);
}

const roundTo = (n: number, digits: number) => Math.round(n * 10 ** digits) / 10 ** digits;

export function plural(n: number, singular: string, pluralForm = `${singular}s`): string {
  const count = formatNumber(n, { digits: Number.isInteger(n) ? 0 : 1 });
  return `${count} ${n === 1 ? singular : pluralForm}`;
}

const SESSION_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** A value as a Date: a bare "YYYY-MM-DD" is that calendar day, never shifted by time zone. */
function toDate(value: Date | string | number | null | undefined): Date | null {
  if (value == null || value === "") return null;
  if (typeof value === "string") {
    const day = SESSION_DATE.exec(value.trim());
    if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
  }
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

const two = (n: number) => String(n).padStart(2, "0");

/**
 * A date: "10 Dec 2026". A market session date ("2026-12-10") is a calendar day and reads the
 * same in every time zone; an instant reads as its day in the viewer's zone.
 */
export function formatDate(value: Date | string | number | null | undefined): string {
  const date = toDate(value);
  if (!date) return MISSING;
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

/**
 * A chart axis tick: a short form, chosen by how long the axis runs so ticks don't repeat. Up to
 * about four months a tick is a day ("2 Sep"); longer, a month and year ("Dec 2026"), never a
 * two-digit year that reads as a day.
 * Only axis ticks use these short forms; labels, rows and sentences use formatDate.
 */
export function formatAxisDate(value: Date | string | number | null | undefined, spanDays: number): string {
  const date = toDate(value);
  if (!date) return "";
  if (spanDays <= AXIS_DAY_SPAN) return `${date.getDate()} ${MONTHS[date.getMonth()]}`;
  return `${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

/** Axes up to this many days long tick by day. */
export const AXIS_DAY_SPAN = 124;

/** The days an axis runs, from its first and last values; 0 when either is missing. */
export function axisSpanDays(
  first: Date | string | number | null | undefined,
  last: Date | string | number | null | undefined,
): number {
  const a = toDate(first);
  const b = toDate(last);
  return a && b ? Math.round(Math.abs(b.getTime() - a.getTime()) / 86_400_000) : 0; // whole days, across clock changes
}

/**
 * A date with a time, in the viewer's time zone on a 24-hour clock: "10 Dec 2026, 14:49".
 * A string with no zone is read as local time; a caller holding a UTC time with no zone
 * makes it a Date first.
 */
export function formatDateTime(value: Date | string | number | null | undefined): string {
  const date = toDate(value);
  if (!date) return MISSING;
  return `${formatDate(date)}, ${two(date.getHours())}:${two(date.getMinutes())}`;
}

/** A span of dates: "4 Dec 2025 → 4 Dec 2026". */
export function formatDateRange(
  start: Date | string | number | null | undefined,
  end: Date | string | number | null | undefined,
): string {
  const has = (v: unknown) => v !== null && v !== undefined && v !== "";
  if (has(start) && !has(end)) return `from ${formatDate(start)}`;
  if (!has(start) && has(end)) return `to ${formatDate(end)}`;
  return `${formatDate(start)} → ${formatDate(end)}`;
}

/** A count to one decimal at most, with its noun: 3.84 → "3.8 days", 1.04 → "1 day". */
function oneDecimal(n: number, noun: string): string {
  return plural(Math.round(n * 10) / 10, noun);
}

/**
 * A duration, one decimal at most and singular when 1: days as a number ("3.8 days"), or
 * seconds for a short span ("45 s", "12 min", "5.5 hours").
 */
export function formatDuration(value: number | { seconds: number } | null | undefined): string {
  if (value == null) return MISSING;
  if (typeof value === "number") return finite(value) ? oneDecimal(value, "day") : MISSING;
  const seconds = value.seconds;
  if (!finite(seconds)) return MISSING;
  // Each unit is chosen after rounding: 59.6 s is "1 min", 3,570 s "1 hour", never "60 min".
  if (Math.round(seconds) < 60) return `${formatNumber(seconds)} s`;
  if (Math.round(seconds / 60) < 60) return `${formatNumber(seconds / 60)} min`;
  if (roundTo(seconds / 3600, 1) < 24) return oneDecimal(seconds / 3600, "hour");
  return oneDecimal(seconds / 86400, "day");
}

const LEAN_SPAN = /^(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2}(?:\.\d+)?)$/;

/** LEAN's duration string, "days.hours:minutes:seconds" ("3.19:46:36"), as seconds; else null. */
export function parseLeanDuration(text: string | null | undefined): number | null {
  const match = LEAN_SPAN.exec(String(text ?? "").trim());
  if (!match) return null;
  const [, days, hours, minutes, seconds] = match;
  return Number(days ?? 0) * 86400 + Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds);
}
