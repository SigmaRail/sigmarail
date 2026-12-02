import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { cn } from "../../lib/utils";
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
  const slotMeta = authoring.slots.find((s) => s.slot === slot);
  if (!slotMeta) return null;
  const ruleFields = authoring.rule?.fields ?? [];
  const priorityMeta = ruleFields.find((f) => f.name === "priority");
  const onceMeta = ruleFields.find((f) => f.name === "once");
  const actionMetas = authoring.actions.filter((a) => slotMeta.actions.includes(a.type));

  const updateRule = (index: number, rule: V3Rule) => onChange(rules.map((r, i) => (i === index ? rule : r)));

  return (
    <section aria-label={`${slot} rules`} className="space-y-2">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Rules</h3>
        <p className="text-[11px] text-ink-muted">
          Runs for {slotMeta.decision_unit}. No matching rule means <strong>{slotMeta.no_match}</strong>.
        </p>
      </header>
      <V3DiagnosticList diagnostics={diagnostics.filter((d) => d.path === path)} />

      {rules.length === 0 ? <p className="text-[11px] italic text-ink-muted">No rules yet.</p> : null}

      {rules.map((rule, index) => {
        const itemKey = `${slot}.rule.${rule.id}`;
        const changedElsewhere = highlighted.has(itemKey);
        const description = descriptions[itemKey];
        return (
          <article
            key={`${rule.id}-${index}`}
            aria-label={`Rule ${rule.id}`}
            data-changed-elsewhere={changedElsewhere ? "true" : undefined}
            className={cn(
              "space-y-2 rounded-lg border border-line bg-surface p-2.5",
              changedElsewhere && "border-accent ring-1 ring-accent/50",
            )}
          >
            <div className="flex flex-wrap items-center gap-2">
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
                <label className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
                  priority
                  <Input
                    aria-label="Rule priority"
                    type="number"
                    step={1}
                    className="h-7 w-16 text-[11px]"
                    value={rule.priority ?? (priorityMeta.default as number | undefined) ?? 0}
                    onChange={(e) => {
                      const next: V3Rule = { ...rule };
                      const value = Number.parseInt(e.target.value, 10);
                      if (Number.isNaN(value) || value === priorityMeta.default) delete next.priority;
                      else next.priority = value;
                      updateRule(index, next);
                    }}
                  />
                </label>
              ) : null}
              {onceMeta ? (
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
              ) : null}
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2" aria-label="Move rule up"
                disabled={index === 0} onClick={() => onChange(moveItem(rules, index, -1))}>↑</Button>
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2" aria-label="Move rule down"
                disabled={index === rules.length - 1} onClick={() => onChange(moveItem(rules, index, 1))}>↓</Button>
              <Button type="button" variant="ghost" size="sm" className="h-7 px-2 text-danger" aria-label="Delete rule"
                onClick={() => onChange(rules.filter((_, i) => i !== index))}>Delete</Button>
            </div>

            {description ? (
              <p className="text-[11px] text-ink-muted" data-testid="rule-description">
                {description}
              </p>
            ) : null}
            {changedElsewhere ? <p className="text-[10px] font-semibold text-accent">Changed by another author</p> : null}

            <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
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

            <div className="flex items-start gap-2">
              <span className="mt-1.5 w-10 shrink-0 text-[11px] font-semibold text-ink-muted">then</span>
              <div className="flex flex-1 flex-col gap-1.5">
                {rule.then.map((action, ai) => (
                  <ActionCard
                    key={ai}
                    path={`${path}[id=${rule.id}].then[${ai}]`}
                    action={action}
                    meta={actionMetas.find((m) => m.type === action.type)}
                    ruleId={rule.id}
                    namespaces={slotMeta.namespaces}
                    authoring={authoring}
                    doc={doc}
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
                    <option key={m.type} value={m.type}>
                      {m.type}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <V3DiagnosticList diagnostics={diagnosticsForRule(diagnostics, slot, rule.id)} />
          </article>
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
  path,
  action,
  meta,
  ruleId,
  namespaces,
  authoring,
  doc,
  onChange,
  onRemove,
}: {
  path: string;
  action: V3Action;
  meta: V3Authoring["actions"][number] | undefined;
  ruleId: string;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
  onChange: (next: V3Action) => void;
  onRemove: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded border border-line/70 bg-surface-raised/40 px-2 py-1.5">
      <span className="font-mono text-[11px] font-semibold text-ink">{action.type}</span>
      {!meta ? <span className="text-[11px] text-danger">not allowed in this slot</span> : null}
      {meta?.fields.map((field) => {
        const current = action[field.name];
        const set = (value: unknown) => {
          const next = { ...action };
          if (value === undefined) delete next[field.name];
          else next[field.name] = value;
          onChange(next);
        };
        if (field.kind === "enum") {
          return (
            <label key={field.name} className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
              {field.name}
              <select
                aria-label={field.name}
                data-path={`${path}.${field.name}`}
                className={selectClass}
                value={current == null ? "" : String(current)}
                onChange={(e) => set(e.target.value === "" ? undefined : e.target.value)}
              >
                {!field.required ? <option value="">—</option> : null}
                {(field.values ?? []).map((v) => (
                  <option key={String(v)} value={String(v)}>
                    {String(v)}
                  </option>
                ))}
              </select>
            </label>
          );
        }
        if (field.kind === "string") {
          // An insight's setup defaults to the rule id (ADR 0040), so the id is the placeholder.
          return (
            <label key={field.name} className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
              {field.name}
              <Input
                aria-label={field.name}
                data-path={`${path}.${field.name}`}
                className="h-7 w-28 font-mono text-[11px]"
                value={current == null ? "" : String(current)}
                placeholder={field.name === "setup" ? ruleId : undefined}
                onChange={(e) => set(e.target.value === "" && !field.required ? undefined : e.target.value)}
              />
            </label>
          );
        }
        if (field.kind === "expr") {
          const present = field.required || current != null;
          return (
            <span key={field.name} className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-1 text-[10px] text-ink-muted">
              {field.name}
              {present ? (
                <V3ExprEditor
                  label={field.name}
                  path={`${path}.${field.name}`}
                  value={current as V3Expr | null}
                  onChange={(next) => set(next === null && !field.required ? undefined : next)}
                  expect="number"
                  namespaces={namespaces}
                  authoring={authoring}
                  doc={doc}
                />
              ) : (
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
          );
        }
        return null;
      })}
      <button type="button" aria-label={`Remove ${action.type}`} className="ml-auto px-1 text-[11px] text-ink-muted hover:text-danger" onClick={onRemove}>
        ×
      </button>
    </div>
  );
}
