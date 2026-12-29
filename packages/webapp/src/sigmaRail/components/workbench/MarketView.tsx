import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { CartesianGrid, ChartTooltip, Line, LineChart, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { STRENGTH_PERIODS, type StrengthPeriod } from "../../api/marketData";
import { DeploymentStrip } from "../../dashboard/DeploymentStrip";
import { startDate, useDeployments, useRulesRead } from "../../dashboard/useDeployments";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatNumber, formatPercent } from "../../lib/format";
import {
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

function MeasureChart({ measure, days, asOf }: { measure: Measure; days: MarketDay[]; asOf: string }) {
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
      <div className="flex flex-wrap items-start justify-between gap-2 border-b px-3 py-2.5 sm:px-4">
        <div>
          <h3 className="text-sm font-semibold">{measure.name}</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            The last {data.length} sessions to {formatDate(data[data.length - 1]?.date)}. The dashed line is {measure.line.label}.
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
      <div className="h-64 min-w-0 p-3 sm:h-80 sm:p-4">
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
            <Line type="monotone" dataKey="value" name="value" stroke="#2563eb" strokeWidth={2} dot={false} isAnimationActive={false} />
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
    cell: (row) => `${formatNumber(row.change, { digits: 0, sign: "always" })} points`,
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
      <h4 className="px-3 pt-3 text-xs font-semibold sm:px-4">{title}</h4>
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
      <div className="flex flex-wrap items-start justify-between gap-2 border-b px-3 py-2.5 sm:px-4">
        <div className="max-w-3xl">
          <h3 className="text-sm font-semibold">Industries whose strength changed most in a week</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Each industry has a strength percentile from 0 to 100, measured on its stocks' performance over {periodWords}: 100 is the strongest
            industry and 0 the weakest. A rise is a gain in strength.
            {nowDate && beforeDate ? ` Compared: ${formatDate(beforeDate)} and ${formatDate(nowDate)}.` : ""} Industries with fewer than{" "}
            {MIN_INDUSTRY_MEMBERS} stocks are left out.
          </p>
        </div>
        <div className="flex gap-1" role="group" aria-label="Performance measured over">
          {STRENGTH_PERIODS.map((p) => (
            <Button key={p.value} type="button" size="sm" variant={p.value === period ? "secondary" : "ghost"} aria-pressed={p.value === period} onClick={() => setPeriod(p.value)}>
              {p.label}
            </Button>
          ))}
        </div>
      </div>
      {status.kind !== "ready" ? (
        <div className="p-3 sm:p-4">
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
  onOpenDashboard: () => void;
}

export function MarketView({ asOf, availableDates, onSelectDate, onOpenDashboard }: MarketViewProps) {
  const location = useLocation();
  const asked = new URLSearchParams(location.search).get("measure");
  const [measureId, setMeasureId] = useState<string>(() => measureById(asked)?.id ?? MEASURES[0].id);
  useEffect(() => {
    const next = measureById(asked);
    if (next) setMeasureId(next.id);
  }, [asked]);
  const measure = measureById(measureId) ?? MEASURES[0];

  const selection = useDeployments();
  const rules = useRulesRead(selection.selected);
  const { context, sp500, days } = useMarketDays(asOf, startDate(selection.selected));
  const status = panelStatus(context, {
    what: "the market's stored figures",
    empty: (rows) => (rows.length === 0 ? { text: `No market figures are stored on or before ${formatDate(asOf)}.` } : null),
  });
  const at = sessionIndex(days, asOf);
  const read = at >= 0 ? days[at].date : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-end justify-between gap-3 border-b bg-background px-3 py-3 sm:px-4">
        <PageHeadline header="Market" subheader="The measures you follow, and what each crossed since the session before." className="space-y-1" />
        <DateNavigator currentDate={asOf} availableDates={availableDates} onChangeDate={onSelectDate} compact />
      </header>
      <DeploymentStrip selection={selection} days={days} asOf={asOf} onOpenDashboard={onOpenDashboard} onOpenMarket={() => undefined} />
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 sm:p-4">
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
            <div className="grid gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
              <Card className="p-0 shadow-none">
                <div className="border-b px-3 py-2.5 sm:px-4">
                  <h3 className="text-sm font-semibold">Measures</h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {rules.kind === "known"
                      ? rules.measures.size > 0
                        ? "The marked measures are read by the selected deployment's rules."
                        : "The selected deployment's rules read none of these measures."
                      : rules.kind === "unknown"
                        ? rules.reason
                        : "Choose a measure to chart it."}
                    {rules.kind === "known" && rules.others > 0
                      ? ` Its rules also read ${rules.others} other stored market ${rules.others === 1 ? "figure" : "figures"} that this page doesn't chart yet.`
                      : ""}
                  </p>
                </div>
                <ul data-testid="market-measures">
                  {MEASURES.map((m) => {
                    const reading = measureReading(m, days, asOf);
                    const fromSp500 = m.column.startsWith("sp500_") && sp500.data === undefined;
                    const waiting = fromSp500 && !sp500.error;
                    const failed = fromSp500 && Boolean(sp500.error);
                    const crossed = reading.crossing === "above" || reading.crossing === "below";
                    return (
                      <li key={m.id}>
                        <button
                          type="button"
                          data-testid={`measure-${m.id}`}
                          aria-pressed={m.id === measure.id}
                          onClick={() => setMeasureId(m.id)}
                          className={`grid w-full grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-3 border-b px-3 py-2 text-left hover:bg-surface-sunk sm:px-4 ${m.id === measure.id ? "bg-surface-sunk" : ""}`}
                        >
                          <span className="min-w-0">
                            <span className="flex flex-wrap items-center gap-x-2 text-[12px] font-medium text-ink">
                              {m.name}
                              {rules.kind === "known" && rules.measures.has(m.id) ? (
                                <span data-testid={`measure-read-${m.id}`} className="rounded bg-accent px-1.5 py-0.5 text-[10px] font-medium text-white">
                                  Read by the deployment's rules
                                </span>
                              ) : null}
                            </span>
                            <span className={`mt-0.5 block text-[11px] ${crossed ? "font-medium text-ink" : "text-ink-muted"}`}>
                              {waiting ? "Checking the stored figure…" : failed ? "This measure couldn't be loaded." : crossingWords(m, reading)}
                            </span>
                          </span>
                          <Sparkline values={reading.spark} className="text-ink-muted" />
                          <span className="w-20 text-right text-[12px] tabular-nums text-ink">{waiting || failed ? "" : measureValueText(m, reading.value)}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </Card>
              <MeasureChart measure={measure} days={days} asOf={asOf} />
            </div>
            <IndustryMoves days={days} asOf={asOf} />
          </>
        )}
      </div>
    </div>
  );
}
