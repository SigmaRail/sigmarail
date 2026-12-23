import { useState, type ReactNode } from "react";
import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import exampleJson from "../../../../../sigmarail-spec/examples/v3/trend-template-breakout.json";
import type { UniverseFunnelLine } from "../../api/universeFunnel";
import "../../index.css";
import { LearnProvider } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3ExprViewProvider, type V3ExprDescriptions } from "../strategyV3/V3ExprView";
import type { ConditionCounts, CountStat } from "../../api/conditionCounts";
import {
  ChartPeriodLine,
  useConditionChartSlot,
  type AnsweredCounts,
  type ChartPeriodSource,
  type ChartsStatus,
} from "../strategyV3/V3ConditionCharts";
import { V3QueryEditor, type QueryCounts } from "../strategyV3/V3QueryEditor";
import { BeforeRulesNote } from "../strategyV3/V3StrategyEditor";
import { UNIVERSE_COUNTS_TOPIC } from "../strategyV3/V3UniverseFunnel";
import { documentForEditing, type V3Authoring, type V3Document, type V3Expr, type V3Query } from "../strategyV3/v3Document";

/*
 * The query editor (#1141, ADR 0113 rule 2) in each state the Screener is built from next (#1142):
 * Universe's rows with counts, sort and keep; counting; count failed; an empty query; an "any of
 * these" group; a 120-character condition; 15 conditions. Under each sentence, stage 3's
 * condition chart (#1143): "left" as a line, "alone" as bars, over the period on the line above
 * the rows; the "Condition chart" stories show its states. The Spec example
 * trend-template-breakout's query, with fixture counts, sentences and synthetic series (example
 * data only).
 */

const authoring = authoringJson as unknown as V3Authoring;
const EXAMPLE = documentForEditing(exampleJson as unknown as V3Document);
const CONTENT = learnContentFromSpec(specTeachingFromAuthoring(authoring));
const PATH = "universe.query";
const item = (i: number) => `${PATH}.where.items[${i}]`;

const ref = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const atLeast = (field: string, value: number): V3Expr => ({ type: "gte", left: ref(field), right: { type: "lit", value } });

/** A condition, its sentence and its counts. */
type Row = { expr: V3Expr; text: string; after: number; alone: number; unknown?: number };

const ROWS: Row[] = [
  { expr: ref("minervini_tt_all_conditions_full"), text: "Trend Template, all 8 conditions met (yes/no)", after: 4518, alone: 0 },
  { expr: atLeast("rs_rating", 80), text: "Relative strength rating (percentile 0-100) is at least 80", after: 2210, alone: 9199, unknown: 129 },
  { expr: ref("price_within_25pct_52w_high"), text: "Close within 25% of the 52-week high (yes/no)", after: 1630, alone: 412 },
  { expr: atLeast("closeunadj", 10), text: "Close, unadjusted as traded (price) is at least 10", after: 1402, alone: 88 },
  { expr: atLeast("adv20_dollar", 10_000_000), text: "20-day average dollar volume (dollars) is at least 10,000,000", after: 1177, alone: 225 },
];

/** "Any of these": one row, edited whole, with its own counts. */
const ANY: Row = {
  expr: { type: "any", items: [ref("breakout_signal"), ref("price_above_sma50d")] },
  text: "Session high at a new 90-day high (yes/no) or Close above the 50-day moving average (yes/no)",
  after: 903,
  alone: 274,
};

/** A condition whose sentence is 120 characters. */
const LONG: Row = {
  expr: atLeast("atr_14_pct", 2),
  text: "Average true range over the last 14 sessions, as a percent of the split-adjusted close (percent) is at least 2 (percent)",
  after: 871,
  alone: 32,
};

const MANY: Row[] = Array.from({ length: 15 }, (_, i) => ({
  ...ROWS[i % ROWS.length]!,
  after: 4518 - i * 230,
  alone: i % 4 === 0 ? 0 : 40 + i * 7,
}));

/** The query, its sentences and its counts for these rows. */
function fixture(rows: Row[] | null) {
  const query: V3Query = { ...EXAMPLE.universe.query!, where: rows ? { type: "all", items: rows.map((r) => r.expr) } : null };
  const descriptions: V3ExprDescriptions = {
    [`${PATH}.order_by[0].expr`]: "Relative strength rating (percentile 0-100)",
    [`${PATH}.order_by[1].expr`]: "Ticker (text)",
    [`${PATH}.limit`]: "50",
  };
  const lines: UniverseFunnelLine[] = [];
  (rows ?? []).forEach((row, i) => {
    descriptions[item(i)] = row.text;
    lines.push({ path: item(i), text: row.text, after: row.after, removes_alone: row.alone, redundant: row.alone === 0, true: row.after, false: 0, unknown: row.unknown ?? 0 });
  });
  const matched = rows?.length ? rows[rows.length - 1]!.after : 12380;
  const counts: QueryCounts = {
    asOf: "2026-12-10",
    picker: { value: "2026-12-10", latest: "2026-12-10", pinned: false, pick: () => undefined },
    funnel: { rows_scanned: 12380, matched, lines },
    failed: false,
    fetching: false,
    whereChanged: false,
    limitChanged: false,
    retry: () => undefined,
  };
  return { query, descriptions, counts };
}

/** `n` weekday sessions ending on `end`, oldest first (synthetic: no holidays). */
function weekdays(end: string, n: number): string[] {
  const out: string[] = [];
  const d = new Date(`${end}T00:00:00Z`);
  while (out.length < n) {
    const wd = d.getUTCDay();
    if (wd !== 0 && wd !== 6) out.push(d.toISOString().slice(0, 10));
    d.setUTCDate(d.getUTCDate() - 1);
  }
  return out.reverse();
}

const one = (values: (number | null)[]): CountStat => ({ mean: values, least: values, most: values });

/**
 * Synthetic series for these rows over `n` sessions ending 10 Dec 2026: each row's left drifts
 * around its count on the date and ends on it, alone likewise; `gaps` sessions have no count.
 */
function syntheticCounts(rows: Row[], n: number, gaps: number[] = [], end = "2026-12-10"): ConditionCounts {
  const dates = weekdays(end, n);
  const missing = new Set(gaps);
  const wave = (row: number, i: number, base: number, swing: number) =>
    missing.has(i) ? null : Math.max(0, Math.round(base * (1 + swing * Math.sin((i - n + 1) / 23 + row) - swing * Math.sin(row))));
  return {
    start: dates[0]!,
    end: dates[n - 1]!,
    bucket: "session",
    limit: 50,
    summary: { sessions: n, counted: n - missing.size, not_counted: missing.size },
    series: {
      bucket: "session",
      start: dates,
      end: dates,
      sessions: dates.map(() => 1),
      counted: dates.map((_, i) => (missing.has(i) ? 0 : 1)),
      query: { scanned: one([]), matched: one([]), members: one([]), cut: one([]) },
      lines: rows.map((row, r) => ({
        path: `where.items[${r}]`,
        text: row.text,
        left: one(dates.map((_, i) => wave(r, i, row.after, 0.12))),
        alone: one(dates.map((_, i) => wave(r + 2, i, row.alone, 0.6))),
        unknown: one(dates.map((_, i) => wave(r, i, row.unknown ?? 0, 0.1))),
      })),
    },
  };
}

/** How the story's charts are: their series, the period line's status and where the period comes from. */
type Charts = {
  sessions: number;
  /** The period's last session, when not the page's date. */
  end?: string;
  status?: ChartsStatus;
  gaps?: number[];
  /** The answer is for the rows before an edit: dimmed. */
  stale?: boolean;
  /** No answer yet. */
  none?: boolean;
  source?: ChartPeriodSource;
  date?: string;
  hover?: { point: number; row: number; touched?: boolean };
};

function useStoryCharts(rows: Row[] | null, charts: Charts | null, answeredRows: Row[] | null) {
  const counted = answeredRows ?? rows ?? [];
  const counts = syntheticCounts(counted, charts?.sessions ?? 252, charts?.gaps, charts?.end);
  const answer: AnsweredCounts = { query: fixture(counted).query, counts };
  const [date, setDate] = useState(charts?.date ?? "2026-12-10");
  const [period, setPeriod] = useState({ start: counts.start, end: counts.end });
  const status = charts?.status ?? { kind: "ready" };
  const slot = useConditionChartSlot({
    queryPath: PATH,
    answer: charts?.none ? null : answer,
    stale: Boolean(charts?.stale),
    status,
    date,
    onPick: setDate,
    initialHover: charts?.hover ? { point: charts.hover.point, path: item(charts.hover.row), touched: charts.hover.touched } : null,
  });
  if (!charts) return { slot: undefined, period: undefined, date };
  return {
    slot,
    date,
    period: (
      <ChartPeriodLine
        period={period}
        source={charts.source ?? null}
        date={date}
        status={status}
        onChange={setPeriod}
        onRetry={() => undefined}
      />
    ),
  };
}

function Editor({
  rows,
  counts: countsOf = (c) => c,
  charts = { sessions: 252 },
  answeredRows = null,
  width,
}: {
  rows: Row[] | null;
  counts?: (counts: QueryCounts) => QueryCounts;
  /** The condition charts, or null for none (no slot). */
  charts?: Charts | null;
  /** The rows the charts were counted for, when not these (after an edit). */
  answeredRows?: Row[] | null;
  /** The editor column's width in pixels: 560 is 1024 with Learn open. */
  width?: number;
}) {
  const start = fixture(rows);
  const shownCharts = useStoryCharts(rows, charts, answeredRows);
  const [query, setQuery] = useState(start.query);
  const doc = { ...EXAMPLE, universe: { ...EXAMPLE.universe, query } };
  return (
    <Frame width={width}>
      <V3ExprViewProvider descriptions={start.descriptions} params={EXAMPLE.params}>
        <V3QueryEditor
          query={query}
          onChange={setQuery}
          path={PATH}
          doc={doc}
          authoring={authoring}
          diagnostics={[]}
          counts={countsOf({ ...start.counts, asOf: shownCharts.date, picker: start.counts.picker && { ...start.counts.picker, value: shownCharts.date } })}
          countsTopic={UNIVERSE_COUNTS_TOPIC}
          keepNote={<BeforeRulesNote authoring={authoring} />}
          conditionChart={shownCharts.slot}
          chartPeriod={shownCharts.period}
        />
      </V3ExprViewProvider>
    </Frame>
  );
}

function Frame({ children, width }: { children: ReactNode; width?: number }) {
  return (
    <LearnProvider content={CONTENT} storage={null}>
      <section aria-label="Universe query" className="max-w-5xl space-y-3 bg-surface p-4 text-ink" style={width ? { width } : undefined}>
        {children}
      </section>
    </LearnProvider>
  );
}

export default { title: "SigmaRail/Query editor" };

/** Universe today: rows with counts, Sort by and Keep. */
export const WithCounts = () => <Editor rows={ROWS} />;
/** The same rows as Universe shows them in this stage, with no chart slot. */
export const WithoutChartSlot = () => <Editor rows={ROWS} charts={null} />;
export const Counting = () => <Editor rows={ROWS} counts={(c) => ({ ...c, funnel: null, fetching: true })} />;
export const CountFailed = () => <Editor rows={ROWS} counts={(c) => ({ ...c, funnel: null, failed: true })} />;
export const EmptyQuery = () => <Editor rows={null} />;
export const AnyOfTheseGroup = () => <Editor rows={[ROWS[0]!, ANY, ROWS[4]!]} />;
export const LongCondition = () => <Editor rows={[ROWS[0]!, LONG, ROWS[4]!]} />;
export const FifteenConditions = () => <Editor rows={MANY} />;

/* Condition chart (#1143): each state the Product designer checks before the page (points 1, 6, 11-14, 16). */
const EDITED: Row[] = [ROWS[0]!, ROWS[2]!, ROWS[1]!, ROWS[3]!, LONG];

/** The Screener's default: 252 sessions ending on the page's date. */
export const ConditionChart252Sessions = () => <Editor rows={ROWS} charts={{ sessions: 252 }} />;
/** Universe of a strategy with no backtest yet: says where the period comes from. */
export const ConditionChartUniverseDefault = () => <Editor rows={ROWS} charts={{ sessions: 252, source: "default" }} />;
/** 5,000 sessions: more than the chart's pixels, so each column draws its sessions' least to most. */
export const ConditionChart5000Sessions = () => <Editor rows={ROWS} charts={{ sessions: 5000, source: "backtest" }} />;
/** Counting: every band a skeleton; the period line says what is counted. */
export const ConditionChartCounting = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, none: true, status: { kind: "counting", sessions: 252 } }} />
);
/** After an edit (moved, removed, added): the old charts stay dimmed; the new condition's band is a skeleton. */
export const ConditionChartUpdatingAfterEdit = () => (
  <Editor rows={EDITED} answeredRows={ROWS} charts={{ sessions: 252, stale: true, status: { kind: "counting", sessions: 252 } }} />
);
/** Sessions with no count: a gap in both lanes, never a zero. */
export const ConditionChartGap = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, gaps: Array.from({ length: 12 }, (_, i) => 120 + i), hover: { point: 125, row: 1 } }} />
);
/** Refused for the time limit: one message on the period line, bands an outline. */
export const ConditionChartRefusedTimeLimit = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, status: { kind: "refused", code: "query_time_limit" } }} />
);
/** Refused for the memory limit. */
export const ConditionChartRefusedMemoryLimit = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, status: { kind: "refused", code: "query_memory_limit" } }} />
);
/** The charts couldn't load: Try again. */
export const ConditionChartFailed = () => <Editor rows={ROWS} charts={{ sessions: 252, status: { kind: "failed" } }} />;
/** The page's date outside the period. */
export const ConditionChartDateOutsidePeriod = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, end: "2026-06-30", date: "2026-12-10" }} />
);
/** An "any of these" group: one chart for the group, as it has one row. */
export const ConditionChartAnyOfTheseGroup = () => <Editor rows={[ROWS[0]!, ANY, ROWS[4]!]} charts={{ sessions: 252 }} />;
/** The readout open on the second row, the hover line on every row. */
export const ConditionChartReadout = () => <Editor rows={ROWS} charts={{ sessions: 252, hover: { point: 200, row: 1 } }} />;
/** The editor column at 1024 wide with Learn open. */
export const ConditionChartAt1024WithLearn = () => <Editor rows={ROWS} charts={{ sessions: 252 }} width={560} />;
/** The editor column at 768 wide. */
export const ConditionChartAt768 = () => <Editor rows={ROWS} charts={{ sessions: 252, hover: { point: 30, row: 0 } }} width={736} />;
/** A tablet: the tapped readout and Show this date, in the row's flow under the chart. */
export const ConditionChartTappedAt768 = () => (
  <Editor rows={ROWS} charts={{ sessions: 252, hover: { point: 30, row: 0, touched: true } }} width={736} />
);
