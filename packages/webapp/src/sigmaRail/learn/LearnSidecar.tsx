import { useEffect, useId, useRef, useState, useSyncExternalStore, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useLearn } from "./LearnProvider";
import { SpecInline, SpecText } from "./SpecText";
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

/**
 * How to use Learn. This is the only place Learn's instructions appear: in the sidecar's body
 * the first time and whenever no topic is open, and behind the header's "?" after that.
 */
function LearnIntro({ id }: { id?: string }) {
  return (
    <ul id={id} className="list-disc space-y-1 pl-4 text-[12px]" data-testid="learn-intro">
      <li>Click any tab, field or action to read what it means here.</li>
      <li>On a focused control, press F1.</li>
      <li>While this panel is open, clicks read and don&apos;t edit; tabs still switch.</li>
      <li>Close with ✕ or Esc to turn Learn off.</li>
    </ul>
  );
}

/** The tour's start or resume buttons, shown with the intro. */
function TourStart() {
  const learn = useLearn();
  const tour = learn?.tours[0];
  if (!learn || !tour) return null;
  const saved = learn.savedStep(tour.id);
  const button =
    "inline-flex h-8 items-center rounded border border-line bg-surface px-3 text-[12px] font-semibold text-ink hover:bg-surface-sunk focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";
  return (
    <div className="flex flex-wrap gap-1.5">
      {saved != null && saved > 0 ? (
        <>
          <button type="button" className={button} onClick={() => learn.startTour(tour.id, saved)}>
            Resume tour (step {saved + 1} of {tour.steps.length})
          </button>
          <button type="button" className="h-8 rounded px-2 text-[12px] text-ink-muted hover:text-ink" onClick={() => learn.startTour(tour.id, 0)}>
            Start over
          </button>
        </>
      ) : (
        <button type="button" className={button} onClick={() => learn.startTour(tour.id, 0)}>
          Take the tour
        </button>
      )}
      <p className="w-full text-[11px] text-ink-muted">The tour opens the saved worked example, not a copy of it.</p>
    </div>
  );
}

const navButton =
  "inline-flex h-8 items-center rounded border border-line bg-surface px-2.5 text-[12px] text-ink hover:bg-surface-sunk disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";

/**
 * The right-hand explanation panel (#684). For the open topic it shows, in order: a plain line,
 * the definition with its value in this strategy, what the runtime does on its own, a worked
 * example, related topics, and the records as Source, last. Every word of a topic comes from
 * the Spec (principle 8); this component only lays it out.
 */
/** Below 900px the sidecar is a sheet over the page rather than a column beside it. */
const SHEET_QUERY = "(max-width: 899px)";

function subscribeSheet(onChange: () => void) {
  const query = window.matchMedia?.(SHEET_QUERY);
  query?.addEventListener?.("change", onChange);
  return () => query?.removeEventListener?.("change", onChange);
}

function useSheet(): boolean {
  return useSyncExternalStore(subscribeSheet, () => window.matchMedia?.(SHEET_QUERY).matches ?? false, () => false);
}

export function LearnSidecar() {
  const learn = useLearn();
  const sheet = useSheet();
  const headingId = useId();
  const helpId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const focusRequest = learn?.focusRequest ?? 0;
  useEffect(() => {
    if (focusRequest) headingRef.current?.focus();
  }, [focusRequest]);
  const { entry, activeTour } = learn ?? { entry: null, activeTour: null };
  // The first time Learn opens, the intro fills the body. After that, with no topic open, the
  // body has one line and the intro waits behind the header's "?".
  const [firstOpen, setFirstOpen] = useState(() => !learn?.introSeen);
  const noTopic = !entry && !activeTour;
  const showIntro = noTopic && firstOpen;
  // Once a topic or tour opens, the intro is done for this visit: closing the topic shows the
  // short empty state, not the intro again (#712).
  useEffect(() => {
    if (!noTopic) setFirstOpen(false);
  }, [noTopic]);
  const markIntroSeen = learn?.markIntroSeen;
  useEffect(() => {
    if (showIntro) markIntroSeen?.();
  }, [showIntro, markIntroSeen]);
  if (!learn) return null;
  const topic = entry ? learn.topic(entry.topic) : undefined;
  const related = (topic?.related ?? []).map((id) => ({ id, topic: learn.topic(id) })).filter((r) => r.topic);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      if (activeTour) learn.skipTour();
      learn.turnOff();
    }
  };

  const sidecar = (
    <aside
      id="learn-sidecar"
      aria-labelledby={headingId}
      data-testid="learn-sidecar"
      onKeyDown={onKeyDown}
      // Beside the page from 900px up; below that a sheet over the page from the right, so the
      // page keeps its width. The sheet sits above the app's sticky header (z-40).
      className="flex w-[22rem] max-w-[40vw] shrink-0 flex-col border-l border-line bg-surface-raised text-[13px] leading-snug text-ink max-[899px]:fixed max-[899px]:inset-y-0 max-[899px]:right-0 max-[899px]:z-50 max-[899px]:max-w-[85vw] max-[899px]:shadow-2xl max-[639px]:inset-x-0 max-[639px]:w-full max-[639px]:max-w-none"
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
        {showIntro ? null : (
          <span className="group relative">
            <button type="button" className={navButton} aria-label="How Learn works" aria-describedby={helpId}>
              ?
            </button>
            <span
              role="tooltip"
              className="invisible absolute right-0 top-9 z-50 w-72 rounded border border-line bg-surface p-2.5 shadow-lg group-focus-within:visible group-hover:visible"
            >
              <LearnIntro id={helpId} />
            </span>
          </span>
        )}
        <button
          type="button"
          className={navButton}
          aria-label="Close Learn"
          title="Close Learn"
          onClick={() => {
            if (activeTour) learn.skipTour();
            learn.turnOff();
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
              // The spotlight's blue, set here: the theme's accent is near white in some themes (#688 review).
              className="inline-flex h-8 items-center rounded border px-3 text-[12px] font-semibold text-white hover:opacity-90 focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-1"
              style={{ background: "rgb(47 91 211)", borderColor: "rgb(47 91 211)" }}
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
        {showIntro ? (
          <section aria-label="How Learn works" className="space-y-2 rounded border border-line bg-surface p-2.5">
            <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-[15px] font-semibold focus:outline-none">
              Learn
            </h2>
            <LearnIntro />
            {activeTour ? null : <TourStart />}
          </section>
        ) : null}
        {noTopic && !showIntro ? (
          <section aria-label="Learn" className="space-y-2">
            <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-[15px] font-semibold focus:outline-none">
              Learn
            </h2>
            <p className="text-[12px] text-ink-muted" data-testid="learn-empty">
              Click anything on the page to read about it here.
            </p>
            <TourStart />
          </section>
        ) : null}
        {activeTour && !entry ? (
          <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-[15px] font-semibold focus:outline-none">
            Tour
          </h2>
        ) : null}
        {entry ? (
          <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-[15px] font-semibold focus:outline-none" aria-live="polite">
            {topic?.title ?? topicName(entry.topic)}
          </h2>
        ) : null}
        {!entry ? null : !topic || !(topic.line || topic.definition || topic.fixed?.length || topic.example) ? (
          <p className="text-[12px] text-ink-muted" data-testid="learn-missing">
            No explanation is served for this yet.
          </p>
        ) : (
          <>
            {topic.line ? (
              <p data-testid="learn-line" className="text-ink-muted">
                <SpecInline text={topic.line} />
              </p>
            ) : null}
            {topic.definition || entry.value ? (
              <section aria-label="Definition" className="space-y-1.5">
                {topic.definition ? <SpecText text={topic.definition} className="space-y-1.5" testId="learn-definition" /> : null}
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
            {topic.note ? (
              <p data-testid="learn-note" className="rounded border border-line bg-surface px-2 py-1.5 text-[12px] text-ink-muted">
                {topic.note}
              </p>
            ) : null}
            {topic.example ? (
              <section aria-label="Example" className="space-y-1">
                <h3 className="text-[12px] font-semibold text-ink-muted">Example</h3>
                <p data-testid="learn-example" className="text-[12px]">{topic.example}</p>
              </section>
            ) : null}
            {related.length ? (
              <section aria-label={topic.ownTopics ? "Topics" : "Related"} className="space-y-1">
                <h3 className="text-[12px] font-semibold text-ink-muted">{topic.ownTopics ? "Topics" : "Related"}</h3>
                <ul className={topic.ownTopics ? "space-y-1" : "flex flex-wrap gap-1.5"}>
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
  // The sheet renders on the body, outside the page's scroll container. On the iPhone (#846) the
  // in-page sheet painted under the app's sticky header, whose transparent bar took the taps on
  // ✕ and showed the menu icon over the back arrow.
  return sheet ? createPortal(sidecar, document.body) : sidecar;
}
