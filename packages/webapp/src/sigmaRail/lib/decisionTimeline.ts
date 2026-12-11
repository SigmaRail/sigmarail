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
  /** A plain first sentence, where the Spec serves one; `text` is then the detail. */
  summary?: string;
  text: string;
  cites?: TimelineCite[];
  /** How a held sale can end: codes for traces, and each code's served words. */
  outcomes?: string[];
  outcome_words?: Record<string, string>;
};

export type DecisionTimeline = {
  decide: string;
  title: string;
  session: string;
  stages: string[];
  steps: TimelineStep[];
  differences: TimelineDifference[];
  records?: string[];
  /** What D means, and what it means for this timing (`timings[decide]`); absent from older servers. */
  definitions?: { session: string; timings?: Record<string, string>; cites?: TimelineCite[] };
  /** Whether paper runs this timing today, and why not when it doesn't. */
  paper?: { available: boolean; text: string; cites?: TimelineCite[] };
};

export type TimelineStage = "backtest" | "paper" | "live";

export function isUnavailable(entry: TimelineStageEntry | undefined): entry is TimelineUnavailable {
  return !!entry && (entry as TimelineUnavailable).available === false;
}

/**
 * An order row's heading from the order action's served titles (ADR 0082), e.g. "Limit order, for
 * the day"; the row's own `type:session` token when a title isn't served.
 */
export function orderRowTitle(order: string, authoring: { actions?: { type: string; fields: { name: string; value_text?: { value: string; title?: string }[] }[] }[] } | null | undefined): string {
  const [type, session] = order.split(":");
  const fields = authoring?.actions?.find((a) => a.type === "order")?.fields ?? [];
  const title = (name: string, value: string | undefined) =>
    fields.find((f) => f.name === name)?.value_text?.find((t) => t.value === value)?.title;
  const typeTitle = title("order_type", type);
  const sessionTitle = title("session", session);
  if (!typeTitle || !sessionTitle) return order.replace(":", " · ");
  return `${typeTitle} order, ${sessionTitle.charAt(0).toLowerCase()}${sessionTitle.slice(1)}`;
}

/** The served timeline for a decide value, or null from an older server or an unknown value. */
export function timelineFor(
  timelines: Record<string, DecisionTimeline> | null | undefined,
  decide: string | null | undefined,
): DecisionTimeline | null {
  if (!timelines || !decide) return null;
  return timelines[decide] ?? null;
}
