import { useMemo } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import type { BacktestSpecSummary } from "../../types";

/**
 * Read-only view of a saved strategy the schema 2 editors must not load (ADR 0025).
 *
 * Legacy strategies are history: they are shown, never edited, compiled, validated or
 * submitted. Version 3 documents are shown here until Studio has version 3 slot editors.
 */
export function StoredStrategyReadOnly({ spec }: { spec: BacktestSpecSummary }) {
  const isV3 = spec.schema_status === "v3";
  const documentJson = useMemo(() => {
    const raw = spec.spec ?? (spec.algorithm_json ? safeParse(spec.algorithm_json) : null);
    return JSON.stringify(raw ?? {}, null, 2);
  }, [spec.spec, spec.algorithm_json]);

  return (
    <Card className="space-y-3 rounded-lg p-3.5 shadow-sm" data-testid="stored-strategy-read-only">
      <div
        role="status"
        className={
          isV3
            ? "rounded border border-line bg-surface-raised/40 px-3 py-2 text-[12px] text-ink"
            : "rounded border border-warn/30 bg-warn-soft px-3 py-2 text-[12px] text-warn"
        }
      >
        {isV3 ? (
          <>
            <strong>Version 3 strategy.</strong> Studio shows it read-only until the version 3 slot
            editors are available. Validate, save and backtest it through SigmaRail MCP.
          </>
        ) : (
          <>
            <strong>Legacy strategy, not editable.</strong> It was saved before strategy document
            version 3 and is kept as read-only history (ADR 0025). Write a new version 3 strategy
            to continue this idea.
          </>
        )}
      </div>
      <pre
        aria-label="Stored strategy document"
        className="max-h-[60vh] overflow-auto rounded border border-line bg-surface-sunk p-3 font-mono text-[11px] leading-relaxed text-ink"
      >
        {documentJson}
      </pre>
    </Card>
  );
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
