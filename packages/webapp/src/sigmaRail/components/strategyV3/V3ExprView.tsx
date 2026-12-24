import { formatNumber } from "../../lib/format";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { V3Expr, V3Param } from "./v3Document";

/** Expression descriptions keyed by the editor's path (Spec `describe_expressions`). */
export type V3ExprDescriptions = Record<string, string>;

export type V3ExprView = {
  descriptions: V3ExprDescriptions;
  /** Served field titles keyed `ns.field` (ADR 0082), for the stand-in before a description arrives. */
  fieldTitles: Record<string, string>;
  /** Each expression node's served title or word ("is at least"), for the same stand-in (#1004). */
  nodeWords: Record<string, string>;
  /** The document's parameters, so a sentence shows each one's value beside its name (#671). */
  params: Record<string, V3Param>;
  isOpen: (path: string) => boolean;
  setOpen: (path: string, open: boolean) => void;
};

const ExprViewContext = createContext<V3ExprView | null>(null);

/**
 * Read first, edit on demand (issue #152): expressions start collapsed to one line, and the
 * editor remembers which ones the author opened while the strategy stays open.
 */
const NO_TITLES: Record<string, string> = {};
const NO_PARAMS: Record<string, V3Param> = {};

export function V3ExprViewProvider({
  descriptions,
  fieldTitles = NO_TITLES,
  nodeWords = NO_TITLES,
  params = NO_PARAMS,
  children,
}: {
  descriptions: V3ExprDescriptions;
  fieldTitles?: Record<string, string>;
  nodeWords?: Record<string, string>;
  params?: Record<string, V3Param>;
  children: ReactNode;
}) {
  const [open, setOpenPaths] = useState<ReadonlySet<string>>(() => new Set());
  const setOpen = useCallback((path: string, next: boolean) => {
    setOpenPaths((current) => {
      if (current.has(path) === next) return current;
      const copy = new Set(current);
      if (next) copy.add(path);
      else copy.delete(path);
      return copy;
    });
  }, []);
  const value = useMemo<V3ExprView>(
    () => ({ descriptions, fieldTitles, nodeWords, params, isOpen: (path) => open.has(path), setOpen }),
    [descriptions, fieldTitles, nodeWords, params, open, setOpen],
  );
  return <ExprViewContext.Provider value={value}>{children}</ExprViewContext.Provider>;
}

/** The collapse state, or null outside a provider (the editor then always shows the form). */
export function useExprView(): V3ExprView | null {
  return useContext(ExprViewContext);
}

/**
 * A short stand-in until the Spec's description arrives, or while the expression doesn't parse.
 * A field reads by its served title, as the description will (#671); names otherwise. A node reads
 * by the Spec's word, else its served title (`nodeWordsOf`), a comparison as "<left> is at least
 * <right>"; a node with neither reads "…" and never by its type (#1004).
 */
export function fallbackDescription(
  value: V3Expr,
  fieldTitles: Record<string, string> = NO_TITLES,
  nodeWords: Record<string, string> = NO_TITLES,
): string {
  if (value.type === "ref") {
    if (typeof value.field !== "string" || !value.field) return "field…";
    if (value.ns === "param") return `parameter ${value.field}`;
    if (value.ns === "def") return `definition ${value.field}`;
    return fieldTitles[`${String(value.ns)}.${value.field}`] || value.field;
  }
  if (value.type === "lit") {
    if (value.value === undefined || value.value === "") return "value…";
    // As the Spec's description will read it (lang/nodes.py _fmt_number): a whole number grouped,
    // any other as written, so the sentence doesn't change form when the description arrives (#1142).
    const v = value.value;
    return typeof v === "number" && Number.isInteger(v) ? v.toLocaleString("en-US") : String(v);
  }
  const word = nodeWords[String(value.type)];
  if (!word) return "…";
  const { left, right } = value as { left?: unknown; right?: unknown };
  if (isExpr(left) && isExpr(right)) {
    return `${fallbackDescription(left, fieldTitles, nodeWords)} ${word} ${fallbackDescription(right, fieldTitles, nodeWords)}`;
  }
  return `${word} …`;
}

function isExpr(value: unknown): value is V3Expr {
  return typeof value === "object" && value !== null && typeof (value as { type?: unknown }).type === "string";
}

/**
 * The word a stand-in sentence uses for each node: the Spec's own word ("equals"), as the served
 * description will read it, else its served title; a node with neither is left out. The title is a
 * name ("Equals"), so it would read wrong mid-sentence where a word exists (#730).
 */
export function nodeWordsOf(nodes: { type: string; title?: string; label?: string }[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const node of nodes) {
    const word = node.label || node.title;
    if (word) out[node.type] = word;
  }
  return out;
}

/**
 * A parameter's value as a sentence quotes it (#1003 number rule): digits grouped and decimals as
 * written ("20,000,000", "0.1"). A parameter carries no unit in the Spec, so none is guessed.
 */
export function paramValueWords(value: V3Param["value"]): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return String(value);
  // Decimals as written, read from exponent form too: String(1e-7) is "1e-7", which has 7.
  const [mantissa, exponent] = String(value).split("e");
  const written = (mantissa!.split(".")[1] ?? "").length - Number(exponent ?? 0);
  const decimals = Math.min(12, Math.max(0, written));
  return formatNumber(value, { digits: decimals });
}

/**
 * The definitions an expression or a rule reads, each with the formula served for it (empty until
 * one is). Read from the tree, so a sentence only labels the definitions it really uses.
 */
export function definitionsRead(value: unknown, descriptions: V3ExprDescriptions): Record<string, string> {
  const out: Record<string, string> = {};
  const walk = (node: unknown) => {
    if (Array.isArray(node)) node.forEach(walk);
    else if (node && typeof node === "object") {
      const { type, ns, field } = node as { type?: unknown; ns?: unknown; field?: unknown };
      if (type === "ref" && ns === "def" && typeof field === "string" && field) out[field] ??= descriptions[`defs.${field}`] ?? "";
      else Object.values(node).forEach(walk);
    }
  };
  walk(value);
  return out;
}

// A link inside a line of text can't be made 44 px tall without moving the lines, so its press area is
// laid over the line, out of the flow, and the words lie above every such area (#1402).
const PRESS_AREA =
  "relative after:absolute after:left-1/2 after:top-1/2 after:h-11 after:w-full after:min-w-11 after:-translate-x-1/2 after:-translate-y-1/2 after:content-['']";

/** A definition's name in a sentence, labelled as one; pressing it shows its formula beside it. */
function DefinitionInline({ name, formula, params }: { name: string; formula: string; params?: Record<string, V3Param> }) {
  const [open, setOpen] = useState(false);
  if (!formula) return <span data-testid="def-inline">definition {name}</span>;
  return (
    <span data-testid="def-inline">
      <button
        type="button"
        aria-expanded={open}
        className={`${PRESS_AREA} underline decoration-dotted underline-offset-2 hover:text-accent`}
        onClick={() => setOpen((was) => !was)}
      >
        <span className="relative z-[1]">definition {name}</span>
      </button>
      {open ? (
        <>
          {" ("}
          <DescribedText text={formula} params={params} />
          {")"}
        </>
      ) : null}
    </span>
  );
}

/**
 * A description as a sentence (#671): each "parameter <name>" keeps its name as written and shows
 * the value it has in this strategy beside it, underlined, e.g. "parameter top_n (5)". The Spec
 * writes a definition by its bare name; given the definitions the sentence reads (`defs`, from
 * `definitionsRead`), each is labelled "definition <name>" and its formula can be read there.
 */
export function DescribedText({
  text,
  params,
  defs,
}: {
  text: string;
  params?: Record<string, V3Param>;
  defs?: Record<string, string>;
}) {
  const view = useExprView();
  const values = params ?? view?.params ?? NO_PARAMS;
  const names = Object.keys(defs ?? {}).filter((name) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(name));
  const defPattern = names.length ? `|\\b(?:${names.join("|")})\\b` : "";
  const parts = text.split(new RegExp(`(\\bparameter [A-Za-z_][A-Za-z0-9_]*${defPattern})`));
  if (parts.length === 1) return <>{text}</>;
  return (
    <>
      {parts.map((part, i) => {
        if (defs && Object.hasOwn(defs, part)) return <DefinitionInline key={i} name={part} formula={defs[part]!} params={params} />;
        const match = /^parameter ([A-Za-z_][A-Za-z0-9_]*)$/.exec(part);
        const param = match ? values[match[1]!] : undefined;
        if (!match || !param) return part;
        return (
          <span key={i} data-testid="param-inline" className="relative z-[1] underline decoration-dotted underline-offset-2" title={`${part} = ${String(param.value)}`}>
            {part} ({paramValueWords(param.value)})
          </span>
        );
      })}
    </>
  );
}
