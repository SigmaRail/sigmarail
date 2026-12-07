import { Button } from "@sb/webapp-core/components/ui/button";

import type { V3SlotKey } from "./v3Document";

const SLOT_NAMES: Record<Exclude<V3SlotKey, "universe">, string> = {
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

/**
 * What a slot other than Universe can show before a run (#506): nothing yet, because its rules
 * act on positions and run state. Says so, with the Run backtest button beside it (#436).
 */
export function V3RunAfterBacktest({
  slot,
  canRun,
  reason,
  onRun,
}: {
  slot: Exclude<V3SlotKey, "universe">;
  /** True for a saved strategy with no unsaved edits. */
  canRun: boolean;
  /** Why the button is disabled, when it is. */
  reason?: string;
  onRun: () => void;
}) {
  return (
    <div
      data-testid={`run-after-backtest-${slot}`}
      className="flex flex-wrap items-center justify-between gap-2 rounded border border-line bg-surface-muted px-3 py-2 text-[12px] text-ink"
    >
      <span>
        {SLOT_NAMES[slot]} results appear after a backtest: they depend on positions and run state.
        {!canRun && reason ? <span className="text-ink-muted"> {reason}</span> : null}
      </span>
      <Button type="button" size="sm" variant="outline" disabled={!canRun} onClick={onRun}>
        Run backtest
      </Button>
    </div>
  );
}
