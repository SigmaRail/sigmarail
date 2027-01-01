/**
 * Sector summary of a universe on one date: members, share and RS / score / ATR quartiles per
 * sector, with a filter and sortable columns. Shared by the schema 2 Universe card and the
 * version 3 Universe tab (issue #193).
 */

import { Fragment, useMemo, useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import type { UniverseSectorMetricSummary } from "../../types";
import { sectorColor } from "./sectorColors";

export type NumericSummary = UniverseSectorMetricSummary;

export type SectorSummary = {
  sector: string;
  /** Position in the caller's own order ("Rank order"). */
  alphaOrder: number;
  count: number;
  share: number;
  rs: NumericSummary | null;
  score: NumericSummary | null;
  atr: NumericSummary | null;
};

/** One sector of a server summary; `overall_score` is absent where the source has no score. */
export type SectorSummaryInput = {
  sector: string;
  count: number;
  rs_rating: NumericSummary | null;
  overall_score?: NumericSummary | null;
  atr_14_pct: NumericSummary | null;
};

export const UNKNOWN_SECTOR = "Unknown / unclassified";

type SectorSortKey =
  | "alpha"
  | "sector"
  | "count"
  | "share"
  | "rsMean"
  | "rsQ1"
  | "rsMedian"
  | "rsQ3"
  | "scoreQ1"
  | "scoreMedian"
  | "scoreQ3"
  | "atrMedian";

type MetricKey = Exclude<SectorSortKey, "alpha">;

const SECTOR_METRIC_COLUMNS: { key: MetricKey; label: string; align: "left" | "right"; score?: true }[] = [
  { key: "sector", label: "Sector", align: "left" },
  { key: "count", label: "Members", align: "right" },
  { key: "share", label: "Share", align: "right" },
  { key: "rsMean", label: "RS mean", align: "right" },
  { key: "rsQ1", label: "RS P25", align: "right" },
  { key: "rsMedian", label: "RS median", align: "right" },
  { key: "rsQ3", label: "RS P75", align: "right" },
  { key: "scoreQ1", label: "Score P25", align: "right", score: true },
  { key: "scoreMedian", label: "Score median", align: "right", score: true },
  { key: "scoreQ3", label: "Score P75", align: "right", score: true },
  { key: "atrMedian", label: "ATR P50", align: "right" },
];

/** Whole class names, so Tailwind sees each one (#810 review): compact tables keep no min width on a phone. */
const TABLE_MIN_WIDTH = {
  full: { score: "min-w-[1050px]", plain: "min-w-[720px]" },
  compact: { score: "sm:min-w-[1050px]", plain: "sm:min-w-[720px]" },
} as const;

function sectorSortValue(row: SectorSummary, key: MetricKey): string | number | null {
  switch (key) {
    case "sector": return row.sector;
    case "count": return row.count;
    case "share": return row.share;
    case "rsMean": return row.rs?.mean ?? null;
    case "rsQ1": return row.rs?.q1 ?? null;
    case "rsMedian": return row.rs?.median ?? null;
    case "rsQ3": return row.rs?.q3 ?? null;
    case "scoreQ1": return row.score?.q1 ?? null;
    case "scoreMedian": return row.score?.median ?? null;
    case "scoreQ3": return row.score?.q3 ?? null;
    case "atrMedian": return row.atr?.median ?? null;
  }
}

export function formatRating(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

export function rowSector(row: Record<string, unknown>): string {
  const raw = row.sector;
  return typeof raw === "string" && raw.trim() ? raw.trim() : UNKNOWN_SECTOR;
}

export function summarizeNumericField(rows: Record<string, unknown>[], field: string): NumericSummary | null {
  const values = rows
    .map((row) => row[field])
    .filter((value) => value != null && value !== "")
    .map(Number)
    .filter(Number.isFinite)
    .sort((a, b) => a - b);
  if (!values.length) return null;

  const quantile = (p: number) => {
    const position = (values.length - 1) * p;
    const lower = Math.floor(position);
    const upper = Math.ceil(position);
    return values[lower]! + (values[upper]! - values[lower]!) * (position - lower);
  };

  return {
    count: values.length,
    mean: values.reduce((sum, value) => sum + value, 0) / values.length,
    q1: quantile(0.25),
    median: quantile(0.5),
    q3: quantile(0.75),
  };
}

/**
 * Sector rows from a complete server-side summary. `alphaOrder` is the rank of each sector's
 * first member in `rankedRows` (rows that carry `sector`); sectors with no ranked row follow,
 * largest first. Without ranked rows the order is largest first.
 */
export function sectorSummariesFromServer(
  summary: { count: number; sectors: SectorSummaryInput[] },
  rankedRows: Record<string, unknown>[] = [],
): SectorSummary[] {
  const firstRank = new Map<string, number>();
  rankedRows.forEach((row, index) => {
    const sector = rowSector(row);
    if (!firstRank.has(sector)) firstRank.set(sector, index);
  });
  const total = summary.count;
  return [...summary.sectors]
    .sort((a, b) => {
      const left = firstRank.get(a.sector) ?? Number.POSITIVE_INFINITY;
      const right = firstRank.get(b.sector) ?? Number.POSITIVE_INFINITY;
      return left === right ? b.count - a.count || a.sector.localeCompare(b.sector) : left - right;
    })
    .map((item, alphaOrder) => ({
      sector: item.sector,
      alphaOrder,
      count: item.count,
      share: total ? item.count / total * 100 : 0,
      rs: item.rs_rating,
      score: item.overall_score ?? null,
      atr: item.atr_14_pct,
    }));
}

/** Sector rows from member rows already in rank order (first occurrence keeps the rank). */
export function sectorSummariesFromRows(rows: Record<string, unknown>[]): SectorSummary[] {
  const groups = new Map<string, Record<string, unknown>[]>();
  for (const row of rows) {
    const sector = rowSector(row);
    const members = groups.get(sector) ?? [];
    members.push(row);
    groups.set(sector, members);
  }
  return [...groups.entries()].map(([sector, members], alphaOrder): SectorSummary => ({
    sector,
    alphaOrder,
    count: members.length,
    share: rows.length ? members.length / rows.length * 100 : 0,
    rs: summarizeNumericField(members, "rs_rating"),
    score: summarizeNumericField(members, "overall_score"),
    atr: summarizeNumericField(members, "atr_14_pct"),
  }));
}

export function UniverseSectorSummaryTable({
  sectors,
  caption,
  rankLabel = "Rank order",
  title = "Sector summary",
  selectedSector = null,
  onSelectSector,
  membersOf,
  compactOnPhone = false,
}: {
  sectors: SectorSummary[];
  /** Shown beside the title: date, member total, medians. */
  caption?: ReactNode;
  /** Name of the callers' own order, shown while no column sort is active. */
  rankLabel?: string;
  title?: string;
  /** The sector the caller filters by (#750): its row shows pressed. */
  selectedSector?: string | null;
  /** Makes each sector name a button that picks it, or clears it when picked again (#750). */
  onSelectSector?: (sector: string | null) => void;
  /** A sector's member tickers, shown when its row is expanded inline (#750). */
  membersOf?: (sector: string) => string[];
  /** On a phone, only sector, members and share (#750); the rest from the `sm` width up. */
  compactOnPhone?: boolean;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [sectorFilter, setSectorFilter] = useState("");
  const [sectorSort, setSectorSort] = useState<{ key: SectorSortKey; direction: "asc" | "desc" }>({
    key: "alpha",
    direction: "asc",
  });
  // A source without a score (the version 3 screener) shows no score columns.
  const hasScore = sectors.some((row) => row.score != null);
  const columns = SECTOR_METRIC_COLUMNS.filter((column) => hasScore || !column.score);
  const metric = compactOnPhone ? "hidden sm:table-cell " : "";
  const isMetric = (key: MetricKey) => key !== "sector" && key !== "count" && key !== "share";

  const visibleSectors = useMemo(() => {
    const query = sectorFilter.trim().toLocaleLowerCase();
    const rows = sectors.filter((row) => !query || row.sector.toLocaleLowerCase().includes(query));
    const key = sectorSort.key;
    if (key === "alpha") return rows;
    const direction = sectorSort.direction === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const left = sectorSortValue(a, key);
      const right = sectorSortValue(b, key);
      if (left == null && right != null) return 1;
      if (right == null && left != null) return -1;
      if (left == null || right == null) return a.alphaOrder - b.alphaOrder;
      const comparison = typeof left === "string" && typeof right === "string"
        ? left.localeCompare(right)
        : Number(left) - Number(right);
      return comparison === 0 ? a.alphaOrder - b.alphaOrder : comparison * direction;
    });
  }, [sectors, sectorFilter, sectorSort]);

  function handleSectorSort(key: MetricKey) {
    setSectorSort((current) => current.key === key
      ? { key, direction: current.direction === "asc" ? "desc" : "asc" }
      : { key, direction: key === "sector" ? "asc" : "desc" });
  }

  const sortLabel = sectorSort.key === "alpha"
    ? rankLabel
    : `Sorted by ${SECTOR_METRIC_COLUMNS.find((column) => column.key === sectorSort.key)?.label ?? sectorSort.key} ${sectorSort.direction}`;

  return (
    <section
      aria-labelledby="universe-sector-mix-title"
      className="min-w-0 rounded-md border border-border/70 bg-surface/40 p-3"
      data-testid="universe-sector-mix"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 id="universe-sector-mix-title" className="text-xs font-semibold text-heading">
          {title}
        </h3>
        <p className="font-mono text-[10px] text-muted-foreground">
          {caption}
          {caption ? " · " : ""}
          {sortLabel}
        </p>
      </div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <input
          type="search"
          value={sectorFilter}
          onChange={(event) => setSectorFilter(event.target.value)}
          aria-label="Filter sectors"
          placeholder="Filter sectors…"
          className="h-8 w-full max-w-xs rounded border border-input bg-background px-2 text-xs text-foreground placeholder:text-muted-foreground"
        />
        {sectorSort.key !== "alpha" ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 px-2 text-[10px]"
            onClick={() => setSectorSort({ key: "alpha", direction: "asc" })}
          >
            Reset to {rankLabel.toLocaleLowerCase()}
          </Button>
        ) : null}
      </div>
      <div className="overflow-x-auto rounded border border-line">
        <table
          className={`w-full border-collapse text-left text-[11px] ${TABLE_MIN_WIDTH[compactOnPhone ? "compact" : "full"][hasScore ? "score" : "plain"]}`}
        >
          <thead className="bg-surface-sunk text-ink-muted">
            <tr>
              {columns.map(({ key, label, align }) => (
                <th
                  key={key}
                  scope="col"
                  aria-sort={sectorSort.key === key
                    ? sectorSort.direction === "asc" ? "ascending" : "descending"
                    : "none"}
                  className={`${isMetric(key) ? metric : ""}whitespace-nowrap border-b border-line px-2.5 py-2 font-semibold ${align === "right" ? "text-right" : "text-left"}`}
                >
                  <button
                    type="button"
                    className="hover:text-ink focus-visible:outline-none focus-visible:underline"
                    onClick={() => handleSectorSort(key)}
                  >
                    {label}{sectorSort.key === key ? (sectorSort.direction === "asc" ? " ↑" : " ↓") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleSectors.map(({ sector, count, share, rs, score, atr }) => {
              const picked = selectedSector === sector;
              const open = expanded === sector;
              const members = open && membersOf ? membersOf(sector) : [];
              return (
              <Fragment key={sector}>
              <tr
                data-sector={sector}
                className={`border-b border-line/70 last:border-0 hover:bg-surface-sunk/40 ${picked ? "bg-accent-soft" : ""}`}
              >
                <th scope="row" className="whitespace-nowrap px-2.5 py-2 font-medium text-ink">
                  <span className="inline-flex items-center gap-1">
                    {membersOf ? (
                      <button
                        type="button"
                        aria-expanded={open}
                        aria-label={`${open ? "Hide" : "Show"} ${sector} members`}
                        className="w-4 text-ink-muted hover:text-ink"
                        onClick={() => setExpanded(open ? null : sector)}
                      >
                        {open ? "▾" : "▸"}
                      </button>
                    ) : null}
                    {onSelectSector ? (
                      <button
                        type="button"
                        aria-pressed={picked}
                        title={picked ? "Show every sector below" : `Show only ${sector} below`}
                        className="rounded text-left hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
                        onClick={() => onSelectSector(picked ? null : sector)}
                      >
                        {sector}
                      </button>
                    ) : (
                      sector
                    )}
                  </span>
                </th>
                <td className="px-2.5 py-2 text-right font-mono tabular-nums">{count.toLocaleString()}</td>
                <td className="px-2.5 py-2 text-right font-mono tabular-nums sm:min-w-28">
                  <div className="flex items-center justify-end gap-2">
                    <span>{share.toFixed(1)}%</span>
                    <span className="hidden h-1.5 w-14 overflow-hidden rounded-full bg-muted sm:block" aria-hidden="true">
                      <span
                        className={`block h-full rounded-full ${sectorColor(sector).className}`}
                        style={{ width: `${share}%` }}
                      />
                    </span>
                  </div>
                </td>
                <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{rs ? rs.mean.toFixed(1) : "—"}</td>
                <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{rs ? formatRating(rs.q1) : "—"}</td>
                <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{rs ? formatRating(rs.median) : "—"}</td>
                <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{rs ? formatRating(rs.q3) : "—"}</td>
                {hasScore ? (
                  <>
                    <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{score ? score.q1.toFixed(1) : "—"}</td>
                    <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{score ? score.median.toFixed(1) : "—"}</td>
                    <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{score ? score.q3.toFixed(1) : "—"}</td>
                  </>
                ) : null}
                <td className={`${metric}px-2.5 py-2 text-right font-mono tabular-nums`}>{atr ? `${atr.median.toFixed(1)}%` : "—"}</td>
              </tr>
              {open ? (
                <tr data-sector-members={sector} className="border-b border-line/70">
                  <td colSpan={columns.length} className="px-2.5 py-2 font-mono text-[11px] text-ink-muted [overflow-wrap:anywhere]">
                    {members.length ? members.join(", ") : "No members loaded for this sector."}
                  </td>
                </tr>
              ) : null}
              </Fragment>
              );
            })}
            {!visibleSectors.length ? (
              <tr>
                <td colSpan={columns.length} className="px-3 py-5 text-center text-muted-foreground">
                  No sectors match this filter.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </section>
  );
}
