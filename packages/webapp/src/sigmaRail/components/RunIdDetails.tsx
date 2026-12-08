import { CopyIdBadge } from "./CopyIdBadge";

/**
 * A run's and its strategy's ids, for support and the SigmaRail MCP, behind a plain Details
 * (issue #516): the run header carries no internal names or database queries.
 */
export function RunIdDetails({ runId, strategyId }: { runId: string; strategyId?: string | null }) {
  return (
    <details data-testid="run-details" className="text-[11px] text-ink-muted">
      <summary className="cursor-pointer select-none hover:text-ink">Details</summary>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        <CopyIdBadge id={runId} label="Run ID" truncate={false} />
        {strategyId ? <CopyIdBadge id={strategyId} label="Strategy ID" head={12} tail={8} /> : null}
      </div>
    </details>
  );
}
