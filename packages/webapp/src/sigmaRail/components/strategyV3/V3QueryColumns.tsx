import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";

import { cn } from "../../lib/utils";
import { roomBeside } from "../ruleFieldPicker/placeList";
import { V3ExprEditor } from "./V3ExprEditor";
import { useExprView } from "./V3ExprView";
import { servedLabel } from "../../lib/servedTitle";
import type { V3Authoring, V3Document, V3Expr } from "./v3Document";

/**
 * The result table's columns are the query's returned fields (#833): `universe.query.fields`,
 * edited here through the same document edit as the query editor. There is no column list of the
 * table's own, so the AST, Check and the MCP see exactly what the table shows.
 */

export type QueryFields = Record<string, V3Expr>;

const NAME = /^[a-z_][a-z0-9_]*$/;
const NAMESPACES = ["row", "param", "def"];
/** The `data-path` of a new computed column's expression, before it has a name. */
export const NEW_COLUMN_PATH = "universe.query.fields:new";
const SLOTS = ["universe", "alpha", "portfolio", "risk", "execution"] as const;

/** The table's columns: Ticker first, then the query's other fields in their order. */
export function queryColumns(fields: QueryFields): string[] {
  return ["ticker", ...Object.keys(fields).filter((name) => name !== "ticker")];
}

function readsRow(value: unknown, name: string): boolean {
  if (Array.isArray(value)) return value.some((v) => readsRow(v, name));
  if (!value || typeof value !== "object") return false;
  const node = value as Record<string, unknown>;
  if (node.type === "ref" && node.ns === "row" && node.field === name) return true;
  return Object.values(node).some((v) => readsRow(v, name));
}

/** Who reads a returned field after the screen: rule ids, and each slot's other settings by name. */
export function readersOf(doc: V3Document, name: string): string[] {
  const readers: string[] = [];
  const document = doc as unknown as Record<string, Record<string, unknown> | undefined>;
  for (const slot of SLOTS) {
    const body = document[slot];
    if (!body) continue;
    for (const [key, value] of Object.entries(body)) {
      if (key === "query") continue;
      if (key === "rules" && Array.isArray(value)) {
        for (const rule of value as Array<Record<string, unknown>>) {
          if (readsRow(rule, name)) readers.push(String(rule.id ?? `${slot} rule`));
        }
      } else if (readsRow(value, name)) {
        readers.push(`${slot} ${key}`);
      }
    }
  }
  return readers;
}

/** "that rule", "those settings", "those rules and settings": rule ids are one word, settings two. */
function readersNoun(readers: string[]): string {
  const settings = readers.filter((r) => r.includes(" ")).length;
  const rules = readers.length - settings;
  if (rules && settings) return "those rules and settings";
  if (rules) return rules === 1 ? "that rule" : "those rules";
  return settings === 1 ? "that setting" : "those settings";
}

function renamed(fields: QueryFields, from: string, to: string): QueryFields {
  return Object.fromEntries(Object.entries(fields).map(([name, expr]) => [name === from ? to : name, expr]));
}

function nameProblem(name: string, fields: QueryFields, current?: string): string | null {
  if (!NAME.test(name)) return "Use a lowercase name: letters, digits and underscores.";
  if (name !== current && name in fields) return `${name} is already a column.`;
  return null;
}

/** Below this much room under its opener, the panel opens above it when there is more room there (#889). */
const MIN_ROOM_BELOW = 240;
const EDGE = 8;

type Place = { top?: number; bottom?: number; left: number; maxHeight: number };

/**
 * Where the panel goes by its opener: below it, or above it when the room below is short and the
 * room above is larger, and never taller than the room it has, so every choice can be scrolled
 * to inside it (#889). Kept in step with scrolling and resizing.
 */
export function placePopover(rect: { top: number; bottom: number; left: number }, viewport: { width: number; height: number }): Place {
  const left = Math.max(EDGE, Math.min(rect.left, viewport.width - 288));
  const { up, room } = roomBeside(rect, viewport.height, 4 + EDGE, MIN_ROOM_BELOW);
  if (!up) return { top: rect.bottom + 4, left, maxHeight: Math.max(room, 120) };
  return { bottom: viewport.height - rect.top + 4, left, maxHeight: room };
}

/** A small fixed panel by its opener on wider screens; a bottom sheet on a phone. */
function Popover({
  anchor,
  onClose,
  label,
  children,
  role = "dialog",
}: {
  anchor: HTMLElement | null;
  onClose: () => void;
  label: string;
  children: ReactNode;
  role?: "dialog" | "menu";
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<Place | null>(null);
  useLayoutEffect(() => {
    if (!anchor) return;
    const update = () =>
      setPlace(placePopover(anchor.getBoundingClientRect(), { width: window.innerWidth, height: window.innerHeight }));
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [anchor]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
        anchor?.focus();
      }
    };
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!ref.current?.contains(target) && !anchor?.contains(target)) onClose();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [anchor, onClose]);
  return (
    <div
      ref={ref}
      role={role}
      aria-label={label}
      data-testid="query-popover"
      style={
        place
          ? ({ top: place.top, bottom: place.bottom, left: place.left, "--popover-max": `${place.maxHeight}px` } as CSSProperties)
          : undefined
      }
      className={cn(
        "fixed z-50 w-72 overflow-y-auto rounded-md border border-line bg-surface p-1.5 font-sans text-xs text-ink shadow-lg",
        // Never taller than the room by its opener; on a phone, at most most of the screen.
        "max-h-[var(--popover-max)] max-[639px]:!max-h-[75vh]",
        // On a phone the panel is a bottom sheet.
        "max-[639px]:!inset-x-0 max-[639px]:!bottom-0 max-[639px]:!left-0 max-[639px]:!top-auto max-[639px]:w-full max-[639px]:rounded-b-none max-[639px]:p-3",
      )}
    >
      {children}
    </div>
  );
}

const itemClass = "block w-full rounded px-2 py-1.5 text-left hover:bg-muted focus:bg-muted focus:outline-none";
/** At least 44 px tall below 1024 px wide, where the menu is tapped (#1142). */
const moveClass = "max-[1023px]:min-h-11";

/**
 * A column header's ⋯ menu: Rename, Edit expression, Move left, Move right, Remove column (warning
 * first when read). A move with nowhere to go isn't offered.
 */
function ColumnMenu({
  name,
  readers,
  onRename,
  onEdit,
  onMoveLeft,
  onMoveRight,
  onRemove,
}: {
  name: string;
  readers: string[];
  onRename: () => void;
  onEdit: () => void;
  onMoveLeft: (() => void) | null;
  onMoveRight: (() => void) | null;
  onRemove: () => void;
}) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const [confirm, setConfirm] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => {
    setAnchor(null);
    setConfirm(false);
  };
  const act = (fn: () => void) => () => {
    close();
    fn();
  };
  return (
    <>
      <button
        ref={button}
        type="button"
        aria-haspopup="menu"
        aria-expanded={Boolean(anchor)}
        aria-label={`Column ${name} options`}
        data-column-menu={name}
        className={cn(
          "rounded px-1 font-sans text-[11px] leading-none text-ink-muted hover:bg-muted hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-accent",
          // Shown on hover and focus on wider screens; always on a phone.
          "sm:opacity-0 sm:focus:opacity-100 sm:group-hover/col:opacity-100",
          anchor && "sm:opacity-100",
        )}
        onClick={() => setAnchor((current) => (current ? null : button.current))}
      >
        ⋯
      </button>
      {anchor ? (
        <Popover anchor={anchor} onClose={close} label={`Column ${name}`} role="menu">
          {confirm ? (
            <div className="space-y-2 p-1" data-testid="column-remove-warning">
              <p>
                Read by {readers.join(", ")}. Removing it makes {readersNoun(readers)} fail Check.
              </p>
              <div className="flex gap-2">
                <Button type="button" size="sm" variant="destructive" className="h-7 px-2 text-[11px]" onClick={act(onRemove)}>
                  Remove anyway
                </Button>
                <Button type="button" size="sm" variant="outline" className="h-7 px-2 text-[11px]" onClick={close}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <>
              <button type="button" role="menuitem" className={itemClass} onClick={act(onRename)}>
                Rename
              </button>
              <button type="button" role="menuitem" className={itemClass} onClick={act(onEdit)}>
                Edit expression
              </button>
              {onMoveLeft ? (
                <button type="button" role="menuitem" className={cn(itemClass, moveClass)} onClick={act(onMoveLeft)}>
                  Move left
                </button>
              ) : null}
              {onMoveRight ? (
                <button type="button" role="menuitem" className={cn(itemClass, moveClass)} onClick={act(onMoveRight)}>
                  Move right
                </button>
              ) : null}
              <button
                type="button"
                role="menuitem"
                className={cn(itemClass, "text-danger")}
                onClick={readers.length ? () => setConfirm(true) : act(onRemove)}
              >
                Remove column
              </button>
            </>
          )}
        </Popover>
      ) : null}
    </>
  );
}

/** + Column: a searchable picker of screener fields, by served title with the raw name, and Expression…. */
function AddColumn({
  authoring,
  fields,
  onPick,
  onExpression,
  className,
}: {
  authoring: V3Authoring;
  fields: QueryFields;
  onPick: (name: string) => void;
  onExpression: () => void;
  className?: string;
}) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const [search, setSearch] = useState("");
  const button = useRef<HTMLButtonElement>(null);
  const choices = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return authoring.fields
      // A field the data doesn't compute yet is always unknown: it is not offered (#889 review).
      .filter((f) => f.ns === "row" && f.built !== false && !(f.name in fields))
      .filter((f) => !needle || f.name.includes(needle) || (f.title ?? "").toLowerCase().includes(needle))
      .sort((a, b) => (a.title ?? a.name).localeCompare(b.title ?? b.name));
  }, [authoring.fields, fields, search]);
  const close = () => {
    setAnchor(null);
    setSearch("");
  };
  return (
    <>
      <button
        ref={button}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={Boolean(anchor)}
        data-testid="add-column"
        className={cn("whitespace-nowrap font-sans text-[11px] text-accent hover:underline", className)}
        onClick={() => setAnchor((current) => (current ? null : button.current))}
      >
        + Column
      </button>
      {anchor ? (
        <Popover anchor={anchor} onClose={close} label="Add a column">
          <input
            autoFocus
            type="search"
            aria-label="Find a field"
            placeholder="Find a field"
            className="mb-1 w-full rounded border border-line bg-background px-2 py-1 text-xs"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <ul className="max-h-64 overflow-auto" data-testid="add-column-choices">
            {choices.map((f) => (
              <li key={f.name}>
                <button
                  type="button"
                  className={itemClass}
                  data-field={f.name}
                  title={`${f.meaning ?? f.description ?? ""}${f.meaning || f.description ? " " : ""}Exact name: ${f.name}`}
                  onClick={() => {
                    close();
                    onPick(f.name);
                  }}
                >
                  {/* The served title; the exact name is in the hover, not printed beside it (#1004). */}
                  <span className="block">{servedLabel({ text: f.title || f.description || f.name, exact: f.name, source: f.title || f.description ? "title" : "none" })}</span>
                </button>
              </li>
            ))}
            {!choices.length ? <li className="px-2 py-1.5 text-ink-muted">No field matches.</li> : null}
          </ul>
          <button
            type="button"
            className={cn(itemClass, "mt-1 border-t border-line text-accent")}
            onClick={() => {
              close();
              onExpression();
            }}
          >
            Expression…
          </button>
        </Popover>
      ) : null}
    </>
  );
}

type Editing =
  | { kind: "new" }
  | { kind: "expression"; name: string }
  | { kind: "rename"; name: string };

/** The panel above the table for a new computed column, an expression or a rename. */
function ColumnPanel({
  editing,
  fields,
  authoring,
  doc,
  onFields,
  onClose,
}: {
  editing: Editing;
  fields: QueryFields;
  authoring: V3Authoring;
  doc: V3Document;
  onFields: (fields: QueryFields) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(editing.kind === "new" ? "" : editing.name);
  const [expr, setExpr] = useState<V3Expr | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Edit expression applies live; Cancel and Esc put the column back as it was (#833 review).
  const [original] = useState(fields);
  const title =
    editing.kind === "new" ? "New column" : editing.kind === "rename" ? `Rename column ${editing.name}` : `Expression of column ${editing.name}`;
  const cancel = () => {
    if (editing.kind === "expression") onFields(original);
    onClose();
  };

  const commitName = () => {
    if (editing.kind !== "rename") return;
    const next = name.trim();
    const issue = nameProblem(next, fields, editing.name);
    if (issue) return setProblem(issue);
    if (next !== editing.name) onFields(renamed(fields, editing.name, next));
    onClose();
  };
  const commitNew = () => {
    const next = name.trim();
    const issue = nameProblem(next, fields) ?? (expr ? null : "Choose the column's expression.");
    if (issue) return setProblem(issue);
    onFields({ ...fields, [next]: expr! });
    onClose();
  };

  return (
    <section
      aria-label={title}
      data-testid="column-panel"
      className="space-y-1.5 rounded border border-line bg-surface-raised/40 p-2 text-[11px]"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          cancel();
        }
      }}
    >
      <p className="font-semibold text-ink">{title}</p>
      {editing.kind !== "expression" ? (
        <label className="flex flex-wrap items-center gap-1.5">
          <span className="text-ink-muted">Name</span>
          <input
            autoFocus
            aria-label="Column name"
            className="w-44 rounded border border-line bg-background px-1.5 py-0.5 font-mono text-[11px]"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setProblem(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") (editing.kind === "rename" ? commitName : commitNew)();
            }}
          />
        </label>
      ) : null}
      {editing.kind === "new" ? (
        <V3ExprEditor
          label="Column expression"
          path={NEW_COLUMN_PATH}
          value={expr}
          onChange={setExpr}
          expect="any"
          namespaces={NAMESPACES}
          authoring={authoring}
          doc={doc}
        />
      ) : null}
      {editing.kind === "expression" ? (
        <V3ExprEditor
          label={`Field ${editing.name}`}
          path={`universe.query.fields.${editing.name}`}
          value={fields[editing.name] ?? null}
          onChange={(next) => next && onFields({ ...fields, [editing.name]: next })}
          expect="any"
          namespaces={NAMESPACES}
          authoring={authoring}
          doc={doc}
        />
      ) : null}
      {editing.kind === "rename" ? (
        <p className="text-ink-muted">Rules that read the old name are flagged by Check; they are not rewritten.</p>
      ) : null}
      {problem ? (
        <p role="alert" className="text-warn">
          {problem}
        </p>
      ) : null}
      <div className="flex gap-2">
        <Button
          type="button"
          size="sm"
          className="h-7 px-2 text-[11px]"
          onClick={editing.kind === "rename" ? commitName : editing.kind === "new" ? commitNew : onClose}
        >
          Save
        </Button>
        <Button type="button" size="sm" variant="outline" className="h-7 px-2 text-[11px]" onClick={cancel}>
          Cancel
        </Button>
      </div>
    </section>
  );
}

/**
 * Column editing for the result table (#833). Returns the pieces the results place: each header's
 * ⋯ menu, the + Column control (in the header row, or above the table on a phone), and the panel
 * and undo line above the table.
 */
export function useQueryColumns({
  doc,
  authoring,
  onFields,
}: {
  doc: V3Document;
  authoring: V3Authoring | null | undefined;
  onFields: ((fields: QueryFields) => void) | null | undefined;
}) {
  const view = useExprView();
  const fields = doc.universe.query?.fields ?? null;
  const [editing, setEditing] = useState<Editing | null>(null);
  // Undo puts back only the removed column, where it was; any other edit of the columns disarms
  // it, so it never reverts that edit (#834 review).
  const [undo, setUndo] = useState<{ name: string; expr: V3Expr; index: number; after: QueryFields } | null>(null);
  useEffect(() => {
    if (!undo) return;
    const timer = window.setTimeout(() => setUndo(null), 8000);
    return () => window.clearTimeout(timer);
  }, [undo]);
  useEffect(() => {
    if (undo && fields !== undo.after) setUndo(null);
  }, [fields, undo]);

  if (!fields || !authoring || !onFields) return null;

  const remove = (name: string) => {
    const next = { ...fields };
    delete next[name];
    setUndo({ name, expr: fields[name]!, index: Object.keys(fields).indexOf(name), after: next });
    onFields(next);
  };
  const restore = (removed: NonNullable<typeof undo>) => {
    const entries = Object.entries(fields);
    entries.splice(removed.index, 0, [removed.name, removed.expr]);
    onFields(Object.fromEntries(entries));
  };
  /** Swaps a column with its neighbour; ticker stays first. */
  const move = (name: string, by: -1 | 1) => {
    const entries = Object.entries(fields);
    const at = entries.findIndex(([key]) => key === name);
    const to = at + by;
    if (at < 0 || to < 0 || to >= entries.length || entries[to]![0] === "ticker") return null;
    return () => {
      [entries[at], entries[to]] = [entries[to]!, entries[at]!];
      onFields(Object.fromEntries(entries));
    };
  };
  const add = (name: string) => onFields({ ...fields, [name]: { type: "ref", ns: "row", field: name } });

  const addColumn = (className?: string) => (
    <AddColumn authoring={authoring} fields={fields} onPick={add} onExpression={() => setEditing({ kind: "new" })} className={className} />
  );

  return {
    columns: queryColumns(fields),
    headerMenu: (col: string) =>
      col === "ticker" || !(col in fields) ? null : (
        <ColumnMenu
          name={col}
          readers={readersOf(doc, col)}
          onRename={() => setEditing({ kind: "rename", name: col })}
          onEdit={() => {
            view?.setOpen(`universe.query.fields.${col}`, true);
            setEditing({ kind: "expression", name: col });
          }}
          onMoveLeft={move(col, -1)}
          onMoveRight={move(col, 1)}
          onRemove={() => remove(col)}
        />
      ),
    /** In the header row on wider screens. */
    headerEnd: addColumn("max-[639px]:hidden"),
    /** Above the table on a phone, beside the count line. */
    phoneAdd: addColumn("sm:hidden"),
    panel: (
      <>
        {editing ? (
          <ColumnPanel
            key={JSON.stringify(editing)}
            editing={editing}
            fields={fields}
            authoring={authoring}
            doc={doc}
            onFields={onFields}
            onClose={() => setEditing(null)}
          />
        ) : null}
        {undo ? (
          <p role="status" data-testid="column-undo" className="text-[11px] text-ink-muted">
            Removed {undo.name}.{" "}
            <button
              type="button"
              className="text-accent hover:underline"
              onClick={() => {
                restore(undo);
                setUndo(null);
              }}
            >
              Undo
            </button>
          </p>
        ) : null}
      </>
    ),
  };
}
