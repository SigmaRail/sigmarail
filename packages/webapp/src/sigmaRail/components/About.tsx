import { useId, useState, type ReactNode } from "react";

/** The "?" alone, for a place that shows the opened text somewhere else, such as a table's header. */
export function AboutButton({ what, open, controls, onToggle }: { what: string; open: boolean; controls: string; onToggle: () => void }) {
  return (
    <button
      type="button"
      aria-label={`About ${what}`}
      aria-expanded={open}
      aria-controls={open ? controls : undefined}
      onClick={onToggle}
      className="inline-flex h-10 w-8 shrink-0 items-center justify-center text-ink-muted hover:text-ink sm:h-5 sm:w-5"
    >
      <span aria-hidden className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[9px] font-semibold">
        ?
      </span>
    </button>
  );
}

/**
 * The "?" beside a title: a longer explanation that is one press away, so the page keeps its
 * rows on screen. Put it in a wrapping flex row; the opened text takes the row below.
 */
export function About({ what, children }: { what: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <AboutButton what={what} open={open} controls={id} onToggle={() => setOpen((was) => !was)} />
      {open ? (
        <p id={id} data-testid="about-text" className="order-last basis-full text-[11px] font-normal text-ink-muted">
          {children}
        </p>
      ) : null}
    </>
  );
}
