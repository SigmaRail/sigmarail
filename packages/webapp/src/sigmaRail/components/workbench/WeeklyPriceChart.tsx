import { formatPercent } from "../../lib/format";
import { hasClose, type StockReviewBar } from "../../types";
import { stockPath } from "../../routes";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { Link } from "react-router-dom";
import { RETURN_PERIODS, closesUpTo, periodReturn } from "../strategyV3/V3TickerQuickLook";

type WeeklyClose = { week: string; close: number };

function weekStart(value: string): string {
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`);
  const day = date.getUTCDay() || 7;
  date.setUTCDate(date.getUTCDate() - day + 1);
  return date.toISOString().slice(0, 10);
}

function weeklyCloses(candles: StockReviewBar[], asOfDate: string): WeeklyClose[] {
  const byWeek = new Map<string, number>();
  for (const candle of candles.filter(hasClose).sort((a, b) => a.time.localeCompare(b.time))) {
    const date = candle.time.slice(0, 10);
    if (date <= asOfDate) {
      byWeek.set(weekStart(date), candle.close);
    }
  }
  return [...byWeek.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(-52)
    .map(([week, close]) => ({ week, close }));
}

/** The quick look's periods under this chart's shorter labels, so both count the same sessions (#1466). */
const SESSIONS = new Map(RETURN_PERIODS);
const PERIODS = [
  ["1W", SESSIONS.get("1 week")!],
  ["1M", SESSIONS.get("1 month")!],
  ["3M", SESSIONS.get("3 months")!],
  ["6M", SESSIONS.get("6 months")!],
  ["1Y", SESSIONS.get("1 year")!],
] as const;

function returnClass(value: number | null): string {
  if (value === null || value === 0) return "text-ink-muted";
  return value > 0 ? "text-emerald-500" : "text-rose-500";
}

/** The date of the last close on or before `asOfDate`; null when there is none. */
function lastCloseDate(candles: StockReviewBar[], asOfDate: string): string | null {
  const dates = candles.filter(hasClose).map((candle) => candle.time.slice(0, 10));
  return dates.filter((date) => date <= asOfDate).sort().at(-1) ?? null;
}

function caption(lastDate: string | null, asOfDate: string): string {
  if (lastDate === null) return `No known close on or before ${asOfDate}`;
  if (lastDate === asOfDate) return `To the close of ${lastDate}`;
  return `To the close of ${lastDate}, the last known close before ${asOfDate}`;
}

export function WeeklyPriceChart({
  ticker,
  asOfDate,
  candles,
}: {
  ticker: string;
  asOfDate: string;
  candles: StockReviewBar[];
}) {
  const generateLocalePath = useGenerateLocalePath();
  const points = weeklyCloses(candles, asOfDate);
  const values = points.map((point) => point.close);
  const min = values.length ? Math.min(...values) : 0;
  const max = values.length ? Math.max(...values) : 0;
  const range = max - min || Math.max(max * 0.05, 1);
  const coords = values.map((value, index) => {
    const x = points.length <= 1 ? 0 : (index / (points.length - 1)) * 1000;
    const y = 170 - ((value - min) / range) * 150;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const last = values.at(-1);
  const lastDate = lastCloseDate(candles, asOfDate);
  const closes = closesUpTo(candles, asOfDate);
  const yearStart = `${asOfDate.slice(0, 4)}-01-01`;
  const ytdPrior = candles
    .filter(hasClose)
    .filter((candle) => candle.time.slice(0, 10) < yearStart)
    .sort((a, b) => b.time.localeCompare(a.time))[0]?.close;
  // Percent. With no close in the as-of date's year, the year's return is unknown.
  const ytd = last !== undefined && ytdPrior !== undefined && lastDate !== null && lastDate >= yearStart
    ? (last / ytdPrior - 1) * 100
    : null;
  const periods = PERIODS.map(([label, sessions]) => [label, periodReturn(closes, sessions)] as const);
  const returns = [...periods.slice(0, -1), ["YTD", ytd] as const, ...periods.slice(-1)];
  const chartPath = generateLocalePath(stockPath(ticker).replace(/^\/+/, ""));
  const chartHref = `${chartPath}?as_of=${encodeURIComponent(asOfDate)}`;

  return (
    <section className="min-w-0 border-b border-line bg-surface px-3 py-3 sm:px-4" aria-label={`${ticker} 52-week price chart`}>
      <div className="mb-2 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-xs font-semibold text-ink">Price · weekly closes</h2>
          <p className="text-[10px] text-ink-muted">{caption(lastDate, asOfDate)}</p>
        </div>
        <Link to={chartHref} className="shrink-0 rounded border border-line px-2.5 py-1.5 text-[10px] font-semibold text-ink hover:bg-surface-raised">
          Full chart <span aria-hidden="true">↗</span>
        </Link>
      </div>
      {points.length < 2 ? (
        <div className="flex h-32 items-center justify-center text-xs text-ink-muted">Not enough weekly price history</div>
      ) : (
        <svg viewBox="0 0 1000 190" role="img" aria-label={`${ticker} weekly closing prices`} className="block h-32 w-full overflow-visible sm:h-40">
          <line x1="0" x2="1000" y1="20" y2="20" stroke="currentColor" opacity="0.12" />
          <line x1="0" x2="1000" y1="95" y2="95" stroke="currentColor" opacity="0.12" />
          <line x1="0" x2="1000" y1="170" y2="170" stroke="currentColor" opacity="0.18" />
          <polyline points={coords.join(" ")} fill="none" stroke="currentColor" strokeWidth="3" vectorEffect="non-scaling-stroke" className={last !== undefined && values[0] !== undefined && last >= values[0] ? "text-emerald-500" : "text-rose-500"} />
          <text x="0" y="187" fill="currentColor" opacity="0.55" fontSize="22">{points[0]?.week.slice(0, 7)}</text>
          <text x="1000" y="187" fill="currentColor" opacity="0.55" fontSize="22" textAnchor="end">{points.at(-1)?.week.slice(0, 7)}</text>
        </svg>
      )}
      <div className="grid grid-cols-3 gap-2 border-t border-line/60 pt-2 sm:grid-cols-6">
        {returns.map(([label, value]) => (
          <div key={label} className="text-center">
            <div className="text-[9px] text-ink-muted">{label}</div>
            <div className={`font-mono text-[11px] font-semibold tabular-nums ${returnClass(value)}`}>
              {formatPercent(value === null ? null : value / 100, { sign: "always" })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
