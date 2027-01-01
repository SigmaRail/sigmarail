import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@sb/webapp-core/components/ui/dialog";
import { GraduationCap } from "lucide-react";
import { fetchBacktestSpecs, submitBacktest } from "../api/backtests";
import { AS_OF_RANGE_QUERY } from "../lib/asOfRangeQuery";
import type { EvaluationConfig, SubmitBacktestResponse } from "../types";
import { evaluationExtraEnv, stampEvaluation } from "../lib/evaluationSpec";
import { EMPTY_RUN_COSTS, RUN_COST_FIELDS, parseRunCosts, type RunCostsDraft } from "../lib/runCosts";
import { costsDraft, strategyRunNote, type LastRunSettings } from "../lib/strategyRun";
import { Learnable, topicHasText } from "../learn/Learnable";
import { useLearn } from "../learn/LearnProvider";
import { INITIAL_EVALUATION_CONFIG, EvaluationSettingsPanel } from "./workbench/EvaluationSettingsPanel";

/** The form's Learn topic: running a backtest, from the Spec glossary (#918); until it's served, what a backtest is. */
const FORM_TOPIC = "glossary:run_backtest";
const FORM_TOPIC_FALLBACK = "glossary:backtest";

export function BacktestRunSetupDialog({
  open,
  onOpenChange,
  initialIrId,
  lastRun = null,
  runNotes = {},
  onQueued,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialIrId?: string;
  /** The last run of `initialIrId`: its dates and costs fill the form (#436). */
  lastRun?: LastRunSettings | null;
  /** Why a listed strategy can't run, by id, when the caller knows (#436). */
  runNotes?: Record<string, string>;
  onQueued?: (irId: string, queued: SubmitBacktestResponse) => void;
}) {
  const queryClient = useQueryClient();
  const learn = useLearn();
  const learnBeside = Boolean(learn?.enabled && !learn.narrow);
  const formTopic = !learn || topicHasText(learn.topic(FORM_TOPIC)) ? FORM_TOPIC : FORM_TOPIC_FALLBACK;
  const [irId, setIrId] = useState(initialIrId ?? "");
  const [config, setConfig] = useState<EvaluationConfig>(INITIAL_EVALUATION_CONFIG);
  const [costs, setCosts] = useState<RunCostsDraft>(EMPTY_RUN_COSTS);
  // The last run's settings fill the form once per opening, unless the person already typed (#436).
  const filledFrom = useRef<string | null>(null);
  const touched = useRef(false);
  const [filledNote, setFilledNote] = useState<string | null>(null);
  const specsQuery = useQuery({
    queryKey: ["strategy-specs-library", "backtest-setup"],
    queryFn: () => fetchBacktestSpecs({ limit: 200, is_template: false }),
    enabled: open,
  });
  const datesQuery = useQuery({
    ...AS_OF_RANGE_QUERY,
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

  useEffect(() => {
    if (!open) {
      filledFrom.current = null;
      touched.current = false;
      setFilledNote(null);
      return;
    }
    if (irId !== initialIrId) {
      // Another strategy was chosen: the filled costs and note were the first strategy's.
      if (filledFrom.current && !touched.current) {
        filledFrom.current = null;
        setCosts(EMPTY_RUN_COSTS);
        setFilledNote(null);
      }
      return;
    }
    if (!lastRun || touched.current || filledFrom.current === lastRun.runId) return;
    filledFrom.current = lastRun.runId;
    const cash = Number(lastRun.extraEnv["initial-cash"]);
    const benchmark = lastRun.extraEnv.benchmark;
    setConfig((current) => ({
      ...current,
      start_date: lastRun.start_date,
      end_date: lastRun.end_date,
      ...(Number.isFinite(cash) && cash > 0 ? { initial_cash: cash } : {}),
      ...(benchmark ? { benchmark } : {}),
    }));
    if (lastRun.costs) setCosts(costsDraft(lastRun.costs));
    setFilledNote(
      lastRun.costs
        ? `Settings from the last run (${lastRun.start_date} to ${lastRun.end_date}), costs included.`
        : `Settings from the last run (${lastRun.start_date} to ${lastRun.end_date}); enter its costs.`,
    );
  }, [open, lastRun, irId, initialIrId]);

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
    onSuccess: (queued) => {
      // The job is queued once the submit returns. Refresh the lists without waiting for
      // them: a slow or failing run list must not hold the dialog open on "Queuing…".
      void queryClient.invalidateQueries({ queryKey: ["backtest-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["backtest-runs"] });
      onQueued?.(irId, queued);
      onOpenChange(false);
    },
  });

  const selected = (specsQuery.data ?? []).find((spec) => spec.ir_id === irId);
  const noteFor = (spec: { ir_id: string; schema_status?: unknown }) => runNotes[spec.ir_id] ?? strategyRunNote(spec);
  const selectedNote = selected ? noteFor(selected) : null;
  const selectedLabel = selected
    ? `${selected.title}${selectedNote ? ` (${selectedNote})` : ""}`
    : irId || undefined;

  const body = (
    <div data-testid="backtest-setup-body" className="min-w-0 space-y-4">
      <label className="block min-w-0 space-y-1 text-xs font-medium">
        <span>Strategy</span>
        <Select value={irId} onValueChange={setIrId}>
          <SelectTrigger aria-label="Strategy" title={selectedLabel} data-ir-id={irId || undefined} className="w-full min-w-0">
            <SelectValue placeholder={specsQuery.isLoading ? "Loading strategies…" : "Choose a saved strategy"}>
              {selectedLabel ? (
                <span data-testid="backtest-setup-strategy" className="block min-w-0 truncate">
                  {selectedLabel}
                </span>
              ) : undefined}
            </SelectValue>
          </SelectTrigger>
          <SelectContent className="max-w-[min(36rem,calc(100vw-2rem))]">
            {(specsQuery.data ?? []).map((spec) => (
              <SelectItem key={spec.ir_id} value={spec.ir_id} title={`${spec.title} (Strategy id: ${spec.ir_id})`} className="[overflow-wrap:anywhere]">
                {spec.title}
                {noteFor(spec) ? (
                  <span data-testid="backtest-setup-strategy-note" className="ml-1 text-ink-muted">({noteFor(spec)})</span>
                ) : null}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </label>
      {specsQuery.isError ? <p role="alert" className="text-xs text-danger">Could not load saved strategies: {(specsQuery.error as Error).message}</p> : null}
      {specsQuery.data?.length === 0 && !specsQuery.isLoading ? <p className="text-xs text-ink-muted">Save a strategy before starting a backtest.</p> : null}
      {filledNote ? (
        <p data-testid="backtest-setup-filled" className="text-xs text-ink-muted">{filledNote}</p>
      ) : null}
      <EvaluationSettingsPanel
        config={config}
        onChangeConfig={(next) => {
          touched.current = true;
          setConfig(next);
        }}
        compact
        baselineOnly
      />
      <fieldset className="space-y-1">
        <Learnable topic="model:run.costs" id="backtest-form:costs">
          <legend className="text-[11px] font-bold uppercase text-ink-muted">Trading costs (required; 0 for none)</legend>
        </Learnable>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {RUN_COST_FIELDS.map(({ key, label, max, step, example }) => (
            <label key={key} className="block min-w-0 space-y-1 text-xs font-medium">
              <span>{label}</span>
              <Input
                type="number"
                inputMode="decimal"
                min={0}
                max={max}
                step={step}
                placeholder={`e.g. ${example}`}
                className="h-9 w-full min-w-0 px-2.5 py-1.5 text-xs font-mono"
                value={costs[key]}
                onChange={(e) => {
                  touched.current = true;
                  setCosts((current) => ({ ...current, [key]: e.target.value }));
                }}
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
  );

  // In Learn mode the form sits in the page beside the sidecar instead of in a dialog over it, so
  // Learn can explain it without closing it, and a tour can spotlight it (#918). What was typed
  // stays: the state lives here, not in the dialog.
  if (learnBeside) {
    return open ? (
      <section
        data-testid="backtest-setup-inline"
        aria-labelledby="backtest-setup-inline-title"
        className="fixed left-4 right-[23rem] top-16 z-40 mx-auto max-h-[calc(100dvh-5rem)] max-w-xl overflow-y-auto rounded-lg border border-line bg-surface p-4 shadow-xl"
      >
        <Learnable topic={formTopic} id="backtest-form">
          <h2 id="backtest-setup-inline-title" className="mb-3 text-base font-semibold text-heading">New backtest</h2>
        </Learnable>
        {body}
      </section>
    ) : null;
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* The single grid track is minmax(0, 1fr), so a long strategy name can never widen the
          dialog past its frame and push the cost fields out of view (issue #443). */}
      <DialogContent
        size="md"
        className="max-h-[90dvh] grid-cols-[minmax(0,1fr)] overflow-y-auto"
        // Turning Learn on, or using its sidecar, doesn't close the form (#918).
        onInteractOutside={(event) => {
          const target = event.target instanceof Element ? event.target : null;
          if (target?.closest("[data-learn-button], #learn-sidecar")) event.preventDefault();
        }}
      >
        <DialogHeader className="flex-row items-center justify-between gap-2 space-y-0">
          <DialogTitle>New backtest</DialogTitle>
          {learn && !learn.narrow ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 gap-1 px-2 text-[11px]"
              onClick={() => {
                learn.setEnabled(true);
                learn.open(formTopic);
              }}
            >
              <GraduationCap aria-hidden="true" className="h-4 w-4" />
              Explain this form
            </Button>
          ) : null}
        </DialogHeader>
        {body}
      </DialogContent>
    </Dialog>
  );
}
