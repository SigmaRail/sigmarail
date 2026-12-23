/**
 * What the rule field picker lists: the fields that fit the place, grouped, and narrowed by a
 * search. Pure, so the order and the matches are tested without the page.
 */

/** What a field holds; a computed column whose type isn't known has none. */
export type FieldFit = "number" | "string" | "bool";

export interface PickableField {
  /** The reference the rule stores, such as `row.sma50d`. */
  id: string;
  /** The exact name, shown only when it helps tell the field apart. */
  name: string;
  /** The served title; for a column the author named, that name. */
  title: string;
  type?: FieldFit;
  meaning?: string;
  /** The author's own column, worked out in Universe. */
  computed?: boolean;
  /** The served title of the stored field a renamed column reads. */
  storedTitle?: string;
  /** A stored field that can't be added: Universe uses its name for a different column. */
  nameTaken?: boolean;
}

export interface FieldGroup {
  id: string;
  title: string;
  fields: PickableField[];
}

/** Why nothing can be added at all. */
export type AddBlock = "full" | "no-screen";

export type FieldCatalog =
  | { status: "loading" }
  | { status: "failed" }
  | {
      status: "ready";
      /** Every field the Universe returns, in its order. */
      universe: PickableField[];
      /** The other values the slot reads: Position, Market and so on, with served titles. */
      others: FieldGroup[];
      /** The stored fields the Universe doesn't return. */
      add: PickableField[];
      addBlock?: AddBlock;
      /** The screen reads past sessions, where a field from another table can change which stocks it returns. */
      looksBack?: boolean;
    };

export type ReadyCatalog = Extract<FieldCatalog, { status: "ready" }>;

export interface ListedField {
  /** Unique in the list: a taken name is in two groups under one reference. */
  key: string;
  field: PickableField;
  /** Its name is exactly what was typed. */
  exact: boolean;
  showName: boolean;
  disabled: boolean;
  adds: boolean;
}

export interface ListedGroup {
  id: string;
  title: string;
  adds: boolean;
  fields: ListedField[];
  /** How many the group holds before the search. */
  total: number;
}

export interface FieldListing {
  groups: ListedGroup[];
  /** Some fields, or with a search some that match it, were left out because the place needs another kind. */
  leftOut: boolean;
}

const normalise = (text: string) =>
  text
    .toLowerCase()
    .replace(/[-_(),.:/]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const titleText = (field: PickableField) => normalise(`${field.title} ${field.storedTitle ?? ""}`);

const everyWordStarts = (words: string[], text: string) => words.every((word) => ` ${text}`.includes(` ${word}`));

/** 0 the exact name, 1 every word starts a word, 2 found inside a word, null no match. */
function matchRank(field: PickableField, words: string[], typed: string): 0 | 1 | 2 | null {
  const text = `${titleText(field)} ${normalise(field.name)}`;
  if (field.name.toLowerCase() === typed) return 0;
  if (everyWordStarts(words, text)) return 1;
  return words.every((word) => text.includes(word)) ? 2 : null;
}

/** The last resort: words found in what the field means. */
function meaningRank(field: PickableField, words: string[]): 1 | null {
  return everyWordStarts(words, `${titleText(field)} ${normalise(field.meaning ?? "")}`) ? 1 : null;
}

const byTitle = (a: PickableField, b: PickableField) => a.title.localeCompare(b.title, "en", { numeric: true });

export function listFields(catalog: ReadyCatalog, query: string, fit?: FieldFit): FieldListing {
  const sources: (FieldGroup & { adds: boolean })[] = [
    { id: "universe", title: "In your Universe", fields: catalog.universe, adds: false },
    ...catalog.others.map((group) => ({ ...group, adds: false })),
    { id: "add", title: "Add to Universe", fields: [...catalog.add].sort(byTitle), adds: true },
  ];
  const fits = (field: PickableField) => !fit || !field.type || field.type === fit;
  const fitting = sources.map((group) => ({ ...group, fields: group.fields.filter(fits) }));

  const titles = new Map<string, number>();
  for (const { title } of fitting.flatMap((group) => group.fields)) titles.set(title, (titles.get(title) ?? 0) + 1);

  const typed = query.trim().toLowerCase();
  const words = normalise(query).split(" ").filter(Boolean);
  const byName = (field: PickableField) => words.length > 0 && !words.every((word) => titleText(field).includes(word));

  const narrow = (rank: (field: PickableField) => number | null, nameShown: (field: PickableField) => boolean) =>
    fitting
      .map(({ id, title, adds, fields }) => ({
        id,
        title,
        adds,
        total: fields.length,
        fields: fields
          .map((field) => ({ field, rank: rank(field) }))
          .filter((match): match is { field: PickableField; rank: number } => match.rank !== null)
          .sort((a, b) => a.rank - b.rank)
          .map(({ field, rank: matched }) => ({
            key: `${id}:${field.id}`,
            field,
            exact: matched === 0,
            adds,
            disabled: adds && (Boolean(catalog.addBlock) || Boolean(field.nameTaken)),
            showName: field.name !== field.title && ((titles.get(field.title) ?? 0) > 1 || nameShown(field)),
          })),
      }))
      .filter((group) => group.fields.length > 0);

  const named = (field: PickableField) => (typed ? matchRank(field, words, typed) : 1);
  const meant = (field: PickableField) => meaningRank(field, words);
  const leftOut = (rank: (field: PickableField) => number | null) =>
    sources.some((group) => group.fields.some((field) => !fits(field) && rank(field) !== null));

  const groups = narrow(named, byName);
  if (groups.length > 0 || words.length === 0) return { groups, leftOut: leftOut(named) };
  return { groups: narrow(meant, () => false), leftOut: leftOut(named) || leftOut(meant) };
}
