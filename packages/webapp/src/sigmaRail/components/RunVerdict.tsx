import { tradingCostsLine } from "../lib/costWords";
import type { BacktestReport } from "../types";
import { Learnable } from "../learn/Learnable";

/**
 * The top of a run's Overview (#550): the result in words and numbers, then the settings that
 * decide whether two runs can be compared. Every value is one the report served; a value the
 * run didn't record reads as not recorded, never as zero (principles: missing is unknown).
 */

const pct = (v: number, digits = 1) => `${(v * 100).toFixed(digits)}%`;
const signedPts = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(1)} points`;
const money = (v: number, digits = 2) => `$${v.toLocaleString(undefined, { maximumFractionDigits: digits })}`;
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
  alpha:
    "Return not explained by the benchmark, as LEAN computes it, scaled to a yearly rate. On a run shorter than a year it is an estimate from fewer sessions.",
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

const sessionsWord = (n: number) => `${n} session${n === 1 ? "" : "s"}`;

/**
 * A label for annual return that says when it is scaled up from a run shorter than a year. LEAN
 * compounds it over calendar time, so the basis is calendar days; the run's sessions are named too
 * when recorded, so "95 days" is not read as 95 trading days.
 */
export function annualReturnLabel(report: BacktestReport): string {
  const days = runDays(report);
  if (days == null || days >= 365) return "Annual return";
  const sessions = runSessions(report);
  return `Annual return (annualised from ${days} calendar days${sessions != null ? `, ${sessionsWord(sessions)}` : ""})`;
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

/** What the run's costs were, in one phrase, from the recorded cost model. */
export function costsPhrase(report: BacktestReport): string {
  const costs = report.costs;
  if (!costs) return "costs not reported";
  if (costs.stated !== true) return "no cost model recorded: fees and slippage unknown";
  if (costs.terms) {
    const terms = Object.entries(costs.terms).map(([term, v]) => {
      const said = v && typeof v === "object" ? (v as { describe?: unknown }).describe : undefined;
      return typeof said === "string" && said.trim() ? `${term.replace(/_/g, " ")}: ${said.trim()}` : term.replace(/_/g, " ");
    });
    return `costs as stated expressions (${terms.join("; ")})`;
  }
  const parts: string[] = [];
  const perShare = num(costs.commission_per_share);
  const minimum = num(costs.commission_minimum);
  const slip = num(costs.slippage_bps);
  if (perShare != null) parts.push(`commission ${money(perShare, 4)}/share${minimum != null ? `, ${money(minimum)} minimum` : ""}`);
  if (slip != null) parts.push(`slippage ${slip} bps`);
  return parts.length ? parts.join("; ") : "costs stated";
}

/** Total costs charged over the run, as recorded: the cost totals, else the fees. */
export function totalCosts(report: BacktestReport): { value: number; title: string; label: string } | null {
  const totals = report.costs?.totals;
  if (totals) {
    const sum = (num(totals.slippage) ?? 0) + (num(totals.commission) ?? 0) + (num(totals.fees) ?? 0);
    return { value: sum, title: "Trading costs", label: "The run's trading costs: fees (commission and fees) and slippage, in dollars." };
  }
  // Without recorded cost totals only the fees are known; slippage and commission are not.
  const fees = num(report.metrics?.total_fees);
  return fees != null ? { value: fees, title: "Fees", label: "Fees charged over the run; slippage and commission are not included." } : null;
}

function Metric({ label, value, definition, note, topic }: { label: string; value: string; definition?: string; note?: string; topic: string }) {
  return (
    <Learnable topic={topic} value={value}>
    <div className="min-w-0" title={definition}>
      <div className="text-[10px] text-ink-muted">
        {label}
        {definition ? <span className="ml-1 cursor-help text-ink-faint" aria-label={`${label}: ${definition}`}>ⓘ</span> : null}
      </div>
      <div className="text-[14px] font-semibold tabular-nums text-ink">{value}</div>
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
export function RunVerdict({ report, trades }: { report: BacktestReport; trades: number | "loading" | null }) {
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
    sentence = `Returned ${pct(total)} against ${pct(benchReturn)} for ${ticker ?? "the benchmark"} over the same sessions (${signedPts(relative)}).`;
  else
    sentence = `Returned ${pct(total)}. ${ticker ? `${ticker} as benchmark` : "The benchmark"} isn't available for this run${bench?.reason ? ` (${bench.reason.replace(/_/g, " ")})` : ""}.`;

  // Each run setting is a Learn target (#684); the line reads the same either way.
  const settings: [string, string][] = [];
  if (report.period?.start || report.period?.end) settings.push(["model:run.period", `${report.period?.start || "?"} → ${report.period?.end || "?"}`]);
  const start = num(m.start_equity);
  settings.push(["model:run.start_equity", start != null ? `starting equity ${money(start)}` : "starting equity not recorded"]);
  settings.push(["model:run.costs", costsPhrase(report)]);
  settings.push(["model:run.benchmark", ticker ? `benchmark ${ticker}` : "no benchmark recorded"]);
  const hash = report.provenance?.ir_content_hash;
  settings.push(["glossary:revision", hash ? `strategy revision ${hash.slice(0, 12)}` : "strategy revision not recorded"]);

  return (
    <section data-testid="run-verdict" className="mb-4 space-y-2 rounded border border-line bg-surface px-3 py-2.5">
      <Learnable topic="glossary:total_return" value={sentence}>
        <p data-testid="run-verdict-sentence" className="text-[13px] font-medium text-ink">{sentence}</p>
      </Learnable>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Metric topic="glossary:max_drawdown" label="Worst drawdown" value={drawdown != null ? pct(Math.abs(drawdown)) : "not recorded"} definition={metricDefinition(report, "max_drawdown")} />
        <Metric topic="glossary:trade" label="Trades" value={trades === "loading" ? "loading…" : trades != null ? String(trades) : "not recorded"} definition="Closed trades as LEAN counts them: each sale that reduces a position closes one, so a position sold in two parts counts twice." />
        <Metric
          topic="glossary:win_rate"
          label="Win rate"
          value={winRate != null ? pct(winRate, 0) : "not recorded"}
          note={WIN_RATE_BASIS.win_rate}
          definition={metricDefinition(report, "win_rate")}
        />
        <Metric
          topic="model:run.costs"
          label={costs?.title ?? "Costs"}
          value={costs ? money(costs.value) : "not recorded"}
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
