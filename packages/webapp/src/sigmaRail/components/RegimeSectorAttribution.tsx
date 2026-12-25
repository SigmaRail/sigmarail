import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { fetchRunAttribution } from "../api/backtests";
import { Input } from "@sb/webapp-core/components/ui/input";
import { expectancyWords } from "../lib/expectancyWords";
import { formatMoney, formatNumber, formatPercent, MISSING, plural } from "../lib/format";
import type { IndustryAttribution, SectorAttribution } from "../types";
import { DataTable, type GridColumn } from "./DataTable";

/** A total of closed trades' results: whole dollars, signed (#1003). */
const pnl = (v: number | null | undefined) => formatMoney(v, { sign: "always" });
/** The share of closed trades that made money: a whole percent. Never "win rate" alone (ADR 0089 rule 4). */
const won = (v: number | null | undefined) => formatPercent(v, { digits: 0 });
/**
 * Profit factor to two decimals. The server sends 99 for a group whose trades lost nothing
 * (run_artifacts.py), which is no ratio at all: it reads "no losses".
 */
const NO_LOSSES_PROFIT_FACTOR = 99;
const ratio = (v: number | null | undefined) => (v === NO_LOSSES_PROFIT_FACTOR ? "no losses" : formatNumber(v, { digits: 2 }));

/**
 * What each regime means, as the server groups trades (run_artifacts.py). Its own description is the
 * first trade's breadth, and reads "< 40%" for a bear signal at any breadth, so the page says the rule.
 */
const REGIME_WORDS: Record<string, string> = {
  "Bull / Strong Breadth": "60% or more of S&P 500 stocks above their 40-week average",
  "Neutral / Moderate": "40% to 60% of S&P 500 stocks above their 40-week average",
  "Bear / Weak Breadth": "Fewer than 40% of S&P 500 stocks above their 40-week average, or a bear-market signal",
};
const avgReturn = (v: number | null | undefined) => formatPercent(v, { sign: "always" });
const tone = (v: number) => (v >= 0 ? "text-accent" : "text-danger");

const SECTOR_COLUMNS: GridColumn<SectorAttribution>[] = [
  { id: "sector", label: "Sector", accessor: (r) => r.sector, always: true, cellClass: "font-medium text-ink" },
  { id: "total_pnl", label: "Net P/L", accessor: (r) => r.total_pnl, align: "right", cell: (r) => <span className={`font-semibold ${tone(r.total_pnl)}`}>{pnl(r.total_pnl)}</span> },
  { id: "total_trades", label: "Trades", accessor: (r) => r.total_trades, align: "right", cell: (r) => formatNumber(r.total_trades) },
  { id: "win_rate", label: "Trades won", accessor: (r) => r.win_rate, align: "right", cell: (r) => won(r.win_rate) },
  { id: "profit_factor", label: "Profit factor", accessor: (r) => r.profit_factor, align: "right", cell: (r) => ratio(r.profit_factor) },
  { id: "avg_return_pct", label: "Average return", accessor: (r) => r.avg_return_pct, align: "right", cell: (r) => avgReturn(r.avg_return_pct) },
  { id: "symbols", label: "Top tickers", accessor: (r) => r.symbols.join(", "), sortable: false, cellClass: "max-w-xs truncate text-ink-faint" },
];

const INDUSTRY_COLUMNS: GridColumn<IndustryAttribution>[] = [
  { id: "industry", label: "Industry", accessor: (r) => r.industry, always: true, cellClass: "font-medium text-ink" },
  { id: "sector", label: "Sector", accessor: (r) => r.sector, cellClass: "text-ink-muted" },
  { id: "total_pnl", label: "Net P/L", accessor: (r) => r.total_pnl, align: "right", cell: (r) => <span className={`font-semibold ${tone(r.total_pnl)}`}>{pnl(r.total_pnl)}</span> },
  { id: "total_trades", label: "Trades", accessor: (r) => r.total_trades, align: "right", cell: (r) => formatNumber(r.total_trades) },
  { id: "win_rate", label: "Trades won", accessor: (r) => r.win_rate, align: "right", cell: (r) => won(r.win_rate) },
  { id: "profit_factor", label: "Profit factor", accessor: (r) => r.profit_factor, align: "right", cell: (r) => ratio(r.profit_factor) },
];

export function RegimeSectorAttribution({ runId }: { runId: string }) {
  const [industrySearch, setIndustrySearch] = useState("");

  const attributionQuery = useQuery({
    queryKey: ["run-attribution", runId],
    queryFn: () => fetchRunAttribution(runId),
  });

  const data = attributionQuery.data;

  const filteredIndustries = useMemo(() => {
    const list = data?.industries ?? [];
    if (!industrySearch.trim()) return list;
    const lower = industrySearch.toLowerCase();
    return list.filter(
      (i) =>
        i.industry.toLowerCase().includes(lower) ||
        i.sector.toLowerCase().includes(lower),
    );
  }, [data?.industries, industrySearch]);

  if (attributionQuery.isLoading) {
    return (
      <div className="flex h-64 items-center justify-center text-[12px] text-ink-muted">
        Analyzing sector and market regime attribution…
      </div>
    );
  }

  if (attributionQuery.isError || !data || data.error) {
    return (
      <div className="p-4 text-[12px] text-danger">
        {data?.error || (attributionQuery.error as Error)?.message || "Failed to load attribution."}
      </div>
    );
  }

  // #1486: closed trades that weren't recorded are a null count, never an empty list: a run that
  // recorded none serves 0 and reads as it always has. The sentence shown is the one the server serves.
  const notRecorded = data.summary.total_trades == null;
  const notRecordedReason = notRecorded ? data.reason : null;

  const maxSectorPnl = Math.max(
    ...data.sectors.map((s) => Math.abs(s.total_pnl)),
    1,
  );

  return (
    <div className="space-y-6 p-4">
      {/* Attribution Summary KPIs */}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-3">
        <div className="rounded border border-line bg-surface p-3 shadow-sm">
          <span className="text-[10.5px] font-medium text-ink-faint">Total closed-trade P/L</span>
          {/* #1486: a run that didn't record its closed trades has neither figure; the served reason says so. */}
          <p className={`mt-1 font-mono text-lg font-bold ${data.summary.total_pnl == null ? "text-ink" : tone(data.summary.total_pnl)}`}>{pnl(data.summary.total_pnl)}</p>
          <span data-testid="attribution-trade-count" className="text-[10px] text-ink-muted">
            {data.summary.total_trades == null ? data.reason : `Across ${plural(data.summary.total_trades, "closed trade")}`}
          </span>
        </div>

        <div className="rounded border border-line bg-surface p-3 shadow-sm">
          <span className="text-[10.5px] font-medium text-ink-faint">Top sector</span>
          <p className="mt-1 truncate text-base font-bold text-ink">{notRecorded ? MISSING : data.summary.top_sector}</p>
          <span className="font-mono text-[10.5px] font-semibold text-accent">{pnl(data.summary.top_sector_pnl)}</span>
        </div>

        <div className="rounded border border-line bg-surface p-3 shadow-sm">
          <span className="text-[10.5px] font-medium text-ink-faint">Best market regime</span>
          <p className="mt-1 truncate text-xs font-bold text-ink">{notRecorded ? MISSING : data.summary.best_regime}</p>
          <span className="text-[10px] text-ink-muted">Highest total P/L of its closed trades</span>
        </div>

        <div className="rounded border border-line bg-surface p-3 shadow-sm">
          <span className="text-[10.5px] font-medium text-ink-faint">Sectors traded</span>
          <p className="mt-1 font-mono text-lg font-bold text-ink">{notRecorded ? MISSING : formatNumber(data.sectors.length)}</p>
          {notRecorded ? null : <span className="text-[10px] text-ink-muted">{plural(data.industries.length, "industry", "industries")}</span>}
        </div>
      </div>

      {/* Market Regime Breakdown */}
      <div className="rounded border border-line bg-surface p-4 shadow-sm">
        <div className="border-b border-line pb-3">
          <h3 className="text-sm font-semibold text-ink">Results by market regime</h3>
          <p className="text-[11px] text-ink-muted">
            Closed trades grouped by market breadth in the week each was bought: the share of S&P 500 stocks above their 40-week average, measured weekly.
          </p>
        </div>

        {notRecordedReason ? (
          <p data-testid="regime-not-recorded" className="mt-4 text-[12px] text-ink-muted">{notRecordedReason}</p>
        ) : null}
        <div data-testid="regime-cards" className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-3">
          {data.regimes.map((reg) => {
            const isBull = reg.regime.includes("Bull");
            const isBear = reg.regime.includes("Bear");
            const borderCol = isBull
              ? "border-emerald-500/40 bg-emerald-500/5"
              : isBear
                ? "border-rose-500/40 bg-rose-500/5"
                : "border-amber-500/40 bg-amber-500/5";

            const badgeCol = isBull
              ? "bg-emerald-500/20 text-emerald-400"
              : isBear
                ? "bg-rose-500/20 text-rose-400"
                : "bg-amber-500/20 text-amber-400";

            return (
              <div
                key={reg.regime}
                data-testid="regime-card"
                className={`flex flex-col justify-between rounded border p-3.5 transition-all ${borderCol}`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h4 className="text-[12.5px] font-bold text-ink">{reg.regime}</h4>
                      <p className="text-[10.5px] text-ink-muted">{REGIME_WORDS[reg.regime] ?? reg.description}</p>
                    </div>
                    <span className={`shrink-0 whitespace-nowrap rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${badgeCol}`}>
                      {plural(reg.total_trades, "trade")}
                    </span>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <span className="text-[10px] text-ink-faint">Net P/L</span>
                      <p className={`font-mono text-sm font-bold ${tone(reg.total_pnl)}`}>{pnl(reg.total_pnl)}</p>
                    </div>

                    <div>
                      <span className="text-[10px] text-ink-faint">Trades won</span>
                      <p className="font-mono text-sm font-bold text-ink">{won(reg.win_rate)}</p>
                    </div>

                    <div>
                      <span className="text-[10px] text-ink-faint">Profit factor</span>
                      <p className="font-mono font-semibold text-ink">{ratio(reg.profit_factor)}</p>
                    </div>

                    <div>
                      <span className="text-[10px] text-ink-faint">Expectancy</span>
                      <p className="font-mono font-semibold text-ink">{reg.expectancy != null ? expectancyWords(reg.expectancy) : MISSING}</p>
                    </div>
                  </div>
                </div>

                <div className="mt-3 border-t border-line/50 pt-2 text-[10px] text-ink-faint">
                  Average return per trade{" "}
                  <span className="font-mono font-semibold text-ink-muted">{avgReturn(reg.avg_return_pct)}</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Sector Breakdown */}
      <div className="rounded border border-line bg-surface p-4 shadow-sm">
        <div className="border-b border-line pb-3">
          <h3 className="text-sm font-semibold text-ink">Results by sector</h3>
          <p className="text-[11px] text-ink-muted">Net profit of closed trades, and the share that made money, by sector</p>
        </div>

        {/* Sector Visual Bars */}
        <div className="mt-4 space-y-2.5">
          {data.sectors.map((sec) => {
            const barWidthPct = Math.min(
              100,
              Math.max(4, Math.round((Math.abs(sec.total_pnl) / maxSectorPnl) * 100)),
            );

            return (
              <div key={sec.sector} className="space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-x-3 text-[11px]">
                  <span className="font-medium text-ink">{sec.sector}</span>
                  <div className="flex items-center gap-3 font-mono text-[10.5px]">
                    <span className="whitespace-nowrap text-ink-muted">
                      {plural(sec.total_trades, "trade")}, {won(sec.win_rate)} won
                    </span>
                    <span className={`whitespace-nowrap font-bold ${tone(sec.total_pnl)}`}>{pnl(sec.total_pnl)}</span>
                  </div>
                </div>

                {/* Bar */}
                <div className="h-2 w-full overflow-hidden rounded-full bg-surface-sunk border border-line/40">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${sec.total_pnl >= 0 ? "bg-accent" : "bg-danger"}`}
                    style={{ width: `${barWidthPct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>

        <div data-testid="sector-table" className="mt-5 border-t border-line pt-4">
          <DataTable<SectorAttribution>
            rows={data.sectors}
            columns={SECTOR_COLUMNS}
            viewId="run-attribution.sectors"
            getRowId={(r) => r.sector}
            persistColumns={false}
            showColumnToggle={false}
            showDensityToggle={false}
            emptyLabel={notRecordedReason || "No closed trades with a sector"}
          />
        </div>
      </div>

      {/* Industry Drilldown Table */}
      {data.industries.length > 0 ? (
        <div className="rounded border border-line bg-surface p-4 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <div>
              <h3 className="text-sm font-semibold text-ink">Results by industry</h3>
              <p className="text-[11px] text-ink-muted">Each industry's closed trades and the share that made money</p>
            </div>
            <Input
              type="text"
              value={industrySearch}
              onChange={(e) => setIndustrySearch(e.target.value)}
              aria-label="Search industries and sectors"
              placeholder="Search industry or sector..."
              className="h-9 w-full sm:w-64"
            />
          </div>

          <div data-testid="industry-table" className="mt-3">
            <DataTable<IndustryAttribution>
              rows={filteredIndustries}
              columns={INDUSTRY_COLUMNS}
              viewId="run-attribution.industries"
              getRowId={(r) => `${r.sector}/${r.industry}`}
              persistColumns={false}
              showColumnToggle={false}
              showDensityToggle={false}
              emptyLabel="No industry matches the search"
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
