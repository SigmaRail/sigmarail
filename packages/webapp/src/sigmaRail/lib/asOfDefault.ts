import { formatDate } from "./format";

/**
 * The date Screens and the chart page open on when the address names none (#579): the latest
 * loaded session from the as-of range (newest first), not the calendar day, which may have no
 * session yet. `null` while the range is loading. Once the range has settled with no date (it
 * failed, or is empty), today.
 */
export function defaultAsOfDate(
  datesDesc: readonly string[],
  rangeSettled: boolean,
  today: string,
): string | null {
  if (datesDesc.length > 0) return datesDesc[0]!;
  return rangeSettled ? today : null;
}

/** Says which date is shown when the latest loaded session is not today; otherwise null. */
export function asOfDefaultNote(asOf: string, latestLoaded: string | null, today: string): string | null {
  if (!latestLoaded || asOf !== latestLoaded || latestLoaded === today) return null;
  return `Showing ${formatDate(latestLoaded)}, the latest loaded session. ${formatDate(today)} has no data loaded yet.`;
}
