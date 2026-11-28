import type { ExitTranche, SlotExpr } from "../strategy/StrategyDocument";
import type { ScreenField } from "../../types";
import type { RuleSpec } from "../../lib/rulesAst";
import { RuleListEditor } from "./RuleListEditor";
import { RuleTableTester } from "./RuleTableTester";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Button } from "@sb/webapp-core/components/ui/button";

interface RiskSlotCardProps {
  riskConfigured: boolean;
  riskMode?: "none" | null;
  onChangeRiskMode: (mode: "none" | null) => void;
  // These remain in the component contract while legacy documents migrate.
  // They are intentionally not rendered as editable strategy controls.
  tranches: ExitTranche[];
  onChangeTranches: (next: ExitTranche[]) => void;
  trailingStopPct?: number;
  onChangeTrailingStopPct: (v: number) => void;
  maxHoldDays?: number;
  onChangeMaxHoldDays: (v: number) => void;
  atrStopMultiplier?: number;
  onChangeAtrStopMultiplier: (v: number) => void;
  maxStopLossPct?: number;
  onChangeMaxStopLossPct: (v: number) => void;
  useAtrStops?: boolean;
  onChangeUseAtrStops: (v: boolean) => void;
  breakevenTimeStopDays?: number;
  onChangeBreakevenTimeStopDays: (v: number) => void;
  breakevenRTrigger?: number;
  onChangeBreakevenRTrigger: (v: number) => void;
  stopCooldownDays?: number;
  onChangeStopCooldownDays: (v: number) => void;
  slotFields?: ScreenField[];
  skipTimeStopExpr?: SlotExpr | null;
  onChangeSkipTimeStopExpr?: (v: SlotExpr | null) => void;
  rules?: RuleSpec[];
  onChangeRules?: (next: RuleSpec[]) => void;
  initStop?: Record<string, unknown> | null;
  onChangeInitStop?: (next: Record<string, unknown> | null) => void;
  testIrId?: string | null;
}

export function RiskSlotCard({
  riskConfigured,
  riskMode,
  onChangeRiskMode,
  tranches,
  trailingStopPct,
  maxHoldDays,
  atrStopMultiplier,
  maxStopLossPct,
  useAtrStops,
  breakevenTimeStopDays,
  breakevenRTrigger,
  stopCooldownDays,
  skipTimeStopExpr,
  rules = [],
  onChangeRules,
  initStop,
  testIrId,
  slotFields = [],
}: RiskSlotCardProps) {
  // Keep imported legacy behavior visible as a migration diagnostic, but do
  // not expose a second, hard-coded rule editor beside the expression AST.
  const hasLegacyRiskSettings = Boolean(
    tranches.length || trailingStopPct !== undefined || maxHoldDays !== undefined ||
    atrStopMultiplier !== undefined || maxStopLossPct !== undefined ||
    useAtrStops !== undefined || breakevenTimeStopDays !== undefined ||
    breakevenRTrigger !== undefined || stopCooldownDays !== undefined ||
    initStop != null || skipTimeStopExpr != null,
  );

  return (
    <Card className="space-y-3 p-3.5 shadow-sm">
      {!riskConfigured ? (
        <div className="rounded border border-warn/50 bg-warn/10 p-3 text-[11px] text-warn" role="status">
          <p className="font-semibold">Risk slot is not configured.</p>
          <p className="mt-1">Add a rule or explicitly select “No risk.” Runs require a deliberate choice for every slot.</p>
          <Button type="button" variant="outline" size="sm" className="mt-2 h-7 px-2 text-[10px]" onClick={() => onChangeRiskMode("none")}>
            Select no risk
          </Button>
        </div>
      ) : null}
      {riskConfigured && riskMode === "none" ? (
        <div className="rounded border border-line/60 bg-surface/50 p-3 text-[11px] text-ink-muted" role="status">
          Risk is explicitly configured as <strong>no risk rules</strong>.
          <Button type="button" variant="outline" size="sm" className="ml-2 h-7 px-2 text-[10px]" onClick={() => onChangeRiskMode(null)}>
            Add a risk rule
          </Button>
        </div>
      ) : null}
      {riskMode !== "none" && onChangeRules ? (
        <>
          <RuleListEditor label="Risk rules" rules={rules} onChangeRules={onChangeRules} fields={slotFields} />
          <RuleTableTester slot="risk" irId={testIrId ?? null} rules={rules} />
        </>
      ) : null}
      {riskMode !== "none" && hasLegacyRiskSettings ? (
        <div className="rounded border border-warn/40 bg-warn/5 p-3 text-[11px] text-warn" role="status">
          This saved strategy still contains legacy Risk settings. They are preserved for its pinned legacy runtime, but are not editable as composable rules here. Migrate these settings before running this strategy with the typed slot-rule runtime.
        </div>
      ) : null}
    </Card>
  );
}
