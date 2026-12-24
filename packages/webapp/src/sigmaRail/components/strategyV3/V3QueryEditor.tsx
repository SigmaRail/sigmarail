import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { ArrowDown, ArrowUp, GripVertical, Pencil, X } from "lucide-react";
import { cn } from "../../lib/utils";
import { useLearn } from "../../learn/LearnProvider";
import { formatDate, formatNumber } from "../../lib/format";
import type { UniverseFunnel } from "../../api/universeFunnel";
import { PROBLEM_LOOK, UndoLine } from "../ruleFieldPicker/FieldNotice";
import { TryAgainButton } from "../TryAgainButton";
import { columnNameToShow, isEmptySortKey, isLookBack, LookBackProblems, placeQueryProblems } from "./LookBackProblems";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { checkParts, V3ExprEditor } from "./V3ExprEditor";
import { rowFieldsIn, rowFieldTitles, withPlainFieldNames } from "./plainFieldNames";
import { V3ConditionDialog } from "./V3ConditionDialog";
import { DescribedText, fallbackDescription, useExprView, type V3ExprDescriptions } from "./V3ExprView";
import { moveItem, type V3Authoring, type V3Diagnostic, type V3Document, type V3Expr, type V3OrderKey, type V3Query } from "./v3Document";

/*
 * The query editor (#1141, ADR 0113 rule 2): a version 3 query's rows, each condition's counts,
 * Sort by and Keep, and the Expression editor dialog. Strategy → Universe uses it; the Screener
 * is built from the same component next (#1142). It reads sentences and open editors from the
 * surrounding `V3ExprViewProvider`, keyed by the query's paths under `path`.
 */

/**
 * The counts' session picker (#1091): the date the person picked, if any, the latest session,
 * and the setter. The scanned line's date and the results' picker are one state.
 */
export type FunnelDatePicker = { value: string; latest: string; pinned: boolean; pick: (date: string | null) => void };

/** What the rows show of one count of the query: the page gives it, the editor writes it. */
export type QueryCounts = {
  /** The session counted. */
  asOf: string;
  /** The date picker behind "counts for …", or null when the date is only text. */
  picker: FunnelDatePicker | null;
  /** The last counts that arrived, or null before any. */
  funnel: Pick<UniverseFunnel, "rows_scanned" | "lines" | "matched"> | null;
  /** The count failed, and asking again may help. */
  failed: boolean;
  /** The sentence of a count that can't run until a problem with the query is fixed (#1385, #1409); no asking again. */
  waits?: string | null;
  /** A count is running, or about to. */
  fetching: boolean;
  /**
   * The counts shown were counted for another filter or session than the one on screen: an edit
   * or a move not yet counted (#834 review, #1091), or the last date's counts while the new date's
   * load. No row shows them beside the new order.
   */
  whereChanged: boolean;
  /** As `whereChanged`, for the limit's "of N". */
  limitChanged: boolean;
  retry: () => void;
};

export type V3QueryEditorProps = {
  query: V3Query;
  onChange: (query: V3Query) => void;
  /** The query's document path, e.g. `universe.query`: rows, sentences and counts are keyed under it. */
  path: string;
  /** The document the query's expressions are checked in: its parameters and definitions. */
  doc: V3Document;
  authoring: V3Authoring;
  /** The checker's messages under the query. */
  diagnostics: V3Diagnostic[];
  /** Counts for the rows, or null for none (no session yet): nothing shows in their place. */
  counts: QueryCounts | null;
  /** The Learn topic that explains left, alone and unknown; the numbers are plain text without it. */
  countsTopic?: string;
  /** Shown under Keep, e.g. Universe's "The limit comes first…". */
  keepNote?: ReactNode;
  /**
   * Stage 3's per-condition chart (#1139): under the sentence, above the counts, the sentence's
   * full width, about 40px tall. Nothing is reserved when absent.
   */
  conditionChart?: (path: string, condition: V3Expr) => ReactNode;
  /** The charts' period line (#1143): after "counts for …", on the line above the rows. */
  chartPeriod?: ReactNode;
};

const selectClass =
  "h-7 rounded border border-line bg-surface px-1.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-accent";

/** At least 44 px to tap at 1024 px wide and below (#1396). */
const TAP_SIZE = "max-[1024px]:min-h-11 max-[1024px]:min-w-11";

/** The query's labels column: "Screen for", "Sort by", "Keep". */
const rowLabel = "w-20 shrink-0 pt-1 text-[11px] font-semibold text-ink-muted";
/**
 * Row buttons: at least 44px square below 1024px wide, where they are tapped (#1091); 24px with a
 * mouse, so five charted conditions and the result heading fit in 768px (#1143).
 */
const rowButton =
  "inline-flex h-11 w-11 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-raised hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-accent lg:h-6 lg:w-6";

/** Where each part of the query is, under its document path. */
function queryPaths(path: string) {
  return {
    where: `${path}.where`,
    /** `universe.query.where.items[2]` */
    condition: (i: number) => `${path}.where.items[${i}]`,
    order: `${path}.order_by`,
    limit: `${path}.limit`,
  };
}
type QueryPaths = ReturnType<typeof queryPaths>;

/**
 * The sentences the rows read, from the checker's descriptions of the document: each condition of
 * a top-level `all` read as its part of the query's sentence (#833), and row fields by their plain
 * names (#831). The plain names apply after the split, so a title holding "and" never changes it.
 */
export function withQuerySentences(
  descriptions: V3ExprDescriptions,
  query: V3Query | null | undefined,
  path: string,
  authoring: V3Authoring,
): V3ExprDescriptions {
  const paths = queryPaths(path);
  const next: V3ExprDescriptions = { ...descriptions };
  const where = query?.where;
  if (where?.type === "all" && Array.isArray(where.items)) {
    checkParts(descriptions[paths.where], "all", where.items.length)?.forEach((part, i) => {
      next[paths.condition(i)] ??= part;
    });
  }
  const fields = rowFieldsIn(query);
  if (!fields.size) return next;
  const titles = rowFieldTitles(authoring);
  for (const [key, text] of Object.entries(next)) {
    if (key.startsWith(`${path}.`) && typeof text === "string") next[key] = withPlainFieldNames(text, fields, titles);
  }
  return next;
}

/** A version 3 query's Screen for, Sort by and Keep rows (#833, #1091, #1141). */
export function V3QueryEditor({
  query,
  onChange,
  path,
  doc,
  authoring,
  diagnostics,
  counts,
  countsTopic,
  keepNote,
  conditionChart,
  chartPeriod,
}: V3QueryEditorProps) {
  const paths = queryPaths(path);
  const setQuery = (next: Partial<V3Query>) => onChange({ ...query, ...next });
  const shown = { counts, topic: countsTopic, period: chartPeriod };
  const problems = placeQueryProblems(diagnostics, { query, path, doc, authoring });
  return (
    <>
      <ScreenForEditor
        where={query.where ?? null}
        onChange={(where) => setQuery({ where })}
        doc={doc}
        paths={paths}
        shown={shown}
        conditionChart={conditionChart}
        problems={problems.conditions}
      />
      <SortRow
        keys={query.order_by}
        onChange={(order_by) => setQuery({ order_by })}
        authoring={authoring}
        doc={doc}
        path={paths.order}
        problems={problems.sort}
      />
      <div className="space-y-0.5">
        <KeepRow
          limit={query.limit ?? null}
          onChange={(limit) => setQuery({ limit })}
          authoring={authoring}
          doc={doc}
          path={paths.limit}
          shown={shown}
        />
        {keepNote}
      </div>
      {problems.columns.map(({ name, problems: ofColumn }) => (
        <LookBackProblems key={name} problems={ofColumn} column={columnNameToShow(query, name)} />
      ))}
      {/* A look-back problem looks the same wherever it shows, also where its place can't be told. */}
      <LookBackProblems problems={problems.rest.filter(isLookBack)} />
      <V3DiagnosticList diagnostics={problems.rest.filter((problem) => !isLookBack(problem))} />
    </>
  );
}

/** The counts and the topic that explains them, as each row reads them. */
type Shown = { counts: QueryCounts | null; topic: string | undefined; period?: ReactNode };

const count = (n: number) => formatNumber(n);

const counting = (testId: string) => (
  <span data-testid={testId} className="text-[11px] text-ink-faint">
    Counting…
  </span>
);

/** Numbers that open the topic explaining them (#833); plain text outside Learn. */
function CountsButton({
  children,
  className,
  testId,
  topic,
}: {
  children: ReactNode;
  className?: string;
  testId?: string;
  topic: string | undefined;
}) {
  const learn = useLearn();
  const classes = cn("tabular-nums", className);
  if (!learn || !topic) {
    return (
      <span data-testid={testId} className={classes}>
        {children}
      </span>
    );
  }
  return (
    <button
      type="button"
      data-learn-pass=""
      data-testid={testId}
      title="What these counts mean"
      className={cn(classes, "rounded text-left hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent")}
      onClick={(event) => learn.explain(topic, undefined, event.currentTarget)}
    >
      {children}
    </button>
  );
}

/** An ISO day as every Studio page writes dates (#1003); the text itself when it isn't one. */
function longDay(iso: string): string {
  return /^\d{4}-\d{2}-\d{2}/.test(iso) ? formatDate(iso.slice(0, 10)) : iso;
}

/**
 * Above the conditions (#833): "12,517 scanned · counts for 4 Dec 2026", "Counting…" while a
 * recount runs, or "Couldn't count. Try again" on an error; a count that waits for a problem with
 * the query says so, with the charts' period (#1385, #1409). The date is the date picker (#1091).
 */
function ScannedLine({ shown: { counts, topic, period } }: { shown: Shown }) {
  if (!counts) return null;
  const { funnel, fetching, whereChanged } = counts;
  if (counts.waits) {
    return (
      <div data-testid="query-funnel-scanned" className="relative text-[11px] text-ink-muted">
        <p className={PROBLEM_LOOK}>{counts.waits}</p>
        {period ? <div className="mt-1">{period}</div> : null}
      </div>
    );
  }
  if (counts.failed) {
    return (
      <div data-testid="query-funnel-scanned" className="relative text-[11px] text-ink-muted">
        <span className="text-warn">Couldn&rsquo;t count.</span>{" "}
        {/* At least 44 px to press below 1024 px wide, as the charts' own Try again on this line. */}
        <TryAgainButton
          inText
          data-learn-pass=""
          className="text-warn underline hover:no-underline max-lg:inline-flex max-lg:min-h-11 max-lg:min-w-11 max-lg:items-center"
          onClick={counts.retry}
        />
        {period ? <> · {period}</> : null}
      </div>
    );
  }
  return (
    <div data-testid="query-funnel-scanned" className="relative text-[11px] text-ink-muted">
      {funnel ? (
        <CountsButton topic={topic} className={cn((fetching || whereChanged) && "opacity-50")}>
          {count(funnel.rows_scanned)} scanned
        </CountsButton>
      ) : null}
      {funnel ? " · " : null}
      <CountsDate asOf={counts.asOf} picker={counts.picker} />
      {fetching || whereChanged ? <span className="text-ink-faint"> · Counting…</span> : null}
      {period ? <> · {period}</> : null}
    </div>
  );
}

/**
 * "counts for 10 Dec 2026 ▾": the date opens a picker that is the results' session picker, so
 * changing either changes both (#1091). Plain text when the page gives no picker.
 */
function CountsDate({ asOf, picker }: { asOf: string; picker: FunnelDatePicker | null }) {
  const [open, setOpen] = useState(false);
  if (!picker) return <span>counts for {longDay(asOf)}</span>;
  const choose = (date: string | null) => {
    picker.pick(date);
    setOpen(false);
  };
  return (
    <>
      <button
        type="button"
        data-learn-pass=""
        data-testid="query-counts-date"
        aria-haspopup="dialog"
        aria-expanded={open}
        className="rounded hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
        onClick={() => setOpen((o) => !o)}
      >
        counts for {longDay(asOf)} <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div
          role="dialog"
          aria-label="Counts date"
          data-testid="query-counts-date-picker"
          className="absolute left-0 top-full z-20 mt-1 flex items-center gap-2 rounded border border-line bg-surface p-2 shadow-md"
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
          }}
        >
          <input
            type="date"
            autoFocus
            aria-label="Counts date"
            className="rounded border border-line bg-background px-1.5 py-0.5 font-mono text-[11px] text-ink"
            value={picker.value}
            max={picker.latest || undefined}
            onChange={(event) => choose(event.target.value || null)}
          />
          {picker.pinned ? (
            <button type="button" data-learn-pass="" className="text-accent hover:underline" onClick={() => choose(null)}>
              Back to latest
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

/** The count failed or waits: the scanned line says so, and no row shows a count. */
const stopped = (counts: QueryCounts) => counts.failed || Boolean(counts.waits);

/** One condition's counts (#833): "645 left · −13 alone · 111 unknown"; muted when it removes none. */
function ConditionCounts({ path, shown: { counts, topic } }: { path: string; shown: Shown }) {
  if (!counts || stopped(counts)) return null;
  // After an edit, counts matched by path may belong to another condition: none show until the
  // edited filter is counted (#834 review).
  if (counts.whereChanged) return counting("query-condition-counting");
  const line = counts.funnel?.lines.find((l) => l.path === path);
  if (!line) return counts.fetching ? counting("query-condition-counting") : null;
  const quiet = line.redundant || line.removes_alone === 0;
  return (
    <CountsButton
      topic={topic}
      testId="query-condition-counts"
      className={cn("shrink-0 text-[11px]", quiet ? "text-ink-faint" : "text-ink-muted", counts.fetching && "opacity-50")}
    >
      {count(line.after)} left · {quiet ? "none alone" : `−${count(line.removes_alone)} alone`}
      {line.unknown > 0 ? ` · ${count(line.unknown)} unknown` : ""}
    </CountsButton>
  );
}

/** A filter that isn't one top-level `all`: its total, "442 matched". */
function MatchedCounts({ shown: { counts, topic } }: { shown: Shown }) {
  if (!counts) return null;
  if (stopped(counts)) return null;
  if (counts.whereChanged) return counting("query-condition-counting");
  if (!counts.funnel) return null;
  return (
    <CountsButton
      topic={topic}
      testId="query-condition-counts"
      className={cn("shrink-0 text-[11px] text-ink-muted", counts.fetching && "opacity-50")}
    >
      {count(counts.funnel.matched)} matched
    </CountsButton>
  );
}

/** The end of the Keep row (#833, #1091): "Keep top 50 of 442" ends "of 442", the rows matched. */
function LimitCounts({ shown: { counts, topic } }: { shown: Shown }) {
  if (!counts) return null;
  if (stopped(counts)) return null;
  if (counts.limitChanged) return counting("query-limit-counting");
  if (!counts.funnel) return null;
  return (
    <CountsButton topic={topic} testId="query-limit-counts" className={cn("text-ink-muted", counts.fetching && "opacity-50")}>
      of {count(counts.funnel.matched)}
    </CountsButton>
  );
}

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
      className={cn("text-[10px] text-accent hover:underline", TAP_SIZE)}
      onClick={() => view?.setOpen(path, false)}
    >
      Done
    </button>
  );
}

/** An Edit button that opens the Expression editor dialog; `data-path` keeps `<path>:open` for drivers. */
function DialogEditButton({ path, label, onClick }: { path: string; label: string; onClick: () => void }) {
  return (
    <button type="button" data-learn-pass="" data-path={`${path}:open`} aria-label={label} title={label} className={rowButton} onClick={onClick}>
      <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
    </button>
  );
}

/**
 * A condition's sentence and its counts: beside each other from 1280px wide, the counts under the
 * sentence on a tablet or beside the sidecar. With a chart, the chart sits between them.
 */
function ConditionBody({
  sentence,
  counts,
  chart,
  actions,
}: {
  sentence: ReactNode;
  counts: ReactNode;
  chart?: ReactNode;
  /** Move, Edit and Remove. */
  actions: ReactNode;
}) {
  const text = (
    <span data-testid="query-condition-text" className="min-w-0 flex-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
      {sentence}
    </span>
  );
  if (chart != null) {
    return (
      // The actions sit beside the sentence only, so the chart and counts take the row's whole
      // width under them (#1143 layout: at least 300 px at 1024 with Learn open), and the counts
      // keep their own line height so five conditions and the result heading fit in 768 px.
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex min-w-0 items-start gap-1">
          <span className="min-w-0 flex-1 pt-1 text-[12px] leading-snug">{text}</span>
          {actions}
        </div>
        <div data-testid="query-condition-chart" className="min-h-10 w-full min-w-0">
          {chart}
        </div>
        <span className="shrink-0 text-[11px] leading-tight">{counts}</span>
      </div>
    );
  }
  return (
    <>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-1 xl:flex-row xl:items-baseline xl:gap-3">
        {text}
        {/* The counts' own size, not the page's 24 px line: a five-condition screen keeps a result row in view (#1142). */}
        <span className="shrink-0 text-[11px] leading-tight xl:text-right">{counts}</span>
      </div>
      {actions}
    </>
  );
}

/**
 * Screen for (#833, #1091): a top-level `all` reads one row per condition: a drag handle, the
 * condition's sentence, its counts for the session in the scanned line, then Move up, Move down,
 * Edit and Remove. Any other filter reads as one row with its total. Reordering and removing
 * change only the order and the items of the `where` list.
 */
function ScreenForEditor({
  where,
  onChange,
  doc,
  paths,
  shown,
  conditionChart,
  problems,
}: {
  where: V3Expr | null;
  onChange: (where: V3Expr | null) => void;
  doc: V3Document;
  paths: QueryPaths;
  shown: Shown;
  conditionChart?: (path: string, condition: V3Expr) => ReactNode;
  /** Look-back problems, by the condition that reads the field. */
  problems: Map<number, V3Diagnostic[]>;
}) {
  const sentence = useSentences();
  const view = useExprView();
  // The Expression editor dialog edits one condition as text (ADR 0107 rule 7): a row's, a new
  // one's, or the whole filter's when it isn't one `all`.
  const [editing, setEditing] = useState<{ kind: "item"; i: number } | { kind: "new" } | { kind: "where" } | null>(null);
  // A page can ask for a new condition from outside the list, as `+ Condition` does: by opening
  // the add path in the surrounding view (#1142, the Screener's first step).
  const addPath = `${paths.where}.items:add`;
  const addAsked = view?.isOpen(addPath) ?? false;
  const canAdd = where == null || (where.type === "all" && Array.isArray(where.items));
  useEffect(() => {
    if (!addAsked) return;
    view?.setOpen(addPath, false);
    if (canAdd) setEditing({ kind: "new" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [addAsked]);
  const [dragged, setDragged] = useState<number | null>(null);
  // A removed condition can be put back until the filter is next edited: any other edit disarms it,
  // so it never reverts one (#834 review). There is no timer.
  const [undo, setUndo] = useState<{ before: V3Expr; after: V3Expr | null; n: number } | null>(null);
  useEffect(() => {
    if (undo && where !== undo.after) setUndo(null);
  }, [where, undo]);
  // A cleared filter reads as an `all` with no conditions yet (#836): an empty line and + Condition,
  // never a bare expression select. Its first condition makes it an `all` again.
  const items =
    where == null ? [] : where.type === "all" && Array.isArray(where.items) ? (where.items as V3Expr[]) : null;
  const setItems = (next: V3Expr[]) =>
    onChange(where?.type === "all" ? { ...where, items: next } : { type: "all", items: next });
  const closeEditors = () => setEditing(null);
  const dialog =
    editing?.kind === "item" && items?.[editing.i]
      ? { title: `Edit condition ${editing.i + 1}`, value: items[editing.i]!, path: paths.condition(editing.i) }
      : editing?.kind === "new"
        ? { title: "New condition", value: null, path: paths.condition(items?.length ?? 0) }
        : editing?.kind === "where" && where
          ? { title: "Edit condition 1", value: where, path: paths.where }
          : null;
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

  const undoLine = undo ? (
    <UndoLine
      testId="condition-undo"
      text={`Removed condition ${undo.n}.`}
      onUndo={() => {
        onChange(undo.before);
        setUndo(null);
      }}
    />
  ) : null;

  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
      <span className={rowLabel} title="where">Screen for</span>
      <div className="min-w-0 flex-1 space-y-1">
        <ScannedLine shown={shown} />
        {items ? (
          <>
            {items.length === 0 ? (
              <p data-testid="query-conditions-empty" className="mt-1 text-[11px] text-ink-muted">
                No conditions yet. Every scanned symbol passes the filter.
              </p>
            ) : null}
            <ol data-testid="query-conditions" className="space-y-0.5">
              {items.map((item, i) => {
                const path = paths.condition(i);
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
                      <ConditionBody
                        sentence={sentence(item, path)}
                        chart={conditionChart?.(path, item)}
                        counts={<ConditionCounts path={path} shown={shown} />}
                        actions={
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
                          <DialogEditButton path={path} label={`Edit condition ${n}`} onClick={() => setEditing({ kind: "item", i })} />
                          <button type="button" data-learn-pass="" aria-label={`Remove condition ${n}`} title={`Remove condition ${n}`}
                            className={cn(rowButton, "hover:text-danger")} onClick={() => removeItem(i)}>
                            <X aria-hidden="true" className="h-3.5 w-3.5" />
                          </button>
                        </span>
                        }
                      />
                    </div>
                    <LookBackProblems problems={problems.get(i)} className="mb-1 ml-5 mt-2" />
                  </li>
                );
              })}
            </ol>
            {undoLine}
            <button
              type="button"
              data-path={`${paths.where}.items:add`}
              className="text-[11px] text-accent hover:underline"
              onClick={() => setEditing({ kind: "new" })}
            >
              + Condition
            </button>
          </>
        ) : (
          // A filter that isn't one top-level `all` (#1091 item 9): one row, its total, Edit and Remove.
          <>
            <div data-condition-path={paths.where} className="min-w-0">
              <div className="flex min-w-0 items-start gap-1">
                <ConditionBody
                  sentence={sentence(where, paths.where)}
                  chart={where ? conditionChart?.(paths.where, where) : undefined}
                  counts={<MatchedCounts shown={shown} />}
                  actions={
                  <span className="flex shrink-0 items-start">
                    <DialogEditButton path={paths.where} label="Edit condition 1" onClick={() => setEditing({ kind: "where" })} />
                    <button type="button" data-learn-pass="" aria-label="Remove condition 1" title="Remove condition 1"
                      className={cn(rowButton, "hover:text-danger")}
                      onClick={() => {
                        closeEditors();
                        setUndo({ before: where!, after: null, n: 1 });
                        onChange(null);
                      }}>
                      <X aria-hidden="true" className="h-3.5 w-3.5" />
                    </button>
                  </span>
                  }
                />
              </div>
              <LookBackProblems problems={problems.get(0)} className="mb-1 mt-2" />
            </div>
            {undoLine}
          </>
        )}
      </div>
      <V3ConditionDialog
        open={dialog !== null}
        title={dialog?.title ?? ""}
        value={dialog?.value ?? null}
        site={paths.where}
        example="px.close >= 10"
        doc={doc}
        sentence={dialog?.value ? sentence(dialog.value, dialog.path) : null}
        onClose={closeEditors}
        onSave={(next) => {
          // Only the node at the condition's path is replaced; every other key and item stays.
          if (editing?.kind === "item" && items) setItems(items.map((it, j) => (j === editing.i ? next : it)));
          else if (editing?.kind === "new") setItems([...(items ?? []), next]);
          else if (editing?.kind === "where") onChange(next);
          closeEditors();
        }}
      />
    </div>
  );
}

/** A list of sort keys, each an expression and a direction, with Move up, Remove and + add sort key. */
export function OrderKeysEditor({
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
            className={cn(selectClass, TAP_SIZE)}
            value={key.direction}
            onChange={(e) =>
              onChange(keys.map((k, j) => (j === i ? { ...k, direction: e.target.value as "asc" | "desc" } : k)))
            }
          >
            <option value="asc">ascending</option>
            <option value="desc">descending</option>
          </select>
          <Button type="button" variant="ghost" size="sm" className={cn("h-7 px-2", TAP_SIZE)} aria-label="Move up"
            disabled={i === 0} onClick={() => onChange(moveItem(keys, i, -1))}>↑</Button>
          <Button type="button" variant="ghost" size="sm" className={cn("h-7 px-2 text-danger", TAP_SIZE)} aria-label="Remove sort key"
            data-path={`${path}[${i}]:remove`}
            onClick={() => onChange(keys.filter((_, j) => j !== i))}>×</Button>
        </div>
      ))}
      <button
        type="button"
        data-path={`${path}:add`}
        className={cn("text-[11px] text-accent hover:underline", TAP_SIZE)}
        onClick={() => onChange([...keys, { expr: null, direction: "desc" }])}
      >
        + add sort key
      </button>
    </div>
  );
}

/** "Relative strength rating, descending · Ticker, ascending" (#1091 item 8). */
function SortRow({
  keys,
  onChange,
  authoring,
  doc,
  path,
  problems,
}: {
  keys: V3OrderKey[];
  onChange: (keys: V3OrderKey[]) => void;
  authoring: V3Authoring;
  doc: V3Document;
  path: string;
  problems: V3Diagnostic[];
}) {
  const view = useExprView();
  const sentence = useSentences();
  const open = view ? view.isOpen(path) : true;
  // The line names the keys that read something; an empty key says nothing here, as it sorts nothing.
  const set = keys.map((key, i) => ({ key, i })).filter(({ key }) => !isEmptySortKey(key));
  return (
    <div className="space-y-1">
      <div data-testid="query-sort-row" className="flex min-w-0 items-start gap-x-2">
        <span className={rowLabel} title="order_by">Sort by</span>{" "}
        <span data-testid="query-sort-text" className="min-w-0 flex-1 py-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
          {set.length
            ? set.map(({ key, i }, n) => (
                <span key={i}>
                  {n > 0 ? " · " : null}
                  {sentence(key.expr, `${path}[${i}].expr`)}, {key.direction === "asc" ? "ascending" : "descending"}
                </span>
              ))
            : <span className="text-ink-faint">none</span>}
        </span>
        <EditButton path={path} label="Edit sort order" />
      </div>
      <LookBackProblems problems={problems} className="pl-[5.5rem] max-sm:pl-0" />
      {open ? (
        <div className="space-y-1 pl-[5.5rem] max-sm:pl-0">
          <OrderKeysEditor
            label="Sort by"
            rawName="order_by"
            path={path}
            keys={keys}
            onChange={onChange}
            namespaces={["row", "param", "def"]}
            authoring={authoring}
            doc={doc}
          />
          {view ? <DoneButton path={path} label="Sort by" /> : null}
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
  path,
  shown,
}: {
  limit: V3Expr | null;
  onChange: (limit: V3Expr | null) => void;
  authoring: V3Authoring;
  doc: V3Document;
  path: string;
  shown: Shown;
}) {
  const view = useExprView();
  const sentence = useSentences();
  const open = view ? view.isOpen(path) : true;
  return (
    <div className="space-y-1">
      <div data-testid="query-keep-row" className="flex min-w-0 items-start gap-x-2">
        <span className={rowLabel} title="limit">Keep</span>{" "}
        <span className="min-w-0 flex-1 py-1 text-[12px] leading-snug text-ink [overflow-wrap:anywhere]">
          <span data-testid="query-keep-text">{limit ? <>top {sentence(limit, path)}</> : "all"}</span>{" "}
          <LimitCounts shown={shown} />
        </span>
        <EditButton path={path} label="Edit limit" />
      </div>
      {open ? (
        <div className="flex flex-wrap items-center gap-2 pl-[5.5rem] max-sm:pl-0">
          <V3ExprEditor
            label="Query limit"
            path={path}
            value={limit}
            onChange={onChange}
            expect="number"
            namespaces={["param"]}
            authoring={authoring}
            doc={doc}
          />
          {view && !limit ? <DoneButton path={path} label="Keep" /> : null}
        </div>
      ) : null}
    </div>
  );
}
