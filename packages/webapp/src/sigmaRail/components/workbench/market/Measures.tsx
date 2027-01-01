import { useMemo, useState } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import { formatDate, formatMoney, formatNumber, formatPercent } from "../../../lib/format";
import { MeasureState } from "../../../market/MeasureState";
import {
  crossingShort,
  crossingWords,
  lineValue,
  MEASURES,
  measureById,
  measureReading,
  sessionIndex,
  type MarketDay,
  type Measure,
} from "../../../market/measures";
import { Sparkline } from "../../../market/Sparkline";
import { useMarketDays } from "../../../market/useMarketData";
import { About } from "../../About";
import { PanelState, panelStatus } from "../../PanelState";
import { SessionNote, Toggle } from "./parts";
import { LINE, SeriesChart } from "./SeriesChart";

const UNKNOWN = "unknown";

/** A measure's value in its own unit; a missing one reads "unknown", never 0. */
function measureValueText(measure: Measure, value: number | null): string {
  if (value === null) return UNKNOWN;
  if (measure.unit === "share") return formatPercent(value);
  if (measure.unit === "price") return formatMoney(value, { digits: 2 });
  return formatNumber(value, { digits: 2 });
}

const CHART_SESSIONS = [["30", "30 sessions"], ["60", "60 sessions"], ["120", "120 sessions"]] as const;

function MeasureChart({ measure, days, asOf, words }: { measure: Measure; days: MarketDay[]; asOf: string; words: string }) {
  const [sessions, setSessions] = useState<(typeof CHART_SESSIONS)[number][0]>("60");
  const at = sessionIndex(days, asOf);
  const data = useMemo(
    () =>
      (at < 0 ? [] : days.slice(Math.max(0, at - Number(sessions) + 1), at + 1)).map((day) => ({
        date: day.date,
        value: day.values[measure.column] ?? null,
        line: lineValue(measure, day),
      })),
    [days, at, sessions, measure],
  );
  return (
    <Card data-testid="measure-chart" className="min-w-0 p-0 shadow-none">
      <div className="flex flex-wrap items-center justify-between gap-x-2 border-b px-3 py-1">
        <div>
          <h3 className="text-[13px] font-semibold text-heading">{measure.name}</h3>
          <p className="text-[11px] text-muted-foreground">
            <span data-testid="measure-chart-words">{words}</span> The last {data.length} sessions to {formatDate(data[data.length - 1]?.date)}. The dashed line is {measure.line.label}.
          </p>
        </div>
        <Toggle label="Sessions shown" value={sessions} options={CHART_SESSIONS} onChange={setSessions} />
      </div>
      <SeriesChart
        name={measure.name}
        data={data}
        series={[
          { key: "value", name: measure.unit === "share" ? "Stocks above" : measure.name.split(" ")[0], color: LINE.main },
          { key: "line", name: measure.line.label, color: LINE.second, dash: "5 4" },
        ]}
        format={(value) => measureValueText(measure, value)}
        tick={(value) => (measure.unit === "share" ? formatPercent(value, { digits: 0 }) : formatNumber(value, { digits: 0 }))}
      />
    </Card>
  );
}

/** The measures a rule can read, each against its own line, and the chart of the chosen one. */
export function Measures({ asOf, exact = false }: { asOf: string; /** Only this session's figures: an older one's aren't shown in their place. */ exact?: boolean }) {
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

  if (status.kind !== "ready") return <PanelState size="inline" testId="market-state" status={status} />;
  if (exact && read !== asOf) return <PanelState size="inline" testId="market-state" status={{ kind: "empty", text: `No figures for the measures are stored for ${formatDate(asOf)}.` }} />;
  return (
    <>
      <SessionNote asOf={asOf} read={read} testId="market-session-note" />
      {sp500.error ? <PanelState size="inline" testId="market-sp500-state" status={panelStatus(sp500, { what: "the S&P 500 measures" })} /> : null}
      <div className="grid items-start gap-2 xl:grid-cols-2">
        <Card className="min-w-0 p-0 shadow-none">
          <div className="flex flex-wrap items-center gap-x-2 border-b px-3 py-1">
            <h3 className="text-[13px] font-semibold text-heading">Measures</h3>
            <About what="Market">Trend, breadth and volatility for one session, and what changed since the session before.</About>
            <p className="text-[11px] text-muted-foreground">Choose a measure to chart it.</p>
          </div>
          <ul data-testid="market-measures">
            {MEASURES.map((m) => {
              const { reading, waiting, failed, words } = statusOf(m);
              const crossed = reading.crossing === "above" || reading.crossing === "below";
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
                    <MeasureState words={words} short={waiting || failed ? "" : crossingShort(reading)} crossed={crossed} />
                  </button>
                </li>
              );
            })}
          </ul>
        </Card>
        <MeasureChart measure={measure} days={days} asOf={asOf} words={statusOf(measure).words} />
      </div>
    </>
  );
}
