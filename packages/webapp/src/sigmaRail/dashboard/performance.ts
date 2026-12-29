/**
 * Performance from a value per session (issue 1654): the same figures for an account, for a part
 * of an account and for a paper deployment. Returns have deposits and withdrawals taken out, so
 * money added is never read as a gain.
 */

export type ValuePoint = {
  date: string;
  /** The value at the session's close. */
  value: number;
  /** Deposits minus withdrawals on this session. */
  net_deposits: number;
  /** SPY's close on the same session; null when it is not stored. */
  spy_close: number | null;
};

export type Performance = {
  /** The latest value; null with no session. */
  value: number | null;
  /** The latest session's return. */
  today: number | null;
  since_start: number | null;
  /** SPY over the same sessions. */
  spy_since_start: number | null;
  /** The largest fall from a high, as a fraction at or below 0. */
  worst_drop: number | null;
  /** The return since the start per session, as growth of 1. */
  line: number[];
};

export function performanceOf(points: ValuePoint[]): Performance {
  if (points.length === 0) return { value: null, today: null, since_start: null, spy_since_start: null, worst_drop: null, line: [] };
  const line = [1];
  for (let i = 1; i < points.length; i += 1) {
    const before = points[i - 1].value;
    const grew = before > 0 ? (points[i].value - points[i].net_deposits) / before : 1;
    line.push(line[i - 1] * grew);
  }
  const last = points[points.length - 1];
  if (points.length < 2) return { value: last.value, today: null, since_start: null, spy_since_start: null, worst_drop: null, line };
  let high = line[0];
  let worst = 0;
  for (const level of line) {
    high = Math.max(high, level);
    worst = Math.min(worst, level / high - 1);
  }
  const spyStart = points[0].spy_close;
  const spyEnd = last.spy_close;
  return {
    value: last.value,
    today: line[line.length - 1] / line[line.length - 2] - 1,
    since_start: line[line.length - 1] - 1,
    spy_since_start: spyStart === null || spyEnd === null || !(spyStart > 0) ? null : spyEnd / spyStart - 1,
    worst_drop: worst,
    line,
  };
}

/** How many alerts need a person; null when the alerts are not known. */
export function alertsNeedingWords(count: number | null): string {
  if (count === null) return "unknown";
  if (count === 0) return "None";
  return count === 1 ? "1 needs you" : `${count} need you`;
}
