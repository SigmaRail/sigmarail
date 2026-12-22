import { Button } from "@sb/webapp-core/components/ui/button";
import { cn } from "@sb/webapp-core/lib/utils";
import { useState, type ReactNode } from "react";

import { formatAxisDate, formatCompactMoney, formatMoney, formatPercent, MISSING } from "../../lib/format";

import { Explain, NotYetAvailable } from "./figures";
import type { Trend, TrendPeriod, TrendQuarter, TrendSeries } from "./types";
import { noTrend, periodDetail, TREND } from "./words";

export type TrendView = "quarterly" | "annual";

const PLOT = 128;
/** Room at each end for the latest bar's value, clear of every bar. */
const PAD = 18;
const formatEps = (value: number) => formatMoney(value, { digits: 2 });
const formatMargin = (fraction: number) => formatPercent(fraction);

export function TrendViewSwitch({ view, onView }: { view: TrendView; onView: (view: TrendView) => void }) {
  return (
    <div className="my-1 inline-flex rounded-md border border-line bg-surface">
      {(["annual", "quarterly"] as const).map((option) => (
        <Button
          key={option}
          type="button"
          size="sm"
          variant={view === option ? "secondary" : "ghost"}
          aria-pressed={view === option}
          onClick={() => onView(option)}
          className="h-11 px-3 text-xs"
        >
          {TREND[option]}
        </Button>
      ))}
    </div>
  );
}

export function TrendCharts({ trend, view, ticker, wide }: { trend: Trend; view: TrendView; ticker: string; wide: boolean }) {
  const series = trend[view];
  if (series.state === "unknown") return <p className="py-1 text-[13px] text-ink-muted">{noTrend(view, ticker)}</p>;
  const quarterly = view === "quarterly";
  return (
    <div className={cn("grid gap-x-6 gap-y-3", wide && quarterly ? "grid-cols-3" : "grid-cols-2")}>
      <TrendPart title={`${TREND.sales} ($)`} series={series}>
        {(periods) => <Bars view={view} label={TREND.sales} periods={periods} valueOf={(period) => period.salesUsd} format={formatCompactMoney} />}
      </TrendPart>
      <TrendPart title={`${TREND.eps} ($)`} series={series}>
        {(periods) => <Bars view={view} label={TREND.eps} periods={periods} valueOf={(period) => period.epsUsd} format={formatEps} />}
      </TrendPart>
      {quarterly && trend.quarterly.state !== "unknown" ? (
        <div className={wide ? undefined : "col-span-2"}>
          <TrendPart title={`${TREND.margins} (%)`} series={trend.quarterly}>
            {(periods) => <Margins periods={periods} />}
          </TrendPart>
        </div>
      ) : null}
    </div>
  );
}

function TrendPart<P>({ title, series, children }: { title: string; series: Exclude<TrendSeries<P>, { state: "unknown" }>; children: (periods: P[]) => ReactNode }) {
  return (
    <figure aria-label={title} className="min-w-0">
      <figcaption className="pb-1 text-[11px] font-medium text-ink-muted">{title}</figcaption>
      {series.state === "known" ? (
        children(series.periods)
      ) : (
        <div className="flex items-center justify-center text-[13px]" style={{ height: PLOT + 18 }}>
          <NotYetAvailable fill />
        </div>
      )}
    </figure>
  );
}

/** Maps a value to its distance from the top; the scale always takes in zero. */
export function plotScale(values: (number | null)[]): (value: number) => number {
  const known = values.filter((value): value is number => value !== null);
  const top = Math.max(0, ...known);
  const bottom = Math.min(0, ...known);
  const span = top - bottom || 1;
  return (value) => PAD + ((top - value) / span) * (PLOT - 2 * PAD);
}

function Bars<P extends TrendPeriod>({
  view,
  label,
  periods,
  valueOf,
  format,
}: {
  view: TrendView;
  label: string;
  periods: P[];
  valueOf: (period: P) => number | null;
  format: (value: number) => string;
}) {
  const y = plotScale(periods.map(valueOf));
  const zero = y(0);
  return (
    <>
      <div className="relative flex" style={{ height: PLOT }}>
        <div aria-hidden="true" className="absolute inset-x-0 border-t border-line-strong" style={{ top: zero }} />
        {periods.map((period, index) => {
          const value = valueOf(period);
          const detail = periodDetail(view, period, [{ label, text: value === null ? MISSING : format(value) }]);
          const at = value === null ? zero : y(value);
          const latest = index === periods.length - 1;
          return (
            <Explain key={period.periodEnd} text={detail} label={detail} below className="group relative h-full min-w-0 flex-1">
              {value === null ? (
                <span className="absolute inset-x-0 text-center text-[13px] text-ink-muted" style={{ top: zero - 20 }}>
                  {MISSING}
                </span>
              ) : (
                <span
                  data-testid="trend-bar"
                  className={cn(
                    "absolute inset-x-[2px] mx-auto max-w-8 bg-sky-600 group-hover:opacity-75 dark:bg-sky-500",
                    value < 0 ? "rounded-b" : "rounded-t",
                  )}
                  style={{ top: Math.min(at, zero), height: Math.max(1, Math.abs(at - zero)) }}
                />
              )}
              {latest && value !== null ? (
                <span
                  className="absolute right-0 whitespace-nowrap text-[11px] font-medium leading-[14px] tabular-nums text-ink"
                  style={{ top: value < 0 ? PLOT - 16 : 2 }}
                >
                  {format(value)}
                </span>
              ) : null}
            </Explain>
          );
        })}
      </div>
      <PeriodEnds periods={periods} />
    </>
  );
}

const LINES = [
  { key: "grossMargin", stroke: "stroke-sky-600 dark:stroke-sky-500", fill: "fill-sky-600 dark:fill-sky-500", dash: undefined },
  { key: "netMargin", stroke: "stroke-amber-700 dark:stroke-orange-600", fill: "fill-amber-700 dark:fill-orange-600", dash: "5 3" },
] as const;

/** Both lines share one scale. A quarter without a value breaks its line. */
function Margins({ periods }: { periods: TrendQuarter[] }) {
  const y = plotScale(periods.flatMap((period) => [period.grossMargin, period.netMargin]));
  const zero = y(0);
  const x = (index: number) => ((index + 0.5) / periods.length) * 100;
  const last = periods.at(-1);
  return (
    <>
      <div className="relative flex" style={{ height: PLOT }}>
        <svg aria-hidden="true" className="absolute inset-0 h-full w-full" viewBox={`0 0 100 ${PLOT}`} preserveAspectRatio="none">
          <line x1="0" x2="100" y1={zero} y2={zero} className="stroke-line-strong" vectorEffect="non-scaling-stroke" />
          {LINES.map(({ key, stroke, dash }) => (
            <path
              key={key}
              d={linePath(periods.map((period) => period[key]), x, y)}
              className={cn("fill-none", stroke)}
              strokeWidth={2}
              strokeDasharray={dash}
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
        {periods.map((period, index) => {
          const detail = periodDetail(
            "quarterly",
            period,
            LINES.map(({ key }) => ({ label: TREND[key], text: period[key] === null ? MISSING : formatMargin(period[key]) })),
          );
          return (
            <Explain key={period.periodEnd} text={detail} label={detail} below className="group relative h-full min-w-0 flex-1">
              <span aria-hidden="true" className="absolute inset-y-0 left-1/2 hidden border-l border-line-strong group-hover:block group-focus-visible:block" />
              {LINES.map(({ key, fill }) => {
                const value = period[key];
                if (value === null) return null;
                // Between two unknown quarters there is no line, so the dot is the only mark.
                const alone = (periods[index - 1]?.[key] ?? null) === null && (periods[index + 1]?.[key] ?? null) === null;
                const always = alone || index === periods.length - 1;
                return (
                  <svg
                    key={key}
                    data-testid={`dot-${key}`}
                    aria-hidden="true"
                    className={cn("absolute left-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2", !always && "hidden group-hover:block group-focus-visible:block")}
                    style={{ top: y(value) }}
                    viewBox="0 0 8 8"
                  >
                    <circle cx="4" cy="4" r="4" className={fill} />
                  </svg>
                );
              })}
            </Explain>
          );
        })}
      </div>
      <PeriodEnds periods={periods} />
      <ul className="flex flex-wrap gap-x-4 pt-1 text-[11px] text-ink-muted">
        {LINES.map(({ key, stroke, dash }) => (
          <li key={key} className="flex items-center gap-1.5">
            <svg aria-hidden="true" width="18" height="4">
              <line x1="0" x2="18" y1="2" y2="2" strokeWidth={2} strokeDasharray={dash} className={stroke} />
            </svg>
            {TREND[key]}
            <span className="font-medium tabular-nums text-ink">{last && last[key] !== null ? formatMargin(last[key]) : MISSING}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

export function linePath(values: (number | null)[], x: (index: number) => number, y: (value: number) => number): string {
  let drawing = false;
  return values
    .map((value, index) => {
      if (value === null) {
        drawing = false;
        return "";
      }
      const command = drawing ? "L" : "M";
      drawing = true;
      return `${command}${x(index)} ${y(value)}`;
    })
    .join("");
}

/** The first and latest period, each centred under its own bar or point while the plot has room. */
function PeriodEnds({ periods }: { periods: TrendPeriod[] }) {
  const ends = [...new Set([periods[0]?.periodEnd, periods.at(-1)?.periodEnd])].filter((end) => end !== undefined);
  return (
    <div className="flex justify-between text-[11px] tabular-nums text-ink-muted" style={{ height: 18 }}>
      {ends.map((end) => (
        <span key={end} className="min-w-fit whitespace-nowrap text-center" style={{ width: `${100 / periods.length}%` }}>
          {formatAxisDate(end, 365)}
        </span>
      ))}
    </div>
  );
}
