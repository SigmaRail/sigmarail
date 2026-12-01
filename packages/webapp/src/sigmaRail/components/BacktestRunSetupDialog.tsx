import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchBacktestSpecs, submitBacktest } from "../api/backtests";
import { fetchAsOfRange } from "../api/screens";
import type { EvaluationConfig } from "../types";
import { INITIAL_EVALUATION_CONFIG, EvaluationSettingsPanel } from "./workbench/EvaluationSettingsPanel";
import { evaluationExtraEnv, stampEvaluation } from "../lib/evaluationSpec";
import { EMPTY_RUN_COSTS, RUN_COST_FIELDS, parseRunCosts, type RunCostsDraft } from "../lib/runCosts";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@sb/webapp-core/components/ui/dialog";

export function BacktestRunSetupDialog({
  open,
  onOpenChange,
  initialIrId,
  onQueued,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialIrId?: string;
  onQueued?: (irId: string) => void;
}) {
  const queryClient = useQueryClient();
  const [irId, setIrId] = useState(initialIrId ?? "");
  const [config, setConfig] = useState<EvaluationConfig>(INITIAL_EVALUATION_CONFIG);
  const [costs, setCosts] = useState<RunCostsDraft>(EMPTY_RUN_COSTS);
  const specsQuery = useQuery({
    queryKey: ["strategy-specs-library", "backtest-setup"],
    queryFn: () => fetchBacktestSpecs({ limit: 200, is_template: false }),
    enabled: open,
  });
  const datesQuery = useQuery({
    queryKey: ["as-of-range-compose"],
    queryFn: () => fetchAsOfRange(10000),
    staleTime: 5 * 60_000,
    enabled: open,
  });

  useEffect(() => {
    const datesDesc = datesQuery.data ?? [];
    if (datesDesc.length === 0) return;
    setConfig((current) => {
      if (current.start_date !== INITIAL_EVALUATION_CONFIG.start_date || current.end_date !== INITIAL_EVALUATION_CONFIG.end_date) {
        return current;
      }
      const startIndex = Math.min(datesDesc.length - 1, 251);
      return {
        ...current,
        start_date: datesDesc[startIndex] ?? datesDesc[datesDesc.length - 1]!,
        end_date: datesDesc[0]!,
      };
    });
  }, [datesQuery.data]);

  useEffect(() => {
    if (open && initialIrId) setIrId(initialIrId);
  }, [open, initialIrId]);

  const queueMutation = useMutation({
    mutationFn: () => {
      if (!irId) throw new Error("Choose a saved strategy.");
      if (!config.start_date || !config.end_date) throw new Error("Choose a date range.");
      const parsedCosts = parseRunCosts(costs);
      if ("error" in parsedCosts) throw new Error(parsedCosts.error);
      return submitBacktest({
        ir_id: irId,
        start_date: config.start_date,
        end_date: config.end_date,
        extra_env: evaluationExtraEnv(stampEvaluation({}, config)),
        cost_assumptions: parsedCosts.costs,
      });
    },
    onSuccess: () => {
      // The job is queued once the submit returns. Refresh the lists without waiting for
      // them: a slow or failing run list must not hold the dialog open on "Queuing…".
      void queryClient.invalidateQueries({ queryKey: ["backtest-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["backtest-runs"] });
      onQueued?.(irId);
      onOpenChange(false);
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="md" className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader><DialogTitle>New backtest</DialogTitle></DialogHeader>
        <div className="space-y-4">
          <label className="block space-y-1 text-xs font-medium">
            <span>Strategy</span>
            <Select value={irId} onValueChange={setIrId}>
              <SelectTrigger><SelectValue placeholder={specsQuery.isLoading ? "Loading strategies…" : "Choose a saved strategy"} /></SelectTrigger>
              <SelectContent>
                {(specsQuery.data ?? []).map((spec) => (
                  <SelectItem key={spec.ir_id} value={spec.ir_id}>{spec.title} · {spec.ir_id}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          {specsQuery.isError ? <p role="alert" className="text-xs text-danger">Could not load saved strategies: {(specsQuery.error as Error).message}</p> : null}
          {specsQuery.data?.length === 0 && !specsQuery.isLoading ? <p className="text-xs text-ink-muted">Save a strategy before starting a backtest.</p> : null}
          <EvaluationSettingsPanel config={config} onChangeConfig={setConfig} compact baselineOnly />
          <fieldset className="space-y-1">
            <legend className="text-[11px] font-bold uppercase text-ink-muted">Trading costs (required; 0 for none)</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {RUN_COST_FIELDS.map(({ key, label, max, step }) => (
                <label key={key} className="block space-y-1 text-xs font-medium">
                  <span>{label}</span>
                  <Input
                    type="number"
                    inputMode="decimal"
                    min={0}
                    max={max}
                    step={step}
                    className="h-9 px-2.5 py-1.5 text-xs font-mono"
                    value={costs[key]}
                    onChange={(e) => setCosts((current) => ({ ...current, [key]: e.target.value }))}
                  />
                </label>
              ))}
            </div>
          </fieldset>
          {queueMutation.isError ? <p role="alert" className="text-xs text-danger">{(queueMutation.error as Error).message}</p> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="button" disabled={!irId || queueMutation.isPending || specsQuery.isError} onClick={() => queueMutation.mutate()}>
              {queueMutation.isPending ? "Queuing…" : "Queue backtest"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
