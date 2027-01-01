/** The sentences at the top of each Market tab (issue 1654), from stored figures. An unknown figure is said, never filled in. */

import type { Average, GroupDay, IndexDay, LeaderDay } from "../api/marketData";
import { formatNumber, formatPercent } from "../lib/format";
import { joinWords } from "../lib/joinWords";
import { shareSignal } from "./signals";
import { nearLine, positionAt, zoneAt, type RotationItem, type Zone } from "./rotation";

/** Sessions in a week, in two weeks and in a month, for every "ago" on the page. Each is a column of the Breadth table. */
export const WEEK = 5;
export const TWO_WEEKS = 10;
export const MONTH = 20;

/** Rows come oldest first, one a session: the one `sessions` before the last, or undefined. */
export const ago = <T>(rows: T[], sessions: number): T | undefined => rows[rows.length - 1 - sessions];

export const AVERAGE_WORDS: Record<Average, string> = { ema21d: "21-day", sma50d: "50-day", sma200d: "200-day" };

/** A share to one decimal, or "unknown"; to more when one would round it across a threshold it is read against. */
export function share(fraction: number | null | undefined): string {
  if (fraction == null) return "unknown";
  const reading = shareSignal(fraction);
  const digits = [1, 2, 3].find((d) => shareSignal(Number((fraction * 100).toFixed(d)) / 100) === reading) ?? 4;
  return formatPercent(fraction, { digits });
}

/** The change between two shares in whole points, as the percents shown in the Breadth table differ; null with either unknown. */
export const pointsChange = (now: number | null, before: number | null): number | null =>
  now === null || before === null ? null : Math.round(now * 100) - Math.round(before * 100);

/** A signed figure already in percent, such as rotation strength. */
export const signed = (value: number | null | undefined, digits = 1): string => formatNumber(value, { digits, sign: "always" });

/** How far a close is from an average, as a fraction of it; null with either unknown. */
export function fromAverage(day: IndexDay | undefined, average: Average): number | null {
  const close = day?.close;
  const level = day?.[average];
  return close != null && level ? close / level - 1 : null;
}

const side = (distance: number) => (distance > 0 ? "above" : distance < 0 ? "below" : "at");

/** A change between two shares as they are shown. */
function changeWords(now: number, before: number): string {
  if (share(now) === share(before)) return "the same as a month ago";
  return `${now < before ? "down" : "up"} from ${share(before)} a month ago`;
}

export function overviewLead(sp500: IndexDay | undefined, now: number | null | undefined, monthAgo: number | null | undefined): string {
  const from21 = fromAverage(sp500, "ema21d");
  const from50 = fromAverage(sp500, "sma50d");
  const index =
    from21 === null || from50 === null
      ? "Where the S&P 500 stands against its averages is unknown"
      : `The S&P 500 is ${side(from21)} its 21-day average and ${side(from50)} its 50-day`;
  if (now == null) return `${index}, and the share of stocks above their own 50-day is unknown.`;
  const since = monthAgo == null ? "" : `, ${changeWords(now, monthAgo)}`;
  return `${index}, while ${share(now)} of stocks are above their own 50-day${since}.`;
}

/** The sectors where more stocks are above their 50-day average than a month ago, and the three largest falls. */
export function sectorChangeWords(sectors: Array<{ name: string; now: number | null; before: number | null }>): string {
  const changes = sectors
    .flatMap(({ name, now, before }) => {
      const points = pointsChange(now, before);
      return points === null ? [] : [{ name, points }];
    })
    .sort((a, b) => b.points - a.points);
  if (!changes.length) return "How the sectors changed over a month is unknown.";
  const up = changes.filter((c) => c.points > 0);
  const falls = changes.filter((c) => c.points < 0).slice(-3).reverse();
  const rose = `More stocks are above their 50-day average than a month ago in ${up.length} of ${changes.length} sectors${up.length ? `: ${joinWords(up.map((c) => c.name))}` : ""}.`;
  return falls.length ? `${rose} The largest falls are in ${joinWords(falls.map((c) => `${c.name} (${signed(c.points, 0)} points)`))}.` : rose;
}

export function breadthLead(groupName: string | null, average: Average, now: number | null | undefined, monthAgo: number | null | undefined): string {
  const stocks = groupName ? `${groupName} stocks` : "stocks";
  const line = `their ${AVERAGE_WORDS[average]} average`;
  if (now == null) return `The share of ${stocks} above ${line} is unknown.`;
  return `${share(now)} of ${stocks} are above ${line}${monthAgo == null ? "" : `, against ${share(monthAgo)} a month ago`}.`;
}

/** The items in a zone in the last week; one near a line says so. */
export function inZone(items: RotationItem[], zone: Zone, week: number): string[] {
  return items.filter((item) => zoneAt(item, week) === zone).map((item) => item.name + (nearLine(positionAt(item, week)) ? " (close to the line)" : ""));
}

/** How many items have a known zone in every one of the weeks. */
export const zonesKnown = (items: RotationItem[], ...weeks: number[]): number => items.filter((item) => weeks.every((week) => zoneAt(item, week) !== null)).length;

/** Where the sectors stand in one week; `weekTo` is its date in words when it isn't the latest. */
export function rotationLead(sectors: RotationItem[], week: number, weekTo?: string): string {
  const when = weekTo ? `Week to ${weekTo}: ` : "";
  const unknown = sectors.length - zonesKnown(sectors, week);
  if (unknown === sectors.length) return when ? `${when}which sectors are leading is unknown.` : "Which sectors are leading is unknown.";
  const leading = inZone(sectors, "Leading", week);
  const improving = inZone(sectors, "Improving", week);
  return `${when}${joinWords(leading) || "No sector"} ${leading.length > 1 ? "are" : "is"} leading. ${joinWords(improving) || "None"} ${improving.length > 1 ? "are" : "is"} behind the market but stronger than two weeks ${when ? "earlier" : "ago"}.${unknown ? ` Unknown for ${unknown} of ${sectors.length} sectors.` : ""}`;
}

export function leadersLead(now: LeaderDay | undefined, twoWeeksAgo: LeaderDay | undefined): string {
  if (now?.leadersBefore === 0) return "No stock led 20 sessions ago.";
  if (now?.held == null) return "How many of the leaders of 20 sessions ago are still above their 50-day average is unknown.";
  return `${share(now.held)} of the leaders of 20 sessions ago are still above their 50-day average${twoWeeksAgo?.held == null ? "" : `, against ${share(twoWeeksAgo.held)} two weeks ago`}.`;
}

/** New 52-week highs less new lows; null with either unknown. */
export const highsLessLows = (day: GroupDay | undefined): number | null => (day?.newHighs == null || day.newLows == null ? null : day.newHighs - day.newLows);

/** The first of these sessions whose leaders aren't known, or null; a list read for it would be empty without meaning that none led. */
export const leadersUnknownOn = (days: LeaderDay[], sessions: string[]): string | null =>
  sessions.find((session) => days.find((day) => day.date === session)?.leaders == null) ?? null;

/** Who joined and who left between two lists of leaders. */
export function leaderChanges(now: string[], before: string[]): { joined: Set<string>; left: number } {
  const held = new Set(before);
  const current = new Set(now);
  return { joined: new Set(now.filter((id) => !held.has(id))), left: before.filter((id) => !current.has(id)).length };
}

/** The sessions the Breadth table shows, oldest first: this one and every fifth back to fifty. */
export const HEAT_STEPS = [50, 45, 40, 35, 30, 25, 20, 15, 10, 5, 0] as const;

/** The stored sessions the page compares sectors on: the table's, one of them a month back. */
export function comparedSessions(days: Array<{ date: string }>): string[] {
  return HEAT_STEPS.flatMap((back) => ago(days, back)?.date ?? []);
}
