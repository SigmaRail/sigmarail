import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { cancelBacktestJob } from "../api/backtests";
import { runProgressFraction, runProgressLine, runStatusWord } from "../lib/runListWords";
import type { BacktestJobListItem } from "../types";

function formatSeconds(sec: number | null | undefined): string {
  if (sec == null || sec <= 0) return "0s";
  const whole = Math.round(sec);
  const m = Math.floor(whole / 60);
  const s = whole % 60;
  if (m === 0) return `${s}s`;
  return `${m}m ${s}s`;
}

export function ActiveBacktestBanner({
  jobs,
  strategyNames = {},
  onViewLog,
}: {
  jobs: BacktestJobListItem[];
  /** Each strategy's name by its id, so a run reads by its strategy's name, not its id (#861). */
  strategyNames?: Record<string, string>;
  onViewLog: (jobId: string, irId?: string | null, status?: string) => void;
}) {
  const queryClient = useQueryClient();
  const [cancellingId, setCancellingId] = useState<string | null>(null);

  const activeJobs = jobs.filter(
    (j) => j.status === "running" || j.status === "pending",
  );

  const cancelMutation = useMutation({
    mutationFn: (jobId: string) => cancelBacktestJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["backtest-jobs"] });
      setCancellingId(null);
    },
    onError: () => {
      setCancellingId(null);
    },
  });

  if (activeJobs.length === 0) return null;

  return (
    <div className="space-y-2 border-b border-line bg-surface-sunk/70 p-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2.5 w-2.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-75" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-accent" />
          </span>
          <h3 className="text-[12px] font-bold text-ink">
            Runs in progress ({activeJobs.length})
          </h3>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
        {activeJobs.map((job) => {
          const isRunning = job.status === "running";
          // Where the run is, in the server's words (#861); the bar moves only while it simulates.
          const line = runProgressLine(job) ?? (isRunning ? "Running" : "Queued");
          const fraction = runProgressFraction(job);
          const pct = fraction == null ? null : Math.round(fraction * 100);
          const name = (job.ir_id && strategyNames[job.ir_id]) || null;

          return (
            <div
              key={job.job_id}
              className="flex flex-col justify-between rounded border border-line bg-surface p-3 shadow-sm"
            >
              <div>
                {/* Header */}
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span data-testid="active-run-name" className="truncate text-[12px] font-semibold text-ink">
                        {name ?? "Strategy not recorded"}
                      </span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold ${
                          isRunning
                            ? "bg-accent/20 text-accent-ink"
                            : "bg-warn/20 text-warn"
                        }`}
                      >
                        {runStatusWord(job.status)}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate font-mono text-[10px] text-ink-faint" title={`Run ${job.job_id}`}>
                      run {job.job_id.slice(0, 8)}…{job.job_id.slice(-4)}
                    </p>
                  </div>

                  <div className="grid grid-cols-2 gap-1.5 sm:flex sm:items-center">
                    <Button
                      type="button"
                      onClick={() => onViewLog(job.job_id, job.ir_id, job.status)}
                      variant="outline"
                      size="sm"
                      className="h-8 min-h-8 px-2 text-xs"
                      title="View live container log"
                    >
                      Live log
                    </Button>
                    <Button
                      type="button"
                      disabled={cancellingId === job.job_id}
                      onClick={() => {
                        if (window.confirm(`Are you sure you want to abort backtest ${job.job_id.slice(0, 8)}?`)) {
                          setCancellingId(job.job_id);
                          cancelMutation.mutate(job.job_id);
                        }
                      }}
                      variant="destructive"
                      size="sm"
                      className="h-8 min-h-8 px-2 text-xs"
                      title="Abort this backtest"
                    >
                      {cancellingId === job.job_id ? "Aborting…" : "Abort"}
                    </Button>
                  </div>
                </div>

                {/* Where the run is and, while it simulates, how far (#861). No raw log line:
                    the full log stays behind Live Log. */}
                <div className="mt-3 space-y-1.5">
                  <div className="flex items-baseline justify-between gap-2 text-[11px]">
                    <span data-testid="active-run-progress" className="text-ink">
                      {line}
                    </span>
                    {pct != null ? <span className="font-mono text-[10px] text-ink-muted">{pct}%</span> : null}
                  </div>
                  <div
                    role="progressbar"
                    aria-label={line}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={pct ?? undefined}
                    className="h-2 w-full overflow-hidden rounded-full border border-line/60 bg-surface-sunk"
                  >
                    {pct != null ? (
                      <div className="h-full bg-accent transition-all duration-500 ease-out" style={{ width: `${Math.max(pct, 2)}%` }} />
                    ) : (
                      // No percent yet: the bar pulses to show the run is live, not a loading placeholder.
                      <div data-pulse="status" className="h-full w-1/4 animate-pulse rounded-full bg-accent/40" />
                    )}
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-ink-faint">
                    <span>
                      Period: {job.start_date || "—"} → {job.end_date || "—"}
                    </span>
                    {isRunning ? (
                      <span>
                        Elapsed: <span className="font-mono text-ink-muted">{formatSeconds(job.elapsed_seconds)}</span>
                        {job.estimated_remaining_seconds != null && job.estimated_remaining_seconds > 0 ? (
                          <>
                            {" "}
                            · about <span className="font-mono text-ink-muted">{formatSeconds(job.estimated_remaining_seconds)}</span> left
                          </>
                        ) : null}
                      </span>
                    ) : null}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
