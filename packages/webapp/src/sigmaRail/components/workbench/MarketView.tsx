import { About } from "../About";
import { useMemo, useState } from "react";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { CartesianGrid, ChartTooltip, Line, LineChart, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { STRENGTH_PERIODS, type StrengthPeriod } from "../../api/marketData";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatNumber, formatPercent } from "../../lib/format";
import {
  crossingShort,
  crossingWords,
  lineValue,
  MEASURES,
  measureById,
  measureReading,
  MIN_INDUSTRY_MEMBERS,
  sessionIndex,
  type IndustryMove,
  type MarketDay,
  type Measure,
} from "../../market/measures";
import { Sparkline } from "../../market/Sparkline";
import { useIndustryMoves, useMarketDays } from "../../market/useMarketData";
import { DataTable, type GridColumn } from "../DataTable";
import { PanelState, panelStatus } from "../PanelState";
import { DateNavigator } from "./DateNavigator";

export const UNKNOWN = "unknown";

/** A measure's value in its own unit; a missing one reads "unknown", never 0. */
export function measureValueText(measure: Measure, value: number | null): string {
  if (value === null) return UNKNOWN;
  if (measure.unit === "share") return formatPercent(value);
  if (measure.unit === "price") return formatMoney(value, { digits: 2 });
  return formatNumber(value, { digits: 2 });
}

const CHART_SESSIONS = [30, 60, 120] as const;

function MeasureChart({ measure, days, asOf, words }: { measure: Measure; days: MarketDay[]; asOf: string; words: string }) {
  const [sessions, setSessions] = useState<number>(60);
  const at = sessionIndex(days, asOf);
  const data = useMemo(
    () =>
      (at < 0 ? [] : days.slice(Math.max(0, at - sessions + 1), at + 1)).map((day) => ({
        date: day.date,
        value: day.values[measure.column] ?? null,
        line: lineValue(measure, day),
      })),
    [days, at, sessions, measure],
  );
  const span = axisSpanDays(data[0]?.date, data[data.length - 1]?.date);
  const tick = (value: number) => (measure.unit === "share" ? formatPercent(value, { digits: 0 }) : formatNumber(value, { digits: 0 }));
  return (
    <Card data-testid="measure-chart" className="flex min-h-0 flex-col p-0 shadow-none">
      <div className="flex flex-wrap items-center justify-between gap-x-2 border-b px-3 py-1">
        <div>
          <h3 className="text-[13px] font-semibold">{measure.name}</h3>
          <p className="text-[11px] text-muted-foreground">
            <span data-testid="measure-chart-words">{words}</span> The last {data.length} sessions to {formatDate(data[data.length - 1]?.date)}. The dashed line is {measure.line.label}.
          </p>
        </div>
        <div className="flex gap-1" role="group" aria-label="Sessions shown">
          {CHART_SESSIONS.map((count) => (
            <Button key={count} type="button" size="sm" variant={count === sessions ? "secondary" : "ghost"} aria-pressed={count === sessions} onClick={() => setSessions(count)}>
              {count} sessions
            </Button>
          ))}
        </div>
      </div>
      <div className="h-56 min-w-0 flex-1 p-2 xl:h-auto xl:min-h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
            <CartesianGrid vertical={false} {...gridDefaults} />
            <XAxis dataKey="date" tickFormatter={(value: string) => formatAxisDate(value, span)} minTickGap={28} {...axisDefaults} />
            <YAxis domain={["auto", "auto"]} width={52} tickFormatter={tick} {...axisDefaults} />
            <ChartTooltip
              title={measure.name}
              labelFormatter={(value) => formatDate(String(value))}
              formatter={(value, name) => `${measureValueText(measure, typeof value === "number" ? value : null)} · ${name}`}
            />
            <Line type="monotone" dataKey="value" name={measure.unit === "share" ? "Stocks above" : measure.name.split(" ")[0]} stroke="#2563eb" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line type="monotone" dataKey="line" name={measure.line.label} stroke="#64748b" strokeWidth={1.5} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}

const percentile = (value: unknown) => formatNumber(typeof value === "number" ? value : null, { digits: 0 });

const MOVE_COLUMNS: GridColumn<IndustryMove>[] = [
  { id: "name", label: "Industry", accessor: (row) => row.name, always: true },
  { id: "members", label: "Stocks", accessor: (row) => row.members, align: "right", cell: (_row, value) => percentile(value) },
  { id: "before", label: "A week earlier", accessor: (row) => row.before, align: "right", cell: (_row, value) => percentile(value) },
  { id: "now", label: "This session", accessor: (row) => row.now, align: "right", cell: (_row, value) => percentile(value) },
  {
    id: "change",
    label: "Change",
    accessor: (row) => row.change,
    align: "right",
    cell: (row) => <span className="whitespace-nowrap">{`${formatNumber(row.change, { digits: 0, sign: "always" })} points`}</span>,
  },
];

function IndustryMoves({ days, asOf }: { days: MarketDay[]; asOf: string }) {
  const [period, setPeriod] = useState<StrengthPeriod>("perf_3m");
  const { query, nowDate, beforeDate } = useIndustryMoves(days, asOf, period);
  const periodWords = STRENGTH_PERIODS.find((p) => p.value === period)!.label;
  const status =
    nowDate && !beforeDate
      ? ({ kind: "empty", text: "No session a week earlier is stored to compare with." } as const)
      : panelStatus(query, {
          what: "the industries' strength",
          empty: (moves) =>
            moves.stored === 0
              ? { text: `No industry strength is stored for ${formatDate(nowDate)}.` }
              : moves.rose.length + moves.fell.length === 0
                ? { text: "No industry's strength percentile changed over the week." }
                : null,
        });
  const table = (title: string, rows: IndustryMove[], id: string) => (
    <div className="min-w-0 flex-1" data-testid={id}>
      <h4 className="px-3 pt-1.5 text-xs font-semibold">{title}</h4>
      <DataTable
        rows={rows}
        columns={MOVE_COLUMNS}
        viewId={`market-${id}`}
        getRowId={(row) => row.name}
        showColumnToggle={false}
        showDensityToggle={false}
        persistColumns={false}
        enableSorting={false}
        emptyLabel="None."
      />
    </div>
  );
  return (
    <Card data-testid="industry-moves" className="p-0 shadow-none">
      <div className="flex flex-wrap items-center gap-x-1.5 border-b px-3 py-1">
        <h3 className="text-[13px] font-semibold">Industries whose strength changed most in a week</h3>
        <About what="the industries' strength">
            Strength is a percentile from 0 (weakest) to 100 (strongest), from the performance of an industry's stocks over {periodWords}.
            {nowDate && beforeDate ? ` ${formatDate(beforeDate)} against ${formatDate(nowDate)}.` : ""} Industries with fewer than {MIN_INDUSTRY_MEMBERS} stocks
            are left out.
        </About>
        <div className="ml-auto flex gap-1" role="group" aria-label="Performance measured over">
          {STRENGTH_PERIODS.map((p) => (
            <Button key={p.value} type="button" size="sm" variant={p.value === period ? "secondary" : "ghost"} aria-pressed={p.value === period} onClick={() => setPeriod(p.value)}>
              {p.label}
            </Button>
          ))}
        </div>
      </div>
      {status.kind !== "ready" ? (
        <div className="px-3 py-2">
          <PanelState size="inline" testId="industry-moves-state" status={status} />
        </div>
      ) : (
        <div className="flex flex-col divide-y lg:flex-row lg:divide-x lg:divide-y-0">
          {table("Gained the most strength", query.data?.rose ?? [], "industries-rose")}
          {table("Lost the most strength", query.data?.fell ?? [], "industries-fell")}
        </div>
      )}
    </Card>
  );
}

interface MarketViewProps {
  /** The session the page reads, shared with the other pages. */
  asOf: string;
  /** The stored sessions, newest first. */
  availableDates: string[];
  onSelectDate: (date: string) => void;
}

export function MarketView({ asOf, availableDates, onSelectDate }: MarketViewProps) {
  const [measureId, setMeasureId] = useState<string>(MEASURES[0].id);
  const measure = measureById(measureId) ?? MEASURES[0];

  const { context, sp500, days } = useMarketDays(asOf);
  const status = panelStatus(context, {
    what: "the market's stored figures",
    empty: (rows) => (rows.length === 0 ? { text: `No market figures are stored on or before ${formatDate(asOf)}.` } : null),
  });
  const at = sessionIndex(days, asOf);
  const read = at >= 0 ? days[at].date : null;

  /** A measure's reading, and its sentence: a S&P 500 measure waits for its own figures. */
  const statusOf = (m: Measure) => {
    const reading = measureReading(m, days, asOf);
    const fromSp500 = m.column.startsWith("sp500_") && sp500.data === undefined;
    const waiting = fromSp500 && !sp500.error;
    const failed = fromSp500 && Boolean(sp500.error);
    const words = waiting ? "Checking the stored figure…" : failed ? "This measure couldn't be loaded." : crossingWords(m, reading);
    return { reading, waiting, failed, words };
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b bg-background px-3 py-1.5">
        <div className="flex flex-wrap items-center gap-x-2">
          <div className="[&_[data-orientation]]:hidden">
          <PageHeadline header="Market" />
        </div>
          <About what="Market">Trend, breadth and volatility for one session, and what changed since the session before.</About>
        </div>
        <DateNavigator currentDate={asOf} availableDates={availableDates} onChangeDate={onSelectDate} compact />
      </header>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2 sm:p-3">
        {status.kind !== "ready" ? (
          <PanelState size="inline" testId="market-state" status={status} />
        ) : (
          <>
            {read && read !== asOf ? (
              <p data-testid="market-session-note" className="text-xs text-ink-muted">
                No figures are stored for {formatDate(asOf)}. These are for {formatDate(read)}, the latest session before it.
              </p>
            ) : null}
            {sp500.error ? (
              <PanelState size="inline" testId="market-sp500-state" status={panelStatus(sp500, { what: "the S&P 500 measures" })} />
            ) : null}
            <div className="grid gap-2 xl:grid-cols-2">
              <Card className="p-0 shadow-none">
                <div className="flex flex-wrap items-baseline gap-x-2 border-b px-3 py-1">
                  <h3 className="text-[13px] font-semibold">Measures</h3>
                  <p className="text-[11px] text-muted-foreground">Choose a measure to chart it.</p>
                </div>
                <ul data-testid="market-measures">
                  {MEASURES.map((m) => {
                    const { reading, waiting, failed, words } = statusOf(m);
                    const crossed = reading.crossing === "above" || reading.crossing === "below";
                    const tone = crossed ? "font-medium text-ink" : "text-ink-muted";
                    return (
                      <li key={m.id}>
                        <button
                          type="button"
                          data-testid={`measure-${m.id}`}
                          aria-pressed={m.id === measure.id}
                          onClick={() => setMeasureId(m.id)}
                          className={`grid min-h-10 w-full grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-3 border-b px-3 py-1 text-left hover:bg-surface-sunk sm:min-h-8 sm:grid-cols-[minmax(0,1fr)_auto_3.5rem_5.25rem] sm:py-0.5 ${m.id === measure.id ? "bg-surface-sunk" : ""}`}
                        >
                          <span className="min-w-0 text-[12px] font-medium text-ink">{m.name}</span>
                          <Sparkline values={reading.spark} className="text-ink-muted" />
                          <span className="w-16 text-right text-[12px] tabular-nums text-ink sm:w-auto">{waiting || failed ? "" : measureValueText(m, reading.value)}</span>
                          {/* The whole sentence on a phone; on a wider screen its first words, and the sentence above the chart. */}
                          <span data-testid="measure-words" className={`col-span-3 text-[11px] sm:hidden ${tone}`}>{words}</span>
                          <span aria-hidden title={words} className={`hidden text-[11px] sm:block ${tone}`}>
                            {waiting || failed ? "" : crossingShort(reading)}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </Card>
              <MeasureChart measure={measure} days={days} asOf={asOf} words={statusOf(measure).words} />
            </div>
            <IndustryMoves days={days} asOf={asOf} />
          </>
        )}
      </div>
    </div>
  );
}
