import { GraduationCap } from "lucide-react";
import { cn } from "../lib/utils";
import { useLearn } from "./LearnProvider";

/**
 * The one way into Learn mode (#684): a small button at the right of the page's top bar.
 * Clicking it opens the sidecar, which is Learn on; it shows pressed while the sidecar is
 * open. The sidecar's ✕ is the way out. Every instruction lives in the sidecar.
 */
export function LearnButton({ className }: { className?: string }) {
  const learn = useLearn();
  if (!learn) return null;
  return (
    <button
      type="button"
      data-learn-button=""
      // It opens the sidecar and, once open, moves focus there; it doesn't toggle (#712).
      // Below 900px there is no sidecar to open: it shows Learn mode as pressed (#849 item 1).
      aria-pressed={learn.narrow ? learn.enabled : undefined}
      aria-expanded={learn.narrow ? undefined : learn.enabled}
      aria-controls={learn.enabled && !learn.narrow ? "learn-sidecar" : undefined}
      title="Learn: read what each part of this page means"
      onClick={() => (learn.enabled ? learn.requestFocus() : learn.setEnabled(true))}
      // Focus stays here after opening Learn, so Escape here closes it too (#687 review).
      onKeyDown={(event) => {
        // The page's own Escape may have handled it already.
        if (event.key !== "Escape" || !learn.enabled || event.defaultPrevented) return;
        event.preventDefault();
        if (learn.activeTour) learn.skipTour();
        learn.turnOff();
      }}
      className={cn(
        "inline-flex h-7 items-center gap-1 rounded px-2 text-[11px] font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-accent",
        learn.enabled
          ? "border border-accent bg-accent-soft text-ink"
          : "border border-transparent text-ink-muted hover:bg-surface-sunk hover:text-ink",
        className,
      )}
    >
      <GraduationCap aria-hidden="true" className="h-4 w-4" />
      Learn
    </button>
  );
}
