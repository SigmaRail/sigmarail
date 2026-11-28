import { useCallback, useMemo, useState } from "react";
import type { ScreenField } from "../../types";
import type {
  PipelineDocument,
  SlotExpr,
  Stage,
  StageMode,
} from "./StrategyDocument";
import type { PolicyRuleRole } from "./StrategyDocument";
import { ALPHA_ADD_MODES } from "../../lib/pipelineSlotBindings";
import { StageBlock, STAGE_MODE_LABELS } from "./StageBlock";
import { AlphaMembershipProbe } from "../AlphaMembershipProbe";
import { AlphaMeasuresPanel } from "../workbench/AlphaMeasuresPanel";
import { AlphaInsightsPanel } from "../workbench/AlphaInsightsPanel";
import { AlphaFactorPerformancePanel } from "../workbench/AlphaFactorPerformancePanel";
import { upsertPolicyRuleForBinding } from "../workbench/PolicyRulesPanel";
import { insightsFieldCatalog } from "../../lib/insightsFieldCatalog";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";

const ALPHA_MODES: StageMode[] = [...ALPHA_ADD_MODES];
const ALL_MODES: StageMode[] = [...ALPHA_MODES, "hedge", "exit"];

const EMPTY_STAGE: Record<StageMode, Omit<Stage, "mode">> = {
  filter: { name: "Filter", filters: [] },
  score: { name: "Rank", factors: [] },
  signal: { name: "Entry Signal", entry_triggers: [] },
  confirm: { name: "Confirm Gate", filters: [] },
  watch: { name: "Watchlist", factors: [] },
  pyramid: { name: "Progressive Exposure", phases: [] },
  hedge: { name: "Market Hedge", instruments: [] },
  exit: { name: "Exit rules", tranches: [] },
};

function patchAlphaBinding(
  doc: PipelineDocument,
  patch: Partial<NonNullable<PipelineDocument["bindings"]>>,
): PipelineDocument {
  let rules = doc.policy_rules ?? [];
  const roles: PolicyRuleRole[] = [
    "alpha_eligibility",
    "alpha_setup",
    "alpha_confidence",
  ];
  for (const role of roles) {
    if (role in patch) {
      rules = upsertPolicyRuleForBinding(
        rules,
        role,
        (patch[role] as SlotExpr | null | undefined) ?? null,
      );
    }
  }
  return {
    ...doc,
    bindings: { ...(doc.bindings ?? {}), ...patch },
    policy_rules: rules,
  };
}

interface PipelineCanvasProps {
  document: PipelineDocument;
  onChange: (doc: PipelineDocument) => void;
  fields?: ScreenField[];
  /** Alpha card: Measures + Insights only (default true). */
  alphaOnly?: boolean;
  hideUniverseConfig?: boolean;
  asOf?: string;
  startDate?: string;
  /**
   * Pipeline for Membership probe (includes live Universe.screen from prepareDocument).
   * Falls back to ``document`` when omitted.
   */
  probePipeline?: PipelineDocument;
}

export function PipelineCanvas({
  document,
  onChange,
  fields,
  alphaOnly = true,
  hideUniverseConfig = true,
  asOf = "",
  startDate = "",
  probePipeline,
}: PipelineCanvasProps) {
  const membershipPipeline = probePipeline ?? document;
  const [addOpen, setAddOpen] = useState(false);
  const [alphaEditorOpen, setAlphaEditorOpen] = useState(false);
  const stages = document.stages ?? [];
  const addModes = alphaOnly ? ALPHA_MODES : ALL_MODES;
  const screenFields = fields ?? [];

  const insightFields = useMemo(
    () =>
      screenFields.length > 0
        ? screenFields
        : insightsFieldCatalog(stages),
    [screenFields, stages],
  );

  const alphaConfigured = Boolean(
    document.alpha?.mode === "always_long" ||
    document.policy_rules?.some((rule) =>
      ["alpha_eligibility", "alpha_setup", "alpha_confidence"].includes(rule.role),
    ) ||
    document.bindings?.alpha_eligibility ||
    document.bindings?.alpha_setup ||
    document.bindings?.alpha_confidence ||
    stages.some((stage) => {
      if (stage.mode === "filter" || stage.mode === "confirm") return Boolean(stage.filters?.length);
      if (stage.mode === "score" || stage.mode === "watch") return Boolean(stage.factors?.length);
      if (stage.mode === "signal") return Boolean(stage.entry_triggers?.length);
      if (stage.mode === "pyramid") return Boolean(stage.phases?.length);
      return Boolean(stage.rules?.some((rule) => rule.enabled !== false && rule.then?.length));
    }),
  );

  const addStage = useCallback(
    (mode: StageMode) => {
      onChange({ ...document, stages: [...stages, { ...EMPTY_STAGE[mode], mode }] });
      setAddOpen(false);
    },
    [document, stages, onChange],
  );

  const strategyName = document.strategy_name ?? "Untitled Strategy";

  if (alphaOnly) {
    if (!alphaConfigured && !alphaEditorOpen) {
      return (
        <div className="rounded border border-line bg-surface p-3.5 shadow-sm">
          <h3 className="text-xs font-semibold text-ink">Alpha slot is unconfigured</h3>
          <p className="mt-1 text-[10.5px] text-ink-muted">
            Add an Alpha rule to define when the strategy emits an insight and what the insight means.
            This slot must be configured before a run can start.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2 h-7 px-2 text-xs"
            onClick={() => setAlphaEditorOpen(true)}
          >
            Add rule
          </Button>
        </div>
      );
    }
    return (
      <div className="space-y-4">
        <AlphaMeasuresPanel document={document} onChange={onChange} fields={screenFields} />
        <AlphaInsightsPanel
          document={document}
          onChange={onChange}
          fields={insightFields}
          onPatchBinding={(patch) => onChange(patchAlphaBinding(document, patch))}
        />
        {asOf ? (
          <AlphaMembershipProbe
            pipeline={membershipPipeline}
            asOf={asOf}
            startDate={startDate}
          />
        ) : null}
        <AlphaFactorPerformancePanel
          document={document}
          fields={screenFields}
          asOf={asOf}
          startDate={startDate}
        />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {!hideUniverseConfig ? (
        <div className="rounded border border-line bg-surface px-3 py-2">
          <label className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
            Strategy Name
          </label>
          <Input
            type="text"
            value={strategyName}
            onChange={(e) => onChange({ ...document, strategy_name: e.target.value })}
            aria-label="Strategy name"
            className="mt-1 h-9 w-full"
            placeholder="Strategy name"
          />
        </div>
      ) : null}

      <AlphaMeasuresPanel document={document} onChange={onChange} fields={screenFields} />
      <AlphaInsightsPanel
        document={document}
        onChange={onChange}
        fields={insightFields}
        onPatchBinding={(patch) => onChange(patchAlphaBinding(document, patch))}
      />
      <AlphaFactorPerformancePanel
        document={document}
        fields={screenFields}
        asOf={asOf}
        startDate={startDate}
      />

      <div className="relative">
        <Button
          type="button"
          onClick={() => setAddOpen((o) => !o)}
          variant="outline"
          className="h-auto w-full border-dashed py-2 text-[12px] font-semibold"
          aria-expanded={addOpen}
        >
          + Add Stage
        </Button>
        {addOpen ? (
          <div className="absolute z-10 mt-1 w-full rounded border border-line bg-surface-raised p-2 shadow-panel">
            {addModes.map((mode) => (
              <Button
                key={mode}
                type="button"
                onClick={() => addStage(mode)}
                variant="ghost"
                className="h-auto w-full justify-between rounded px-2 py-1.5 text-left text-[12px] text-ink"
              >
                <span className="font-semibold">{STAGE_MODE_LABELS[mode]}</span>
                <span className="text-[10px] opacity-60">{EMPTY_STAGE[mode].name}</span>
              </Button>
            ))}
          </div>
        ) : null}
      </div>

      {stages
        .map((stage, i) => ({ stage, i }))
        .filter(
          ({ stage }) =>
            stage.mode === "hedge" ||
            (stage.mode === "score" && !stage.as_gate) ||
            stage.mode === "filter" ||
            stage.mode === "confirm" ||
            stage.mode === "watch",
        )
        .map(({ stage, i }) => (
          <StageBlock
            key={i}
            stage={stage}
            index={i}
            onRemove={(idx) =>
              onChange({ ...document, stages: stages.filter((_, j) => j !== idx) })
            }
            onMoveUp={() => undefined}
            onMoveDown={() => undefined}
            onChange={(idx, next) =>
              onChange({
                ...document,
                stages: stages.map((s, j) => (j === idx ? next : s)),
              })
            }
            fields={fields}
          />
        ))}
    </div>
  );
}
