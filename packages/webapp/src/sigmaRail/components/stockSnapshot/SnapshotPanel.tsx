import { cn } from "@sb/webapp-core/lib/utils";
import { ChevronDown } from "lucide-react";
import { useId, type ReactNode } from "react";

import { PanelState } from "../PanelState";

import { CUE, Explain, PlainFigure, type Shown } from "./figures";
import type { PanelData } from "./types";
import { EXPLAIN, RESTATED } from "./words";

/** A closed panel's header shows its first figure; `null` when the panel can't be closed. */
export type Closing = {
  open: boolean;
  onToggle: () => void;
  label: string;
  figure: { shown: Shown; format: (value: number) => string } | null;
} | null;

export function SnapshotPanel<T>({
  title,
  titleExplanation,
  restated = false,
  note = null,
  narrow,
  action,
  closing = null,
  data,
  ticker,
  failedWhat,
  onRetry,
  className,
  loadingClassName,
  children,
}: {
  title: string;
  titleExplanation?: string;
  restated?: boolean;
  /** What the open panel's figures are for, beside its title. */
  note?: string | null;
  /** A closed header leaves out "Restated", so it keeps to one line. */
  narrow: boolean;
  action?: ReactNode;
  closing?: Closing;
  data: PanelData<T>;
  ticker: string;
  /** Completes "Couldn't load … ." */
  failedWhat: string;
  onRetry: () => void;
  className?: string;
  /** Holds the panel's size, only while it loads. */
  loadingClassName?: string;
  children: (data: T) => ReactNode;
}) {
  const bodyId = useId();
  const titleId = useId();
  // A failure is never hidden behind a closed header.
  const open = !closing || closing.open || data.status === "failed";
  const toggles = closing !== null && data.status !== "failed";
  return (
    <section
      aria-labelledby={titleId}
      className={cn("flex min-w-0 flex-col rounded border border-line bg-surface-raised", className)}
    >
      <header className={cn("relative z-10 flex items-center gap-2 px-3", toggles || action ? "min-h-11" : "min-h-8 pt-1")}>
        <h2 id={titleId} className="text-[13px] font-semibold text-heading">
          {toggles ? (
            // Its area covers the whole header, arrow and figure included; only "Restated" sits above it.
            <button
              type="button"
              aria-expanded={open}
              aria-controls={bodyId}
              onClick={closing.onToggle}
              className="text-left after:absolute after:inset-0 after:z-10 after:rounded focus-visible:outline-none focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:outline-accent"
            >
              {title}
            </button>
          ) : titleExplanation ? (
            <Explain text={titleExplanation} className={cn(CUE, "relative after:absolute after:inset-x-0 after:-inset-y-3")}>
              {title}
            </Explain>
          ) : (
            title
          )}
        </h2>
        {restated && (open || !narrow) ? (
          <Explain
            text={EXPLAIN.restated}
            className="relative z-20 rounded border border-line-strong px-1.5 py-0.5 text-[11px] leading-none text-ink-muted after:absolute after:-inset-x-1 after:-inset-y-[14.5px]"
          >
            {RESTATED}
          </Explain>
        ) : null}
        {note && open ? <span className="text-[11px] leading-none text-ink-muted">{note}</span> : null}
        <div className="ml-auto flex items-center gap-2">
          {action}
          {toggles && !open && closing.figure ? (
            <span className="flex flex-wrap items-baseline justify-end gap-x-2 text-[13px]">
              <span className="text-ink-muted">{closing.label}</span>
              <span className="tabular-nums text-ink">
                <PlainFigure {...closing.figure} />
              </span>
            </span>
          ) : null}
          {toggles ? (
            <ChevronDown aria-hidden="true" className={cn("h-4 w-4 shrink-0 text-ink-muted transition-transform", open && "rotate-180")} />
          ) : null}
        </div>
      </header>
      {open ? (
        <div id={bodyId} className={cn("flex min-h-0 flex-1 flex-col px-3 pb-2", data.status === "loading" && loadingClassName)}>
          <PanelBody data={data} ticker={ticker} failedWhat={failedWhat} onRetry={onRetry}>
            {children}
          </PanelBody>
        </div>
      ) : null}
    </section>
  );
}

export function PanelBody<T>({
  data,
  ticker,
  failedWhat,
  onRetry,
  children,
}: {
  data: PanelData<T>;
  ticker: string;
  failedWhat: string;
  onRetry: () => void;
  children: (data: T) => ReactNode;
}) {
  if (data.status === "ready") return <>{children(data.data)}</>;
  return (
    <PanelState
      className="[&_button]:h-11"
      status={
        data.status === "loading"
          ? { kind: "loading", what: ticker, elapsed: false, onRetry }
          : { kind: "failed", what: failedWhat, error: data.error, onRetry }
      }
    />
  );
}
