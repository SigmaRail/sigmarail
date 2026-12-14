import { useMemo, useState, type ReactElement } from "react";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import type { V3Authoring, V3Document, V3Expr } from "./v3Document";
import { DescribedText, fallbackDescription, useExprView } from "./V3ExprView";
import { fieldName, namespaceName, nodeName, plainCode, servedLabel } from "../../lib/servedTitle";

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
   * each control (`<path>:ns`, `<path>:field`, `<path>:value`) so tests can address any node.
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
  if (!view || depth !== 0 || !path) return <ExprForm {...props} />;
  const name = label ?? "expression";
  // Learn mode never changes how an expression renders (#810 review): it opens only when the
  // person clicks it, which Learn lets through, or when the running tour points inside it.
  const target = learn?.enabled ? learn.activeStep?.target : undefined;
  const toured = Boolean(value && target && (target === path || target.startsWith(`${path}.`)));
  if (value && !view.isOpen(path) && !toured) {
    return (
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
  }
  return (
    <span className="flex min-w-0 max-w-full flex-1 flex-col items-start gap-1">
      <ExprForm
        {...props}
        onChange={(next) => {
          // An edited expression stays open, even one that was empty a moment ago.
          view.setOpen(path, true);
          onChange(next);
        }}
      />
      {value && !toured ? (
        <button
          type="button"
          data-learn-pass
          data-path={`${path}:close`}
          aria-label={`Done editing ${name}`}
          className="text-[10px] text-accent hover:underline"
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
                <span key={i} className="inline-flex min-w-0 max-w-full items-start gap-1">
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
                return depth === 0 && CONNECTIVES.has(value.type) && item ? (
                  <Learnable
                    key={i}
                    topic="glossary:test"
                    id={itemPath}
                    value={(itemPath && view?.descriptions[itemPath]) || partText || fallbackDescription(item, view?.fieldTitles, view?.nodeWords)}
                  >
                    {row}
                  </Learnable>
                ) : (
                  row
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

/** Whether a value of `type` (`number`, `bool`, `string`) can stand where `expect` is wanted. */
export function typeFits(type: string | undefined, expect: ExprExpect): boolean {
  return expect === "any" || type === undefined || type === expect;
}

type FieldChoice = { name: string; type?: string; basis?: string; description?: string; title?: string; meaning?: string };

/**
 * One line under a field picker: the field's title, e.g. "Relative strength rating (percentile 0-100)".
 * Its meaning shows on hover and in Learn (#715 C4). Older servers send no title: then the
 * description, after the price basis.
 */
function FieldCaption({ field }: { field: FieldChoice }) {
  const basis = field.basis && field.basis !== "none" ? (BASIS_WORDS[field.basis] ?? plainCode(field.basis)) : null;
  const text = field.title ?? field.description;
  if (!text && !basis) return null;
  return (
    <span
      className="block w-full truncate text-[10px] leading-tight text-ink-muted"
      data-testid="field-description"
      title={field.meaning ?? field.description}
    >
      {!field.title && basis ? <strong className="font-semibold">{basis} · </strong> : null}
      {text}
    </span>
  );
}

/** The fields a reference in `ns` may name here: only those of the expected type. */
/** The price basis in words; Studio's own, as no text is served for it yet (#1004 gap list). */
const BASIS_WORDS: Record<string, string> = {
  raw: "as traded",
  split_adjusted: "split-adjusted",
  total_return: "total return",
};

/**
 * A field as the picker lists it: its served title (#1004). Parameters and definitions are the
 * author's own names and read as written. Where two fields share a title, the exact name follows
 * it so they read apart.
 */
function choiceLabel(authoring: V3Authoring, ns: string, name: string, repeated = false): string {
  if (ns === "param" || ns === "def") return name;
  const label = servedLabel(fieldName(authoring, ns, name));
  return repeated ? `${label} (${name})` : label;
}

export function fieldChoices(
  ns: string,
  expect: ExprExpect,
  authoring: V3Authoring,
  doc: Pick<V3Document, "params" | "defs">,
): FieldChoice[] {
  let choices: FieldChoice[];
  if (ns === "param") {
    choices = Object.entries(doc.params ?? {})
      .map(([name, spec]) => ({ name, type: spec.type }))
      .sort((a, b) => a.name.localeCompare(b.name));
  } else if (ns === "def") {
    // A def's type is that of its expression, which the editor doesn't infer: offer them all.
    choices = Object.keys(doc.defs ?? {})
      .sort()
      .map((name) => ({ name }));
  } else {
    choices = authoring.fields
      .filter((f) => f.ns === ns)
      .map((f) => ({ name: f.name, type: f.type, basis: f.basis, description: f.description, title: f.title, meaning: f.meaning }));
  }
  return choices.filter((c) => typeFits(c.type, expect));
}

function RefEditor({
  value,
  onChange,
  namespaces,
  authoring,
  doc,
  typeSelect,
  expect,
  path,
}: {
  value: V3Expr;
  onChange: (next: V3Expr | null) => void;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
  typeSelect: ReactElement;
  expect: ExprExpect;
  path?: string;
}) {
  const ns = typeof value.ns === "string" ? value.ns : "";
  const choices = useMemo(() => fieldChoices(ns, expect, authoring, doc), [ns, expect, authoring, doc]);
  const field = typeof value.field === "string" ? value.field : "";
  const selected = choices.find((c) => c.name === field);
  const repeatedTitles = useMemo(() => {
    const seen = new Set<string>();
    const repeated = new Set<string>();
    for (const c of choices) {
      if (!c.title) continue;
      if (seen.has(c.title)) repeated.add(c.title);
      seen.add(c.title);
    }
    return repeated;
  }, [choices]);

  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-1">
      {typeSelect}
      <Learnable topic={ns ? `namespace:${ns}` : "glossary:namespace"}>
      <select
        aria-label="Namespace"
        data-path={sub(path, ":ns")}
        className={selectClass}
        value={ns}
        onChange={(e) => onChange({ type: "ref", ns: e.target.value, field: null })}
      >
        <option value="">ns…</option>
        {namespaces.map((n) => (
          <option key={n} value={n} title={`Exact name: ${n}`}>
            {servedLabel(namespaceName(authoring, n))}
          </option>
        ))}
      </select>
      </Learnable>
      <Learnable topic={ns === "param" || ns === "def" ? `namespace:${ns}` : ns && field ? `field:${ns}.${field}` : "glossary:field"}>
      <select
        aria-label="Field"
        data-path={sub(path, ":field")}
        className={cn(selectClass, "max-w-48")}
        value={field}
        onChange={(e) => onChange({ type: "ref", ns, field: e.target.value })}
        disabled={!ns}
      >
        <option value="">field…</option>
        {field && !selected ? <option value={field}>{choiceLabel(authoring, ns, field)} (not offered here)</option> : null}
        {choices.map((c) => (
          <option key={c.name} value={c.name} title={`${c.meaning ?? c.description ?? ""}${c.meaning || c.description ? " " : ""}Exact name: ${c.name}`}>
            {choiceLabel(authoring, ns, c.name, repeatedTitles.has(c.title ?? ""))}
            {c.basis && BASIS_WORDS[c.basis] ? ` · ${BASIS_WORDS[c.basis]}` : ""}
          </option>
        ))}
      </select>
      </Learnable>
      {selected ? <FieldCaption field={selected} /> : null}
    </span>
  );
}
