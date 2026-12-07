import { useEffect, useRef } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { stockChartPath, type ChartOrigin } from "../../routes";
import { useLocaleHref } from "../TickerLink";
import { StockIntrospectionPanel } from "../workbench/StockIntrospectionPanel";

/** True when a key press belongs to a text field, not to the panel. */
function typingIn(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  if (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return true;
  // Widgets that use the arrow keys themselves.
  return Boolean(el.closest?.('[role="tablist"],[role="listbox"],[role="menu"],[role="slider"],[role="grid"]'));
}

/**
 * The strategy builder's quick look at one ticker (issue #474): the full chart in a side panel
 * over the builder, so the strategy, its open slot and the preview date stay as they are.
 * Up and Down step through the results in their shown order; Esc closes the panel.
 */
export function V3TickerQuickLook({
  ticker,
  asOf,
  tickers,
  row,
  fields,
  chartOrigin = null,
  onStep,
  onClose,
}: {
  ticker: string;
  /** The session the results are for. */
  asOf: string;
  /** The results' tickers in their shown order. */
  tickers: string[];
  /** The ticker's result row: the query's fields on `asOf`. */
  row: Record<string, unknown> | null;
  /** The query's fields, in declared order. */
  fields: string[];
  chartOrigin?: ChartOrigin | null;
  onStep: (ticker: string) => void;
  onClose: () => void;
}) {
  const localeHref = useLocaleHref();
  const index = tickers.indexOf(ticker);
  const previous = index > 0 ? tickers[index - 1]! : null;
  const next = index >= 0 && index < tickers.length - 1 ? tickers[index + 1]! : null;

  // The latest handlers, read by one window listener for the panel's life.
  const keys = useRef({ previous, next, onStep, onClose });
  keys.current = { previous, next, onStep, onClose };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || typingIn(event.target)) return;
      const { previous: prev, next: nxt, onStep: step, onClose: close } = keys.current;
      if (event.key === "Escape") {
        event.preventDefault();
        close();
      } else if (event.key === "ArrowUp" && prev) {
        event.preventDefault();
        step(prev);
      } else if (event.key === "ArrowDown" && nxt) {
        event.preventDefault();
        step(nxt);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const values = index >= 0 ? fields.filter((f) => f !== "ticker" && row && row[f] !== undefined) : [];

  // A dialog over the builder: focus moves in on open and back to where it was on close.
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    return () => before?.focus?.();
  }, []);

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/50"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        data-testid="v3-quick-look"
        aria-label={`${ticker} quick look`}
        className="flex h-[100dvh] w-full flex-col outline-none border-l border-line bg-surface shadow-2xl sm:w-[min(92vw,42rem)] lg:w-[min(58vw,52rem)]"
      >
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line px-3 py-2 text-[12px]">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!previous}
            onClick={() => previous && onStep(previous)}
            aria-label="Previous ticker"
            title="Previous ticker (Up)"
          >
            ↑
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!next}
            onClick={() => next && onStep(next)}
            aria-label="Next ticker"
            title="Next ticker (Down)"
          >
            ↓
          </Button>
          <span className="text-ink-muted">
            {index >= 0 ? `${index + 1} of ${tickers.length}` : "Not in the results"}
          </span>
          <a
            href={localeHref(stockChartPath(ticker, { asOf, from: chartOrigin }))}
            target="_blank"
            rel="noopener"
            className="ml-auto font-semibold text-accent hover:underline"
          >
            Open in new tab
          </a>
        </div>
        <section data-testid="v3-quick-look-why" aria-label="Why it is in" className="shrink-0 border-b border-line px-3 py-2 text-[12px]">
          <p className="text-ink">
            {index >= 0 && row
              ? `In the query's results on ${asOf}, row ${index + 1} of ${tickers.length}.`
              : `Not in the query's results on ${asOf}.`}
          </p>
          {values.length ? (
            <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px]">
              {values.map((field) => (
                <div key={field} className="flex gap-1">
                  <dt className="text-ink-muted">{field}</dt>
                  <dd className="font-mono text-ink">{String(row?.[field] ?? "—")}</dd>
                </div>
              ))}
            </dl>
          ) : null}
        </section>
        <StockIntrospectionPanel ticker={ticker} asOfDate={asOf} compact showOverview onClose={onClose} className="min-h-0 flex-1" />
      </aside>
    </div>
  );
}
