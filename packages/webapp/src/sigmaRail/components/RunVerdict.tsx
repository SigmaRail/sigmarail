import { plainCode } from "../lib/servedTitle";
import { versionName } from "../lib/versionWords";
import { tradingCostsLine } from "../lib/costWords";
import { formatDateRange, formatMoney, formatNumber, MISSING, plural } from "../lib/format";
import { formatMeasure, measureLabel, NOT_RECORDED_HOVER, notRecordedLabel, useMeasureTerms } from "../lib/measures";
import type { BacktestReport } from "../types";
import { Learnable } from "../learn/Learnable";

/**
 * The top of a run's Overview (#550): the result in words and numbers, then the settings that
 * decide whether two runs can be compared. Every value is one the report served; a value the
 * run didn't record reads as not recorded, never as zero (principles: missing is unknown).
 */

/** A difference of two returns in a sentence: "+2.1 points". */
const signedPoints = (v: number) => `${formatNumber(v * 100, { digits: 1, sign: "always" })} points`;
/** A per-share commission with the cents it needs and no more: "$0.005", "$0.0035", "$0.01". */
function perShareMoney(v: number): string {
  const digits = [2, 3, 4].find((d) => Math.abs(Number(v.toFixed(d)) - v) < 1e-9) ?? 4;
  return formatMoney(v, { digits });
}
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** One-line definitions for metrics the report serves no definition for. */
const LOCAL_DEFINITIONS: Record<string, string> = {
  total_return: "The account's return over the run after commissions, fees and slippage: ending equity ÷ starting cash − 1. Stored as a fraction, shown as a percent (0.12 = 12%).",
  annual_return: "The total return compounded to a yearly rate. Stored as a fraction, shown as a percent.",
  max_drawdown: "The largest fall of the account's daily equity from a previous high over the whole run, as a share of that high. Stored as a positive fraction, shown as a percent (0.083 = an 8.3% fall), and never reset.",
  win_rate: "Share of closing fills that made money after fees. A position sold in three parts counts three times.",
  closed_record_win_rate: "Win rate by closed trade, before fees: the percentage of closed trades that made money before fees.",
  benchmark_return: "The benchmark's total return over the run's sessions, in percent.",
  relative_return: "The portfolio's total return minus the benchmark's, in percentage points.",
  sharpe_ratio:
    "Return per unit of volatility, as LEAN computes it: from daily returns, scaled to a year of 252 sessions. On a run shorter than a year it is an estimate from fewer sessions.",
  sortino_ratio:
    "Like Sharpe, but counting only downside volatility; also scaled to a year of 252 sessions, so on a run shorter than a year it is an estimate.",
  profit_factor: "Total dollars won on winning trades divided by total dollars lost on losing trades, before fees.",
  average_win_loss_ratio: "The average winning trade in dollars divided by the average losing trade's size in dollars.",
  total_orders: "Orders the run placed, filled or not.",
  total_fees: "Fees charged over the run, in dollars, kept apart from each trade's profit.",
  start_equity: "The portfolio's value in dollars when the run started.",
  end_equity: "The portfolio's value in dollars when the run ended.",
  alpha: "The yearly return left after the benchmark's effect and the risk-free rate are taken out.",
  beta: "How much the portfolio moved with the benchmark.",
  information_ratio: "Excess return over the benchmark per unit of tracking error.",
};

/**
 * Which count a win rate is taken over, said beside its number (#577): LEAN's win rate counts
 * closing fills after fees, the closed-trade one counts whole trades before fees. Their full
 * definitions are the report's own (`rate_definitions`).
 */
export const WIN_RATE_BASIS: Record<string, string> = {
  win_rate: "by closing fill, after fees",
  closed_record_win_rate: "by closed trade, before fees",
};

/** The definition of a headline metric: the report's own, else a plain local one. */
export function metricDefinition(report: BacktestReport, key: string): string | undefined {
  return report.rate_definitions?.[`metrics.${key}`] ?? LOCAL_DEFINITIONS[key];
}

/** Calendar days the run's period spans, or null when it has no full period. */
export function runDays(report: BacktestReport): number | null {
  const start = report.period?.start ? Date.parse(report.period.start) : NaN;
  const end = report.period?.end ? Date.parse(report.period.end) : NaN;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null;
  return Math.round((end - start) / 86_400_000) + 1;
}

/**
 * Market sessions in the run, as recorded with its benchmark evidence (the sessions the portfolio
 * and the benchmark were both checked over), or null when not recorded.
 */
export function runSessions(report: BacktestReport): number | null {
  const n = report.metric_metadata?.benchmark?.observation_count;
  return typeof n === "number" && Number.isFinite(n) && n > 0 ? n : null;
}

const sessionsWord = (n: number) => plural(n, "session");

/**
 * A label for annual return that says when it is scaled up from a run shorter than a year. LEAN
 * compounds it over calendar time, so the basis is calendar days; the run's sessions are named too
 * when recorded, so "95 days" is not read as 95 trading days.
 */
export function annualReturnLabel(report: BacktestReport): string {
  const days = runDays(report);
  if (days == null || days >= 365) return "Annual return";
  const sessions = runSessions(report);
  return `Annual return (annualised from ${plural(days, "calendar day")}${sessions != null ? `, ${sessionsWord(sessions)}` : ""})`;
}

/** Metrics LEAN scales to a year of 252 sessions from daily returns. */
const SESSION_ANNUALISED: Record<string, string> = {
  sharpe_ratio: "Sharpe",
  sortino_ratio: "Sortino",
  alpha: "Alpha",
};

/**
 * The label of a metric scaled to a yearly rate from daily returns, marked as annualised on a run
 * shorter than a year, with the sessions it was scaled from when recorded. Null for other metrics.
 */
export function sessionAnnualisedLabel(report: BacktestReport, key: string): string | null {
  const name = SESSION_ANNUALISED[key];
  if (!name) return null;
  const days = runDays(report);
  if (days == null || days >= 365) return name;
  const sessions = runSessions(report);
  return `${name} (annualised from ${sessions != null ? sessionsWord(sessions) : "under a year"})`;
}

type Benchmark = { ticker?: string | null; status?: string | null; reason?: string | null };

function benchmarkOf(report: BacktestReport): Benchmark | null {
  const b = report.metric_metadata?.benchmark;
  return b && typeof b === "object" ? (b as Benchmark) : null;
}

/**
 * Why the benchmark isn't available, in words. No text is served for these codes (#1004 gap list),
 * so Studio words the ones the report writes; any other reads as its exact name, marked.
 */
const BENCHMARK_REASON_WORDS: Record<string, string> = {
  benchmark_chart_mismatch: "its chart doesn't match the run's dates",
  benchmark_read_failed: "it couldn't be read",
  corporate_action_without_close: "a corporate action has no close",
  invalid_market_observations: "some of its prices are invalid",
  invalid_observation: "a price is invalid",
  invalid_period: "the run's period is invalid",
  invalid_price: "a price is invalid",
  invalid_price_basis: "its prices are on the wrong basis",
  invalid_series: "its series is invalid",
  missing_market_observation: "a session's price is missing",
  missing_market_observations: "some sessions' prices are missing",
  missing_period: "the run's period wasn't recorded",
  missing_series: "it has no series",
  short_series: "too few sessions to compare",
  stale_series: "its series is out of date",
  unaligned_or_duplicate_dates: "its dates don't line up with the run's",
};

export function benchmarkReasonWords(reason: string): string {
  return BENCHMARK_REASON_WORDS[reason] ?? plainCode(reason);
}

/** What the run's costs were, in one phrase, from the recorded cost model. */
export function costsPhrase(report: BacktestReport): string {
  const costs = report.costs;
  if (!costs) return "costs not reported";
  if (costs.stated !== true) return "no cost model recorded: fees and slippage unknown";
  if (costs.terms) {
    const terms = Object.entries(costs.terms).map(([term, v]) => {
      const said = v && typeof v === "object" ? (v as { describe?: unknown }).describe : undefined;
      return typeof said === "string" && said.trim() ? `${plainCode(term)}: ${said.trim()}` : plainCode(term);
    });
    return `costs as stated expressions (${terms.join("; ")})`;
  }
  const parts: string[] = [];
  const perShare = num(costs.commission_per_share);
  const minimum = num(costs.commission_minimum);
  const slip = num(costs.slippage_bps);
  if (perShare != null) parts.push(`commission ${perShareMoney(perShare)}/share${minimum != null ? `, ${formatMoney(minimum, { digits: 2 })} minimum` : ""}`);
  if (slip != null) parts.push(`slippage ${slip} bps`);
  return parts.length ? parts.join("; ") : "costs stated";
}

/**
 * Total costs charged over the run, as recorded: the cost totals, else the fees. The value is null
 * when a fill left a term out: the total isn't known, and a missing term is never added as 0 (#1486).
 */
export function totalCosts(report: BacktestReport): { value: number | null; title: string; label: string } | null {
  const totals = report.costs?.totals;
  if (totals) {
    const terms = [num(totals.slippage), num(totals.commission), num(totals.fees)];
    const sum = terms.reduce<number | null>((total, term) => (total == null || term == null ? null : total + term), 0);
    return { value: sum, title: "Trading costs", label: "The run's trading costs: fees (commission and fees) and slippage, in dollars." };
  }
  // Without recorded cost totals only the fees are known; slippage and commission are not.
  const fees = num(report.metrics?.total_fees);
  return fees != null ? { value: fees, title: "Fees", label: "Fees charged over the run; slippage and commission are not included." } : null;
}

function Metric({ label, value, definition, note, topic }: { label: string; value: string; definition?: string; note?: string; topic: string }) {
  return (
    <Learnable topic={topic} value={value}>
    <div
      data-testid="verdict-metric"
      className="min-w-0"
      title={definition}
      aria-label={value === MISSING ? notRecordedLabel(label) : undefined}
    >
      <div className="text-[10px] text-ink-muted">
        {label}
        {definition ? <span className="ml-1 cursor-help text-ink-faint" aria-label={`${label}: ${definition}`}>ⓘ</span> : null}
      </div>
      {/* A card is a cell: a value the run didn't record is the missing mark, said on hover (#1003). */}
      <div className="text-[14px] font-semibold tabular-nums text-ink" title={value === MISSING ? NOT_RECORDED_HOVER : undefined}>
        {value}
      </div>
      {note ? <div className="text-[10px] text-ink-muted">{note}</div> : null}
    </div>
    </Learnable>
  );
}

/**
 * `trades` is the closed-trades count: a number once read, "loading" while the request is
 * pending, and null when the run's trades could not be read (unknown, not zero).
 * A failed or running run never reaches the report: its status card takes this place.
 */
export function RunVerdict({
  report,
  trades,
  versionSavedAt,
}: {
  report: BacktestReport;
  trades: number | "loading" | null;
  /** When the run's version was first saved, from the runs list (#1035); "loading" while it is looked up. */
  versionSavedAt?: string | null | "loading";
}) {
  // Names come from the served glossary, loaded once with the app shell (#1003).
  const terms = useMeasureTerms() ?? {};
  const m = report.metrics ?? {};
  const total = num(m.total_return);
  const benchReturn = num(m.benchmark_return);
  const relative = num(m.relative_return);
  const drawdown = num(m.max_drawdown);
  const winRate = num(m.win_rate);
  const bench = benchmarkOf(report);
  const ticker = bench?.ticker ?? null;
  const costs = totalCosts(report);
  const tradingCosts = tradingCostsLine(report);

  let sentence: string;
  if (total == null) sentence = "The run recorded no total return.";
  else if (benchReturn != null && relative != null)
    sentence = `Returned ${formatMeasure("total_return", total)} against ${formatMeasure("benchmark_return", benchReturn)} for ${ticker ?? "the benchmark"} over the same sessions (${signedPoints(relative)}).`;
  else
    sentence = `Returned ${formatMeasure("total_return", total)}. ${ticker ? `${ticker} as benchmark` : "The benchmark"} isn't available for this run${bench?.reason ? ` (${benchmarkReasonWords(bench.reason)})` : ""}.`;

  // Each run setting is a Learn target (#684); the line reads the same either way.
  const settings: [string, string][] = [];
  if (report.period?.start || report.period?.end) settings.push(["model:run.period", formatDateRange(report.period?.start, report.period?.end)]);
  const start = num(m.start_equity);
  settings.push(["model:run.start_equity", start != null ? `starting equity ${formatMeasure("start_equity", start)}` : "starting equity not recorded"]);
  settings.push(["model:run.costs", costsPhrase(report)]);
  settings.push(["model:run.benchmark", ticker ? `benchmark ${ticker}` : "no benchmark recorded"]);
  const hash = report.provenance?.ir_content_hash;
  settings.push([
    "glossary:revision",
    versionSavedAt === "loading" ? "version (save time loading)" : (versionName(versionSavedAt, hash) ?? "version not recorded"),
  ]);

  return (
    <section data-testid="run-verdict" className="mb-4 space-y-2 rounded border border-line bg-surface px-3 py-2.5">
      <Learnable topic="glossary:total_return" value={sentence}>
        <p data-testid="run-verdict-sentence" className="text-[13px] font-medium text-ink">{sentence}</p>
      </Learnable>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Metric topic="glossary:max_drawdown" label={measureLabel("max_drawdown", terms)} value={formatMeasure("max_drawdown", drawdown)} definition={metricDefinition(report, "max_drawdown")} />
        <Metric topic="glossary:trade" label="Trades" value={trades === "loading" ? "loading…" : formatNumber(trades)} definition="Closed trades: each sale is matched to the purchases it closes, oldest first, and each matched pair counts as one, so a position bought or sold in parts counts more than once." />
        <Metric
          topic="glossary:win_rate"
          label={measureLabel("win_rate", terms)}
          value={formatMeasure("win_rate", winRate)}
          note={WIN_RATE_BASIS.win_rate}
          definition={metricDefinition(report, "win_rate")}
        />
        <Metric
          topic="model:run.costs"
          label={costs?.title ?? "Costs"}
          value={costs?.value != null ? formatMoney(costs.value, { digits: 2 }) : MISSING}
          definition={costs?.label}
        />
      </div>
      {tradingCosts ? (
        <Learnable topic="model:run.costs" value={tradingCosts.line}>
          <p data-testid="run-trading-costs" className="text-[12px] text-ink">
            {tradingCosts.line}
            {tradingCosts.explanation ? <span className="block text-[11px] text-ink-muted">{tradingCosts.explanation}</span> : null}
          </p>
        </Learnable>
      ) : null}
      <p data-testid="run-settings" className="text-[11px] text-ink-muted">
        {settings.map(([topic, text], i) => (
          <span key={topic}>
            {i ? " · " : null}
            <Learnable topic={topic} value={text}>
              <span>{text}</span>
            </Learnable>
          </span>
        ))}
      </p>
    </section>
  );
}
