import { useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";

/** Same position and compact disclosure for point-in-time history in both screener surfaces. */
export function ScreenerMembershipHistory({
  children,
  defaultOpen = true,
  storageKey = null,
}: {
  children: ReactNode;
  defaultOpen?: boolean;
  /** Starts closed and keeps the person's choice in this browser under this key (#1142). */
  storageKey?: string | null;
}) {
  const [open, setOpenState] = useState(() => {
    if (!storageKey) return defaultOpen;
    try {
      return window.localStorage.getItem(storageKey) === "open";
    } catch {
      return false;
    }
  });
  const setOpen = (update: (value: boolean) => boolean) =>
    setOpenState((value) => {
      const next = update(value);
      if (storageKey) {
        try {
          window.localStorage.setItem(storageKey, next ? "open" : "closed");
        } catch {
          // A browser that keeps nothing opens it closed each time.
        }
      }
      return next;
    });
  return (
    <section className="min-w-0 border-b border-line bg-surface">
      <Button
        type="button"
        onClick={() => setOpen((value) => !value)}
        variant="ghost"
        className="h-auto w-full justify-between rounded-none px-3 py-1.5 text-left"
        aria-expanded={open}
      >
        <span className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">Membership history</span>
        <span className="font-mono text-[10px] text-ink-muted" aria-hidden="true">{open ? "⌄" : "›"}</span>
      </Button>
      {open ? <div className="border-t border-line px-3 py-2">{children}</div> : null}
    </section>
  );
}
