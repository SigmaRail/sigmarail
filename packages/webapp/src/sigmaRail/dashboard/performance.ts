/**
 * Performance from a value per session (issue 1654): the same figures for an account, for a part
 * of an account and for a paper deployment. Returns have deposits and withdrawals taken out, so
 * money added is never read as a gain.
 */

export type ValuePoint = {
  date: string;
  /** The value at the session's close. */
  value: number;
  /** Deposits minus withdrawals since the session before; null when they are not known. */
  net_deposits: number | null;
  /** SPY's close on the same session; null when it is not stored. */
  spy_close: number | null;
};

export type Performance = {
  /** The latest value; null with no session. */
  value: number | null;
  /** The latest session's return; null when that session's deposits are not known or it starts from a value of 0 or below. */
  today: number | null;
  /** Null when any session's return is not known: a deposit is never read as a gain, and no return is made up across a value of 0 or below. */
  since_start: number | null;
  /** SPY over the same sessions. */
  spy_since_start: number | null;
  /** The largest fall from a high, as a fraction at or below 0. */
  worst_drop: number | null;
  /** The return since the start per session, as growth of 1; empty when any session's return is not known, so nothing is drawn across it. */
  line: number[];
};

export function performanceOf(points: ValuePoint[]): Performance {
  if (points.length === 0) return { value: null, today: null, since_start: null, spy_since_start: null, worst_drop: null, line: [] };
  // Each session's growth over the one before; null where its deposits are not known, and where
  // the value it starts from is 0 or below (borrowing), which no return can be worked out from.
  const steps: Array<number | null> = [];
  for (let i = 1; i < points.length; i += 1) {
    const before = points[i - 1].value;
    const flows = points[i].net_deposits;
    steps.push(flows === null || !(before > 0) ? null : (points[i].value - flows) / before);
  }
  const known = steps.every((step) => step !== null);
  const line = known ? (steps as number[]).reduce((levels, step) => [...levels, levels[levels.length - 1] * step], [1]) : [];
  const last = points[points.length - 1];
  if (points.length < 2) return { value: last.value, today: null, since_start: null, spy_since_start: null, worst_drop: null, line };
  let high = 1;
  let worst = 0;
  for (const level of line) {
    high = Math.max(high, level);
    worst = Math.min(worst, level / high - 1);
  }
  const spyStart = points[0].spy_close;
  const spyEnd = last.spy_close;
  const lastStep = steps[steps.length - 1];
  return {
    value: last.value,
    today: lastStep === null ? null : lastStep - 1,
    since_start: known ? line[line.length - 1] - 1 : null,
    spy_since_start: spyStart === null || spyEnd === null || !(spyStart > 0) ? null : spyEnd / spyStart - 1,
    worst_drop: known ? worst : null,
    line,
  };
}

/** How many alerts need a person; null when the alerts are not known. */
export function alertsNeedingWords(count: number | null): string {
  if (count === null) return "unknown";
  if (count === 0) return "None";
  return count === 1 ? "1 needs you" : `${count} need you`;
}
