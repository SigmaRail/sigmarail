import { FieldHint, fieldTitle, valueMeaning, valueTitle } from "./fieldWords";
import { Fragment, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { DescribedText, definitionsRead, useExprView } from "./V3ExprView";
import { saysStartingSentence, STARTING_RULE_WORDS } from "./startingRule";
import { actionName, servedLabel } from "../../lib/servedTitle";
import { ServedNameText } from "../ServedNameText";
import { actionValue, exprValue } from "./v3LearnValues";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { V3ExprEditor } from "./V3ExprEditor";
import {
  blankAction,
  diagnosticsForRule,
  moveItem,
  nextRuleId,
  type V3Action,
  type V3Authoring,
  type V3Diagnostic,
  type V3OrderPair,
  type V3Document,
  type V3Expr,
  type V3Rule,
  type V3RuleDescriptions,
  type V3SlotKey,
} from "./v3Document";

const selectClass =
  "h-7 rounded border border-line bg-surface px-1.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-accent";

export type V3RuleListEditorProps = {
  slot: V3SlotKey;
  rules: V3Rule[];
  onChange: (rules: V3Rule[]) => void;
  authoring: V3Authoring;
  doc: V3Document;
  diagnostics: V3Diagnostic[];
  /** Document path of the rule list, e.g. `alpha.rules`. */
  path: string;
  /** Rule descriptions keyed `<slot>.rule.<id>`. */
  descriptions?: V3RuleDescriptions;
  /** Item keys another author changed; their rule cards are highlighted. */
  highlighted?: ReadonlySet<string>;
};

const NOTE_SHOWN = "sigmarail.starting-rule-note-shown";
/** Whether the note had been shown in this browser before this page was opened; read once. */
let noteShownBefore: boolean | null = null;
/** For tests: read the browser's record again. */
export function forgetStartingRuleNote(): void {
  noteShownBefore = null;
}
function startingRuleNoteShownBefore(): boolean {
  if (noteShownBefore === null) {
    try {
      noteShownBefore = window.localStorage.getItem(NOTE_SHOWN) !== null;
      window.localStorage.setItem(NOTE_SHOWN, "1");
    } catch {
      noteShownBefore = false;
    }
  }
  return noteShownBefore;
}

/**
 * The starting sell rule in the words agreed for it (#431), while it still does what it was
 * written to do and the Universe column it reads is still RS rating. That it is a starting rule is said beside it the first time, on every visit to
 * the rule until the page is reloaded; after that it waits behind the question mark.
 */
function StartingRuleSentence() {
  const [open, setOpen] = useState(() => !startingRuleNoteShownBefore());
  const [asked] = useState(open);
  return (
    <div className="space-y-1 text-[12px]">
      <p className="text-ink">
        <span data-testid="rule-description">{STARTING_RULE_WORDS.sentence}</span>
        {asked ? null : (
          <button
            type="button"
            aria-label="About this starting rule"
            aria-expanded={open}
            className="ml-1.5 inline-flex h-6 min-w-6 items-center justify-center rounded-full border border-line px-1 text-[11px] font-semibold text-ink-muted hover:border-accent hover:text-accent"
            onClick={() => setOpen((was) => !was)}
          >
            ?
          </button>
        )}
      </p>
      {open ? (
        <p className="text-ink-muted" data-testid="starting-rule-note">
          {STARTING_RULE_WORDS.note}
        </p>
      ) : null}
    </div>
  );
}

/** Ordered `when → then` rules for one slot (ADR 0005); actions limited to the slot's own. */
export function V3RuleListEditor({
  slot,
  rules,
  onChange,
  authoring,
  doc,
  diagnostics,
  path,
  descriptions = {},
  highlighted = new Set<string>(),
}: V3RuleListEditorProps) {
  const view = useExprView();
  const slotMeta = authoring.slots.find((s) => s.slot === slot);
  if (!slotMeta) return null;
  const ruleFields = authoring.rule?.fields ?? [];
  const priorityMeta = ruleFields.find((f) => f.name === "priority");
  const onceMeta = ruleFields.find((f) => f.name === "once");
  const actionMetas = authoring.actions.filter((a) => slotMeta.actions.includes(a.type));
  const exprDescriptions = view?.descriptions ?? {};

  const updateRule = (index: number, rule: V3Rule) => onChange(rules.map((r, i) => (i === index ? rule : r)));

  return (
    <section aria-label={`${slot} rules`} className="space-y-2">
      {/* The slot header above says what the rules run for and what no match means (#625). */}
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Rules</h3>
      <V3DiagnosticList diagnostics={diagnostics.filter((d) => d.path === path)} />

      {rules.length === 0 ? <p className="text-[11px] italic text-ink-muted">No rules yet.</p> : null}

      {rules.map((rule, index) => {
        const itemKey = `${slot}.rule.${rule.id}`;
        const changedElsewhere = highlighted.has(itemKey);
        const description = descriptions[itemKey];
        const priority = rule.priority ?? (priorityMeta?.default as number | undefined) ?? 0;
        const drawnFields = new Set(
          rule.then.flatMap((action, ai) =>
            drawnFieldNames(actionMetas.find((m) => m.type === action.type)).map(
              (name) => `${path}[id=${rule.id}].then[${ai}].${name}`,
            ),
          ),
        );
        return (
          <Learnable key={`${rule.id}-${index}`} topic="glossary:rule" id={`rule:${rule.id}`} value={description ?? rule.label}>
          <article
            aria-label={`Rule ${rule.id}`}
            data-changed-elsewhere={changedElsewhere ? "true" : undefined}
            className={cn(
              "space-y-2 rounded-lg border border-line bg-surface p-2.5",
              changedElsewhere && "border-accent ring-1 ring-accent/50",
            )}
          >
            {/* The controls round the sentence stay above the press areas of its links (#1402). */}
            <div className="relative z-[1] flex flex-wrap items-center gap-2">
              <Input
                aria-label="Rule id"
                className="h-7 w-16 font-mono text-[11px]"
                value={rule.id}
                onChange={(e) => updateRule(index, { ...rule, id: e.target.value })}
              />
              <Input
                aria-label="Rule label"
                className="h-7 min-w-40 flex-1 text-[12px]"
                value={rule.label}
                placeholder="What this rule does"
                onChange={(e) => updateRule(index, { ...rule, label: e.target.value })}
              />
              {priorityMeta ? (
                <Learnable topic="glossary:priority" id={`rule:${rule.id}.priority`} value={`${rule.id} has priority ${priority}`}>
                <label className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
                  priority
                  <Input
                    aria-label="Rule priority"
                    type="number"
                    step={1}
                    className="h-7 w-16 text-[11px]"
                    value={priority}
                    onChange={(e) => {
                      const next: V3Rule = { ...rule };
                      const value = Number.parseInt(e.target.value, 10);
                      if (Number.isNaN(value) || value === priorityMeta.default) delete next.priority;
                      else next.priority = value;
                      updateRule(index, next);
                    }}
                  />
                </label>
                </Learnable>
              ) : null}
              {onceMeta ? (
                <Learnable topic="glossary:once" id={`rule:${rule.id}.once`} value={`${rule.id}: once ${rule.once ?? "none"}`}>
                <label className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
                  once
                  <select
                    aria-label="Rule once"
                    className={selectClass}
                    value={rule.once ?? ""}
                    onChange={(e) => {
                      const next: V3Rule = { ...rule };
                      if (e.target.value) next.once = e.target.value;
                      else delete next.once;
                      updateRule(index, next);
                    }}
                  >
                    <option value="">none</option>
                    {(onceMeta.values ?? []).map((v) => (
                      <option key={String(v)} value={String(v)}>
                        per {String(v)}
                      </option>
                    ))}
                  </select>
                </label>
                </Learnable>
              ) : null}
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2" aria-label="Move rule up"
                disabled={index === 0} onClick={() => onChange(moveItem(rules, index, -1))}>↑</Button>
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2" aria-label="Move rule down"
                disabled={index === rules.length - 1} onClick={() => onChange(moveItem(rules, index, 1))}>↓</Button>
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2 text-danger" aria-label="Delete rule"
                onClick={() => onChange(rules.filter((_, i) => i !== index))}>Delete</Button>
            </div>

            {saysStartingSentence(rule, doc.universe.query?.fields ?? {}) ? (
              <StartingRuleSentence />
            ) : description ? (
              <p className="isolate text-[11px] text-ink-muted" data-testid="rule-description">
                <DescribedText text={description} defs={definitionsRead(rule, exprDescriptions)} />
              </p>
            ) : null}
            {changedElsewhere ? <p className="text-[10px] font-semibold text-accent">Changed by another author</p> : null}

            <Learnable topic="glossary:condition" id={`rule:${rule.id}.when`} value={exprDescriptions[`${path}[id=${rule.id}].when`]}>
            <div className="relative flex flex-wrap items-start gap-x-2 gap-y-1">
              <span className="mt-1.5 w-10 shrink-0 text-[11px] font-semibold text-ink-muted">when</span>
              <V3ExprEditor
                label="Condition"
                path={`${path}[id=${rule.id}].when`}
                value={rule.when}
                onChange={(when) => updateRule(index, { ...rule, when })}
                expect="bool"
                namespaces={slotMeta.namespaces}
                authoring={authoring}
                doc={doc}
              />
            </div>
            </Learnable>

            <Learnable topic="glossary:action" id={`rule:${rule.id}.then`} value={rule.then.map((a) => a.type).join(", ") || undefined}>
            <div className="flex items-start gap-2">
              <span className="mt-1.5 w-10 shrink-0 text-[11px] font-semibold text-ink-muted">then</span>
              <div className="flex flex-1 flex-col gap-1.5">
                {rule.then.map((action, ai) => (
                  <ActionCard
                    key={ai}
                    learnId={`rule:${rule.id}.then[${ai}]`}
                    path={`${path}[id=${rule.id}].then[${ai}]`}
                    action={action}
                    meta={actionMetas.find((m) => m.type === action.type)}
                    ruleId={rule.id}
                    namespaces={slotMeta.namespaces}
                    authoring={authoring}
                    doc={doc}
                    diagnostics={diagnostics}
                    onChange={(next) =>
                      updateRule(index, { ...rule, then: rule.then.map((a, j) => (j === ai ? next : a)) })
                    }
                    onRemove={() => updateRule(index, { ...rule, then: rule.then.filter((_, j) => j !== ai) })}
                  />
                ))}
                <select
                  aria-label="Add action"
                  className={cn(selectClass, "self-start")}
                  value=""
                  onChange={(e) => {
                    const meta = actionMetas.find((m) => m.type === e.target.value);
                    if (meta) updateRule(index, { ...rule, then: [...rule.then, blankAction(meta)] });
                  }}
                >
                  <option value="">+ add action…</option>
                  {actionMetas.map((m) => (
                    <option key={m.type} value={m.type} title={`Exact name: ${m.type}`}>
                      {servedLabel(actionName(authoring, m.type))}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            </Learnable>
            {/* A diagnostic on an action field the card draws shows beside that field, not again here (#1371). */}
            <V3DiagnosticList
              diagnostics={diagnosticsForRule(diagnostics, slot, rule.id).filter((d) => !drawnFields.has(d.path))}
            />
          </article>
          </Learnable>
        );
      })}

      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() =>
          onChange([...rules, { id: nextRuleId(rules, slot), label: "", when: null, then: [] }])
        }
      >
        + Add rule
      </Button>
    </section>
  );
}

function ActionCard({
  learnId,
  path,
  action,
  meta,
  ruleId,
  namespaces,
  authoring,
  doc,
  diagnostics,
  onChange,
  onRemove,
}: {
  learnId: string;
  path: string;
  action: V3Action;
  meta: V3Authoring["actions"][number] | undefined;
  ruleId: string;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
  diagnostics: V3Diagnostic[];
  onChange: (next: V3Action) => void;
  onRemove: () => void;
}) {
  const descriptions = useExprView()?.descriptions ?? {};
  const choices = (field: { name: string; values?: (string | number | boolean)[] }) =>
    action.type === "order" ? orderChoices(field, action, authoring, doc) : (field.values ?? []).map(String);
  const describe = (field: string) => descriptions[`${path}.${field}`];
  return (
    <Learnable topic={`action:${action.type}`} id={learnId} value={actionValue(action, doc, describe)}>
    <div data-action-card="" className="flex flex-wrap items-center gap-2 rounded border border-line/70 bg-surface-raised/40 px-2 py-1.5">
      {/* The action's served title; its exact name is in the hover (#1004). */}
      <ServedNameText name={actionName(authoring, action.type)} className="text-[11px] font-semibold text-ink" />
      {!meta ? <span className="text-[11px] text-danger">not allowed in this slot</span> : null}
      {meta?.fields.map((field) => {
        const current = action[field.name];
        const set = (value: unknown) => {
          const next = { ...action };
          if (value === undefined) delete next[field.name];
          else next[field.name] = value;
          onChange(next);
        };
        // The served Check message for this field, with no path in front (#839 review, #1371).
        const problems = <FieldDiagnostics diagnostics={diagnostics.filter((d) => d.path === `${path}.${field.name}`)} />;
        if (field.kind === "enum") {
          return (
            <Fragment key={field.name}>
            <Learnable topic={`action:${action.type}.${field.name}`} value={current == null ? undefined : String(current)}>
            <label className="inline-flex items-center gap-1 text-[10px] text-ink-muted" title={field.meaning}>
              {fieldTitle(field)}
              <select
                aria-label={fieldTitle(field)}
                data-path={`${path}.${field.name}`}
                className={selectClass}
                value={current == null ? "" : String(current)}
                onChange={(e) => {
                  const value = e.target.value === "" ? undefined : e.target.value;
                  if (action.type === "order" && field.name === "order_type" && value !== undefined) {
                    onChange(withOrderType(action, value, authoring, doc));
                  } else set(value);
                }}
              >
                {!field.required ? <option value="">—</option> : null}
                {choices(field).map((v) => (
                  <option key={v} value={v} title={valueMeaning(field, v)}>
                    {valueTitle(field, v)}
                  </option>
                ))}
              </select>
            </label>
            </Learnable>
            {problems}
            </Fragment>
          );
        }
        if (field.kind === "string") {
          // An insight's setup defaults to the rule id (ADR 0040), so the id is the placeholder.
          return (
            <Fragment key={field.name}>
            <Learnable topic={`action:${action.type}.${field.name}`} value={current == null ? undefined : String(current)}>
            <label className="inline-flex items-center gap-1 text-[10px] text-ink-muted" title={field.meaning}>
              {fieldTitle(field)}
              <Input
                aria-label={fieldTitle(field)}
                data-path={`${path}.${field.name}`}
                className="h-7 w-28 font-mono text-[11px]"
                value={current == null ? "" : String(current)}
                placeholder={field.name === "setup" ? ruleId : undefined}
                onChange={(e) => set(e.target.value === "" && !field.required ? undefined : e.target.value)}
              />
            </label>
            </Learnable>
            {problems}
            </Fragment>
          );
        }
        if (field.kind === "expr") {
          const present = field.required || current != null;
          return (
            <Fragment key={field.name}>
            <Learnable topic={`action:${action.type}.${field.name}`} value={exprValue(current, doc, describe(field.name))}>
            <span className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-1 text-[10px] text-ink-muted" title={field.meaning}>
              {fieldTitle(field)}
              {present ? (
                <V3ExprEditor
                  label={fieldTitle(field)}
                  path={`${path}.${field.name}`}
                  value={current as V3Expr | null}
                  onChange={(next) => set(next === null && !field.required ? undefined : next)}
                  expect="number"
                  namespaces={namespaces}
                  authoring={authoring}
                  doc={doc}
                />
              ) : null}
              {present && field.unit_text ? <FieldHint field={{ ...field, summary: undefined }} value={current as V3Expr | null} /> : null}
              {present ? null : (
                <button
                  type="button"
                  data-path={`${path}.${field.name}:set`}
                  className="text-accent hover:underline"
                  onClick={() => set(null)}
                >
                  + set
                </button>
              )}
            </span>
            </Learnable>
            {problems}
            </Fragment>
          );
        }
        return null;
      })}
      <button type="button" aria-label={`Remove ${servedLabel(actionName(authoring, action.type))}`} className="ml-auto px-1 text-[11px] text-ink-muted hover:text-danger" onClick={onRemove}>
        ×
      </button>
    </div>
    </Learnable>
  );
}

/** The kinds of action field the card draws a control for. */
const DRAWN_KINDS = new Set(["enum", "string", "expr"]);

/** The fields of an action the card draws; none for an action the slot doesn't allow. */
function drawnFieldNames(meta: V3Authoring["actions"][number] | undefined): string[] {
  return (meta?.fields ?? []).filter((field) => DRAWN_KINDS.has(field.kind)).map((field) => field.name);
}

/** The served order pairs for the document's decide value, or null when the server serves none. */
function servedOrders(authoring: V3Authoring, doc: V3Document): V3OrderPair[] | null {
  const orders = authoring.schedule.orders;
  if (!orders) return null;
  return orders[doc.schedule.decide] ?? [];
}

/**
 * An order's type and session choices: only the pairs the runtime places under the strategy's
 * decide value (#839, ADR 0096 rule 2). A stored value outside them stays listed, so it shows as
 * stored next to its Check message. An older server without `orders` keeps the field's values.
 */
function orderChoices(
  field: { name: string; values?: (string | number | boolean)[] },
  action: V3Action,
  authoring: V3Authoring,
  doc: V3Document,
): string[] {
  const all = (field.values ?? []).map(String);
  const pairs = servedOrders(authoring, doc);
  if (!pairs || (field.name !== "order_type" && field.name !== "session")) return all;
  const offered =
    field.name === "order_type"
      ? pairs.map((p) => p.order_type)
      : pairs.filter((p) => p.order_type === String(action.order_type)).map((p) => p.session);
  const current = action[field.name];
  const keep = new Set([...offered, ...(current == null ? [] : [String(current)])]);
  // In the field's own order, then anything served that the field doesn't list.
  return [...all.filter((v) => keep.has(v)), ...[...keep].filter((v) => !all.includes(v))];
}

/** A new order type keeps its session if the runtime places that pair, else takes its first served one. */
function withOrderType(action: V3Action, orderType: string, authoring: V3Authoring, doc: V3Document): V3Action {
  const pairs = servedOrders(authoring, doc);
  const next: V3Action = { ...action, order_type: orderType };
  if (!pairs) return next;
  const sessions = pairs.filter((p) => p.order_type === orderType).map((p) => p.session);
  if (sessions.length && !sessions.includes(String(action.session))) next.session = sessions[0];
  return next;
}

/** One field's Check messages, shown under it; the document path is kept as data-diagnostic-path (#845, #851). */
function FieldDiagnostics({ diagnostics }: { diagnostics: V3Diagnostic[] }) {
  if (diagnostics.length === 0) return null;
  return (
    <ul role="alert" className="basis-full space-y-0.5 rounded border border-warn/30 bg-warn-soft px-2 py-1 text-[11px] text-warn">
      {diagnostics.map((d, i) => (
        <li key={`${d.code}-${i}`} data-diagnostic-path={d.path}>
          {d.message}
        </li>
      ))}
    </ul>
  );
}
