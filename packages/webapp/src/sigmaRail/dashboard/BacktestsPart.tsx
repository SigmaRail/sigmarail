/**
 * The Dashboard's backtests (issue 1654): the runs that are running or waiting, read from the
 * same jobs as Runs. A row opens its run on Runs; stopping a run and its log stay there.
 */

import { useMemo, useRef, type MouseEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchBacktestJobs } from "../api/backtests";
import { DataTable, type GridColumn } from "../components/DataTable";
import { PanelState, panelStatus } from "../components/PanelState";
import { isNewTabClick, useLocaleHref } from "../components/TickerLink";
import { formatDateRange } from "../lib/format";
import { runProgressFraction, runProgressLine, runStatusWord, runTimeLabel } from "../lib/runListWords";
import { backtestRunPath, TAB_PATHS } from "../routes";
import type { BacktestJobListItem } from "../types";
import { finishedToday, runIdOf, runningAndWaiting, timeLeftWords, UNKNOWN } from "./backtestRows";
import { columnsThatFit, type Drop } from "./columnsByWidth";
import { NOT_RECORDED } from "./DeployedStrategies";
import { Part, PartLine, Said, TABLE } from "./parts";

export const NO_BACKTEST = "No backtest is running or waiting.";

/** The columns left out as the table narrows: when it started, then its period; at phone width the status goes under the name. */
export const BACKTEST_DROPS: Drop[] = [
  { id: "started", below: 900 },
  { id: "period", below: 760 },
  { id: "status", below: 560 },
  { id: "left", below: 560 },
];
const PHONE = 560;

type Row = { job: BacktestJobListItem; name: string; href: string };

const progressWords = (job: BacktestJobListItem) => runProgressLine(job) ?? runStatusWord(job.status);

/** Where the run is, over a thin bar that moves while it simulates. A waiting run has no bar. */
function Progress({ job }: { job: BacktestJobListItem }) {
  const line = progressWords(job);
  const fraction = runProgressFraction(job);
  const pct = fraction == null ? null : Math.round(fraction * 100);
  return (
    <div className="min-w-28 max-w-64 whitespace-normal font-sans">
      <span data-testid="backtest-progress" className="text-[11px] text-ink">
        {line}
      </span>
      {job.status === "running" ? (
        <div role="progressbar" aria-label={line} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} className="mt-1 h-1.5 w-full overflow-hidden rounded-full border border-line/60 bg-surface-sunk">
          {pct != null ? (
            <div className="h-full bg-accent transition-all duration-500 ease-out" style={{ width: `${Math.max(pct, 2)}%` }} />
          ) : (
            // No share done yet: the bar pulses to show the run is live.
            <div data-pulse="status" className="h-full w-1/4 animate-pulse rounded-full bg-accent/40" />
          )}
        </div>
      ) : null}
    </div>
  );
}

function backtestColumns(onOpen: (event: MouseEvent, row: Row) => void, phone: boolean): GridColumn<Row>[] {
  return [
    {
      id: "strategy",
      label: "Strategy",
      accessor: (row) => row.name,
      always: true,
      cell: (row) => (
        <div className="w-36 min-w-0 font-sans sm:w-64">
          <a href={row.href} title={row.name} onClick={(event) => onOpen(event, row)} className="flex min-h-10 items-center text-[12px] font-medium text-ink hover:underline sm:min-h-0">
            <span className="truncate">{row.name}</span>
          </a>
          {phone ? <span className="block pb-1 text-[10px] text-ink-muted">{runStatusWord(row.job.status)}</span> : null}
        </div>
      ),
    },
    { id: "status", label: "Status", accessor: (row) => row.job.status, cell: (row) => runStatusWord(row.job.status) },
    { id: "progress", label: "Progress", accessor: (row) => row.job.progress_pct, cell: (row) => <Progress job={row.job} /> },
    { id: "period", label: "Period", accessor: (row) => row.job.start_date, cell: (row) => (row.job.start_date || row.job.end_date ? formatDateRange(row.job.start_date, row.job.end_date) : UNKNOWN) },
    {
      id: "started",
      label: "Started",
      accessor: (row) => row.job.started_at,
      cell: (row) =>
        row.job.status === "running" ? (
          runTimeLabel(row.job.started_at) ?? UNKNOWN
        ) : (
          // A waiting run has not started: the time it was queued, under that word.
          <>
            <span className="block font-sans text-[10px] text-ink-muted">Queued</span>
            {runTimeLabel(row.job.submitted_at) ?? UNKNOWN}
          </>
        ),
    },
    { id: "left", label: "Time left", accessor: (row) => row.job.estimated_remaining_seconds, cell: (row) => (row.job.status === "running" ? timeLeftWords(row.job.estimated_remaining_seconds) : UNKNOWN) },
  ];
}

/** How many jobs the page asks for, newest first. */
export const JOBS_ASKED = 50;
/** How often the page asks again: while something is live, and otherwise. */
export const LIVE_MS = 2500;
export const IDLE_MS = 5000;

/** `names` is each strategy's name by its id, from the finished runs; `width` the room the table has. */
export function BacktestsPart({ names, width }: { names: Record<string, string>; width: number | null }) {
  const navigate = useNavigate();
  const href = useLocaleHref();
  const query = useQuery({
    queryKey: ["backtest-jobs", "dashboard"],
    queryFn: () => fetchBacktestJobs(JOBS_ASKED),
    // Often while a run is live, so its row moves; otherwise often enough that a new run shows within 5 seconds.
    refetchInterval: (q) => ((q.state.data ?? []).some((job) => job.status === "pending" || job.status === "running") ? LIVE_MS : IDLE_MS),
  });
  const status = panelStatus(query, { what: "your backtests" });
  const jobs = useMemo(() => query.data ?? [], [query.data]);
  const rows = useMemo<Row[]>(
    () => runningAndWaiting(jobs).map((job) => ({ job, name: job.strategy_title || (job.ir_id && names[job.ir_id]) || NOT_RECORDED, href: href(backtestRunPath(runIdOf(job))) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- href is made anew each render and reads only the locale
    [jobs, names],
  );
  const go = useRef(navigate);
  go.current = navigate;
  const phone = width !== null && width < PHONE;
  const columns = useMemo(
    () =>
      columnsThatFit(
        backtestColumns((event, row) => {
          // The row opens the run too, so the link's own press is not also the row's.
          event.stopPropagation();
          if (isNewTabClick(event)) return;
          event.preventDefault();
          go.current(row.href);
        }, phone),
        width,
        BACKTEST_DROPS,
      ),
    [width, phone],
  );
  const runsHref = href(TAB_PATHS.runs);
  const toRuns = (event: MouseEvent) => {
    if (isNewTabClick(event)) return;
    event.preventDefault();
    navigate(runsHref);
  };
  // Counted only when the server gave every job it has: a full answer may leave some out.
  const finished = jobs.length < JOBS_ASKED ? finishedToday(jobs) : 0;
  const link = "inline-flex min-h-10 items-center text-accent-ink underline sm:min-h-0";
  const finishedLink =
    finished > 0 ? (
      <a data-testid="backtests-finished-today" href={runsHref} onClick={toRuns} className={link}>
        {finished} finished today
      </a>
    ) : null;
  if (status.kind !== "ready" || rows.length === 0) {
    return (
      <PartLine title="Backtests" testId="dashboard-backtests">
        {status.kind !== "ready" ? (
          <PanelState size="inline" testId="dashboard-backtests-state" status={status} />
        ) : (
          <>
            <Said>{NO_BACKTEST}</Said>
            <a href={runsHref} onClick={toRuns} className={link}>
              Runs
            </a>
            {finishedLink}
          </>
        )}
      </PartLine>
    );
  }
  return (
    <Part title="Backtests" testId="dashboard-backtests">
      <DataTable rows={rows} columns={columns} viewId="dashboard-backtests" getRowId={(row) => row.job.job_id} onRowClick={(row) => navigate(row.href)} {...TABLE} />
      {finishedLink ? <p className="border-t px-3 py-1 text-[12px]">{finishedLink}</p> : null}
    </Part>
  );
}
