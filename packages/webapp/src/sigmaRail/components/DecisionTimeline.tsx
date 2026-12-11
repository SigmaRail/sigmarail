import { useQuery } from "@tanstack/react-query";
import { fetchV3Authoring } from "../api/strategyV3";
import {
  isUnavailable,
  orderRowTitle,
  timelineFor,
  type DecisionTimeline,
  type TimelineCite,
  type TimelineDifference,
  type TimelineStage,
  type TimelineStageEntry,
} from "../lib/decisionTimeline";
import { Learnable } from "../learn/Learnable";
import type { V3Authoring } from "./strategyV3/v3Document";
import { RECORDS_INDEX, recordLabel } from "./RecordLink";

/*
 * The decision timeline (ADR 0101, #946): one decision session, step by step, for the backtest,
 * paper and live, drawn from the strategy-authoring read. Every time, rule and difference is the
 * served text with its records; Studio adds only the column names and the frame.
 */

const STAGE_TITLE: Record<TimelineStage, string> = { backtest: "Backtest", paper: "Paper", live: "Live" };
const STAGES: TimelineStage[] = ["backtest", "paper", "live"];

/** The served timeline for a decide value, from the authoring read every editor already loads. */
function useAuthoring(): V3Authoring | undefined {
  return useQuery({ queryKey: ["strategy-v3-authoring"], queryFn: fetchV3Authoring, staleTime: Infinity }).data;
}

function Cites({ cites }: { cites?: TimelineCite[] }) {
  if (!cites?.length) return null;
  return (
    <span className="text-[9.5px] text-ink-faint">
      {cites.map((cite, i) => (
        <span key={`${cite.record}-${cite.rule ?? ""}-${i}`}>
          {i ? ", " : ""}
          {recordLabel(cite.record, cite.rule)}
        </span>
      ))}
    </span>
  );
}

/** Where each step sits, so a difference explained at another step can point there. */
type StepIndex = Map<string, { number: number; title: string }>;

function Entry({
  stage,
  entry,
  stepId,
  differences,
  steps,
}: {
  stage: TimelineStage;
  entry: TimelineStageEntry;
  stepId: string;
  differences: Map<string, TimelineDifference>;
  steps: StepIndex;
}) {
  if (isUnavailable(entry)) {
    return (
      <div data-testid={`timeline-${stage}`} className="text-[11px] italic text-ink-muted">
        {entry.text}
      </div>
    );
  }
  const named = (entry.differences ?? []).map((id) => differences.get(id)).filter((d): d is TimelineDifference => !!d);
  return (
    <div data-testid={`timeline-${stage}`} className="min-w-0 space-y-1 text-[11px]">
      {entry.time ? <div className="font-semibold text-ink">{entry.time}</div> : null}
      <p className="text-ink">{entry.text}</p>
      <Cites cites={entry.cites} />
      {named.length ? (
        <ul className="space-y-1 border-l-2 border-amber-400 pl-2" aria-label="How paper differs from the backtest">
          {named.map((difference) => {
            // Each difference is told in full once, at its own step; elsewhere a line points there.
            const home = difference.step !== stepId ? steps.get(difference.step) : undefined;
            return home ? (
              <li key={difference.id} data-testid="timeline-difference-pointer" className="text-ink-muted">
                {/* "See also", not "Differs": the count in the closed line counts each difference once. */}
                <span className="font-semibold">See also: </span>
                step {home.number}, {home.title}.
              </li>
            ) : (
              <li key={difference.id} data-testid="timeline-difference" className="text-ink">
                <span className="font-semibold text-amber-700 dark:text-amber-300">Differs: </span>
                {difference.summary ? (
                  <>
                    {difference.summary}
                    <details className="mt-0.5">
                      <summary className="cursor-pointer text-ink-muted">In detail</summary>
                      <p className="mt-0.5">
                        {difference.text} <Cites cites={difference.cites} />
                      </p>
                      {/* The served words for each way it can end; the codes are for traces. */}
                      {difference.outcome_words ? (
                        <ul data-testid="timeline-outcomes" className="mt-0.5 list-disc pl-4">
                          {(difference.outcomes ?? Object.keys(difference.outcome_words)).map((code) =>
                            difference.outcome_words?.[code] ? <li key={code}>{difference.outcome_words[code]}</li> : null,
                          )}
                        </ul>
                      ) : null}
                    </details>
                  </>
                ) : (
                  <>
                    {difference.text} <Cites cites={difference.cites} />
                  </>
                )}
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

function StageRow({
  label,
  entries,
  stepId,
  differences,
  steps,
}: {
  label?: string;
  entries: Record<TimelineStage, TimelineStageEntry>;
  stepId: string;
  differences: Map<string, TimelineDifference>;
  steps: StepIndex;
}) {
  return (
    <div className="space-y-1">
      {label ? <div className="text-[11px] font-semibold text-ink">{label}</div> : null}
      <div className="grid gap-2 sm:grid-cols-[1fr_1fr_8rem]">
        {STAGES.map((stage) => (
          <div key={stage} className="min-w-0 rounded border border-line/70 px-2 py-1.5">
            {/* The column names repeat in each cell on a phone, where the columns stack. */}
            <div className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-ink-muted sm:hidden">{STAGE_TITLE[stage]}</div>
            <Entry stage={stage} entry={entries[stage]} stepId={stepId} differences={differences} steps={steps} />
          </div>
        ))}
      </div>
    </div>
  );
}

/** One decide value's timeline; collapsed to its one-line summary unless `defaultOpen`. */
export function DecisionTimelineView({
  timeline,
  authoring,
  defaultOpen = false,
}: {
  timeline: DecisionTimeline;
  /** For the order rows' served titles; without it a row shows its `type:session` token. */
  authoring?: V3Authoring;
  defaultOpen?: boolean;
}) {
  const differences = new Map(timeline.differences.map((d) => [d.id, d]));
  const steps: StepIndex = new Map(timeline.steps.map((s, i) => [s.id, { number: i + 1, title: s.title }]));
  const paper = timeline.paper;
  return (
    <details
      data-testid="decision-timeline"
      open={defaultOpen}
      className="rounded border border-line bg-surface px-3 py-2 text-[12px]"
    >
      <summary className="cursor-pointer select-none font-semibold text-ink">
        Decision timeline: {timeline.title}
        <span className="ml-2 font-normal text-ink-muted">
          one decision session (
          <Learnable topic="glossary:decision_session">
            <span className="underline decoration-dotted">{timeline.session}</span>
          </Learnable>
          ) in a backtest, on paper and live · {timeline.differences.length}{" "}
          {timeline.differences.length === 1 ? "way paper differs" : "ways paper differs"}
        </span>
      </summary>
      <div className="mt-2 space-y-3">
        {paper && !paper.available ? (
          <p data-testid="timeline-paper-unavailable" className="rounded border border-amber-300 bg-amber-50 px-2 py-1.5 text-[11px] text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            {paper.text} <Cites cites={paper.cites} />
          </p>
        ) : null}
        {timeline.definitions ? (
          <div data-testid="timeline-definitions" className="text-[11px] text-ink">
            <p>{timeline.definitions.session}</p>
            {timeline.definitions.timings?.[timeline.decide] ? <p>{timeline.definitions.timings[timeline.decide]}</p> : null}
            <Cites cites={timeline.definitions.cites} />
          </div>
        ) : null}
        {/* Cites are plain text: the index is the one place they resolve, so it is linked once (#946 review). */}
        <p className="text-[10px] text-ink-muted">
          Each line cites the design records it comes from.{" "}
          <a href={RECORDS_INDEX} target="_blank" rel="noreferrer" className="text-accent hover:underline">
            Design records
          </a>
        </p>
        <div className="hidden gap-2 px-0 text-[10px] font-semibold uppercase tracking-wide text-ink-muted sm:grid sm:grid-cols-[1fr_1fr_8rem]">
          {STAGES.map((stage) => (
            <div key={stage} className="px-2">
              {STAGE_TITLE[stage]}
            </div>
          ))}
        </div>
        <ol className="space-y-3">
          {timeline.steps.map((step, index) => (
            <li key={step.id} data-testid={`timeline-step-${step.id}`} className="space-y-1.5">
              <h4 className="text-[12px] font-semibold text-ink">
                {index + 1}. {step.title}
              </h4>
              {step.slots?.length ? <div className="text-[11px] text-ink-muted">{step.slots.join(" → ")}</div> : null}
              {step.orders?.length ? (
                step.orders.map((row) => (
                  <StageRow key={row.order} label={orderRowTitle(row.order, authoring)} entries={row} stepId={step.id} differences={differences} steps={steps} />
                ))
              ) : (
                <StageRow entries={step} stepId={step.id} differences={differences} steps={steps} />
              )}
              {step.measurement ? (
                <div data-testid="timeline-measurement" className="rounded border border-line bg-background px-2 py-1.5 text-[11px] text-ink">
                  <span className="font-semibold capitalize">{step.measurement.label}</span>
                  {step.measurement.source ? <span className="text-ink-muted"> ({step.measurement.source})</span> : null}
                  {": "}
                  {step.measurement.text} <Cites cites={step.measurement.cites} />
                </div>
              ) : null}
            </li>
          ))}
        </ol>
      </div>
    </details>
  );
}

/** The timeline for a decide value, or nothing while it loads or from an older server. */
export function DecisionTimelineFor({ decide, defaultOpen }: { decide: string | null | undefined; defaultOpen?: boolean }) {
  const authoring = useAuthoring();
  const timeline = timelineFor(authoring?.decision_timeline, decide);
  return timeline ? <DecisionTimelineView timeline={timeline} authoring={authoring} defaultOpen={defaultOpen} /> : null;
}
