import type { ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import { SpecInline } from "../../learn/SpecText";
import { exprValue } from "./v3LearnValues";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { V3ExprEditor } from "./V3ExprEditor";
import { useExprView, V3ExprViewProvider, type V3ExprDescriptions } from "./V3ExprView";
import { V3RuleListEditor } from "./V3RuleListEditor";
import { V3SlotTitle } from "./V3SlotTitle";
import {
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
      : diagnosticsUnder(diagnostics, tab).length;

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

  // One title row per slot page; the teaching lives in the Learn sidecar (#810).
  const header = (slot: V3SlotKey) => <V3SlotTitle slot={slot} authoring={authoring} />;

  return (
    <V3ExprViewProvider descriptions={expressionDescriptions}>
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
  const extraFields = Object.entries(query.fields).filter(([name]) => name !== "ticker");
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
        <span className="font-normal normal-case">from {query.from}</span>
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
      <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
        <span className="mt-1.5 w-20 shrink-0 text-[11px] font-semibold text-ink-muted" title="where">Screen for</span>
        <V3ExprEditor
          label="Query filter"
          path="universe.query.where"
          value={query.where ?? null}
          onChange={(where) => setQuery({ where })}
          expect="bool"
          namespaces={namespaces}
          authoring={authoring}
          doc={doc}
        />
      </div>
      <div className="space-y-1">
        <span className="text-[11px] font-semibold text-ink-muted" title="fields">Return</span>
        <p className="font-mono text-[11px] text-ink-muted">ticker (always returned)</p>
        {extraFields.map(([name, expr]) => (
          <div key={name} className="flex flex-wrap items-center gap-1.5">
            <Learnable topic={`field:row.${name}`} value={`row.${name}`}>
              <span className="font-mono text-[11px] [overflow-wrap:anywhere]">{name}</span>
            </Learnable>
            <V3ExprEditor
              label={`Field ${name}`}
              path={`universe.query.fields.${name}`}
              value={expr}
              onChange={(next) => setQuery({ fields: { ...query.fields, [name]: next as V3Expr } })}
              expect="any"
              namespaces={namespaces}
              authoring={authoring}
              doc={doc}
            />
            <button
              type="button"
              aria-label={`Remove field ${name}`}
              className="px-1 text-[11px] text-ink-muted hover:text-danger"
              onClick={() => {
                const fields = { ...query.fields };
                delete fields[name];
                setQuery({ fields });
              }}
            >
              ×
            </button>
          </div>
        ))}
        <NewNameInput
          placeholder="new field name"
          existing={Object.keys(query.fields)}
          onAdd={(name) => setQuery({ fields: { ...query.fields, [name]: { type: "ref", ns: "row", field: name } } })}
        />
      </div>
      <OrderKeysEditor
        label="Sort by"
        rawName="order_by"
        path="universe.query.order_by"
        keys={query.order_by}
        onChange={(order_by) => setQuery({ order_by })}
        namespaces={namespaces}
        authoring={authoring}
        doc={doc}
      />
      <div className="space-y-0.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="w-20 shrink-0 text-[11px] font-semibold text-ink-muted" title="limit">Keep the top</span>
          <V3ExprEditor
            label="Query limit"
            path="universe.query.limit"
            value={query.limit}
            onChange={(limit) => setQuery({ limit })}
            expect="number"
            namespaces={["param"]}
            authoring={authoring}
            doc={doc}
          />
        </div>
        <BeforeRulesNote authoring={authoring} />
      </div>
      <V3DiagnosticList diagnostics={queryDiagnostics} />
      </>
      )}
    </section>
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
          onClick={() => {
            if (!learn.enabled) learn.setEnabled(true);
            learn.open(id);
          }}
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
    return what === "ticker" ? `ticker ${key.direction === "asc" ? "A–Z" : "Z–A"}` : `${what} ${key.direction === "asc" ? "ascending" : "descending"}`;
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
            <span className="w-28 shrink-0 text-[11px] font-semibold text-ink-muted">{field.name}</span>
            <V3ExprEditor
              label={field.name}
              path={`portfolio.allocation.${field.name}`}
              value={allocation[field.name as keyof V3Allocation] as V3Expr | null}
              onChange={(expr) => onChange({ ...allocation, [field.name]: expr })}
              expect="number"
              namespaces={["param"]}
              authoring={authoring}
              doc={doc}
            />
          </div>
          </Learnable>
        ))}
      <Learnable topic="model:allocation.overflow" value={allocation.overflow}>
      <label className="flex items-center gap-2 text-[11px] font-semibold text-ink-muted">
        <span className="w-28">overflow</span>
        <select
          aria-label="overflow"
          data-path="portfolio.allocation.overflow"
          className={selectClass}
          value={allocation.overflow ?? ""}
          onChange={(e) => onChange({ ...allocation, overflow: (e.target.value || null) as V3Allocation["overflow"] })}
        >
          <option value="">Choose…</option>
          {(authoring.allocation.fields.find((f) => f.name === "overflow")?.values ?? []).map((v) => (
            <option key={String(v)} value={String(v)}>
              {String(v)}
            </option>
          ))}
        </select>
      </label>
      </Learnable>
      <V3DiagnosticList diagnostics={diagnostics} />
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
  const paramTypes = (authoring.param.fields.find((f) => f.name === "type")?.values ?? ["number"]) as V3Param["type"][];
  return (
    <>
      <label className="flex items-center gap-2 text-[12px]">
        <span className="w-28 font-semibold text-ink-muted">Name</span>
        <Input aria-label="Strategy name" className="h-8 max-w-md" value={doc.name}
          onChange={(e) => onChange({ ...doc, name: e.target.value })} />
      </label>
      <Learnable topic="model:schedule.minutes" value={`${doc.schedule.minutes} minutes before the open`}>
      <label className="flex items-center gap-2 text-[12px]">
        <span className="w-28 font-semibold text-ink-muted">Decide</span>
        <Input
          aria-label="Minutes before the open"
          type="number"
          className="h-8 w-24"
          min={minutes?.ge}
          max={minutes?.le}
          value={doc.schedule.minutes}
          onChange={(e) => onChange({ ...doc, schedule: { ...doc.schedule, minutes: Number(e.target.value) } })}
        />
        <span className="text-[11px] text-ink-muted">minutes before the open, on the prior session&apos;s data</span>
      </label>
      </Learnable>

      <section aria-label="Parameters" className="space-y-1.5">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Parameters</h3>
        <p className="text-[11px] text-ink-muted">Declared values rules read as <code>param.name</code>; optimization varies only these.</p>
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
                  {t}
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
