import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import { useMemo } from "react";
import type { MonthlyReturnsResponse } from "../types";
import { formatNumber, formatPercent } from "../lib/format";
import { PanelState, type PanelStatus } from "./PanelState";

const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function getCellColor(val: number | undefined): string {
  if (val == null) return "text-ink-faint bg-surface/30";
  if (val >= 0.05) return "bg-positive text-background font-bold";
  if (val >= 0.02) return "bg-positive-soft text-positive font-semibold ring-1 ring-inset ring-positive/40";
  if (val > 0) return "bg-positive-soft text-positive";
  if (val <= -0.05) return "bg-negative text-background font-bold";
  if (val <= -0.02) return "bg-negative-soft text-negative font-semibold ring-1 ring-inset ring-negative/40";
  if (val < 0) return "bg-negative-soft text-negative";
  return "text-ink-muted bg-surface/40";
}

/** A month's return as the page writes returns: one decimal, signed, zero unsigned (#1003). */
function formatCell(val: number | undefined): string {
  return formatPercent(val, { sign: "always" });
}

/** A month cell: empty for a month outside the run, which has no return to miss (designer, #1003). */
function monthCell(val: number | undefined): string {
  return val == null ? "" : formatCell(val);
}

export function MonthlyReturnsHeatmap({
  data,
  status,
  showHeading = true,
}: {
  data: MonthlyReturnsResponse | undefined;
  /** The data's load state (#1000): loading, failed or refused shows here; empty is drawn below. */
  status?: PanelStatus;
  /** False where the page around it already names the section. */
  showHeading?: boolean;
}) {
  const years = useMemo(() => {
    if (!data?.years || data.years.length === 0) return [];
    return [...data.years].sort((a, b) => b - a); // Descending years
  }, [data]);

  if (status && status.kind !== "ready" && status.kind !== "empty") {
    return (
      <div className="mb-4 rounded border border-line bg-surface">
        <PanelState size="inline" testId="monthly-returns-state" status={status} />
      </div>
    );
  }

  const heading = showHeading ? (
    <h3 className="text-[12px] uppercase tracking-wider font-semibold text-heading">Monthly returns</h3>
  ) : null;

  if (!data || years.length === 0) {
    return (
      <section className="mb-4">
        {heading}
        <PanelState
          size="inline"
          className="mt-2 rounded border border-line bg-surface p-4"
          testId="monthly-returns-state"
          status={{ kind: "empty", text: "Monthly returns aren't available for this run." }}
        />
      </section>
    );
  }

  return (
    <section className="mb-4">
      <div className="flex items-center justify-between">
        {heading}
        <span className="text-[11px] text-ink-muted">
          Profitable months:{" "}
          <span className="font-semibold text-positive">
            {formatNumber(data.win_months)} of {formatNumber(data.total_months)} ({formatPercent(data.win_rate_months, { digits: 0 })})
          </span>
        </span>
      </div>

      <div className="mt-2 overflow-x-auto rounded border border-line bg-surface">
        <WorkspaceTable className="min-w-[760px] text-center text-[11px]">
          <WorkspaceTableHeader className="border-b border-line bg-surface-sunk text-ink-faint">
            <WorkspaceTableRow>
              <WorkspaceTableHead className="px-2 py-1.5 text-left font-medium">Year</WorkspaceTableHead>
              {MONTH_NAMES.map((m) => (
                <WorkspaceTableHead key={m} className="px-1.5 py-1.5 font-medium">
                  {m}
                </WorkspaceTableHead>
              ))}
              <WorkspaceTableHead className="border-l border-line px-2 py-1.5 font-semibold text-ink">
                Total
              </WorkspaceTableHead>
            </WorkspaceTableRow>
          </WorkspaceTableHeader>
          <WorkspaceTableBody>
            {years.map((yr) => {
              const yrStr = String(yr);
              const months = data.matrix[yrStr] || {};
              const ytd = months["YTD"];
              return (
                <WorkspaceTableRow key={yr} className="border-t border-line/60 hover:bg-surface-sunk/40">
                  <WorkspaceTableCell className="px-2 py-1 text-left font-mono font-medium text-ink">
                    {yr}
                  </WorkspaceTableCell>
                  {MONTH_NAMES.map((_, idx) => {
                    const moKey = String(idx + 1);
                    const val = months[moKey];
                    return (
                      <WorkspaceTableCell
                        key={idx}
                        className={`px-1 py-1 font-mono text-[10.5px] tabular-nums transition-colors ${getCellColor(
                          val,
                        )}`}
                        title={val != null ? `${MONTH_NAMES[idx]} ${yr}: ${formatCell(val)}` : undefined}
                      >
                        {monthCell(val)}
                      </WorkspaceTableCell>
                    );
                  })}
                  <WorkspaceTableCell
                    className={`border-l border-line px-2 py-1 font-mono text-[11px] font-bold tabular-nums ${getCellColor(
                      ytd,
                    )}`}
                    title={`${yr} total: ${formatCell(ytd)}`}
                  >
                    {formatCell(ytd)}
                  </WorkspaceTableCell>
                </WorkspaceTableRow>
              );
            })}
          </WorkspaceTableBody>
        </WorkspaceTable>
      </div>
    </section>
  );
}
