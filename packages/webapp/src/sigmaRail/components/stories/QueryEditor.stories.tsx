import { useState, type ReactNode } from "react";
import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import exampleJson from "../../../../../sigmarail-spec/examples/v3/trend-template-breakout.json";
import type { UniverseFunnelLine } from "../../api/universeFunnel";
import "../../index.css";
import { LearnProvider } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3ExprViewProvider, type V3ExprDescriptions } from "../strategyV3/V3ExprView";
import { V3QueryEditor, type QueryCounts } from "../strategyV3/V3QueryEditor";
import { BeforeRulesNote } from "../strategyV3/V3StrategyEditor";
import { UNIVERSE_COUNTS_TOPIC } from "../strategyV3/V3UniverseFunnel";
import { documentForEditing, type V3Authoring, type V3Document, type V3Expr, type V3Query } from "../strategyV3/v3Document";

/*
 * The query editor (#1141, ADR 0113 rule 2) in each state the Screener is built from next (#1142):
 * Universe's rows with counts, sort and keep; counting; count failed; an empty query; an "any of
 * these" group; a 120-character condition; 15 conditions. The grey band under each sentence is
 * the slot stage 3's condition chart fills (#1139); the page shows nothing there yet. The Spec
 * example trend-template-breakout's query, with fixture counts and sentences (example data only).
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

/** Stage 3's condition chart goes here (#1139): a grey band so the Screener lays out around it. */
const chartSlot = () => (
  <div aria-hidden="true" className="h-full w-full rounded bg-surface-sunk" title="Condition chart (stage 3)" />
);

function Editor({
  rows,
  counts: countsOf = (c) => c,
  chart = true,
}: {
  rows: Row[] | null;
  counts?: (counts: QueryCounts) => QueryCounts;
  chart?: boolean;
}) {
  const start = fixture(rows);
  const [query, setQuery] = useState(start.query);
  const doc = { ...EXAMPLE, universe: { ...EXAMPLE.universe, query } };
  return (
    <Frame>
      <V3ExprViewProvider descriptions={start.descriptions} params={EXAMPLE.params}>
        <V3QueryEditor
          query={query}
          onChange={setQuery}
          path={PATH}
          doc={doc}
          authoring={authoring}
          diagnostics={[]}
          counts={countsOf(start.counts)}
          countsTopic={UNIVERSE_COUNTS_TOPIC}
          keepNote={<BeforeRulesNote authoring={authoring} />}
          conditionChart={chart ? chartSlot : undefined}
        />
      </V3ExprViewProvider>
    </Frame>
  );
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <LearnProvider content={CONTENT} storage={null}>
      <section aria-label="Universe query" className="max-w-5xl space-y-3 bg-surface p-4 text-ink">
        {children}
      </section>
    </LearnProvider>
  );
}

export default { title: "SigmaRail/Query editor" };

/** Universe today: rows with counts, Sort by and Keep. */
export const WithCounts = () => <Editor rows={ROWS} />;
/** The same rows as Universe shows them in this stage, with no chart slot. */
export const WithoutChartSlot = () => <Editor rows={ROWS} chart={false} />;
export const Counting = () => <Editor rows={ROWS} counts={(c) => ({ ...c, funnel: null, fetching: true })} />;
export const CountFailed = () => <Editor rows={ROWS} counts={(c) => ({ ...c, funnel: null, failed: true })} />;
export const EmptyQuery = () => <Editor rows={null} />;
export const AnyOfTheseGroup = () => <Editor rows={[ROWS[0]!, ANY, ROWS[4]!]} />;
export const LongCondition = () => <Editor rows={[ROWS[0]!, LONG, ROWS[4]!]} />;
export const FifteenConditions = () => <Editor rows={MANY} />;
