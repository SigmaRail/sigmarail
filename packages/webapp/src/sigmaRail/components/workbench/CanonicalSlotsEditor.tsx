import { useEffect, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { BoolExprEditor, OperandEditor } from "./ExprPillEditor";
import { boolText, canonicalSlotPresentation, catalogForCanonicalSlot, expressionNodeTypesForSlot, formatAction, type ActionMeta, type RuleAction } from "../../lib/rulesAst";
import { fetchAsOfRange, fetchFields, previewIr } from "../../api/screens";
import type { IrWhereNode, PreviewResponse, ScreenField, UniverseQueryV1 } from "../../types";
import type { FilterTree } from "../strategy/StrategyDocument";
import { FilterTreeSlotEditor } from "./FilterTreeSlotEditor";
import { filterTreesToIr, irToFilterTrees, screenTreesForWhere } from "../../lib/filterTreeChips";
import { Card } from "@sb/webapp-core/components/ui/card";

export type CanonicalSlot = "universe" | "alpha" | "portfolio" | "risk" | "execution";
export type CanonicalRule = {
  id: string;
  label: string;
  priority: number;
  once: boolean;
  once_scope: "security" | "position" | "pair" | "account" | null;
  when: Record<string, unknown>;
  then: RuleAction[];
};
export type CanonicalSlots = Record<CanonicalSlot, { rules: CanonicalRule[] } & Record<string, unknown>>;
export type CanonicalStrategyDocument = {
  schema_version: 2;
  expression_dialect_version: 3;
  slot_rules_version: 1;
  strategy_name: string;
  universe_query?: UniverseQueryV1;
  slots: CanonicalSlots;
};

const SLOT_NAMES: Array<[CanonicalSlot, string, string]> = (["universe", "alpha", "portfolio", "risk", "execution"] as const)
  .map((slot) => {
    const presentation = canonicalSlotPresentation(slot);
    return [slot, presentation.label, presentation.purpose];
  });

export function emptyCanonicalStrategy(strategyName: string): CanonicalStrategyDocument {
  return {
    schema_version: 2,
    expression_dialect_version: 3,
    slot_rules_version: 1,
    strategy_name: strategyName || "Untitled strategy",
    slots: {
      universe: { rules: [] }, alpha: { rules: [] }, portfolio: { rules: [] },
      risk: { rules: [], mode: null }, execution: { rules: [] },
    },
  };
}

function newId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `rule-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function explicitScreenerQuery(): UniverseQueryV1 {
  return {
    version: 1,
    from: "screener",
    select: ["ticker", "close", "overall_score", "rs_rating", "atr_14_pct", "sector"],
    where: filterTreesToIr([]),
    order_by: [{ field: "overall_score", direction: "desc" }],
    limit_per_day: 5000,
  };
}

function initialAction(meta: ActionMeta): RuleAction {
  const value = structuredClone(meta.example) as unknown as Record<string, unknown>;
  for (const parameter of meta.parameters) {
    if (parameter.kind === "operand" && typeof value[parameter.name] === "number") {
      value[parameter.name] = { type: "lit", value: value[parameter.name] };
    }
  }
  return value as unknown as RuleAction;
}

function ActionParameters({ action, slot, fields, onChange }: {
  action: RuleAction;
  slot: CanonicalSlot;
  fields: ScreenField[];
  onChange: (action: RuleAction) => void;
}) {
  const meta = catalogForCanonicalSlot(slot).find((candidate) => candidate.id === action.type);
  if (!meta) return <span role="alert">Action “{action.type}” is unavailable in this slot.</span>;
  const values = action as unknown as Record<string, unknown>;
  return <div className="flex flex-wrap gap-2">{meta.parameters.map((parameter) => {
    const value = values[parameter.name];
    const patch = (next: unknown) => onChange({ ...action, [parameter.name]: next } as RuleAction);
    if (parameter.kind === "operand") return <label key={parameter.name} className="flex items-center gap-1 text-xs" title={parameter.description}>
      {parameter.label}<OperandEditor value={(value ?? null) as never} onChange={patch} fields={fields} allowedTypes={expressionNodeTypesForSlot(slot, "number")} />
    </label>;
    const options = parameter.schema.enum;
    if (Array.isArray(options)) return <label key={parameter.name} className="flex items-center gap-1 text-xs" title={parameter.description}>
      {parameter.label}<Select value={String(value ?? "")} onValueChange={patch}><SelectTrigger aria-label={parameter.label} className="h-8 w-28"><SelectValue /></SelectTrigger><SelectContent>{options.map((option) => <SelectItem key={String(option)} value={String(option)}>{String(option)}</SelectItem>)}</SelectContent></Select>
    </label>;
    return <label key={parameter.name} className="flex items-center gap-1 text-xs" title={parameter.description}>
      {parameter.label}<Input aria-label={parameter.label} type={parameter.schema.type === "string" ? "text" : "number"} min={typeof parameter.schema.minimum === "number" ? parameter.schema.minimum : undefined} max={typeof parameter.schema.maximum === "number" ? parameter.schema.maximum : undefined} step={parameter.schema.type === "integer" ? 1 : "any"} value={String(value ?? "")} onChange={(event) => patch(parameter.schema.type === "string" ? event.target.value : Number(event.target.value))} className="h-8 w-28" />
    </label>;
  })}{!meta.backends.includes("lean") ? <span className="basis-full text-[10px] text-warn">Draft action: no LEAN slot adapter is registered.</span> : null}</div>;
}

function isCompleteOperand(value: unknown): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const node = value as Record<string, unknown>;
  if (typeof node.type !== "string") return false;
  if (node.type === "lit") return node.value !== undefined && node.value !== null;
  if (node.type === "col") return typeof node.name === "string" && node.name.trim().length > 0;
  if (node.type === "pos") return typeof node.field === "string" && node.field.trim().length > 0;
  if (node.type === "ref") return typeof node.ns === "string" && node.ns.length > 0 && typeof node.field === "string" && node.field.length > 0;
  if (node.type === "formula") return ["+", "-", "*", "/"].includes(String(node.op)) && Array.isArray(node.args) && node.args.length >= 2 && node.args.every(isCompleteOperand);
  if (node.type === "min" || node.type === "max") return Array.isArray(node.args) && node.args.length > 0 && node.args.every(isCompleteOperand);
  if (node.type === "abs") return isCompleteOperand(node.arg);
  if (node.type === "clamp") return isCompleteOperand(node.value) && isCompleteOperand(node.min) && isCompleteOperand(node.max);
  if (node.type === "cond") return isCompleteOperand(node.then) && isCompleteOperand(node.otherwise) && isCompleteBooleanExpression(node.when);
  return false;
}

function isCompleteBooleanExpression(value: unknown): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const node = value as Record<string, unknown>;
  if (typeof node.type !== "string") return false;
  if (["gt", "gte", "lt", "lte", "eq", "neq"].includes(node.type)) return isCompleteOperand(node.left) && isCompleteOperand(node.right);
  if (node.type === "all" || node.type === "any") return Array.isArray(node.items) && node.items.length > 0 && node.items.every(isCompleteBooleanExpression);
  if (node.type === "not") return isCompleteBooleanExpression(node.item);
  if (node.type === "bool") return typeof node.value === "boolean";
  if (node.type === "in_tickers") return Array.isArray(node.tickers) && node.tickers.length > 0 && node.tickers.every((item) => typeof item === "string" && item.trim().length > 0);
  return false;
}

function RuleComposer({ slot, fields, initial, onApply, onCancel }: {
  slot: CanonicalSlot;
  fields: ScreenField[];
  initial?: CanonicalRule;
  onApply: (rule: CanonicalRule) => void;
  onCancel: () => void;
}) {
  const [label, setLabel] = useState(initial?.label ?? "");
  const [priority, setPriority] = useState(initial?.priority ?? 0);
  const [once, setOnce] = useState(initial?.once ?? false);
  const [onceScope, setOnceScope] = useState<CanonicalRule["once_scope"]>(initial?.once_scope ?? null);
  const [when, setWhen] = useState<Record<string, unknown> | null>(initial?.when ? structuredClone(initial.when) : null);
  const [actions, setActions] = useState<RuleAction[]>(initial?.then ? structuredClone(initial.then) : []);
  const catalog = catalogForCanonicalSlot(slot);
  const booleanExpressionTypes = expressionNodeTypesForSlot(slot, "boolean");
  const numericExpressionTypes = expressionNodeTypesForSlot(slot, "number");
  return <section className="space-y-3 rounded border border-accent/50 bg-surface-raised p-3" aria-label={`Compose ${slot} rule`}>
    <h3 className="text-sm font-semibold">Compose {slot} rule</h3>
    <label className="flex items-center gap-2 text-xs">Rule name<Input aria-label="Rule name" value={label} onChange={(event) => setLabel(event.target.value)} className="h-8 max-w-xs" /></label>
    <label className="flex items-center gap-2 text-xs">Priority<Input aria-label="Rule priority" type="number" step={1} value={priority} onChange={(event) => setPriority(Number(event.target.value))} className="h-8 w-24" /></label>
    <div className="space-y-1"><div className="text-xs font-medium">When this expression matches</div><BoolExprEditor value={when} onChange={setWhen} fields={fields} emptyComparison allowedBooleanTypes={booleanExpressionTypes} allowedOperandTypes={numericExpressionTypes} /></div>
    <div className="space-y-2"><div className="text-xs font-medium">Then, in order</div>{actions.map((action, index) => <div key={index} className="rounded border border-line p-2">
      <div className="mb-2 flex items-center justify-between gap-2"><span className="text-xs font-semibold">{index + 1}. {catalog.find((item) => item.id === action.type)?.label ?? action.type}</span><span className="flex gap-1"><Button type="button" variant="ghost" size="sm" aria-label={`Move action ${index + 1} up`} disabled={index === 0} onClick={() => setActions((items) => { const next = [...items]; [next[index - 1], next[index]] = [next[index], next[index - 1]]; return next; })}>↑</Button><Button type="button" variant="ghost" size="sm" aria-label={`Move action ${index + 1} down`} disabled={index === actions.length - 1} onClick={() => setActions((items) => { const next = [...items]; [next[index + 1], next[index]] = [next[index], next[index + 1]]; return next; })}>↓</Button><Button type="button" variant="ghost" size="sm" onClick={() => setActions(actions.filter((_, itemIndex) => itemIndex !== index))}>Remove</Button></span></div>
      <ActionParameters action={action} slot={slot} fields={fields} onChange={(next) => setActions(actions.map((item, itemIndex) => itemIndex === index ? next : item))} />
    </div>)}
      <Select value="" onValueChange={(type) => { const meta = catalog.find((item) => item.id === type); if (meta) setActions([...actions, initialAction(meta)]); }}>
        <SelectTrigger aria-label="Add expression action" className="h-8 w-auto min-w-44 border-dashed"><SelectValue placeholder="+ add action" /></SelectTrigger><SelectContent>{catalog.map((meta) => <SelectItem key={meta.id} value={meta.id}>{meta.label}{!meta.backends.includes("lean") ? " · LEAN pending" : ""}{meta.terminal ? " · stops later rules" : ""}</SelectItem>)}</SelectContent>
      </Select>
    </div>
    <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={once} onChange={(event) => { const checked = event.target.checked; setOnce(checked); if (!checked) setOnceScope(null); }} />Run once per scope</label>
    {once ? <label className="flex items-center gap-2 text-xs">Once scope<Select value={onceScope ?? ""} onValueChange={(value) => setOnceScope(value as CanonicalRule["once_scope"])}><SelectTrigger aria-label="Once scope" className="h-8 w-36"><SelectValue placeholder="Choose scope" /></SelectTrigger><SelectContent>{["security", "position", "pair", "account"].map((scope) => <SelectItem key={scope} value={scope}>{scope}</SelectItem>)}</SelectContent></Select></label> : null}
    <div className="flex gap-2"><Button type="button" onClick={() => onApply({ id: initial?.id ?? newId(), label: label.trim(), priority, once, once_scope: once ? onceScope : null, when: when!, then: actions })} disabled={!label.trim() || !isCompleteBooleanExpression(when) || !actions.length || (once && !onceScope)}>{initial ? "Apply changes" : "Apply rule"}</Button><Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button></div>
  </section>;
}

export function CanonicalSlotsEditor({ document, onChange, activeSlot: requestedSlot, onActiveSlotChange }: {
  document: CanonicalStrategyDocument;
  onChange: (document: CanonicalStrategyDocument) => void;
  activeSlot?: CanonicalSlot;
  onActiveSlotChange?: (slot: CanonicalSlot) => void;
}) {
  const [fields, setFields] = useState<ScreenField[]>([]);
  useEffect(() => {
    let active = true;
    void fetchFields().then((items) => { if (active) setFields(items); }).catch(() => undefined);
    return () => { active = false; };
  }, []);
  const [activeSlot, setActiveSlot] = useState<CanonicalSlot>(requestedSlot ?? "universe");
  useEffect(() => {
    if (requestedSlot) {
      setActiveSlot(requestedSlot);
      setPreviewDateLoading(requestedSlot === "universe");
    }
  }, [requestedSlot]);
  const [editingRule, setEditingRule] = useState<CanonicalRule | null>(null);
  const [composing, setComposing] = useState(false);
  const slotConfig = document.slots[activeSlot];
  const universeQuery = document.universe_query;
  const queryFilters = universeQuery?.where ? irToFilterTrees(universeQuery.where as IrWhereNode) : [];
  const queryIsEditable = universeQuery?.where
    ? screenTreesForWhere(universeQuery.where as IrWhereNode) !== null
    : true;
  const [previewDate, setPreviewDate] = useState("");
  const [previewDateLoading, setPreviewDateLoading] = useState(activeSlot === "universe");
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  useEffect(() => {
    if (activeSlot !== "universe") {
      setPreviewDateLoading(false);
      return;
    }
    let active = true;
    setPreviewDate("");
    setPreviewDateLoading(true);
    setPreviewError(null);
    void fetchAsOfRange(1).then((dates) => {
      if (active) setPreviewDate(dates[0] ?? "");
    }).catch((error: unknown) => {
      if (active) setPreviewError(error instanceof Error ? error.message : String(error));
    }).finally(() => {
      if (active) setPreviewDateLoading(false);
    });
    return () => { active = false; };
  }, [activeSlot]);
  useEffect(() => {
    if (activeSlot !== "universe" || !previewDate || !universeQuery) {
      setPreview(null);
      setPreviewLoading(false);
      return;
    }
    let active = true;
    setPreview(null);
    setPreviewLoading(true);
    setPreviewError(null);
    void previewIr({ as_of: previewDate, spec: universeQuery }).then((result) => {
      if (active) setPreview(result);
    }).catch((error: unknown) => {
      if (active) {
        setPreview(null);
        setPreviewError(error instanceof Error ? error.message : String(error));
      }
    }).finally(() => { if (active) setPreviewLoading(false); });
    return () => { active = false; };
  }, [activeSlot, previewDate, universeQuery]);
  const updateRules = (rules: CanonicalRule[]) => onChange({
    ...document,
    slots: {
      ...document.slots,
      [activeSlot]: activeSlot === "risk" ? { ...slotConfig, rules, mode: rules.length ? "rules" : null } : { ...slotConfig, rules },
    } as CanonicalSlots,
  });
  const setNoRisk = (enabled: boolean) => onChange({
    ...document,
    slots: { ...document.slots, risk: enabled ? { mode: "no_risk", rules: [] } : { mode: null, rules: [] } },
  });
  const moveRule = (index: number, direction: -1 | 1) => {
    const destination = index + direction;
    if (destination < 0 || destination >= slotConfig.rules.length) return;
    const rules = [...slotConfig.rules];
    [rules[index], rules[destination]] = [rules[destination], rules[index]];
    updateRules(rules);
  };
  return <div className="space-y-3">
    <nav className="grid grid-cols-5 gap-1" aria-label="Strategy slots">{SLOT_NAMES.map(([slot, label]) => <Button key={slot} type="button" variant={slot === activeSlot ? "default" : "outline"} onClick={() => { setActiveSlot(slot); setPreviewDateLoading(slot === "universe"); setPreviewDate(""); onActiveSlotChange?.(slot); setComposing(false); setEditingRule(null); }}>{label}</Button>)}</nav>
    <section className="rounded border border-line p-3"><h2 className="text-sm font-semibold">{SLOT_NAMES.find(([slot]) => slot === activeSlot)?.[1]}</h2><p className="mt-1 text-xs text-muted-foreground">{SLOT_NAMES.find(([slot]) => slot === activeSlot)?.[2]}</p>
      {activeSlot === "universe" ? <Card className="mt-3 space-y-2 p-3 shadow-none" aria-label="Universe screener query">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><h3 className="text-xs font-semibold">Screener query</h3><p className="text-[10px] text-muted-foreground">This typed query produces candidate rows. Universe membership rules below decide which candidates qualify for the strategy.</p></div>
          {universeQuery ? <Button type="button" variant="ghost" size="sm" onClick={() => onChange({ ...document, universe_query: undefined })}>Remove query</Button> : null}
        </div>
        {universeQuery ? <>
          <p className="text-[10px] text-muted-foreground">Source: {universeQuery.from ?? universeQuery.spine}. Fields: {universeQuery.select.join(", ")}. Sort: {(universeQuery.order_by ?? []).map((item) => `${item.field ?? "expression"} ${item.direction ?? "asc"}`).join(", ")}. Limit: {universeQuery.limit_per_day ?? "unspecified"} rows per day.</p>
          {queryIsEditable ? <FilterTreeSlotEditor
            filters={queryFilters}
            fields={fields}
            onChange={(filters: FilterTree[]) => onChange({
              ...document,
              universe_query: { ...universeQuery, where: filterTreesToIr(filters) },
            })}
          /> : <div className="rounded border border-warn/40 bg-warn/5 p-2 text-[10px] text-warn" role="alert">This screener expression contains nodes the visual query editor cannot represent losslessly. It is shown in the saved document but cannot be edited here.</div>}
          <section className="space-y-2 border-t border-line pt-2" aria-label="Screener candidate preview">
            <div className="flex items-center justify-between gap-2">
              <div><h4 className="text-xs font-semibold">Candidate preview</h4><p className="text-[10px] text-muted-foreground">Runs the exact saved Universe query against the latest available market session.</p></div>
              {preview?.as_of ? <span className="font-mono text-[10px] text-muted-foreground">as of {preview.as_of}</span> : null}
            </div>
            {previewError ? <p className="text-xs text-danger" role="alert">Screener preview unavailable: {previewError}</p> : null}
            {previewDateLoading ? <p className="text-xs text-muted-foreground">Finding the latest available market session…</p> : null}
            {previewLoading ? <p className="text-xs text-muted-foreground">Running screener query…</p> : null}
            {!previewDateLoading && !previewDate && !previewLoading && !previewError ? <p className="text-xs text-muted-foreground">No market dates are available for the screener preview.</p> : null}
            {preview ? <>
              <p className="font-mono text-[10px] text-muted-foreground">{preview.count} candidate{preview.count === 1 ? "" : "s"}</p>
              <div className="overflow-x-auto rounded border border-line">
                <table className="w-full border-collapse text-left text-[11px]" data-testid="canonical-universe-preview-table">
                  <thead><tr>{universeQuery.select.map((field) => <th key={field} scope="col" className="border-b border-line px-2 py-1.5 font-semibold">{field}</th>)}</tr></thead>
                  <tbody>{preview.rows.map((row, index) => <tr key={`${String(row.ticker ?? "row")}-${index}`}>
                    {universeQuery.select.map((field) => <td key={field} className="border-b border-line/60 px-2 py-1.5 font-mono">{row[field] == null ? "—" : String(row[field])}</td>)}
                  </tr>)}
                  {preview.rows.length === 0 ? <tr><td className="px-2 py-2 text-muted-foreground" colSpan={Math.max(universeQuery.select.length, 1)}>No candidates match this query for the selected session.</td></tr> : null}</tbody>
                </table>
              </div>
            </> : null}
          </section>
        </> : <>
          <p className="text-[10px] text-warn" role="status">No screener query is configured. This Universe slot cannot run until its candidate query and membership rules are both explicit.</p>
          <Button type="button" variant="outline" size="sm" onClick={() => onChange({ ...document, universe_query: explicitScreenerQuery() })}>Configure screener query</Button>
          <p className="text-[10px] text-muted-foreground">The selected query is saved in the strategy: screener source, ticker/price/score/RS/ATR/sector fields, score descending, and a 5,000-row daily cap. Add filters below to narrow candidates.</p>
        </>}
      </Card> : null}
      {activeSlot === "risk" ? <label className="mt-3 flex items-center gap-2 text-xs"><input type="checkbox" checked={slotConfig.mode === "no_risk"} onChange={(event) => setNoRisk(event.target.checked)} />Explicitly select no risk rules</label> : null}
      {slotConfig.rules.length ? <ol className="mt-3 space-y-2">{slotConfig.rules.map((rule, index) => <li key={rule.id} className="flex items-center justify-between rounded border border-line px-3 py-2"><span><strong>{rule.label}</strong><span className="ml-2 font-mono text-xs text-muted-foreground">priority {rule.priority} · when {boolText(rule.when)} · then {rule.then.map(formatAction).join(", ")}</span></span><span className="flex gap-1"><Button type="button" variant="ghost" size="sm" aria-label={`Move ${rule.label} up`} disabled={index === 0} onClick={() => moveRule(index, -1)}>↑</Button><Button type="button" variant="ghost" size="sm" aria-label={`Move ${rule.label} down`} disabled={index === slotConfig.rules.length - 1} onClick={() => moveRule(index, 1)}>↓</Button><Button type="button" variant="outline" size="sm" aria-label={`Edit ${rule.label}`} onClick={() => { setEditingRule(rule); setComposing(true); }}>Edit</Button><Button type="button" variant="ghost" size="sm" aria-label={`Remove ${rule.label}`} onClick={() => updateRules(slotConfig.rules.filter((item) => item.id !== rule.id))}>Remove</Button></span></li>)}</ol> : <p className="mt-3 text-xs text-muted-foreground">No rules configured. This slot must be configured before a run can start.</p>}
      {composing ? <div className="mt-3"><RuleComposer key={editingRule?.id ?? "new-rule"} slot={activeSlot} fields={fields} initial={editingRule ?? undefined} onCancel={() => { setComposing(false); setEditingRule(null); }} onApply={(rule) => { updateRules(editingRule ? slotConfig.rules.map((item) => item.id === rule.id ? rule : item) : [...slotConfig.rules, rule]); setComposing(false); setEditingRule(null); }} /></div> : <Button type="button" variant="outline" className="mt-3" disabled={activeSlot === "risk" && slotConfig.mode === "no_risk"} onClick={() => { setEditingRule(null); setComposing(true); }}>+ Add rule</Button>}
    </section>
  </div>;
}
