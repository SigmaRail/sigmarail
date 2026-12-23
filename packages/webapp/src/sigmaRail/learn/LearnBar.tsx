import { cn } from "../lib/utils";
import { useLearn } from "./LearnProvider";
import { navButton, tourForPage } from "./LearnSidecar";

/**
 * Learn mode below 900px (#849): a slim bar at the bottom of the viewport instead of the
 * sidecar. A tap on the page explains; Done turns Learn off. A control Learn holds back says so
 * here, in place of the bar's text, rather than near the control.
 */
export function LearnBar({ held }: { held: string | null }) {
  const learn = useLearn();
  if (!learn) return null;
  const tour = tourForPage(learn.tours);
  const saved = tour ? learn.savedStep(tour.id) : null;
  return (
    <div
      role="region"
      aria-label="Learn"
      data-testid="learn-bar"
      className="fixed bottom-0 left-0 right-0 md:left-[4.5rem] z-40 flex flex-wrap items-center justify-end gap-x-2 gap-y-1.5 border-t border-line bg-surface-raised px-3 pt-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))] text-[12px] text-ink shadow-[0_-4px_12px_rgb(0_0_0/0.15)]"
    >
      <p
        className={cn("min-w-0 basis-full sm:basis-0 sm:flex-1", held ? "[overflow-wrap:anywhere]" : "truncate")}
        role="status"
        data-testid={held ? "learn-held" : undefined}
      >
        {held
          ? `Learn is on, so “${held}” is paused. Tap Done to use it.`
          : "Learn is on: tap anything to see what it means"}
      </p>
      {tour && !learn.activeTour ? (
        <button type="button" className={navButton} onClick={() => learn.startTour(tour.id, saved ?? 0)}>
          {saved != null && saved > 0 ? `Resume tour (step ${saved + 1} of ${tour.steps.length})` : "Tour"}
        </button>
      ) : null}
      <button
        type="button"
        className={navButton}
        onClick={() => {
          if (learn.activeTour) learn.skipTour();
          learn.turnOff();
        }}
      >
        Done
      </button>
    </div>
  );
}
