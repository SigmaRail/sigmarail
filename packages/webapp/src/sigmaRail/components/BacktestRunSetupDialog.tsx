import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchBacktestSpecs, submitBacktest } from "../api/backtests";
import { fetchAsOfRange } from "../api/screens";
import type { EvaluationConfig } from "../types";
import { INITIAL_EVALUATION_CONFIG, EvaluationSettingsPanel } from "./workbench/EvaluationSettingsPanel";
import { evaluationExtraEnv, stampEvaluation } from "../lib/evaluationSpec";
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
  const specsQuery = useQuery({
    queryKey: ["strategy-specs-library", "backtest-setup"],
    queryFn: () => fetchBacktestSpecs({ limit: 200, is_template: false }),
    enabled: open,
  });
  const selectedSpec = (specsQuery.data ?? []).find((spec) => spec.ir_id === irId);
  const runBlockers = [
    ...(selectedSpec?.slot_warnings ?? []).map((item) => `${item.label}: ${item.message}`),
    ...(selectedSpec?.readiness_diagnostics ?? [])
      .filter((item) => item.severity === "error")
      .map((item) => `${item.slot ?? "Strategy"}: ${item.message}`),
  ];
  const explicitlyNotRunnable = selectedSpec?.is_runnable === false;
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
      return submitBacktest({
        ir_id: irId,
        start_date: config.start_date,
        end_date: config.end_date,
        extra_env: evaluationExtraEnv(stampEvaluation({}, config)),
      });
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["backtest-jobs"] }),
        queryClient.invalidateQueries({ queryKey: ["backtest-runs"] }),
      ]);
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
                  <SelectItem key={spec.ir_id} value={spec.ir_id}>{spec.title}{spec.is_runnable === false ? " · not runnable" : ""} · {spec.ir_id}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          {specsQuery.isError ? <p role="alert" className="text-xs text-danger">Could not load saved strategies: {(specsQuery.error as Error).message}</p> : null}
          {specsQuery.data?.length === 0 && !specsQuery.isLoading ? <p className="text-xs text-ink-muted">Save a strategy before starting a backtest.</p> : null}
          {explicitlyNotRunnable ? <section role="alert" className="rounded border border-danger/40 bg-danger/5 p-3 text-xs text-danger"><strong>This strategy cannot start a backtest.</strong><ul className="mt-1 list-disc pl-4">{runBlockers.length ? runBlockers.map((item) => <li key={item}>{item}</li>) : <li>Its authored slots are incomplete or the active LEAN runtime does not support its rule structure.</li>}</ul></section> : null}
          <EvaluationSettingsPanel config={config} onChangeConfig={setConfig} compact baselineOnly />
          {queueMutation.isError ? <p role="alert" className="text-xs text-danger">{(queueMutation.error as Error).message}</p> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="button" disabled={!irId || queueMutation.isPending || specsQuery.isError || explicitlyNotRunnable} onClick={() => queueMutation.mutate()}>
              {queueMutation.isPending ? "Queuing…" : "Queue backtest"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
