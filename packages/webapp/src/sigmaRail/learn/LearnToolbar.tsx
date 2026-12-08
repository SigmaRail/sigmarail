import { useId } from "react";
import { cn } from "../lib/utils";
import { useLearn } from "./LearnProvider";

/**
 * The Learn switch and the tour buttons (#684). Learn on: click a control, or press F1 on it,
 * to read its explanation on the right. Learn off: the normal UI.
 */
export function LearnToolbar({ tourId, className }: { tourId?: string; className?: string }) {
  const learn = useLearn();
  const hintId = useId();
  if (!learn) return null;
  const tour = tourId ? learn.tours.find((t) => t.id === tourId) : learn.tours[0];
  const saved = tour ? learn.savedStep(tour.id) : null;
  const running = Boolean(learn.activeTour);
  return (
    <div className={cn("flex flex-wrap items-center gap-2 text-[12px]", className)} data-testid="learn-toolbar">
      <button
        type="button"
        role="switch"
        aria-checked={learn.enabled}
        aria-describedby={hintId}
        onClick={() => learn.setEnabled(!learn.enabled)}
        className={cn(
          "inline-flex h-8 items-center gap-2 rounded-full border px-3 font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-accent",
          // Theme tokens: bg-accent is near-white in the dark theme, so the "on" text must use
          // accent-foreground, not white, or the label disappears.
          learn.enabled
            ? "border-accent bg-accent text-accent-foreground"
            : "border-line-strong bg-surface text-ink hover:bg-surface-sunk",
        )}
      >
        <span aria-hidden="true" className={cn("h-2 w-2 rounded-full", learn.enabled ? "bg-emerald-500" : "bg-ink-faint")} />
        {learn.enabled ? "Learn: on" : "Learn: off"}
      </button>
      <span id={hintId} className="text-[11px] text-ink-muted">
        {learn.enabled
          ? "Click a control, or press F1 on it, to read it on the right. Learn only explains: tabs still switch, and nothing edits until Learn is off."
          : "Turn Learn on, then click any tab, field or action to read what it does in a panel on the right."}
      </span>
      {tour && !running ? (
        saved != null && saved > 0 ? (
          <>
            <button
              type="button"
              className="h-8 rounded border border-line bg-surface px-3 font-semibold text-ink hover:bg-surface-sunk focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => learn.startTour(tour.id, saved)}
            >
              Resume tour (step {saved + 1} of {tour.steps.length})
            </button>
            <button
              type="button"
              className="h-8 rounded px-2 text-ink-muted hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => learn.startTour(tour.id, 0)}
            >
              Start over
            </button>
          </>
        ) : (
          <button
            type="button"
            className="h-8 rounded border border-line bg-surface px-3 font-semibold text-ink hover:bg-surface-sunk focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            onClick={() => learn.startTour(tour.id, 0)}
          >
            Take the tour
          </button>
        )
      ) : null}
    </div>
  );
}
