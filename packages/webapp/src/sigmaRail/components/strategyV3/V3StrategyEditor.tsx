import { useEffect, useMemo, useRef, type MutableRefObject, type ReactNode, type Ref } from "react";
import { paramValues, useConditionCharts } from "./V3ConditionCharts";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { DecisionTimelineView } from "../DecisionTimeline";
import { timelineFor } from "../../lib/decisionTimeline";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import { SpecInline } from "../../learn/SpecText";
import { servedLabel } from "../../lib/servedTitle";
import { FieldHint, fieldTitle, valueMeaning, valueTitle } from "./fieldWords";
import { exprValue } from "./v3LearnValues";
import { isLookBack } from "./LookBackProblems";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { V3ExprEditor } from "./V3ExprEditor";
import { UNIVERSE_COUNTS_TOPIC, UniverseFunnelProvider, useUniverseQueryCounts } from "./V3UniverseFunnel";
import { OrderKeysEditor, V3QueryEditor, withQuerySentences } from "./V3QueryEditor";
import { nodeWordsOf, useExprView, V3ExprViewProvider, type V3ExprDescriptions, type V3ExprView } from "./V3ExprView";
import { UniverseFieldPicksProvider, useFieldPicksState } from "./UniverseFieldPicks";
import { V3RuleListEditor } from "./V3RuleListEditor";
import { V3SlotTitle } from "./V3SlotTitle";
import { problemCount,
  blankV3Document,
  diagnosticsUnder,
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
  /** The row of slot tabs, so the page can put the focus on the one on show. */
  slotTabsRef?: Ref<HTMLDivElement>;
  /** Rule descriptions from validation, keyed `<slot>.rule.<id>`. */
  ruleDescriptions?: V3RuleDescriptions;
  /** Expression descriptions from validation, keyed by editor path (Spec `describe_expressions`). */
  expressionDescriptions?: V3ExprDescriptions;
  /** Item keys another author changed since this editor last saved (design section 6.3). */
  highlighted?: ReadonlySet<string>;
  /** Shown under the Universe rules: membership, sectors and rows for one session (#193, #810). */
  universeResults?: ReactNode;
  /** How many times this draft was saved while open. */
  saves?: number;
  /** Check's answer for this very document has a look-back problem on Universe's query (#1385). */
  lookBackProblem?: boolean;
};

/** Version 3 document editor: five rule slots plus document settings (ADR 0009, 0025). */
export function V3StrategyEditor({
  doc,
  onChange: onDocument,
  authoring,
  diagnostics,
  activeTab,
  onTabChange,
  slotTabsRef,
  ruleDescriptions = {},
  expressionDescriptions = NO_DESCRIPTIONS,
  highlighted = new Set<string>(),
  universeResults,
  saves = 0,
  lookBackProblem = false,
}: V3StrategyEditorProps) {
  const universeTab = useRef<HTMLButtonElement>(null);
  const view = useRef<V3ExprView | null>(null);
  const { picks, onChange } = useFieldPicksState({
    doc,
    onChange: onDocument,
    diagnostics,
    saves,
    onGoToUniverse: (problemPath) => {
      // A folded Query draws no problems, so the one to show needs it open.
      if (problemPath && isInQuery(problemPath)) view.current?.setOpen(QUERY_HIDDEN, false);
      onTabChange("universe");
      universeTab.current?.focus();
    },
  });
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

  const query = doc.universe.query;
  const descriptions = useMemo(
    () => withQuerySentences(expressionDescriptions, query, QUERY_SECTION, authoring),
    [expressionDescriptions, query, authoring],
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
    <UniverseFieldPicksProvider picks={picks}>
    <V3ExprViewProvider descriptions={descriptions} fieldTitles={fieldTitles} nodeWords={nodeWords} params={doc.params}>
    <ViewHandle into={view} />
    <Tabs value={activeTab} onValueChange={onTabChange} className="space-y-3">
      {/* Six tabs in a row, or rows of three when the editor is narrow (the Learn sidecar takes
          part of a tablet's width): at least 84px each, so 1024px wide fits six and 768px three. */}
      <Learnable topic="glossary:slot" id="pipeline" value={slotCounts(doc)}>
      <TabsList ref={slotTabsRef} className="grid h-auto w-full grid-cols-[repeat(auto-fit,minmax(5.25rem,1fr))] gap-1">
        {TABS.map(([key, label]) => {
          const count = countFor(key);
          return (
            <Learnable key={key} topic={key === "settings" ? "glossary:document" : `slot:${key}`} value={tabValue(doc, key)}>
            <TabsTrigger ref={key === "universe" ? universeTab : undefined} value={key} className="min-h-9 px-1 text-[11px] sm:text-xs">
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
          <UniverseQueryEditor
            doc={doc}
            onChange={onChange}
            authoring={authoring}
            diagnostics={diagnostics}
            lookBackProblem={lookBackProblem}
          />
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
    </UniverseFieldPicksProvider>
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
const QUERY_HIDDEN = `${QUERY_SECTION}:hidden`;
const isInQuery = (path: string) => path === QUERY_SECTION || path.startsWith(`${QUERY_SECTION}.`);

/** Hands the editor the open and closed state that its own provider holds. */
function ViewHandle({ into }: { into: MutableRefObject<V3ExprView | null> }) {
  const view = useExprView();
  useEffect(() => {
    into.current = view;
  }, [into, view]);
  return null;
}

/**
 * A query's source in words. No title is served for a source yet (#1004 gap list), so Studio names
 * the one source there is; any other reads by its exact name, marked.
 */
const SOURCE_WORDS: Record<string, string> = { screener: "the Screener" };
function sourceWords(source: string): string {
  return SOURCE_WORDS[source] ?? servedLabel({ text: source, exact: source, source: "none" });
}

function UniverseQueryEditor({
  doc,
  onChange,
  authoring,
  diagnostics,
  lookBackProblem,
}: {
  doc: V3Document;
  onChange: (doc: V3Document) => void;
  authoring: V3Authoring;
  diagnostics: V3Diagnostic[];
  lookBackProblem: boolean;
}) {
  const view = useExprView();
  const counts = useUniverseQueryCounts(lookBackProblem);
  const query = doc.universe.query;
  const queryDiagnostics = diagnosticsUnder(diagnostics, "universe.query");
  // Each condition's chart over the page's charts period (#1143): V3StrategyPanel sets it.
  const params = useMemo(() => paramValues(doc.params), [doc.params]);
  const charts = useConditionCharts({
    query: query ?? null,
    params,
    defs: doc.defs,
    // A look-back problem doesn't always stop the charts, so the server says whether it does (#1385).
    enabled: Boolean(query && counts) && (queryDiagnostics.length === 0 || queryDiagnostics.some(isLookBack)),
    date: counts?.asOf ?? "",
    onPickDate: (date) => counts?.picker?.pick(date),
    queryPath: QUERY_SECTION,
    lookBackProblem,
  });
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
  // The whole query folds away so the rules below it show (issue #152); it starts open, and
  // its expressions are already one line each.
  const hidden = view ? view.isOpen(QUERY_HIDDEN) : false;

  return (
    <section aria-label="Universe query" className="space-y-3">
      <Learnable topic="namespace:row" id="query" value={`from ${query.from}`}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">
        <button
          type="button"
          aria-expanded={!hidden}
          data-path={`${QUERY_SECTION}:toggle`}
          className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink"
          onClick={() => view?.setOpen(QUERY_HIDDEN, !hidden)}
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
      <V3QueryEditor
        query={query}
        onChange={(next) => onChange({ ...doc, universe: { ...doc.universe, query: next } })}
        path={QUERY_SECTION}
        doc={doc}
        authoring={authoring}
        diagnostics={queryDiagnostics}
        counts={counts}
        countsTopic={UNIVERSE_COUNTS_TOPIC}
        keepNote={<BeforeRulesNote authoring={authoring} />}
        conditionChart={charts.conditionChart}
        chartPeriod={charts.chartPeriod}
      />
      )}
    </section>
  );
}

/**
 * The quiet note under Keep the top (#750, #810 review): the served summary of Universe's
 * "Sort and keep the top" topic, which opens that topic in the sidecar. Nothing without one.
 */
export function BeforeRulesNote({ authoring }: { authoring: V3Authoring }) {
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
