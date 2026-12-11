/**
 * The decision timeline the strategy-authoring read serves for each `schedule.decide` value
 * (ADR 0101, #944): one decision session, step by step, per stage, with every way paper differs
 * from the backtest and the records that allow it. Studio draws it and writes none of it (0101,
 * "Rejected": Studio text would drift from the records).
 */

export type TimelineCite = { record: string; rule?: string | null };

export type TimelineEntry = {
  text: string;
  cites?: TimelineCite[];
  time?: string | null;
  /** Ids into the timeline's `differences`: how this stage's entry differs from the backtest's. */
  differences?: string[];
};

/** A stage that isn't built yet (live today, 0101 rule 5). */
export type TimelineUnavailable = { available: false; text: string; cites?: TimelineCite[] };

export type TimelineStageEntry = TimelineEntry | TimelineUnavailable;

export type TimelineMeasurement = {
  label: string;
  text: string;
  source?: string;
  cites?: TimelineCite[];
};

export type TimelineOrderRow = {
  order: string;
  backtest: TimelineStageEntry;
  paper: TimelineStageEntry;
  live: TimelineStageEntry;
};

export type TimelineStep = {
  id: string;
  title: string;
  backtest: TimelineStageEntry;
  paper: TimelineStageEntry;
  live: TimelineStageEntry;
  /** The decision step: the slots in the order they run. */
  slots?: string[];
  /** The fills step: one row per order type. */
  orders?: TimelineOrderRow[];
  /** The at_close data step: the #816 measurement of the stand-in (0101 rule 4). */
  measurement?: TimelineMeasurement;
};

export type TimelineDifference = {
  id: string;
  kind: string;
  step: string;
  text: string;
  cites?: TimelineCite[];
};

export type DecisionTimeline = {
  decide: string;
  title: string;
  session: string;
  stages: string[];
  steps: TimelineStep[];
  differences: TimelineDifference[];
  records?: string[];
  /** Whether paper runs this timing today, and why not when it doesn't. */
  paper?: { available: boolean; text: string; cites?: TimelineCite[] };
};

export type TimelineStage = "backtest" | "paper" | "live";

export function isUnavailable(entry: TimelineStageEntry | undefined): entry is TimelineUnavailable {
  return !!entry && (entry as TimelineUnavailable).available === false;
}

/** The served timeline for a decide value, or null from an older server or an unknown value. */
export function timelineFor(
  timelines: Record<string, DecisionTimeline> | null | undefined,
  decide: string | null | undefined,
): DecisionTimeline | null {
  if (!timelines || !decide) return null;
  return timelines[decide] ?? null;
}
