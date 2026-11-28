import type { ExitTranche, SlotExpr } from "../strategy/StrategyDocument";
import type { ScreenField } from "../../types";
import type { OperandAst, RuleSpec } from "../../lib/rulesAst";
import { formulaText } from "../../lib/rulesAst";
import { SlotBoolExprRow } from "./SlotBoolExprRow";
import { UnitNumberField } from "./UnitNumberField";
import { RuleListEditor } from "./RuleListEditor";
import { RuleTableTester } from "./RuleTableTester";
import { EditableOperand } from "./ExprPillEditor";
import { usePositionBindings } from "../../lib/slotFieldCatalog";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Checkbox } from "@sb/webapp-core/components/forms/checkbox";

interface RiskSlotCardProps {
  riskConfigured: boolean;
  riskMode?: "none" | null;
  onChangeRiskMode: (mode: "none" | null) => void;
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
  /** Ordered rule AST (Phase 1, C-FW-RULES) — compiles to Risk Parameters.rules. */
  rules?: RuleSpec[];
  onChangeRules?: (next: RuleSpec[]) => void;
  /** Initial-stop Operand AST (C-SIGMARAIL-EXPR-V2) — compiles to Risk Parameters.init_stop. */
  initStop?: Record<string, unknown> | null;
  onChangeInitStop?: (next: Record<string, unknown> | null) => void;
  /** Saved spec id — enables the rule-table preview tester. */
  testIrId?: string | null;
}

export function RiskSlotCard({
  riskConfigured,
  riskMode,
  onChangeRiskMode,
  tranches,
  onChangeTranches,
  trailingStopPct,
  onChangeTrailingStopPct,
  maxHoldDays,
  onChangeMaxHoldDays,
  atrStopMultiplier,
  onChangeAtrStopMultiplier,
  maxStopLossPct,
  onChangeMaxStopLossPct,
  useAtrStops,
  onChangeUseAtrStops,
  breakevenTimeStopDays,
  onChangeBreakevenTimeStopDays,
  breakevenRTrigger,
  onChangeBreakevenRTrigger,
  stopCooldownDays,
  onChangeStopCooldownDays,
  slotFields = [],
  skipTimeStopExpr,
  onChangeSkipTimeStopExpr,
  rules = [],
  onChangeRules,
  initStop = null,
  onChangeInitStop,
  testIrId,
}: RiskSlotCardProps) {
  // Rules and pre-rule Risk settings are separate serialized representations.
  // Keep both visible when both exist so the editor never implies that adding
  // a rule removed or replaced legacy behavior.
  const hasRules = onChangeRules != null && rules.length > 0;
  // C-SIGMARAIL-EXPR-V2: when the spec carries an init_stop Operand AST the runtime
  // evaluates it at fill — the ATR/max-stop knobs are generation inputs baked
  // into that expression, so they are inert and hidden while the AST exists.
  const hasInitStop = initStop != null;
  // These fields belong to the pre-rule exit-stage contract. Keep imported
  // strategies inspectable, but do not present the legacy parameter panel as
  // the Risk slot's default rule authoring experience. A new rule is authored
  // only in RuleListEditor and never manufactures these settings.
  const hasLegacyRiskSettings = Boolean(
    tranches.length > 0 ||
    trailingStopPct !== undefined ||
    maxHoldDays !== undefined ||
    atrStopMultiplier !== undefined ||
    maxStopLossPct !== undefined ||
    useAtrStops !== undefined ||
    breakevenTimeStopDays !== undefined ||
    breakevenRTrigger !== undefined ||
    stopCooldownDays !== undefined ||
    hasInitStop ||
    skipTimeStopExpr != null,
  );
  const posBindings = usePositionBindings();

  function setTranche(i: number, patch: Partial<ExitTranche>) {
    const next = tranches.map((t, idx) => (idx === i ? { ...t, ...patch } : t));
    onChangeTranches(next);
  }

  return (
    <Card className="space-y-3 p-3.5 shadow-sm">
      {!riskConfigured ? (
        <div className="rounded border border-warn/50 bg-warn/10 p-3 text-[11px] text-warn" role="status">
          <p className="font-semibold">Risk slot is not configured.</p>
          <p className="mt-1">Add an exit rule or explicitly select no risk rules. This draft cannot be run until every slot is configured.</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2 h-7 px-2 text-[10px]"
            onClick={() => onChangeRiskMode("none")}
          >
            Select no risk rules
          </Button>
        </div>
      ) : null}
      {riskConfigured && riskMode === "none" ? (
        <div className="rounded border border-line/60 bg-surface/50 p-3 text-[11px] text-ink-muted" role="status">
          Risk is explicitly configured as <strong>no risk rules</strong>.
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="ml-2 h-7 px-2 text-[10px]"
            onClick={() => onChangeRiskMode(null)}
          >
            Configure risk rules
          </Button>
        </div>
      ) : null}
      {onChangeRules ? (
        <>
          <RuleListEditor
            label="Risk rules"
            rules={rules}
            onChangeRules={onChangeRules}
            fields={slotFields}
          />
          <RuleTableTester slot="risk" irId={testIrId ?? null} rules={rules} />
        </>
      ) : null}

      {riskConfigured && riskMode !== "none" && hasLegacyRiskSettings ? (
        <details className="rounded border border-warn/40 bg-warn/5 p-2.5">
          <summary className="cursor-pointer text-[10.5px] font-semibold text-ink">
            Existing legacy Risk settings
            <span className="ml-2 font-normal text-ink-muted">
              Saved on this strategy; adding a rule does not create these settings.
            </span>
          </summary>
          <div className="mt-2.5 space-y-2.5">
            {hasRules ? (
              <p className="rounded border border-warn/40 bg-warn/10 p-2 text-[10px] text-warn" role="status">
                This document contains both legacy Risk settings and expression rules. The legacy settings remain part of the saved strategy until explicitly removed or migrated.
              </p>
            ) : null}
            <div className="rounded border border-accent/40 bg-accent/5 p-2.5 space-y-2.5">
          {tranches.length > 0 ? <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {tranches.map((t, i) => (
              <div key={i} className="space-y-1.5 rounded border border-line/60 bg-surface/50 p-2">
                <span className="text-[10px] font-semibold text-ink">T{i + 1}</span>
                <UnitNumberField
                  layout="card"
                  label="Trigger"
                  hint={`Profit target in R for tranche ${i + 1}.`}
                  value={t.trigger_r}
                  onChange={(v) => setTranche(i, { trigger_r: v })}
                  unit="R"
                  step={0.5}
                  min={i === 0 ? 1.5 : i === 1 ? 3 : 5}
                  max={i === 0 ? 4 : i === 1 ? 7 : 12}
                  inputClassName="w-14"
                />
                <UnitNumberField
                  layout="card"
                  label="Sell"
                  hint={`Share of the full position sold at the T${i + 1} trigger.`}
                  value={t.sell_pct ?? 0}
                  onChange={(v) => setTranche(i, { sell_pct: v })}
                  unit="%"
                  displayScale={100}
                  step={0.01}
                  min={0.05}
                  max={0.5}
                  inputClassName="w-14"
                />
              </div>
            ))}
          </div> : null}
        </div>

            <div className="rounded border border-accent/40 bg-accent/5 p-2.5 space-y-2.5">
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
          {trailingStopPct !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Chandelier trail (under high)"
              hint="Runner stop trails this percent below the highest price since entry — sells into weakness only as a last resort."
              value={trailingStopPct}
              onChange={onChangeTrailingStopPct}
              unit="%"
              displayScale={100}
              step={0.01}
              min={0.08}
              max={0.25}
            />
          ) : null}
          {maxHoldDays !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Max hold"
              hint="Hard time exit: any position older than this many trading days is closed regardless of P/L."
              value={maxHoldDays}
              onChange={onChangeMaxHoldDays}
              unit="d"
              step={1}
              min={15}
              max={120}
              inputClassName="w-16"
            />
          ) : null}
          {hasInitStop ? (
            <div className="col-span-full space-y-1 rounded border border-line/60 bg-surface/50 p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold text-ink">
                  Initial stop expression
                </span>
                {onChangeInitStop ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 px-2 text-[10px]"
                    title="Clear the init_stop AST so the ATR/max-stop knobs become live again — the next save re-materializes the default expression from them."
                    onClick={() => onChangeInitStop(null)}
                  >
                    Reset to knobs
                  </Button>
                ) : null}
              </div>
              <div className="flex flex-wrap items-center gap-1" title={formulaText(initStop as OperandAst)}>
                <span className="font-mono text-[10px] text-ink-muted">init_stop =</span>
                {onChangeInitStop ? (
                  <EditableOperand
                    value={initStop as OperandAst}
                    onChange={(n) => onChangeInitStop(n as unknown as Record<string, unknown>)}
                    fields={slotFields}
                    posBindings={posBindings}
                    posContext="init"
                  />
                ) : (
                  <code className="text-[10px] text-ink break-all">
                    {formulaText(initStop as OperandAst)}
                  </code>
                )}
              </div>
            </div>
          ) : null}
          {!hasInitStop && useAtrStops !== undefined ? (
            <div className="space-y-1.5 rounded border border-line/60 bg-surface/50 p-2">
              <div title="Place the initial protective stop at ATR × multiplier under entry instead of a fixed percent.">
                <Checkbox
                  checked={useAtrStops}
                  onCheckedChange={(checked) => onChangeUseAtrStops(checked === true)}
                  label="ATR stop after fill"
                  className="text-[10.5px]"
                />
              </div>
            </div>
          ) : null}
          {!hasInitStop && atrStopMultiplier !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Risk ATR"
              hint="Stop distance = this many ATRs below entry (when ATR stop is on)."
              value={atrStopMultiplier}
              onChange={onChangeAtrStopMultiplier}
              unit="×"
              step={0.1}
              min={1}
              max={4}
              inputClassName="w-14"
            />
          ) : null}
          {!hasInitStop && maxStopLossPct !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Max stop"
              hint="Clamp on the ATR stop distance — no stop wider than this percent, no matter the volatility."
              value={maxStopLossPct}
              onChange={onChangeMaxStopLossPct}
              unit="%"
              displayScale={100}
              step={0.01}
              min={0.02}
              max={0.12}
            />
          ) : null}
          {breakevenTimeStopDays !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Time-stop days"
              hint="If the trade hasn’t reached the breakeven R trigger within this many days, exit the full position — capital rotation rule."
              value={breakevenTimeStopDays}
              onChange={onChangeBreakevenTimeStopDays}
              unit="d"
              step={1}
              min={3}
              max={21}
              inputClassName="w-16"
            />
          ) : null}
          {breakevenRTrigger !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Breakeven at"
              hint="Once the trade reaches this R-multiple, the stop moves up to the entry price — after that the worst case is roughly scratch."
              value={breakevenRTrigger}
              onChange={onChangeBreakevenRTrigger}
              unit="R"
              step={0.25}
              min={0.5}
              max={3}
              inputClassName="w-14"
            />
          ) : null}
          {stopCooldownDays !== undefined ? (
            <UnitNumberField
              layout="card"
              label="Stop-out cooldown"
              hint="After a name is stopped out, re-entries are suppressed for this many days (prevents churn on the same setup)."
              value={stopCooldownDays}
              onChange={onChangeStopCooldownDays}
              unit="d"
              step={1}
              min={0}
              max={30}
              inputClassName="w-16"
            />
          ) : null}
        </div>
            </div>


      {hasLegacyRiskSettings && skipTimeStopExpr != null && onChangeSkipTimeStopExpr && slotFields.length > 0 ? (
        <SlotBoolExprRow
          label="Skip time-stop if"
          hint="Condition (over measures / L7, plus pos.*) under which the breakeven time-stop does not fire. Missing columns fail closed — the time-stop applies."
          fields={slotFields}
          value={skipTimeStopExpr}
          onChange={onChangeSkipTimeStopExpr}
        />
      ) : null}
          </div>
        </details>
      ) : null}
    </Card>
  );
}
