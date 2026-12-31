import { useMemo, useState, type ReactElement } from "react";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import { nodeName, servedLabel } from "../../lib/servedTitle";
import { RuleFieldPicker } from "../ruleFieldPicker/RuleFieldPicker";
import type { V3Authoring, V3Document, V3Expr } from "./v3Document";
import { DescribedText, fallbackDescription, useExprView } from "./V3ExprView";
import { PickNotice, useUniverseFieldPicks } from "./UniverseFieldPicks";
import { chosenField, fieldCatalog, readsUniverse } from "./universeFields";

export type ExprExpect = "bool" | "number" | "any";

type NodeMeta = V3Authoring["nodes"][number];

const CONNECTIVES = new Set(["all", "any", "not"]);

const selectClass =
  "h-7 max-w-full rounded border border-line bg-surface px-1.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-accent";

/** What a child field of `node` must return, from the node's own result type. */
export function childExpect(node: NodeMeta, field: string, parent: ExprExpect): ExprExpect {
  if (node.type === "if") return field === "when" ? "bool" : parent;
  if (CONNECTIVES.has(node.type)) return "bool";
  if (node.returns === "number") return "number";
  return "any";
}

function fits(node: NodeMeta, expect: ExprExpect): boolean {
  return expect === "any" || node.returns === "any" || node.returns === expect;
}

function blankNode(node: NodeMeta): V3Expr {
  const out: V3Expr = { type: node.type };
  for (const f of node.fields) {
    if (f.kind === "expr_list") out[f.name] = Array.from({ length: f.min_items ?? 1 }, () => null);
    else if (f.kind === "literal_list") out[f.name] = [];
    else if (node.type === "lit") out[f.name] = "";
    else out[f.name] = null;
  }
  return out;
}

function parseLiteral(text: string): string | number | boolean {
  const trimmed = text.trim();
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (trimmed !== "" && Number.isFinite(Number(trimmed))) return Number(trimmed);
  return text;
}

/**
 * The Spec's sentence for an all/any split into its checks, when it splits into exactly as many
 * parts as there are checks; otherwise null (a check then shows its own short form).
 */
export function checkParts(sentence: string | undefined, type: string, count: number): string[] | null {
  if (!sentence || (type !== "all" && type !== "any")) return null;
  const parts = sentence.split(type === "all" ? " and " : " or ");
  return parts.length === count ? parts : null;
}

export type V3ExprEditorProps = {
  value: V3Expr | null | undefined;
  onChange: (next: V3Expr | null) => void;
  expect: ExprExpect;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
  /** Accessible name for the top-level control. */
  label?: string;
  depth?: number;
  /**
   * Document path of this expression, e.g. `alpha.rules[id=a1].when`. Set as `data-path` on
   * each control (`<path>:value`, and `<path>:field` around the field picker) so tests can address any node.
   */
  path?: string;
};

const sub = (path: string | undefined, suffix: string) => (path ? `${path}${suffix}` : undefined);

/**
 * Edits one expression tree node by node, offering only what the Spec allows here.
 *
 * Inside a `V3ExprViewProvider`, a top-level expression with a path shows collapsed as its
 * Spec description until the author opens it, and stays open once edited (issue #152).
 */
export function V3ExprEditor(props: V3ExprEditorProps) {
  const { value, onChange, label, depth = 0, path } = props;
  const view = useExprView();
  const learn = useLearn();
  const picks = useUniverseFieldPicks();
  if (!view || depth !== 0 || !path) return <ExprForm {...props} />;
  const name = label ?? "expression";
  // Learn mode never changes how an expression renders (#810 review): it opens only when the
  // person clicks it, which Learn lets through, or when the running tour points inside it.
  const target = learn?.enabled ? learn.activeStep?.target : undefined;
  const toured = Boolean(value && target && (target === path || target.startsWith(`${path}.`)));
  if (value && !view.isOpen(path) && !toured) {
    const closed = (
      <button
        type="button"
        data-learn-pass
        data-path={`${path}:open`}
        aria-expanded={false}
        aria-label={`Edit ${name}: ${view.descriptions[path] ?? fallbackDescription(value, view.fieldTitles, view.nodeWords)}`}
        title="Edit"
        className="min-w-0 max-w-full flex-1 rounded border border-transparent px-1.5 py-1 text-left text-[12px] leading-snug text-ink [overflow-wrap:anywhere] hover:border-line hover:bg-surface-raised/60 focus:outline-none focus:ring-1 focus:ring-accent"
        onClick={() => view.setOpen(path, true)}
      >
        {view.descriptions[path] ? (
          <DescribedText text={view.descriptions[path]!} />
        ) : (
          <span className="italic text-ink-muted">{fallbackDescription(value, view.fieldTitles, view.nodeWords)}</span>
        )}
      </button>
    );
    return picks ? (
      <span className="flex min-w-0 max-w-full flex-1 flex-col items-stretch">
        {closed}
        <PickNotice at={path} closed />
      </span>
    ) : (
      closed
    );
  }
  return (
    <span className="flex min-w-0 max-w-full flex-1 flex-col items-start">
      <ExprForm
        {...props}
        onChange={(next) => {
          // An edited expression stays open, even one that was empty a moment ago.
          view.setOpen(path, true);
          onChange(next);
        }}
      />
      <PickNotice at={path} />
      {value && !toured ? (
        <button
          type="button"
          data-learn-pass
          data-path={`${path}:close`}
          aria-label={`Done editing ${name}`}
          className="mt-1 text-[10px] text-accent hover:underline max-[1024px]:min-h-11 max-[1024px]:min-w-11"
          onClick={() => view.setOpen(path, false)}
        >
          Done
        </button>
      ) : null}
    </span>
  );
}

/** Types a plain number; it becomes the value on Enter or leaving the box. */
function NumberBox({ label, path, onCommit }: { label?: string; path?: string; onCommit: (n: number) => void }) {
  const [text, setText] = useState("");
  const commit = () => {
    const n = Number(text.trim());
    if (text.trim() !== "" && Number.isFinite(n)) onCommit(n);
  };
  return (
    <input
      type="number"
      inputMode="decimal"
      aria-label={`${label ?? "Value"}: number`}
      data-path={path ? `${path}:number` : undefined}
      placeholder="number"
      className={cn(selectClass, "w-24")}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
      }}
    />
  );
}

function ExprForm({ value, onChange, expect, namespaces, authoring, doc, label, depth = 0, path }: V3ExprEditorProps) {
  const view = useExprView();
  const nodes = useMemo(() => authoring.nodes.filter((n) => fits(n, expect)), [authoring.nodes, expect]);
  const meta = value ? authoring.nodes.find((n) => n.type === value.type) : undefined;

  const typeSelect = learnNode(
    value?.type,
    (path && view?.descriptions[path]) || undefined,
    <select
      aria-label={label ?? "Expression type"}
      data-path={path}
      className={selectClass}
      value={value?.type ?? ""}
      onChange={(e) => {
        const next = authoring.nodes.find((n) => n.type === e.target.value);
        onChange(next ? blankNode(next) : null);
      }}
    >
      <option value="">{!value && expect === "number" ? "or an expression…" : "Choose…"}</option>
      {nodes.map((n) => (
        <option key={n.type} value={n.type} title={[n.meaning, n.example, `Exact name: ${n.type}`].filter(Boolean).join("\n")}>
          {nodeChoiceLabel(n)}
        </option>
      ))}
    </select>,
  );

  // An empty number is a number box first; an expression is the second choice (#863).
  if (!value && expect === "number") {
    return (
      <span className="inline-flex max-w-full flex-wrap items-center gap-1">
        <NumberBox label={label} path={path} onCommit={(n) => onChange({ type: "lit", value: n })} />
        {typeSelect}
      </span>
    );
  }
  if (!value || !meta) return typeSelect;

  if (value.type === "ref") {
    return (
      <RefEditor
        value={value}
        onChange={onChange}
        namespaces={namespaces}
        authoring={authoring}
        doc={doc}
        typeSelect={typeSelect}
        expect={expect}
        label={label}
        path={path}
      />
    );
  }
  if (value.type === "lit") {
    return (
      <span className="inline-flex max-w-full flex-wrap items-center gap-1">
        {typeSelect}
        <input
          aria-label="Value"
          data-path={sub(path, ":value")}
          className={cn(selectClass, "w-24")}
          value={String(value.value ?? "")}
          onChange={(e) => onChange({ type: "lit", value: parseLiteral(e.target.value) })}
        />
        <span className="text-[10px] text-ink-muted">{typeof value.value}</span>
      </span>
    );
  }

  const block = CONNECTIVES.has(value.type) || value.type === "if";
  return (
    <span
      className={cn(
        "inline-flex min-w-0 max-w-full flex-wrap items-center gap-1",
        block && "w-full flex-col items-start rounded border border-line/70 bg-surface-raised/40 p-1.5",
      )}
      data-depth={depth}
    >
      <span className="inline-flex flex-col">
        <span className="inline-flex items-center gap-1">
          {typeSelect}
          <button
            type="button"
            aria-label="Remove expression"
            className="px-1 text-[11px] text-ink-muted hover:text-danger"
            onClick={() => onChange(null)}
          >
            ×
          </button>
        </span>
        <NodeCaption node={meta} />
      </span>
      {meta.fields.map((field) => {
        const current = value[field.name];
        const update = (next: unknown) => onChange({ ...value, [field.name]: next });
        const childProps = {
          expect: childExpect(meta, field.name, expect),
          namespaces,
          authoring,
          doc,
          depth: depth + 1,
        };
        const childPath = sub(path, `.${field.name}`);
        if (field.kind === "expr") {
          return (
            <span key={field.name} className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-1">
              {/* An operand's name ("left", "right") is styled apart from a field's caption, and stacked
                  below 1280 px it gets its own line with room above, so the caption before it doesn't run on (#688 review). */}
              {meta.fields.length > 1 ? (
                <span className="text-[9px] font-semibold uppercase tracking-wide text-ink-faint max-xl:basis-full max-xl:pt-2" data-testid="operand-label">
                  {field.name}
                </span>
              ) : null}
              <V3ExprEditor {...childProps} path={childPath} label={field.name} value={current as V3Expr | null} onChange={update} />
            </span>
          );
        }
        if (field.kind === "expr_list") {
          const items = Array.isArray(current) ? (current as (V3Expr | null)[]) : [];
          return (
            <span key={field.name} className="flex w-full flex-col gap-1 pl-3">
              {items.map((item, i) => {
                const itemPath = sub(childPath, `[${i}]`);
                const partText = checkParts(depth === 0 && path ? view?.descriptions[path] : undefined, value.type, items.length)?.[i];
                const row = (
                <span className="inline-flex min-w-0 max-w-full items-start gap-1">
                  <V3ExprEditor
                    {...childProps}
                    path={itemPath}
                    label={`${field.name} ${i + 1}`}
                    value={item}
                    onChange={(next) => update(items.map((x, j) => (j === i ? next : x)))}
                  />
                  {items.length > (field.min_items ?? 0) ? (
                    <button
                      type="button"
                      aria-label={`Remove ${field.name} ${i + 1}`}
                      className="px-1 text-[11px] text-ink-muted hover:text-danger"
                      onClick={() => update(items.filter((_, j) => j !== i))}
                    >
                      −
                    </button>
                  ) : null}
                </span>
                );
                // Each test of a rule's top-level all/any is a part of the rule (#684).
                const learned = depth === 0 && CONNECTIVES.has(value.type) && item ? (
                  <Learnable
                    topic="glossary:test"
                    id={itemPath}
                    value={(itemPath && view?.descriptions[itemPath]) || partText || fallbackDescription(item, view?.fieldTitles, view?.nodeWords)}
                  >
                    {row}
                  </Learnable>
                ) : (
                  row
                );
                return (
                  <span key={i} className="flex min-w-0 max-w-full flex-col items-start">
                    {learned}
                    <PickNotice at={itemPath} />
                  </span>
                );
              })}
              <button
                type="button"
                data-path={sub(childPath, ":add")}
                className="self-start text-[10px] text-accent hover:underline"
                onClick={() => update([...items, null])}
              >
                + add {field.name === "items" ? "condition" : "argument"}
              </button>
            </span>
          );
        }
        if (field.kind === "literal_list") {
          const items = Array.isArray(current) ? (current as unknown[]) : [];
          return (
            <input
              key={field.name}
              aria-label={`${field.name} (comma separated)`}
              data-path={childPath}
              className={cn(selectClass, "w-48 max-w-full")}
              value={items.map(String).join(", ")}
              onChange={(e) =>
                update(
                  e.target.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean)
                    .map(parseLiteral),
                )
              }
            />
          );
        }
        return null;
      })}
    </span>
  );
}

/**
 * A node as the picker lists it: its served title, with the Spec's word or symbol after it when that
 * reads differently, e.g. "Plus (+)" but "Is above" (ADR 0088 rule 3, #730). A server that sends no
 * title gives the word, else the exact name marked (#1004).
 */
export function nodeChoiceLabel(node: NodeMeta): string {
  const label = servedLabel(nodeName({ nodes: [node] }, node.type));
  return node.title && node.label && node.label.toLowerCase() !== node.title.toLowerCase() ? `${label} (${node.label})` : label;
}

/** The node picker as a Learn target: its `node:<type>` topic, with this expression's sentence as its value. */
function learnNode(type: string | undefined, value: string | undefined, select: ReactElement): ReactElement {
  return type ? (
    <Learnable topic={`node:${type}`} value={value}>
      {select}
    </Learnable>
  ) : (
    select
  );
}

/**
 * One line under a node picker: the node's served meaning, e.g. "True when the left number is
 * greater than the right one" (ADR 0088 rule 3, #730). The width is the picker's own, so the line
 * never pushes the operands aside; hover shows the whole meaning and the worked example, and Learn
 * has the node's topic.
 */
function NodeCaption({ node }: { node: NodeMeta }) {
  if (!node.meaning) return null;
  return (
    <span
      className="block w-0 min-w-full truncate text-[10px] leading-tight text-ink-muted"
      data-testid="node-description"
      title={[node.meaning, node.example].filter(Boolean).join("\n")}
    >
      {node.meaning}
    </span>
  );
}

/** The field an expression reads: one searchable list of what this place can name. */
function RefEditor({
  value,
  onChange,
  namespaces,
  authoring,
  doc,
  typeSelect,
  expect,
  label = "Field",
  path,
}: Omit<V3ExprEditorProps, "value" | "depth"> & { value: V3Expr; typeSelect: ReactElement }) {
  const picks = useUniverseFieldPicks();
  const returned = Boolean(picks && path && readsUniverse(doc, path));
  const catalog = useMemo(() => fieldCatalog(doc, authoring, namespaces, returned), [doc, authoring, namespaces, returned]);
  const chosen = chosenField(value, catalog, authoring);
  const ns = String(value.ns);
  const topic = ns === "param" || ns === "def" ? `namespace:${ns}` : chosen ? `field:${chosen.id}` : "glossary:field";

  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-1">
      {typeSelect}
      <Learnable topic={topic}>
        <div data-path={sub(path, ":field")} className="w-64 min-w-0 max-w-full">
          <RuleFieldPicker
            label={label}
            catalog={catalog}
            fit={expect === "any" ? undefined : expect}
            firstTime={picks?.firstTime}
            chosen={chosen}
            onPick={(field, { adds }) => {
              const edit = () => onChange({ type: "ref", ns: field.id.split(".")[0], field: field.name });
              if (adds && picks && path) picks.add({ path, field, before: value }, edit);
              else edit();
            }}
            // The strategy's fields are here before its editor is, and only a strategy can add one.
            onRetry={() => undefined}
            onGoToUniverse={() => picks?.goToUniverse()}
          />
        </div>
      </Learnable>
    </span>
  );
}
