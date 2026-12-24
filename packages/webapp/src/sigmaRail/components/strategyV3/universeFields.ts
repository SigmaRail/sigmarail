/**
 * What a rule can read from the Universe, and the one edit that lets it read a stored field the
 * Universe doesn't return yet. Pure: all of it is worked out from the draft document and the
 * served catalogue.
 */
import { fieldName, namespaceName, servedLabel } from "../../lib/servedTitle";
import type { FieldFit, PickableField, ReadyCatalog } from "../ruleFieldPicker/fieldSearch";
import { rowFieldsIn } from "./plainFieldNames";
import { type V3Authoring, type V3Document, type V3Expr, V3_SLOTS } from "./v3Document";

/** The most fields a version 3 query returns (Spec `lang/query.py`). */
export const MAX_UNIVERSE_FIELDS = 200;

/** Read by rules, but set by the Universe's rules after the screen, so never stored or returned (ADR 0042). */
const IN_UNIVERSE = "in_universe";

const FITS: readonly string[] = ["number", "string", "bool"] satisfies FieldFit[];
const asFit = (type: unknown): FieldFit | undefined =>
  typeof type === "string" && FITS.includes(type) ? (type as FieldFit) : undefined;

type ServedField = V3Authoring["fields"][number];

/** The stored field a returned one only passes on, or null when Universe works it out. */
function storedName(expr: V3Expr | null | undefined): string | null {
  return expr?.type === "ref" && expr.ns === "row" && typeof expr.field === "string" ? expr.field : null;
}

const rowRef = (name: string): V3Expr => ({ type: "ref", ns: "row", field: name });

const inScreen = (path: string) => path.startsWith("universe.query");

/** Whether an expression at this path reads what the Universe returns, not the screen's stored fields. */
export function readsUniverse(doc: V3Document, path: string): boolean {
  const definition = /^defs\.([^.[]+)/.exec(path)?.[1];
  // A definition reads what the place that uses it reads: stored fields when only the screen does.
  if (definition)
    return (
      !definitionsRead(doc, screenParts(doc)).has(definition) || definitionsRead(doc, rulesParts(doc)).has(definition)
    );
  return V3_SLOTS.some((slot) => path.startsWith(`${slot}.`)) && !inScreen(path);
}

function servedField(authoring: V3Authoring, field: ServedField): PickableField {
  return {
    id: `${field.ns}.${field.name}`,
    name: field.name,
    title: servedLabel(fieldName(authoring, field.ns, field.name)),
    type: asFit(field.type),
    meaning: field.meaning ?? field.description,
  };
}

/** What a row field holds at the place an expression is read; undefined when that can't be told. */
type RowType = (name: string) => FieldFit | undefined;

/**
 * What an expression holds, from the served types alone: a node's served result, a field's served
 * type, a parameter's own, and a definition's through its expression. Undefined when the served
 * types don't say, such as a node whose result depends on what it is given.
 */
function valueType(
  expr: V3Expr | null | undefined,
  authoring: V3Authoring,
  doc: V3Document,
  rowType: RowType,
  inside: ReadonlySet<string> = new Set()
): FieldFit | undefined {
  if (!expr) return undefined;
  if (expr.type === "lit") return typeof expr.value === "boolean" ? "bool" : asFit(typeof expr.value);
  if (expr.type !== "ref") return asFit(authoring.nodes.find((node) => node.type === expr.type)?.returns);
  const name = String(expr.field);
  if (expr.ns === "param") return asFit(doc.params[name]?.type);
  if (expr.ns === "row") return rowType(name);
  if (expr.ns !== "def") return servedType(authoring, String(expr.ns), name);
  // A definition that reads itself has no type.
  if (inside.has(name) || !(name in doc.defs)) return undefined;
  return valueType(doc.defs[name], authoring, doc, rowType, new Set([...inside, name]));
}

const servedType = (authoring: V3Authoring, ns: string, name: string) =>
  asFit(authoring.fields.find((field) => field.ns === ns && field.name === name)?.type);

/** What a row field holds, for the screen (stored fields) or for what reads the Universe's returned ones. */
function rowTypes(doc: V3Document, authoring: V3Authoring, returned: boolean): RowType {
  const stored: RowType = (name) => servedType(authoring, "row", name);
  if (!returned) return stored;
  const fields = doc.universe.query?.fields ?? {};
  // `in_universe` is the one row field a rule reads that the Universe doesn't return.
  return (name) => (name in fields ? valueType(fields[name], authoring, doc, stored) : stored(name));
}

function returnedField(
  name: string,
  expr: V3Expr | null,
  stored: Map<string, PickableField>,
  authoring: V3Authoring,
  doc: V3Document
): PickableField {
  const id = `row.${name}`;
  const from = storedName(expr);
  if (from === null)
    return { id, name, title: name, type: valueType(expr, authoring, doc, rowTypes(doc, authoring, false)), computed: true };
  const source = stored.get(from);
  if (from === name) return source ?? { id, name, title: name };
  return { id, name, title: name, type: source?.type, meaning: source?.meaning, storedTitle: source?.title ?? from };
}

/** Everything a reference at one place can name. `returned` is false in the screen itself, which reads stored fields. */
export function fieldCatalog(
  doc: V3Document,
  authoring: V3Authoring,
  namespaces: string[],
  returned: boolean
): ReadyCatalog {
  const served = (ns: string) =>
    authoring.fields.filter((field) => field.ns === ns).map((field) => servedField(authoring, field));
  const row = served("row");
  const stored = new Map(row.filter((field) => field.name !== IN_UNIVERSE).map((field) => [field.name, field]));
  const query = doc.universe.query;
  const fields = query?.fields ?? {};
  const readsRow = namespaces.includes("row");
  const defRows = rowTypes(doc, authoring, returned);

  const named = (ns: string): PickableField[] => {
    if (ns === "row") return returned ? row.filter((field) => field.name === IN_UNIVERSE) : [...stored.values()];
    if (ns === "param")
      return Object.keys(doc.params)
        .sort()
        .map((name) => ({ id: `param.${name}`, name, title: name, type: asFit(doc.params[name]?.type) }));
    // A definition holds what its expression does, read as this place reads it.
    if (ns === "def")
      return Object.keys(doc.defs)
        .sort()
        .map((name) => ({ id: `def.${name}`, name, title: name, type: valueType(doc.defs[name], authoring, doc, defRows) }));
    return served(ns);
  };
  const others = namespaces.map((ns) => ({
    id: ns,
    // The served name of this namespace, "Row", is the runtime's word, not a person's.
    title: ns === "row" ? "Fields" : servedLabel(namespaceName(authoring, ns)),
    fields: named(ns),
  }));
  if (!returned || !readsRow) return { status: "ready", universe: [], others, add: [] };

  const passedOn = new Set(Object.values(fields).map(storedName));
  return {
    status: "ready",
    universe: Object.entries(fields).map(([name, expr]) => returnedField(name, expr, stored, authoring, doc)),
    others,
    add: [...stored.values()]
      .filter((field) => !passedOn.has(field.name))
      .map((field) => (field.name in fields ? { ...field, nameTaken: true } : field)),
    addBlock: !query ? "no-screen" : Object.keys(fields).length >= MAX_UNIVERSE_FIELDS ? "full" : undefined,
    looksBack: looksBack(doc, authoring),
  };
}

/** The field a reference names, titled as the list titles it; a name nothing has any more reads as typed. */
export function chosenField(
  value: V3Expr,
  catalog: ReadyCatalog,
  authoring: V3Authoring
): { id: string; title: string } | null {
  if (typeof value.ns !== "string" || typeof value.field !== "string" || !value.ns || !value.field) return null;
  const id = `${value.ns}.${value.field}`;
  const listed = [...catalog.universe, ...catalog.others.flatMap((group) => group.fields)].find(
    (field) => field.id === id
  );
  const served = authoring.fields.some((field) => field.ns === value.ns && field.name === value.field);
  return {
    id,
    title: listed?.title ?? (served ? servedLabel(fieldName(authoring, value.ns, value.field)) : value.field),
  };
}

function walk(value: unknown, path: string, visit: (node: Record<string, unknown>, path: string) => void): void {
  if (Array.isArray(value)) {
    value.forEach((item: unknown, i) => {
      const id = /\.rules$/.test(path) && item && typeof item === "object" ? (item as { id?: unknown }).id : undefined;
      walk(item, `${path}[${id === undefined ? i : `id=${String(id)}`}]`, visit);
    });
  } else if (value && typeof value === "object") {
    const node = value as Record<string, unknown>;
    visit(node, path);
    for (const [key, child] of Object.entries(node)) walk(child, path ? `${path}.${key}` : key, visit);
  }
}

const screenParts = ({ universe: { query } }: V3Document) => (query ? [query.fields, query.where, query.order_by] : []);

/** Everything that reads the Universe's returned fields, apart from definitions. */
function rulesParts({ universe, alpha, portfolio, risk, execution }: V3Document) {
  return { universe: { rules: universe.rules }, alpha, portfolio, risk, execution };
}

/** The definitions `value` uses, also through one another. */
function definitionsRead(doc: V3Document, value: unknown): Set<string> {
  const found = new Set<string>();
  const collect = (from: unknown) =>
    walk(from, "", (node) => {
      const name = String(node.field);
      if (node.type !== "ref" || node.ns !== "def" || found.has(name)) return;
      found.add(name);
      collect(doc.defs[name]);
    });
  collect(value);
  return found;
}

/** The stored fields a part of the screen reads, also through the definitions it uses. */
export function screenFieldsRead(doc: V3Document, value: V3Expr): Set<string> {
  return rowFieldsIn([value, [...definitionsRead(doc, value)].map((name) => doc.defs[name])]);
}

/** Whether the screen reads past sessions, in its fields, filter or sort, or in a definition they use. */
function looksBack(doc: V3Document, authoring: V3Authoring): boolean {
  const history = new Set(authoring.nodes.filter((node) => node.group === "history").map((node) => node.type));
  const screen = screenParts(doc);
  const used = [...definitionsRead(doc, screen)].map((name) => doc.defs[name]);
  let found = false;
  walk([screen, used], "", (node) => {
    if (history.has(String(node.type))) found = true;
  });
  return found;
}

type Step = string | number;

/** The steps to a path such as `alpha.rules[id=a1].when.items[0].left`; null when it names nothing, or two things. */
function stepsTo(doc: V3Document, path: string): Step[] | null {
  const steps: Step[] = [];
  let at: unknown = doc;
  for (const [, key, bracket] of path.matchAll(/([^.[\]]+)|\[([^\]]*)\]/g)) {
    let step: Step = key ?? Number(bracket);
    if (bracket?.startsWith("id=")) {
      if (!Array.isArray(at)) return null;
      const matches = at.flatMap((item: { id?: unknown }, i) => (String(item?.id) === bracket.slice(3) ? [i] : []));
      if (matches.length !== 1) return null;
      step = matches[0]!;
    }
    if (!at || typeof at !== "object" || !(step in at)) return null;
    steps.push(step);
    at = (at as Record<Step, unknown>)[step];
  }
  return steps;
}

export function readAt(doc: V3Document, path: string): unknown {
  const steps = stepsTo(doc, path);
  return steps ? steps.reduce<unknown>((at, step) => (at as Record<Step, unknown>)[step], doc) : undefined;
}

function writeAt(doc: V3Document, path: string, value: V3Expr): V3Document | null {
  const steps = stepsTo(doc, path);
  if (!steps) return null;
  const write = (at: unknown, [step, ...rest]: Step[]): unknown => {
    if (step === undefined) return value;
    const copy = (Array.isArray(at) ? [...at] : { ...(at as object) }) as Record<Step, unknown>;
    copy[step] = write(copy[step], rest);
    return copy;
  };
  return write(doc, steps) as V3Document;
}

/** Where a rule, setting or definition starts: what "another rule" is counted by. */
function owner(path: string): string {
  return /^(?:\w+\.rules\[[^\]]*\]|\w+\.\w+)/.exec(path)?.[0] ?? path;
}

/** What a rule can read of a group limit's group: `grp.<by>_positions` and `grp.<by>_weight` (ADR 0045). */
const GROUP_SUFFIXES = ["positions", "weight"];

/**
 * Every place that reads a returned field, not a stored one. A group limit names its field in `by`,
 * and the values of its group come from that field too.
 */
function readerPaths(doc: V3Document, name: string): string[] {
  const paths: string[] = [];
  const defs = Object.fromEntries(Object.entries(doc.defs).filter(([def]) => readsUniverse(doc, `defs.${def}`)));
  const grouped = doc.portfolio.allocation.groups?.some((group) => group.by === name);
  const groupFields = grouped ? GROUP_SUFFIXES.map((suffix) => `${name}_${suffix}`) : [];
  walk({ ...rulesParts(doc), defs }, "", (node, path) => {
    if (node.type === "ref" && node.ns === "row" && node.field === name) paths.push(path);
    if (node.type === "ref" && node.ns === "grp" && groupFields.includes(String(node.field))) paths.push(path);
    if (node.by === name && path.startsWith("portfolio.allocation.groups[")) paths.push(path);
  });
  return paths;
}

/** The rules, settings and definitions that read a returned field, each once, by the path it starts at. */
export function universeReaders(doc: V3Document, name: string): string[] {
  return [...new Set(readerPaths(doc, name).map(owner))];
}

/** Who uses each definition the paths are in, also through another definition, as "<owner> <definition>". */
function definitionUses(doc: V3Document, paths: string[]): string[] {
  const names = new Set(paths.map(owner).flatMap((path) => (path.startsWith("defs.") ? [path.slice(5)] : [])));
  const uses = new Set<string>();
  walk({ ...rulesParts(doc), universe: doc.universe, defs: doc.defs }, "", (node, path) => {
    if (node.type !== "ref" || node.ns !== "def") return;
    for (const name of definitionsRead(doc, node)) if (names.has(name)) uses.add(`${owner(path)} ${name}`);
  });
  return [...uses];
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export type AddedField = {
  /** Where the rule reads the field. */
  path: string;
  name: string;
  /** The reference that was there before. */
  before: V3Expr;
  /** Every place that read the field right after the pick. */
  readers: string[];
  /** Who used the definitions among those places right after the pick. */
  uses: string[];
};

/** Returns a stored field from Universe in the same edit that made the rule at `path` read it; null when it can't be. */
export function returnField(
  doc: V3Document,
  { path, name, before }: Omit<AddedField, "readers" | "uses">
): { doc: V3Document; added: AddedField } | null {
  const query = doc.universe.query;
  if (!query || name in query.fields || Object.keys(query.fields).length >= MAX_UNIVERSE_FIELDS) return null;
  const fields = { ...query.fields, [name]: rowRef(name) };
  const next = { ...doc, universe: { ...doc.universe, query: { ...query, fields } } };
  const readers = readerPaths(next, name);
  return { doc: next, added: { path, name, before, readers, uses: definitionUses(next, [path, ...readers]) } };
}

/** Whether taking the field back out would still only undo the pick. */
export function canUndoAdd(doc: V3Document, added: AddedField): boolean {
  const { path, name } = added;
  if (!same(readAt(doc, path), rowRef(name)) || !same(doc.universe.query?.fields[name], rowRef(name))) return false;
  const owners = new Set(added.readers.map(owner));
  const places = new Set(added.readers);
  const readers = readerPaths(doc, name);
  // Anything that has since come to use a definition the pick changed, or one that reads the field, needs it.
  if (definitionUses(doc, [path, ...readers]).some((use) => !added.uses.includes(use))) return false;
  // In the rule itself every place counts; in another rule only that it already read the field.
  return readers.every((reader) => (owner(reader) === owner(path) ? places.has(reader) : owners.has(owner(reader))));
}

/** Puts both parts of the pick back on the document as it is now; later edits elsewhere stay. */
export function undoAdd(doc: V3Document, added: AddedField): V3Document | null {
  const query = doc.universe.query;
  if (!query || !canUndoAdd(doc, added)) return null;
  const { [added.name]: _taken, ...fields } = query.fields;
  return writeAt({ ...doc, universe: { ...doc.universe, query: { ...query, fields } } }, added.path, added.before);
}

/** Whether the rule still reads what Undo put back, with the field still out of Universe. */
export function isUndone(doc: V3Document, added: AddedField): boolean {
  return same(readAt(doc, added.path), added.before) && !(added.name in (doc.universe.query?.fields ?? {}));
}
