import { Button } from "@sb/webapp-core/components/ui/button";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";

import { fetchStockIntrospection } from "../../api/screens";
import { fetchStockLinks, type Listing } from "../../api/stockSummary";
import { formatPercent } from "../../lib/format";
import { type ChartOrigin, stockChartPath } from "../../routes";
import { hasClose, type StockReviewBar } from "../../types";
import { OutsideLinks } from "../OutsideLinks";
import { PanelState } from "../PanelState";
import { useLocaleHref } from "../TickerLink";
import type { PanelData } from "../stockSnapshot/types";
import { StockOverviewPanel } from "../workbench/StockOverviewPanel";
import { formatValue } from "./v3Format";

/** Calendar days of history asked for: enough for a year of sessions. */
const HISTORY_DAYS = 400;
/** Return periods, in sessions back from the results' date. */
export const RETURN_PERIODS: ReadonlyArray<readonly [string, number]> = [
  ["1 week", 5],
  ["1 month", 21],
  ["3 months", 63],
  ["6 months", 126],
  ["1 year", 252],
];
/** Sessions the sparkline covers. */
const SPARK_SESSIONS = 126;

/** Daily closes up to and including `asOf`, oldest first. */
export function closesUpTo(series: StockReviewBar[], asOf: string): number[] {
  return series
    .filter(hasClose)
    .filter((p) => p.time.slice(0, 10) <= asOf)
    .sort((a, b) => a.time.localeCompare(b.time))
    .map((p) => p.close);
}

/** Percent change over the last `sessions` closes; null when the history is shorter. */
export function periodReturn(closes: number[], sessions: number): number | null {
  if (closes.length <= sessions) return null;
  const last = closes[closes.length - 1]!;
  const first = closes[closes.length - 1 - sessions]!;
  return (last / first - 1) * 100;
}

function Sparkline({ closes }: { closes: number[] }) {
  if (closes.length < 2) return <p className="text-ink-muted">No price history before this date.</p>;
  const w = 320;
  const h = 64;
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || 1;
  const points = closes
    .map((c, i) => `${((i / (closes.length - 1)) * w).toFixed(1)},${(h - 2 - ((c - min) / span) * (h - 4)).toFixed(1)}`)
    .join(" ");
  const up = closes[closes.length - 1]! >= closes[0]!;
  return (
    <svg
      data-testid="v3-quick-look-sparkline"
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      className="h-16 w-full"
      role="img"
      aria-label={`Daily closes over the last ${closes.length} sessions`}
    >
      <polyline
        points={points}
        fill="none"
        strokeWidth={1.5}
        className={up ? "stroke-emerald-500" : "stroke-rose-500"}
      />
    </svg>
  );
}

/** True when a key press belongs to a text field, not to the panel. */
function typingIn(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  if (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return true;
  // Widgets that use the arrow keys themselves.
  return Boolean(el.closest?.('[role="tablist"],[role="listbox"],[role="menu"],[role="slider"],[role="grid"]'));
}

/**
 * The strategy builder's quick look at one ticker (issue #474): a summary that slides out from
 * the right over the builder, so the strategy, its open slot and the preview date stay as they
 * are. It shows the query's values that put the ticker in the results, a sparkline, returns
 * over several periods and the ticker's technical and fundamental values on that date. The full
 * chart is the separate advanced chart, opened in its own tab. Up and Down step through the
 * results in their shown order; Close or Esc closes the panel, and focus goes back to where it
 * was opened from. The header's row count and "Why it is in" count the same list.
 */
export function V3TickerQuickLook({
  ticker,
  asOf,
  tickers,
  row,
  fields,
  chartOrigin = null,
  verdict = null,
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
  /** The row's verdict after the rules on `asOf`, in the results table's Included and Outcome words (#1197). */
  verdict?: { included: boolean; outcome: string } | null;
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

  const overview = useQuery({
    queryKey: ["v3-quick-look", ticker, asOf],
    queryFn: () => fetchStockIntrospection(ticker, asOf, HISTORY_DAYS, 0, false),
    staleTime: 5 * 60_000,
  });
  // Today's, so the results' date isn't part of the request.
  const links = useQuery({
    queryKey: ["v3-quick-look-links", ticker],
    queryFn: ({ signal }) => fetchStockLinks({ ticker, asOfDate: null, signal }),
    staleTime: 5 * 60_000,
  });
  const listing: PanelData<Listing> = links.data?.listing
    ? { status: "ready", data: links.data.listing }
    : links.isPending
      ? { status: "loading" }
      : { status: "failed", error: null };
  const lastSession = useMemo(
    () =>
      (overview.data?.chart_series ?? [])
        .filter(hasClose)
        .map((p) => p.time.slice(0, 10))
        .filter((d) => d <= asOf)
        .sort()
        .pop() ?? null,
    [overview.data, asOf]
  );
  const closes = useMemo(() => closesUpTo(overview.data?.chart_series ?? [], asOf), [overview.data, asOf]);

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
        className="flex h-[100dvh] w-full flex-col border-l border-line bg-surface shadow-2xl outline-none sm:w-[min(92vw,42rem)] lg:w-[min(58vw,52rem)]"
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
            {index >= 0 ? `Row ${index + 1} of ${tickers.length}` : "Not in the results"}
          </span>
          <a
            href={localeHref(stockChartPath(ticker, { asOf, from: chartOrigin }))}
            target="_blank"
            rel="noopener"
            className="ml-auto font-semibold text-accent hover:underline"
          >
            Open advanced chart
          </a>
          {/* On a phone the panel fills the screen: no outside to tap and no Esc key (#586). */}
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onClose}
            aria-label="Close quick look"
            title="Close (Esc)"
          >
            Close
          </Button>
        </div>
        {/* Keyed by ticker, so stepping starts the next ticker at its top. */}
        <div key={ticker} className="min-h-0 flex-1 overflow-y-auto">
          <header className="border-b border-line px-3 py-2">
            <h2 className="text-[14px] font-bold text-ink">{ticker}</h2>
            {overview.data?.company_name ? (
              <p className="text-[11px] text-ink-muted">
                {[overview.data.company_name, overview.data.sector, overview.data.industry].filter(Boolean).join(" · ")}
              </p>
            ) : null}
            <OutsideLinks ticker={ticker} exchange={links.data?.names?.exchange ?? null} listing={listing} />
          </header>
          <section
            data-testid="v3-quick-look-why"
            aria-label="Why it is in"
            className="border-b border-line px-3 py-2 text-[12px]"
          >
            <h3 className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-ink-muted">Why it is in</h3>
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
                    <dd className="font-mono text-ink">{formatValue(row?.[field])}</dd>
                  </div>
                ))}
              </dl>
            ) : null}
            {verdict && index >= 0 ? (
              <dl data-testid="v3-quick-look-verdict" className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px]">
                <div className="flex gap-1">
                  <dt className="text-ink-muted">Included</dt>
                  <dd className="font-semibold text-ink">{verdict.included ? "Included" : "Excluded"}</dd>
                </div>
                {verdict.outcome ? (
                  <div className="flex gap-1">
                    <dt className="text-ink-muted">Outcome</dt>
                    <dd className="text-ink">{verdict.outcome}</dd>
                  </div>
                ) : null}
              </dl>
            ) : null}
          </section>
          {overview.isError ? (
            <div className="px-3 py-2">
              <PanelState
                size="inline"
                testId="v3-quick-look-error"
                status={{ kind: "failed", what: `${ticker}'s summary`, error: overview.error, retrying: overview.isFetching, onRetry: () => void overview.refetch() }}
              />
            </div>
          ) : overview.isPending ? (
            <div className="px-3 py-2 text-[12px]">
              <PanelState size="inline" status={{ kind: "loading", what: `${ticker}'s summary`, onRetry: () => void overview.refetch() }} />
            </div>
          ) : (
            <>
              <section aria-label="Price" className="border-b border-line px-3 py-2 text-[12px]">
                <h3 className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                  Price to {asOf}
                  {lastSession && lastSession < asOf ? ` (last close ${lastSession})` : ""}
                </h3>
                <Sparkline closes={closes.slice(-SPARK_SESSIONS)} />
                <dl data-testid="v3-quick-look-returns" className="mt-2 grid grid-cols-5 gap-1 text-center text-[11px]">
                  {RETURN_PERIODS.map(([label, sessions]) => {
                    const value = periodReturn(closes, sessions);
                    return (
                      <div key={label}>
                        <dt className="text-ink-muted">{label}</dt>
                        <dd
                          className={
                            value === null
                              ? "text-ink-muted"
                              : value >= 0
                                ? "font-mono text-emerald-500"
                                : "font-mono text-rose-500"
                          }
                        >
                          {formatPercent(value === null ? null : value / 100, { sign: "always" })}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              </section>
              <StockOverviewPanel ticker={ticker} data={overview.data} showYearlyEarnings={false} />
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
