import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { ArrowDown, ArrowUp, GripVertical, Pencil, X } from "lucide-react";
import { DecisionTimelineView } from "../DecisionTimeline";
import { timelineFor } from "../../lib/decisionTimeline";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import { SpecInline } from "../../learn/SpecText";
import { servedLabel } from "../../lib/servedTitle";
import { FieldHint, fieldTitle, valueMeaning, valueTitle } from "./fieldWords";
import { exprValue } from "./v3LearnValues";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { checkParts, V3ExprEditor } from "./V3ExprEditor";
import { rowFieldsIn, rowFieldTitles, withPlainFieldNames } from "./plainFieldNames";
import { ConditionCounts, FunnelScannedLine, LimitCounts, MatchedCounts, UniverseFunnelProvider } from "./V3UniverseFunnel";
import { DescribedText, fallbackDescription, nodeWordsOf, useExprView, V3ExprViewProvider, type V3ExprDescriptions } from "./V3ExprView";
import { V3RuleListEditor } from "./V3RuleListEditor";
import { V3SlotTitle } from "./V3SlotTitle";
import { problemCount,
  blankV3Document,
  diagnosticsUnder,
  moveItem,
  slotRules,
  withSlotRules,
  type V3Allocation,
  type V3Authoring,
  type V3Diagnostic,
  type V3Document,
  type V3Expr,
  type V3OrderKey,
  type V3Decide,
  type V3Param,
  type V3RuleDescriptions,
  type V3SlotKey,
} from "./v3Document";

const selectClass =
  "h-7 rounded border border-line bg-surface px-1.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-accent";

const TABS: [V3SlotKey | "settings", string][] = [
  ["universe", "Universe"],
  ["alpha", "Alpha"],
  ["portfolio", "Portfolio"],
  ["risk", "Risk"],
  ["execution", "Execution"],
  ["settings", "Settings"],
];

export type V3StrategyEditorProps = {
  doc: V3Document;
  onChange: (doc: V3Document) => void;
  authoring: V3Authoring;
  diagnostics: V3Diagnostic[];
  activeTab: string;
  onTabChange: (tab: string) => void;
  /** Rule descriptions from validation, keyed `<slot>.rule.<id>`. */
  ruleDescriptions?: V3RuleDescriptions;
  /** Expression descriptions from validation, keyed by editor path (Spec `describe_expressions`). */
  expressionDescriptions?: V3ExprDescriptions;
  /** Item keys another author changed since this editor last saved (design section 6.3). */
  highlighted?: ReadonlySet<string>;
  /** Shown under the Universe rules: membership, sectors and rows for one session (#193, #810). */
  universeResults?: ReactNode;
};

/** Version 3 document editor: five rule slots plus document settings (ADR 0009, 0025). */
export function V3StrategyEditor({
  doc,
  onChange,
  authoring,
  diagnostics,
  activeTab,
  onTabChange,
  ruleDescriptions = {},
  expressionDescriptions = NO_DESCRIPTIONS,
  highlighted = new Set<string>(),
  universeResults,
}: V3StrategyEditorProps) {
  const riskModeText =
    (authoring as V3Authoring & { risk_mode_text?: Record<string, { title?: string; meaning?: string }> }).risk_mode_text ?? {};
  const countFor = (tab: string) =>
    tab === "settings"
      ? diagnostics.filter((d) => /^(name|params|defs|schedule|\$)/.test(d.path)).length
      : problemCount(diagnosticsUnder(diagnostics, tab), authoring.problem_groups);

  const rulesEditor = (slot: V3SlotKey) => (
    <V3RuleListEditor
      slot={slot}
      rules={slotRules(doc, slot) ?? []}
      onChange={(rules) => onChange(withSlotRules(doc, slot, rules))}
      authoring={authoring}
      doc={doc}
      diagnostics={diagnostics}
      path={`${slot}.rules`}
      descriptions={ruleDescriptions}
      highlighted={highlighted}
    />
  );

  // Screen for shows each condition of a top-level `all` on its own line (#833), each read as its
  // part of the query's sentence.
  const where = doc.universe.query?.where;
  const query = doc.universe.query;
  const descriptions = useMemo(
    () => withPlainQueryNames(withConditionParts(expressionDescriptions, where), query, authoring),
    [expressionDescriptions, where, query, authoring],
  );

  const fieldTitles = useMemo(() => {
    const out: Record<string, string> = {};
    for (const field of authoring.fields) if (field.title) out[`${field.ns}.${field.name}`] = field.title;
    return out;
  }, [authoring.fields]);
  const nodeWords = useMemo(() => nodeWordsOf(authoring.nodes), [authoring.nodes]);

  // One title row per slot page; the teaching lives in the Learn sidecar (#810).
  const header = (slot: V3SlotKey) => <V3SlotTitle slot={slot} authoring={authoring} />;

  return (
    <UniverseFunnelProvider doc={doc}>
    <V3ExprViewProvider descriptions={descriptions} fieldTitles={fieldTitles} nodeWords={nodeWords} params={doc.params}>
    <Tabs value={activeTab} onValueChange={onTabChange} className="space-y-3">
      {/* Six tabs in a row, or rows of three when the editor is narrow (the Learn sidecar takes
          part of a tablet's width): at least 84px each, so 1024px wide fits six and 768px three. */}
      <Learnable topic="glossary:slot" id="pipeline" value={slotCounts(doc)}>
      <TabsList className="grid h-auto w-full grid-cols-[repeat(auto-fit,minmax(5.25rem,1fr))] gap-1">
        {TABS.map(([key, label]) => {
          const count = countFor(key);
          return (
            <Learnable key={key} topic={key === "settings" ? "glossary:document" : `slot:${key}`} value={tabValue(doc, key)}>
            <TabsTrigger value={key} className="min-h-9 px-1 text-[11px] sm:text-xs">
              {label}
              {count ? (
                <span aria-label={`${count} problems`} className="ml-1 rounded bg-warn-soft px-1 text-[10px] text-warn">
                  {count}
                </span>
              ) : null}
            </TabsTrigger>
            </Learnable>
          );
        })}
      </TabsList>
      </Learnable>

      <TabsContent value="universe">
        <Card className="space-y-4 p-3.5 shadow-sm">
          {header("universe")}
          <UniverseQueryEditor doc={doc} onChange={onChange} authoring={authoring} diagnostics={diagnostics} />
          {rulesEditor("universe")}
          {universeResults}
        </Card>
      </TabsContent>

      <TabsContent value="alpha">
        <Card className="space-y-3 p-3.5 shadow-sm">
          {header("alpha")}
          {rulesEditor("alpha")}
        </Card>
      </TabsContent>

      <TabsContent value="portfolio">
        <Card className="space-y-4 p-3.5 shadow-sm">
          {header("portfolio")}
          {rulesEditor("portfolio")}
          <AllocationEditor
            allocation={doc.portfolio.allocation}
            onChange={(allocation) => onChange({ ...doc, portfolio: { ...doc.portfolio, allocation } })}
            authoring={authoring}
            doc={doc}
            diagnostics={diagnosticsUnder(diagnostics, "portfolio.allocation")}
          />
        </Card>
      </TabsContent>

      <TabsContent value="risk">
        <Card className="space-y-3 p-3.5 shadow-sm">
          {header("risk")}
          <fieldset className="flex flex-wrap items-center gap-3 text-[12px]">
            <legend className="sr-only">Risk mode</legend>
            {/* The served titles and meanings of the two modes; each is a Learn target. */}
            <Learnable topic="model:risk_mode.none">
            <label className="inline-flex items-center gap-1.5" title={riskModeText.none?.meaning}>
              <input
                type="radio"
                name="risk-mode"
                checked={"mode" in doc.risk}
                onChange={() => onChange({ ...doc, risk: { mode: "none" } })}
              />
              {riskModeText.none?.title ?? "No risk management"}
            </label>
            </Learnable>
            <Learnable topic="model:risk_mode.rules">
            <label className="inline-flex items-center gap-1.5" title={riskModeText.rules?.meaning}>
              <input
                type="radio"
                name="risk-mode"
                checked={"rules" in doc.risk}
                onChange={() => onChange({ ...doc, risk: { rules: slotRules(doc, "risk") ?? [] } })}
              />
              {riskModeText.rules?.title ?? "Risk rules"}
            </label>
            </Learnable>
          </fieldset>
          {"rules" in doc.risk ? (
            rulesEditor("risk")
          ) : (
            <p className="text-[11px] text-ink-muted">Positions are never exited or stopped by Risk.</p>
          )}
          <V3DiagnosticList diagnostics={diagnostics.filter((d) => d.path === "risk")} />
        </Card>
      </TabsContent>

      <TabsContent value="execution">
        <Card className="space-y-3 p-3.5 shadow-sm">
          {header("execution")}
          {rulesEditor("execution")}
        </Card>
      </TabsContent>

      <TabsContent value="settings">
        <Card className="space-y-4 p-3.5 shadow-sm">
          <SettingsEditor doc={doc} onChange={onChange} authoring={authoring} diagnostics={diagnostics} />
        </Card>
      </TabsContent>
    </Tabs>
    </V3ExprViewProvider>
    </UniverseFunnelProvider>
  );
}

const NO_DESCRIPTIONS: V3ExprDescriptions = {};

const ruleWords = (n: number) => `${n} rule${n === 1 ? "" : "s"}`;

/** A slot tab's value for Learn mode: how many rules this strategy gives it. */
function tabValue(doc: V3Document, tab: string): string | undefined {
  if (tab === "settings") return undefined;
  if (tab === "risk" && "mode" in doc.risk) return `mode ${doc.risk.mode}`;
  return ruleWords(slotRules(doc, tab as V3SlotKey)?.length ?? 0);
}

function slotCounts(doc: V3Document): string {
  return (["universe", "alpha", "portfolio", "risk", "execution"] as V3SlotKey[])
    .map((slot) => `${slot} ${tabValue(doc, slot)}`)
    .join(", ");
}

/** Path under which the open/closed state of the whole Universe query is kept. */
const QUERY_SECTION = "universe.query";

/**
 * A query's source in words. No title is served for a source yet (#1004 gap list), so Studio names
 * the one source there is; any other reads by its exact name, marked.
 */
const SOURCE_WORDS: Record<string, string> = { screener: "the Screener" };
function sourceWords(source: string): string {
  return SOURCE_WORDS[source] ?? servedLabel({ text: source, exact: source, source: "none" });
}

function OrderKeysEditor({
  keys,
  onChange,
  namespaces,
  authoring,
  doc,
  label,
  rawName,
  path,
}: {
  keys: V3OrderKey[];
  onChange: (keys: V3OrderKey[]) => void;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
  label: string;
  /** The document's own name for the list, shown on hover (#810 review). */
  rawName?: string;
  /** Document path of the key list, e.g. `universe.query.order_by`. */
  path: string;
}) {
  return (
    <div className="space-y-1">
      <span className="text-[11px] font-semibold text-ink-muted" title={rawName}>{label}</span>
      {keys.map((key, i) => (
        <div key={i} className="flex flex-wrap items-center gap-1.5">
          <V3ExprEditor
            label={`${label} ${i + 1}`}
            path={`${path}[${i}].expr`}
            value={key.expr}
            onChange={(expr) => onChange(keys.map((k, j) => (j === i ? { ...k, expr } : k)))}
            expect="any"
            namespaces={namespaces}
            authoring={authoring}
            doc={doc}
          />
          <select
            aria-label={`${label} ${i + 1} direction`}
            data-path={`${path}[${i}].direction`}
            className={selectClass}
            value={key.direction}
            onChange={(e) =>
              onChange(keys.map((k, j) => (j === i ? { ...k, direction: e.target.value as "asc" | "desc" } : k)))
            }
          >
            <option value="asc">ascending</option>
            <option value="desc">descending</option>
          </select>
          <Button type="button" variant="ghost" size="sm" className="h-7 px-2" aria-label="Move up"
            disabled={i === 0} onClick={() => onChange(moveItem(keys, i, -1))}>↑</Button>
          <Button type="button" variant="ghost" size="sm" className="h-7 px-2 text-danger" aria-label="Remove sort key"
            data-path={`${path}[${i}]:remove`}
            onClick={() => onChange(keys.filter((_, j) => j !== i))}>×</Button>
        </div>
      ))}
      <button
        type="button"
        data-path={`${path}:add`}
        className="text-[11px] text-accent hover:underline"
        onClick={() => onChange([...keys, { expr: null, direction: "desc" }])}
      >
        + add sort key
      </button>
    </div>
  );
}

function UniverseQueryEditor({
  doc,
  onChange,
  authoring,
  diagnostics,
}: {
  doc: V3Document;
  onChange: (doc: V3Document) => void;
  authoring: V3Authoring;
  diagnostics: V3Diagnostic[];
}) {
  const view = useExprView();
  const query = doc.universe.query;
  if (!query) {
    return (
      <section aria-label="Universe query" className="space-y-2">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Query</h3>
        <p className="text-[11px] italic text-ink-muted">No query yet.</p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() =>
            onChange({ ...doc, universe: { ...doc.universe, query: blankV3Document(doc.name).universe.query } })
          }
        >
          Start query
        </Button>
        <V3DiagnosticList diagnostics={diagnosticsUnder(diagnostics, "universe.query")} />
      </section>
    );
  }
  const setQuery = (next: Partial<NonNullable<typeof query>>) =>
    onChange({ ...doc, universe: { ...doc.universe, query: { ...query, ...next } } });
  const namespaces = ["row", "param", "def"];
  const queryDiagnostics = diagnosticsUnder(diagnostics, "universe.query");
  // The whole query folds away so the rules below it show (issue #152); it starts open, and
  // its expressions are already one line each.
  const hidden = view ? view.isOpen(`${QUERY_SECTION}:hidden`) : false;

  return (
    <section aria-label="Universe query" className="space-y-3">
      <Learnable topic="namespace:row" id="query" value={`from ${query.from}`}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">
        <button
          type="button"
          aria-expanded={!hidden}
          data-path={`${QUERY_SECTION}:toggle`}
          className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink"
          onClick={() => view?.setOpen(`${QUERY_SECTION}:hidden`, !hidden)}
        >
          <span aria-hidden="true">{hidden ? "▸" : "▾"}</span>
          Query
        </button>{" "}
        <span className="font-normal normal-case" title={`Exact name: ${query.from}`}>from {sourceWords(query.from)}</span>
      </h3>
      </Learnable>
      {hidden ? (
        <p className="text-[12px] leading-snug text-ink [overflow-wrap:anywhere]" data-testid="query-summary">
          {querySummary(query, view?.descriptions ?? {})}
          {queryDiagnostics.length ? (
            <span className="ml-1 rounded bg-warn-soft px-1 text-[10px] text-warn">{queryDiagnostics.length} problems</span>
          ) : null}
        </p>
      ) : (
      <>
      <ScreenForEditor
        where={query.where ?? null}
        onChange={(where) => setQuery({ where })}
        namespaces={namespaces}
        authoring={authoring}
        doc={doc}
      />
      <SortRow keys={query.order_by} onChange={(order_by) => setQuery({ order_by })} namespaces={namespaces} authoring={authoring} doc={doc} />
      <div className="space-y-0.5">
        <KeepRow limit={query.limit ?? null} onChange={(limit) => setQuery({ limit })} authoring={authoring} doc={doc} />
        <BeforeRulesNote authoring={authoring} />
      </div>
      <V3DiagnosticList diagnostics={queryDiagnostics} />
      </>
      )}
    </section>
  );
}

/** `universe.query.where.items[2]` */
const conditionPath = (i: number) => `universe.query.where.items[${i}]`;
const ORDER_PATH = "universe.query.order_by";
const LIMIT_PATH = "universe.query.limit";

/** The query's labels column: "Screen for", "Sort by", "Keep". */
const rowLabel = "w-20 shrink-0 pt-1 text-[11px] font-semibold text-ink-muted";
/** Row buttons: at least 44px square below 1024px wide, where they are tapped (#1091). */
const rowButton =
  "inline-flex h-11 w-11 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-raised hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-accent lg:h-7 lg:w-7";

/**
 * Each expression's served sentence, remembered by the expression itself (#1091): a moved
 * condition keeps its sentence while the check that describes it again runs, and a sentence
 * never sits beside another condition. Descriptions shown are always for the current document
 * (`currentDescriptions`), so what is remembered is never another document's.
 */
function useSentences() {
  const view = useExprView();
  const known = useRef(new Map<string, string>());
  return (value: V3Expr | null | undefined, path: string): ReactNode => {
    if (!value) return null;
    const key = JSON.stringify(value);
    const served = view?.descriptions[path];
    if (served) known.current.set(key, served);
    const text = served ?? known.current.get(key);
    if (text) return <DescribedText text={text} />;
    return <span className="italic text-ink-muted">{fallbackDescription(value, view?.fieldTitles, view?.nodeWords)}</span>;
  };
}

/** Edit: opens the existing editor for that line under it (the dialog comes later, ADR 0107). */
function EditButton({ path, label }: { path: string; label: string }) {
  const view = useExprView();
  const open = view?.isOpen(path) ?? false;
  return (
    <button
      type="button"
      data-learn-pass=""
      data-path={`${path}:open`}
      aria-label={label}
      aria-expanded={open}
      title={label}
      className={rowButton}
      onClick={() => view?.setOpen(path, true)}
    >
      <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
    </button>
  );
}

/** Done, under an editor that has no Done of its own (an empty value). */
function DoneButton({ path, label }: { path: string; label: string }) {
  const view = useExprView();
  return (
    <button
      type="button"
      data-learn-pass=""
      data-path={`${path}:close`}
      aria-label={`Done editing ${label}`}
      className="text-[10px] text-accent hover:underline"
      onClick={() => view?.setOpen(path, false)}
    >
      Done
    </button>
  );
}

/**
 * Screen for (#833, #1091): a top-level `all` reads one row per condition: a drag handle, the
 * condition's sentence, its funnel counts for the session in the scanned line, then Move up,
 * Move down, Edit and Remove. Any other filter reads as one row with its total. Reordering and
 * removing change only the order and the items of the `where` list.
 */
function ScreenForEditor({
  where,
  onChange,
  namespaces,
  authoring,
  doc,
}: {
  where: V3Expr | null;
  onChange: (where: V3Expr | null) => void;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
}) {
  const view = useExprView();
  const learn = useLearn();
  const sentence = useSentences();
  const [adding, setAdding] = useState(false);
  const [dragged, setDragged] = useState<number | null>(null);
  // A removed condition can be put back for about 8 seconds (#833 review).
  // It is disarmed by any other edit of the filter, so it never reverts one (#834 review).
  const [undo, setUndo] = useState<{ before: V3Expr; after: V3Expr | null; n: number } | null>(null);
  useEffect(() => {
    if (!undo) return;
    const timer = window.setTimeout(() => setUndo(null), 8000);
    return () => window.clearTimeout(timer);
  }, [undo]);
  useEffect(() => {
    if (undo && where !== undo.after) setUndo(null);
  }, [where, undo]);
  // A cleared filter reads as an `all` with no conditions yet (#836): an empty line and + Condition,
  // never a bare expression select. Its first condition makes it an `all` again.
  const items =
    where == null ? [] : where.type === "all" && Array.isArray(where.items) ? (where.items as V3Expr[]) : null;
  const setItems = (next: V3Expr[]) =>
    onChange(where?.type === "all" ? { ...where, items: next } : { type: "all", items: next });
  // An editor open on a line belongs to the condition there: one that moves or goes closes them.
  const closeEditors = () => items?.forEach((_, i) => view?.setOpen(conditionPath(i), false));
  const removeItem = (i: number) => {
    const rest = items!.filter((_, j) => j !== i);
    // An `all` needs at least one condition: removing the last clears the filter (#834 review).
    const next = rest.length ? { ...where!, items: rest } : null;
    closeEditors();
    setUndo({ before: where!, after: next, n: i + 1 });
    onChange(next);
  };
  const moveTo = (from: number, to: number) => {
    if (!items || from === to || to < 0 || to >= items.length) return;
    const next = [...items];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved!);
    closeEditors();
    // Only the order of the `where` items changes; every other key of the `all` stays (#1091).
    onChange({ ...where!, items: next });
  };
  const toured = (path: string) => {
    const target = learn?.enabled ? learn.activeStep?.target : undefined;
    return Boolean(target && (target === path || target.startsWith(`${path}.`)));
  };
  const editorOpen = (path: string) => Boolean(view?.isOpen(path) || toured(path) || !view);

  const undoLine = undo ? (
    <p role="status" data-testid="condition-undo" className="text-[11px] text-ink-muted">
      Removed condition {undo.n}.{" "}
      <button
        type="button"
        className="text-accent hover:underline"
        onClick={() => {
          onChange(undo.before);
          setUndo(null);
        }}
      >
        Undo
      </button>
    </p>
  ) : null;

  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
      <span className={rowLabel} title="where">Screen for</span>
      <div className="min-w-0 flex-1 space-y-1">
        <FunnelScannedLine />
        {items ? (
          <>
            {items.length === 0 ? (
              <p data-testid="query-conditions-empty" className="mt-1 text-[11px] text-ink-muted">
                No conditions yet. Every scanned symbol passes the filter.
              </p>
            ) : null}
            <ol data-testid="query-conditions" className="space-y-1">
              {items.map((item, i) => {
                const path = conditionPath(i);
                const n = i + 1;
                return (
                  <li
                    key={i}
                    data-condition-path={path}
                    className={cn("min-w-0 rounded", dragged !== null && dragged !== i && "outline-dashed outline-1 outline-line")}
                    onDragOver={(event) => {
                      if (dragged === null) return;
                      event.preventDefault();
                      event.dataTransfer.dropEffect = "move";
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      if (dragged !== null) moveTo(dragged, i);
                      setDragged(null);
                    }}
                  >
                    <div className="flex min-w-0 items-start gap-1">
                      <span
                        draggable
                        role="img"
                        aria-label={`Drag to reorder condition ${n}`}
                        title={`Drag to reorder condition ${n}`}
                        data-testid="condition-handle"
                        className="mt-1 inline-flex h-5 w-4 shrink-0 cursor-grab items-center justify-center text-ink-faint hover:text-ink active:cursor-grabbing"
                        onDragStart={(event) => {
                          event.dataTransfer.effectAllowed = "move";
                          event.dataTransfer.setData("text/plain", String(i));
                          setDragged(i);
                        }}
                        onDragEnd={() => setDragged(null)}
                      >
                        <GripVertical aria-hidden="true" className="h-3.5 w-3.5" />
                      </span>
                      {/* Counts beside the sentence from 1280px wide; under it on a tablet or beside the sidecar. */}
                      <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-1 xl:flex-row xl:items-baseline xl:gap-3">
                        <span data-testid="query-condition-text" className="min-w-0 flex-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
                          {sentence(item, path)}
                        </span>
                        <span className="shrink-0 xl:text-right">
                          <ConditionCounts path={path} />
                        </span>
                      </div>
                      <span className="flex shrink-0 items-start">
                        {i > 0 ? (
                          <button type="button" data-learn-pass="" aria-label={`Move condition ${n} up`} title={`Move condition ${n} up`}
                            className={rowButton} onClick={() => moveTo(i, i - 1)}>
                            <ArrowUp aria-hidden="true" className="h-3.5 w-3.5" />
                          </button>
                        ) : (
                          <span aria-hidden="true" className={cn(rowButton, "invisible")} />
                        )}
                        {i < items.length - 1 ? (
                          <button type="button" data-learn-pass="" aria-label={`Move condition ${n} down`} title={`Move condition ${n} down`}
                            className={rowButton} onClick={() => moveTo(i, i + 1)}>
                            <ArrowDown aria-hidden="true" className="h-3.5 w-3.5" />
                          </button>
                        ) : (
                          <span aria-hidden="true" className={cn(rowButton, "invisible")} />
                        )}
                        <EditButton path={path} label={`Edit condition ${n}`} />
                        <button type="button" data-learn-pass="" aria-label={`Remove condition ${n}`} title={`Remove condition ${n}`}
                          className={cn(rowButton, "hover:text-danger")} onClick={() => removeItem(i)}>
                          <X aria-hidden="true" className="h-3.5 w-3.5" />
                        </button>
                      </span>
                    </div>
                    {editorOpen(path) ? (
                      <div className="pb-1 pl-5">
                        <V3ExprEditor
                          label={`Condition ${n}`}
                          path={path}
                          value={item}
                          onChange={(next) =>
                            next ? setItems(items.map((it, j) => (j === i ? next : it))) : removeItem(i)
                          }
                          expect="bool"
                          namespaces={namespaces}
                          authoring={authoring}
                          doc={doc}
                        />
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ol>
            {undoLine}
            {adding ? (
              <span className="flex flex-wrap items-center gap-2 pl-5">
                <V3ExprEditor
                  label="New condition"
                  // The path the condition takes once added, so its editor stays open there.
                  path={conditionPath(items.length)}
                  value={null}
                  onChange={(next) => {
                    if (next) setItems([...items, next]);
                    setAdding(false);
                  }}
                  expect="bool"
                  namespaces={namespaces}
                  authoring={authoring}
                  doc={doc}
                />
                <button type="button" data-learn-pass="" className="text-[11px] text-accent hover:underline" onClick={() => setAdding(false)}>
                  Cancel
                </button>
              </span>
            ) : (
              <button
                type="button"
                data-path="universe.query.where.items:add"
                className="text-[11px] text-accent hover:underline"
                onClick={() => setAdding(true)}
              >
                + Condition
              </button>
            )}
          </>
        ) : (
          // A filter that isn't one top-level `all` (#1091 item 9): one row, its total, Edit and Remove.
          <>
            <div data-condition-path="universe.query.where" className="min-w-0">
              <div className="flex min-w-0 items-start gap-1">
                <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-1 xl:flex-row xl:items-baseline xl:gap-3">
                  <span data-testid="query-condition-text" className="min-w-0 flex-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
                    {sentence(where, "universe.query.where")}
                  </span>
                  <span className="shrink-0 xl:text-right">
                    <MatchedCounts />
                  </span>
                </div>
                <span className="flex shrink-0 items-start">
                  <EditButton path="universe.query.where" label="Edit condition 1" />
                  <button type="button" data-learn-pass="" aria-label="Remove condition 1" title="Remove condition 1"
                    className={cn(rowButton, "hover:text-danger")}
                    onClick={() => {
                      view?.setOpen("universe.query.where", false);
                      setUndo({ before: where!, after: null, n: 1 });
                      onChange(null);
                    }}>
                    <X aria-hidden="true" className="h-3.5 w-3.5" />
                  </button>
                </span>
              </div>
              {editorOpen("universe.query.where") ? (
                <div className="pb-1">
                  <V3ExprEditor
                    label="Query filter"
                    path="universe.query.where"
                    value={where}
                    onChange={onChange}
                    expect="bool"
                    namespaces={namespaces}
                    authoring={authoring}
                    doc={doc}
                  />
                </div>
              ) : null}
            </div>
            {undoLine}
          </>
        )}
      </div>
    </div>
  );
}

/** "Relative strength rating, descending · Ticker, ascending" (#1091 item 8). */
function SortRow({
  keys,
  onChange,
  namespaces,
  authoring,
  doc,
}: {
  keys: V3OrderKey[];
  onChange: (keys: V3OrderKey[]) => void;
  namespaces: string[];
  authoring: V3Authoring;
  doc: V3Document;
}) {
  const view = useExprView();
  const sentence = useSentences();
  const open = view ? view.isOpen(ORDER_PATH) : true;
  const set = keys.filter((key) => key.expr);
  return (
    <div className="space-y-1">
      <div data-testid="query-sort-row" className="flex min-w-0 items-start gap-x-2">
        <span className={rowLabel} title="order_by">Sort by</span>{" "}
        <span data-testid="query-sort-text" className="min-w-0 flex-1 py-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
          {set.length
            ? keys.map((key, i) =>
                key.expr ? (
                  <span key={i}>
                    {i > 0 ? " · " : null}
                    {sentence(key.expr, `${ORDER_PATH}[${i}].expr`)}, {key.direction === "asc" ? "ascending" : "descending"}
                  </span>
                ) : null,
              )
            : <span className="text-ink-faint">none</span>}
        </span>
        <EditButton path={ORDER_PATH} label="Edit sort order" />
      </div>
      {open ? (
        <div className="space-y-1 pl-[5.5rem] max-sm:pl-0">
          <OrderKeysEditor
            label="Sort by"
            rawName="order_by"
            path={ORDER_PATH}
            keys={keys}
            onChange={onChange}
            namespaces={namespaces}
            authoring={authoring}
            doc={doc}
          />
          {view ? <DoneButton path={ORDER_PATH} label="Sort by" /> : null}
        </div>
      ) : null}
    </div>
  );
}

/** "Keep top 50 of 342", or "Keep all of 342" with no limit (#1091 item 8). */
function KeepRow({
  limit,
  onChange,
  authoring,
  doc,
}: {
  limit: V3Expr | null;
  onChange: (limit: V3Expr | null) => void;
  authoring: V3Authoring;
  doc: V3Document;
}) {
  const view = useExprView();
  const sentence = useSentences();
  const open = view ? view.isOpen(LIMIT_PATH) : true;
  return (
    <div className="space-y-1">
      <div data-testid="query-keep-row" className="flex min-w-0 items-start gap-x-2">
        <span className={rowLabel} title="limit">Keep</span>{" "}
        <span className="min-w-0 flex-1 py-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
          <span data-testid="query-keep-text">{limit ? <>top {sentence(limit, LIMIT_PATH)}</> : "all"}</span>{" "}
          <LimitCounts />
        </span>
        <EditButton path={LIMIT_PATH} label="Edit limit" />
      </div>
      {open ? (
        <div className="flex flex-wrap items-center gap-2 pl-[5.5rem] max-sm:pl-0">
          <V3ExprEditor
            label="Query limit"
            path={LIMIT_PATH}
            value={limit}
            onChange={onChange}
            expect="number"
            namespaces={["param"]}
            authoring={authoring}
            doc={doc}
          />
          {view && !limit ? <DoneButton path={LIMIT_PATH} label="Keep" /> : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * The quiet note under Keep the top (#750, #810 review): the served summary of Universe's
 * "Sort and keep the top" topic, which opens that topic in the sidecar. Nothing without one.
 */
function BeforeRulesNote({ authoring }: { authoring: V3Authoring }) {
  const learn = useLearn();
  const topic = authoring.slots
    .find((s) => s.slot === "universe")
    ?.profile?.capabilities.find((c) => c.id === "sort_keep_top");
  if (!topic?.summary) return null;
  const id = `slot:universe.${topic.id}`;
  const text = (
    <span>
      <SpecInline text={topic.summary} />
    </span>
  );
  return (
    <p data-testid="query-limit-note" className="pl-[5.5rem] text-[11px] text-ink-muted max-sm:pl-0">
      {learn ? (
        <button
          type="button"
          data-learn-pass=""
          className="text-left hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
          onClick={(event) => learn.explain(id, undefined, event.currentTarget)}
        >
          {text}
        </button>
      ) : (
        text
      )}
    </p>
  );
}

/** One line for a folded query: its filter, order and limit, in the Spec's words. */
export function querySummary(query: NonNullable<V3Document["universe"]["query"]>, descriptions: V3ExprDescriptions): string {
  const where = query.where ? descriptions["universe.query.where"] ?? "a filter" : "every row";
  const order = query.order_by
    .map((key, i) => key.expr ? `${descriptions[`universe.query.order_by[${i}].expr`] ?? "…"} ${key.direction}` : null)
    .filter(Boolean)
    .join(", ");
  const limit = query.limit ? descriptions["universe.query.limit"] ?? "…" : null;
  return [`where ${where}`, order ? `order by ${order}` : null, limit ? `limit ${limit}` : null]
    .filter(Boolean)
    .join("; ");
}

/** A candidate order as words, e.g. `rs_rating descending, then ticker A–Z` (#688 review). */
function orderValue(keys: V3OrderKey[], descriptions: V3ExprDescriptions, path: string): string | undefined {
  const words = keys.map((key, i) => {
    const what = descriptions[`${path}[${i}].expr`];
    if (!what) return null;
    // The ticker reads A–Z by its expression, not its description, which is now the field's title (#671).
    const ticker = key.expr?.type === "ref" && key.expr.ns === "row" && key.expr.field === "ticker";
    return ticker ? `ticker ${key.direction === "asc" ? "A–Z" : "Z–A"}` : `${what} ${key.direction === "asc" ? "ascending" : "descending"}`;
  });
  return words.length && words.every(Boolean) ? words.join(", then ") : undefined;
}

function AllocationEditor({
  allocation,
  onChange,
  authoring,
  doc,
  diagnostics,
}: {
  allocation: V3Allocation;
  onChange: (allocation: V3Allocation) => void;
  authoring: V3Authoring;
  doc: V3Document;
  diagnostics: V3Diagnostic[];
}) {
  const view = useExprView();
  const overflowField = authoring.allocation.fields.find((f) => f.name === "overflow");
  return (
    <section aria-label="Allocation" className="space-y-2 border-t border-line pt-3">
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Allocation</h3>
      <p className="text-[11px] text-ink-muted">
        Turns desired targets into final targets: holdings first, then new candidates in this order while the
        limits allow. Every field is required; there are no defaults.
      </p>
      <Learnable topic="model:allocation.order_by" value={orderValue(allocation.order_by, view?.descriptions ?? {}, "portfolio.allocation.order_by")}>
      <div>
      <OrderKeysEditor
        label="Candidate order"
        path="portfolio.allocation.order_by"
        keys={allocation.order_by}
        onChange={(order_by) => onChange({ ...allocation, order_by })}
        namespaces={["row", "param"]}
        authoring={authoring}
        doc={doc}
      />
      </div>
      </Learnable>
      {authoring.allocation.fields
        .filter((f) => f.kind === "expr")
        .map((field) => (
          <Learnable key={field.name} topic={`model:allocation.${field.name}`} value={exprValue(allocation[field.name as keyof V3Allocation], doc, view?.descriptions[`portfolio.allocation.${field.name}`])}>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="w-44 shrink-0 text-[11px] font-semibold text-ink-muted" title={field.meaning ?? field.name}>
              {fieldTitle(field)}
            </span>
            <V3ExprEditor
              label={fieldTitle(field)}
              path={`portfolio.allocation.${field.name}`}
              value={allocation[field.name as keyof V3Allocation] as V3Expr | null}
              onChange={(expr) => onChange({ ...allocation, [field.name]: expr })}
              expect="number"
              namespaces={["param"]}
              authoring={authoring}
              doc={doc}
            />
            <FieldHint field={field} value={allocation[field.name as keyof V3Allocation] as V3Expr | null} testId={`allocation-hint-${field.name}`} />
          </div>
          </Learnable>
        ))}
      <Learnable topic="model:allocation.overflow" value={allocation.overflow}>
      <label className="flex flex-wrap items-center gap-2 text-[11px] font-semibold text-ink-muted">
        <span className="w-44" title={overflowField?.meaning ?? "overflow"}>{fieldTitle(overflowField, "overflow")}</span>
        <select
          aria-label={fieldTitle(overflowField, "overflow")}
          data-path="portfolio.allocation.overflow"
          className={selectClass}
          value={allocation.overflow ?? ""}
          onChange={(e) => onChange({ ...allocation, overflow: (e.target.value || null) as V3Allocation["overflow"] })}
        >
          <option value="">Choose…</option>
          {(overflowField?.values ?? []).map((v) => (
            <option key={String(v)} value={String(v)} title={valueMeaning(overflowField, v)}>
              {valueTitle(overflowField, v)}
            </option>
          ))}
        </select>
        <FieldHint field={overflowField} />
      </label>
      </Learnable>
      <V3DiagnosticList diagnostics={diagnostics} groups={authoring.problem_groups} />
    </section>
  );
}

function SettingsEditor({
  doc,
  onChange,
  authoring,
  diagnostics,
}: {
  doc: V3Document;
  onChange: (doc: V3Document) => void;
  authoring: V3Authoring;
  diagnostics: V3Diagnostic[];
}) {
  const minutes = authoring.schedule.fields.find((f) => f.name === "minutes");
  const decideField = authoring.schedule.fields.find((f) => f.name === "decide");
  // The served values; a stored value the server doesn't list shows as stored, mapped to no mode.
  const served = (decideField?.values ?? []).map(String) as V3Decide[];
  const decideValues = served.includes(doc.schedule.decide) ? served : [...served, doc.schedule.decide];
  // Minutes come back as they were when the author returns to trading at the open; the Spec
  // accepts only 30 today, which a new choice starts from.
  const lastMinutes = useRef(doc.schedule.minutes ?? 30);
  const timeline = timelineFor(authoring.decision_timeline, doc.schedule.decide);
  const paramTypeField = authoring.param.fields.find((f) => f.name === "type");
  const paramTypes = (authoring.param.fields.find((f) => f.name === "type")?.values ?? ["number"]) as V3Param["type"][];
  return (
    <>
      <label className="flex items-center gap-2 text-[12px]">
        <span className="w-28 font-semibold text-ink-muted">Name</span>
        <Input aria-label="Strategy name" className="h-8 max-w-md" value={doc.name}
          onChange={(e) => onChange({ ...doc, name: e.target.value })} />
      </label>
      <fieldset className="space-y-1.5 text-[12px]">
        <legend className="sr-only">{decideField?.title ?? "decide"}</legend>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {/* On a phone the label has its own line and the modes line up under it (#816 review). */}
          <Learnable topic="glossary:when_it_trades" id="settings:when-it-trades">
            <span className="shrink-0 font-semibold text-ink-muted max-sm:w-full sm:w-40" title="schedule.decide">
              {decideField?.title ?? "decide"}
            </span>
          </Learnable>
          {/* The served values with their served titles and meanings (ADR 0096); each is a Learn target. */}
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {decideValues.map((value) => {
            const text = decideField?.value_text?.find((t) => t.value === value);
            return (
              <Learnable key={value} topic={`model:schedule_decide.${value}`}>
                <label className="inline-flex items-center gap-1.5" title={text?.meaning}>
                  <input
                    type="radio"
                    name="schedule-decide"
                    value={value}
                    checked={doc.schedule.decide === value}
                    onChange={() =>
                      onChange({
                        ...doc,
                        // Minutes belong to trading at the open only: Check refuses them at the close.
                        schedule:
                          value === "before_open"
                            ? { decide: value, minutes: doc.schedule.minutes ?? lastMinutes.current }
                            : { decide: value },
                      })
                    }
                  />
                  {text?.title ?? value}
                </label>
              </Learnable>
            );
          })}
          </span>
        </div>
        {doc.schedule.decide === "before_open" ? (
          <Learnable topic="model:schedule.minutes" value={`${doc.schedule.minutes ?? ""}`}>
            <label className="flex items-center gap-2">
              {/* One label column for both schedule rows, wide enough for the served minutes title on one
                  line, so the radios and the input start at the same x (#816 review). */}
              <span className="shrink-0 whitespace-nowrap font-semibold text-ink-muted sm:w-40" title="schedule.minutes">
                {minutes?.title ?? "minutes"}
              </span>
              <Input
                aria-label={minutes?.title ?? "minutes"}
                type="number"
                className="h-8 w-24"
                min={minutes?.ge}
                max={minutes?.le}
                value={doc.schedule.minutes ?? ""}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  lastMinutes.current = next;
                  onChange({ ...doc, schedule: { ...doc.schedule, minutes: next } });
                }}
              />
            </label>
          </Learnable>
        ) : null}
        {/* The chosen timing's timeline, from the Spec (ADR 0101, #946). */}
        {timeline ? <DecisionTimelineView timeline={timeline} authoring={authoring} /> : null}
      </fieldset>

      <section aria-label="Parameters" className="space-y-1.5">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Parameters</h3>
        <p className="text-[11px] text-ink-muted">
          {authoring.param.summary ?? <>Declared values rules read as <code>param.name</code>; optimization varies only these.</>}
        </p>
        {Object.entries(doc.params).map(([name, param]) => (
          <Learnable key={name} topic="glossary:param" id={`param:${name}`} value={`param.${name} = ${String(param.value)}`}>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="w-28 font-mono text-[11px]">{name}</span>
            <select
              aria-label={`${name} type`}
              className={selectClass}
              value={param.type}
              onChange={(e) => {
                const type = e.target.value as V3Param["type"];
                const value = type === "bool" ? false : type === "number" ? 0 : "";
                onChange({ ...doc, params: { ...doc.params, [name]: { type, value } } });
              }}
            >
              {paramTypes.map((t) => (
                <option key={t} value={t}>
                  {valueTitle(paramTypeField, t)}
                </option>
              ))}
            </select>
            {(["value", ...(param.type === "number" ? ["min", "max"] : [])] as ("value" | "min" | "max")[]).map((key) => (
              <label key={key} className="inline-flex items-center gap-1 text-[10px] text-ink-muted">
                {key}
                <input
                  aria-label={`${name} ${key}`}
                  className={cn(selectClass, "w-20")}
                  value={param[key] == null ? "" : String(param[key])}
                  onChange={(e) => {
                    const raw = e.target.value;
                    const next: Record<string, unknown> = { ...param };
                    if (raw === "" && key !== "value") delete next[key];
                    else if (param.type === "number") next[key] = Number(raw);
                    else if (param.type === "bool") next[key] = raw === "true";
                    else next[key] = raw;
                    onChange({ ...doc, params: { ...doc.params, [name]: next as V3Param } });
                  }}
                />
              </label>
            ))}
            <button
              type="button"
              aria-label={`Remove parameter ${name}`}
              className="px-1 text-[11px] text-ink-muted hover:text-danger"
              onClick={() => {
                const params = { ...doc.params };
                delete params[name];
                onChange({ ...doc, params });
              }}
            >
              ×
            </button>
          </div>
          </Learnable>
        ))}
        <NewNameInput
          placeholder="new parameter name"
          existing={Object.keys(doc.params)}
          onAdd={(name) => onChange({ ...doc, params: { ...doc.params, [name]: { type: "number", value: 0 } } })}
        />
        <V3DiagnosticList diagnostics={diagnosticsUnder(diagnostics, "params")} />
      </section>

      <section aria-label="Definitions" className="space-y-1.5">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Definitions</h3>
        <p className="text-[11px] text-ink-muted">Named expressions rules reuse as <code>def.name</code>.</p>
        {Object.entries(doc.defs).map(([name, expr]) => (
          <Learnable key={name} topic="glossary:def" id={`def:${name}`} value={`def.${name}`}>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="w-28 font-mono text-[11px]">{name}</span>
            <V3ExprEditor
              label={`Definition ${name}`}
              path={`defs.${name}`}
              value={expr}
              onChange={(next) => onChange({ ...doc, defs: { ...doc.defs, [name]: next as V3Expr } })}
              expect="any"
              namespaces={["row", "param", "pos", "order", "acct", "cand"]}
              authoring={authoring}
              doc={doc}
            />
            <button
              type="button"
              aria-label={`Remove definition ${name}`}
              className="px-1 text-[11px] text-ink-muted hover:text-danger"
              onClick={() => {
                const defs = { ...doc.defs };
                delete defs[name];
                onChange({ ...doc, defs });
              }}
            >
              ×
            </button>
          </div>
          </Learnable>
        ))}
        <NewNameInput
          placeholder="new definition name"
          existing={Object.keys(doc.defs)}
          onAdd={(name) => onChange({ ...doc, defs: { ...doc.defs, [name]: null as unknown as V3Expr } })}
        />
        <V3DiagnosticList diagnostics={diagnosticsUnder(diagnostics, "defs")} />
      </section>
      <V3DiagnosticList
        diagnostics={diagnostics.filter((d) => d.path === "$" || d.path === "name" || d.path.startsWith("schedule"))}
      />
    </>
  );
}

function NewNameInput({
  placeholder,
  existing,
  onAdd,
}: {
  placeholder: string;
  existing: string[];
  onAdd: (name: string) => void;
}) {
  return (
    <form
      className="flex items-center gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        const input = e.currentTarget.elements.namedItem("name") as HTMLInputElement;
        const name = input.value.trim();
        if (!/^[a-z_][a-z0-9_]*$/.test(name) || existing.includes(name)) {
          input.setCustomValidity("Use a new lowercase name: letters, digits and underscores");
          input.reportValidity();
          return;
        }
        input.setCustomValidity("");
        onAdd(name);
        input.value = "";
      }}
    >
      <input
        name="name"
        aria-label={placeholder}
        placeholder={placeholder}
        className={cn(selectClass, "w-44")}
        onChange={(e) => e.currentTarget.setCustomValidity("")}
      />
      <Button type="submit" variant="outline" size="sm" className="h-7 px-2 text-[11px]">
        Add
      </Button>
    </form>
  );
}

/** Adds each condition's part of the `all` query sentence, keyed by its path, when the parts match. */
/**
 * The Universe query's sentences read row fields by their plain names (#831). Applied after the
 * sentence is split into its conditions, so a title holding "and" never changes the split.
 */
function withPlainQueryNames(
  descriptions: V3ExprDescriptions,
  query: V3Document["universe"]["query"],
  authoring: V3Authoring,
): V3ExprDescriptions {
  const fields = rowFieldsIn(query);
  if (!fields.size) return descriptions;
  const titles = rowFieldTitles(authoring);
  const next: V3ExprDescriptions = { ...descriptions };
  for (const [path, text] of Object.entries(descriptions)) {
    if (path.startsWith("universe.query.") && typeof text === "string") {
      next[path] = withPlainFieldNames(text, fields, titles);
    }
  }
  return next;
}

function withConditionParts(descriptions: V3ExprDescriptions, where: V3Expr | null | undefined): V3ExprDescriptions {
  if (where?.type !== "all" || !Array.isArray(where.items)) return descriptions;
  const parts = checkParts(descriptions["universe.query.where"], "all", where.items.length);
  if (!parts) return descriptions;
  const next = { ...descriptions };
  parts.forEach((part, i) => {
    next[conditionPath(i)] ??= part;
  });
  return next;
}
