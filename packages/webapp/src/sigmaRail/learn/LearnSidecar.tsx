import { useEffect, useId, useRef, type KeyboardEvent } from "react";
import { useLearn } from "./LearnProvider";
import type { LearnRecord } from "./types";

const RECORDS = "https://github.com/SigmaRail/sigmarail/blob/main/docs/adr/README.md";

function RecordLink({ record }: { record: LearnRecord }) {
  if (/^\d{4}$/.test(record)) {
    return (
      <a href={RECORDS} target="_blank" rel="noreferrer" className="text-accent hover:underline">
        ADR {record}
      </a>
    );
  }
  return <span>{record}</span>;
}

/** A readable name for a topic the Spec doesn't serve yet: its id without the kind, e.g. `insight.setup`. */
function topicName(id: string): string {
  return id.slice(id.indexOf(":") + 1).replace(/_/g, " ");
}

const navButton =
  "inline-flex h-8 items-center rounded border border-line bg-surface px-2.5 text-[12px] text-ink hover:bg-surface-sunk disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";

/**
 * The right-hand explanation panel (#684). For the open topic it shows, in order: a plain line,
 * the definition with its value in this strategy, what the runtime does on its own, a worked
 * example, related topics, and the records as Source, last. Every word of a topic comes from
 * the Spec (principle 8); this component only lays it out.
 */
export function LearnSidecar() {
  const learn = useLearn();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const focusRequest = learn?.focusRequest ?? 0;
  useEffect(() => {
    if (focusRequest) headingRef.current?.focus();
  }, [focusRequest]);
  if (!learn) return null;
  const { entry, activeTour } = learn;
  const topic = entry ? learn.topic(entry.topic) : undefined;
  const related = (topic?.related ?? []).map((id) => ({ id, topic: learn.topic(id) })).filter((r) => r.topic);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      if (activeTour) learn.skipTour();
      learn.close();
    }
  };

  return (
    <aside
      aria-labelledby={headingId}
      data-testid="learn-sidecar"
      onKeyDown={onKeyDown}
      className="flex w-[22rem] max-w-[45vw] shrink-0 flex-col border-l border-line bg-surface-raised text-[13px] leading-snug text-ink"
    >
      <div className="flex items-center gap-1.5 border-b border-line px-3 py-2">
        {/* During a tour its own Back and Next move between explanations. */}
        {activeTour ? null : (
          <>
            <button type="button" className={navButton} onClick={learn.back} disabled={!learn.canBack} aria-label="Back to the previous explanation">
              ←
            </button>
            <button type="button" className={navButton} onClick={learn.forward} disabled={!learn.canForward} aria-label="Forward to the next explanation">
              →
            </button>
          </>
        )}
        <span className="flex-1" />
        <button
          type="button"
          className={navButton}
          aria-label="Close the explanation"
          onClick={() => {
            if (activeTour) learn.skipTour();
            learn.close();
          }}
        >
          ✕
        </button>
      </div>

      {activeTour ? (
        <nav aria-label="Tour" className="space-y-2 border-b border-line bg-accent-soft px-3 py-2" data-testid="learn-tour">
          <p className="text-[12px] font-semibold" aria-live="polite">
            Tour · step {activeTour.step + 1} of {activeTour.tour.steps.length}
          </p>
          <div className="flex flex-wrap gap-1.5">
            <button type="button" className={navButton} onClick={learn.prevStep} disabled={activeTour.step === 0}>
              Back
            </button>
            <button
              type="button"
              className="inline-flex h-8 items-center rounded border border-accent bg-accent px-3 text-[12px] font-semibold text-white hover:opacity-90 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1"
              onClick={learn.nextStep}
            >
              {activeTour.step + 1 < activeTour.tour.steps.length ? "Next" : "Finish"}
            </button>
            <button type="button" className={navButton} onClick={learn.skipTour}>
              Skip tour
            </button>
          </div>
        </nav>
      ) : null}

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-3">
        <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-[15px] font-semibold focus:outline-none" aria-live="polite">
          {topic?.title ?? (entry ? topicName(entry.topic) : "Explanation")}
        </h2>
        {!entry ? null : !topic || !(topic.line || topic.definition || topic.fixed?.length || topic.example) ? (
          <p className="text-[12px] text-ink-muted" data-testid="learn-missing">
            No explanation is served for this yet.
          </p>
        ) : (
          <>
            {topic.line ? <p data-testid="learn-line" className="text-ink-muted">{topic.line}</p> : null}
            {topic.definition || entry.value ? (
              <section aria-label="Definition" className="space-y-1.5">
                {topic.definition ? <p data-testid="learn-definition">{topic.definition}</p> : null}
                {entry.value ? (
                  <p data-testid="learn-value" className="rounded bg-surface-sunk px-2 py-1.5 text-[12px]">
                    <strong className="font-semibold">In this strategy:</strong> {entry.value}
                  </p>
                ) : null}
              </section>
            ) : null}
            {topic.fixed?.length ? (
              <section aria-label="What SigmaRail does on its own" className="space-y-1">
                <h3 className="text-[12px] font-semibold text-ink-muted">What SigmaRail does on its own</h3>
                <ul className="list-disc space-y-1 pl-4 text-[12px]">
                  {topic.fixed.map((item) => (
                    <li key={item.id}>{item.text}</li>
                  ))}
                </ul>
              </section>
            ) : null}
            {topic.example ? (
              <section aria-label="Example" className="space-y-1">
                <h3 className="text-[12px] font-semibold text-ink-muted">Example</h3>
                <p data-testid="learn-example" className="text-[12px]">{topic.example}</p>
              </section>
            ) : null}
            {related.length ? (
              <section aria-label="Related" className="space-y-1">
                <h3 className="text-[12px] font-semibold text-ink-muted">Related</h3>
                <ul className="flex flex-wrap gap-1.5">
                  {related.map((r) => (
                    <li key={r.id}>
                      <button
                        type="button"
                        className="rounded border border-line px-2 py-0.5 text-[12px] text-accent hover:bg-surface-sunk focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        onClick={() => learn.open(r.id)}
                      >
                        {r.topic!.title}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            {topic.records.length ? (
              <p data-testid="learn-source" className="border-t border-line pt-2 text-[11px] text-ink-muted">
                Source:{" "}
                {topic.records.map((record, i) => (
                  <span key={record}>
                    {i ? ", " : null}
                    <RecordLink record={record} />
                  </span>
                ))}
              </p>
            ) : null}
          </>
        )}
      </div>
    </aside>
  );
}
