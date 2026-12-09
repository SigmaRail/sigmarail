import type { ReactNode, UIEvent } from "react";
import type { ChartOrigin } from "../routes";
import { TickerLink } from "./TickerLink";
import { cn } from "../lib/utils";
import type { OrderDirection } from "../types";
import { StockIntrospectionPanel } from "./workbench/StockIntrospectionPanel";
import { Button } from "@sb/webapp-core/components/ui/button";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";

export type MembershipRow = Record<string, unknown>;

function tickerOf(row: MembershipRow): string {
  return String(row.ticker ?? "")
    .trim()
    .toUpperCase();
}

/** MarketSurge chart under membership tables — Universe, Alpha, Screens. */
export function MembershipTickerInspect({
  ticker,
  asOfDate,
  onClose,
  onOpenFullChart,
}: {
  ticker: string;
  asOfDate: string;
  onClose: () => void;
  onOpenFullChart?: () => void;
  /** @deprecated Unused — kept so callers can drop props gradually. */
  row?: MembershipRow | null;
  /** @deprecated Unused. */
  conditionCols?: string[];
  /** @deprecated Unused. */
  boolAliases?: ReadonlySet<string> | readonly string[];
  /** @deprecated Unused. */
  chartHeight?: number;
}) {
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <aside className="h-[100dvh] w-full border-l border-line bg-surface shadow-2xl sm:w-[min(92vw,42rem)] lg:w-[min(58vw,52rem)]" aria-label={`${ticker} stock review`}>
        <StockIntrospectionPanel
          ticker={ticker}
          asOfDate={asOfDate}
          compact
          showOverview
          onClose={onClose}
          className="h-full"
        />
      </aside>
    </div>
  );
}

/** Compact as-of membership table with clickable tickers (shared surfaces). */
export function MembershipAsOfTable({
  columns,
  rows,
  sortField,
  sortDir,
  sortableCols,
  selectedTicker,
  onSelectTicker,
  onSort,
  onScroll,
  loading = false,
  emptyLabel = "No members for this date.",
  hint,
  columnLabels,
  formatCell,
  density = "compact",
  scrollMode = "contained",
  tickerLink,
  headerMenu,
  headerEnd,
  columnTitles,
}: {
  columns: string[];
  rows: MembershipRow[];
  sortField: string;
  sortDir: OrderDirection;
  sortableCols?: ReadonlySet<string>;
  selectedTicker: string | null;
  onSelectTicker: (ticker: string) => void;
  onSort: (col: string) => void;
  onScroll?: (e: UIEvent<HTMLDivElement>) => void;
  loading?: boolean;
  emptyLabel?: string;
  hint?: string;
  columnLabels?: Readonly<Record<string, string>>;
  formatCell?: (column: string, value: unknown, row: MembershipRow) => ReactNode;
  density?: "compact" | "comfortable";
  /** Use page scrolling for screener flows; keep the table's internal scroll for embedded probes. */
  scrollMode?: "contained" | "page";
  /** The date and origin a ticker's chart link carries (issue #473). */
  tickerLink?: { asOf?: string | null; from?: ChartOrigin | null };
  /** A control beside a column's label, e.g. the Universe table's ⋯ menu (#833). */
  headerMenu?: (col: string) => ReactNode;
  /** A last header cell after the columns, e.g. + Column (#833). */
  headerEnd?: ReactNode;
  /** A column's hover text, e.g. its raw name and expression. */
  columnTitles?: Readonly<Record<string, string>>;
}) {
  const readable = density === "comfortable";
  const canSort = (col: string) =>
    sortableCols ? sortableCols.has(col) : col !== "exchange";
  const isNumericColumn = (col: string) => {
    const value = rows.find((row) => row[col] != null)?.[col];
    return typeof value === "number" ||
      (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value)));
  };
  const plainLabel = (col: string) =>
    columnLabels?.[col] ?? (readable ? col.replaceAll("_", " ") : col);
  // Editable headers carry long served titles; they wrap rather than widen the table (#833).
  const columnLabel = (col: string) =>
    headerMenu ? <span className="inline-block max-w-[9rem] whitespace-normal text-left leading-tight">{plainLabel(col)}</span> : plainLabel(col);

  return (
    <div className="space-y-1">
      <div
        className={cn(
          "min-w-0 rounded border border-line bg-surface",
          scrollMode === "contained" ? "max-h-52 overflow-auto" : "overflow-x-auto",
          readable && scrollMode === "contained" && "max-h-64",
        )}
        onScroll={onScroll}
      >
        <WorkspaceTable className={cn("w-full min-w-max text-left font-mono text-[10px]", readable && "font-sans text-xs")}>
          <WorkspaceTableHeader>
            <WorkspaceTableRow>
              {columns.map((col) => {
                const sortable = canSort(col);
                const active = sortField === col;
                if (!sortable) {
                  return (
                    <WorkspaceTableHead
                      key={col}
                      className={cn("sticky top-0 bg-surface px-1 py-0.5 font-normal text-ink-faint", col === "ticker" && "left-0 z-[2]", readable && "whitespace-nowrap px-2 py-1.5 font-medium", readable && isNumericColumn(col) && "text-right")}
                    >
                      <span className="group/col inline-flex items-center gap-0.5" title={columnTitles?.[col]}>
                        {columnLabel(col)}
                        {headerMenu?.(col)}
                      </span>
                    </WorkspaceTableHead>
                  );
                }
                return (
                  <WorkspaceTableHead
                    key={col}
                    className={cn("sticky top-0 bg-surface px-1 py-0.5 font-normal", col === "ticker" && "left-0 z-[2]", readable && "whitespace-nowrap px-2 py-1.5 font-medium", readable && isNumericColumn(col) && "text-right")}
                  >
                    <span className="group/col inline-flex items-center gap-0.5">
                    <Button
                      type="button"
                      onClick={() => onSort(col)}
                      variant="ghost"
                      size="sm"
                      className={cn(
                        "h-auto gap-0.5 p-0 text-[10px]",
                        readable && "text-xs",
                        active ? "text-ink font-semibold" : "text-ink-faint",
                      )}
                      title={columnTitles?.[col] ?? `Sort by ${col}`}
                    >
                      {columnLabel(col)}
                      {active ? (
                        <span aria-hidden>{sortDir === "desc" ? "▼" : "▲"}</span>
                      ) : null}
                    </Button>
                    {headerMenu?.(col)}
                    </span>
                  </WorkspaceTableHead>
                );
              })}
              {headerEnd ? (
                <WorkspaceTableHead className={cn("sticky top-0 bg-surface px-1 py-0.5 font-normal", readable && "px-2 py-1.5")}>
                  {headerEnd}
                </WorkspaceTableHead>
              ) : null}
            </WorkspaceTableRow>
          </WorkspaceTableHeader>
          <WorkspaceTableBody>
            {rows.map((row, i) => {
              const ticker = tickerOf(row);
              const selected = selectedTicker === ticker;
              return (
                <WorkspaceTableRow
                  key={`${ticker}-${i}`}
                  className={cn(
                    "group border-t border-line/60",
                    selected && "bg-accent/10",
                  )}
                >
                  {columns.map((col) =>
                    col === "ticker" ? (
                      <WorkspaceTableCell
                        key={col}
                        // The ticker stays in view while the other columns scroll sideways (#750, phone).
                        className={cn("sticky left-0 z-[1] bg-surface px-1 py-0.5", readable && "whitespace-nowrap px-2 py-1.5")}
                      >
                        {/* The cell must be opaque to cover what scrolls under it, so this layer
                            repeats the row's own selected and hover colours on top (#827 review). */}
                        <span
                          aria-hidden="true"
                          data-ticker-shade=""
                          className={cn("pointer-events-none absolute inset-0 group-hover:bg-muted/50", selected && "bg-accent/10")}
                        />
                        <TickerLink
                          ticker={ticker}
                          asOf={tickerLink?.asOf}
                          from={tickerLink?.from}
                          onOpen={onSelectTicker}
                          className={cn(
                            "relative text-[10px] font-semibold underline-offset-2",
                            selected ? "text-accent" : "text-ink",
                          )}
                          title={`Chart ${ticker}`}
                        />
                      </WorkspaceTableCell>
                    ) : (
                      <WorkspaceTableCell key={col} className={cn("px-1 py-0.5 text-ink", readable && "whitespace-nowrap px-2 py-1.5", readable && isNumericColumn(col) && "text-right font-mono tabular-nums")}>
                        {formatCell ? formatCell(col, row[col], row) : String(row[col] ?? "")}
                      </WorkspaceTableCell>
                    ),
                  )}
                  {headerEnd ? <WorkspaceTableCell aria-hidden="true" /> : null}
                </WorkspaceTableRow>
              );
            })}
            {!loading && !rows.length && (
              <WorkspaceTableRow>
                <WorkspaceTableCell
                  colSpan={Math.max(columns.length + (headerEnd ? 1 : 0), 1)}
                  className="px-1 py-2 text-ink-faint"
                >
                  {emptyLabel}
                </WorkspaceTableCell>
              </WorkspaceTableRow>
            )}
          </WorkspaceTableBody>
        </WorkspaceTable>
      </div>
      {hint ? (
        <p className="font-mono text-[10px] text-ink-faint">{hint}</p>
      ) : null}
    </div>
  );
}
