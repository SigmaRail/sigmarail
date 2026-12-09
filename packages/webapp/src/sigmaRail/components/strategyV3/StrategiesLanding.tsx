import { useEffect, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { readLastStrategy } from "../../lib/lastStrategy";
import { SpecLibraryModal } from "../workbench/SpecLibraryModal";

export type StrategiesLandingProps = {
  /** Open a saved strategy; `replace` when Strategies reopens the last one, so Back skips this page. */
  onOpen: (irId: string, options?: { replace?: boolean }) => void;
  /** Start a new unsaved draft from the worked example. */
  onStartFromExample: () => void;
  /** Start a new blank draft. */
  onNewBlank: () => void;
};

/**
 * Strategies with no strategy in the address (#715 C1): it reopens the strategy last opened in
 * this browser. With none, it offers the worked example or a blank strategy, instead of opening
 * a blank draft that starts out not runnable.
 */
export function StrategiesLanding({ onOpen, onStartFromExample, onNewBlank }: StrategiesLandingProps) {
  const [last] = useState(readLastStrategy);
  const [libraryOpen, setLibraryOpen] = useState(false);

  useEffect(() => {
    if (last) onOpen(last, { replace: true });
  }, [last, onOpen]);

  if (last) return null;
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised">
      <div className="mx-auto w-full max-w-xl px-3 py-10 sm:px-6">
        <Card className="space-y-4 px-5 py-6 shadow-none" data-testid="strategies-empty">
          <div className="space-y-1">
            <h2 className="text-[15px] font-semibold text-ink">No strategy open</h2>
            <p className="text-[13px] text-ink-muted">
              The worked example buys stocks that pass the trend template and break out, sizes each from account
              risk, and protects it with a five-rule risk ladder. Start from it and take the tour, or start blank.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" onClick={onStartFromExample}>
              Start from the worked example
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={onNewBlank}>
              New blank strategy
            </Button>
          </div>
          <Button type="button" variant="link" size="sm" className="h-auto px-0 text-[12px]" onClick={() => setLibraryOpen(true)}>
            Open a saved strategy from the library
          </Button>
        </Card>
      </div>
      <SpecLibraryModal
        isOpen={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        onSelectSpec={(spec) => {
          if (spec.ir_id && spec.schema_status === "v3" && !spec.catalog_template_id) onOpen(spec.ir_id);
        }}
      />
    </div>
  );
}
