/**
 * What a strategy begun from a screen starts with (#431): the screen as its Universe, one
 * Portfolio rule that sells, and a buying order. All of it is in the document, where the person
 * reads, changes or deletes it; none of it is a runtime default. A blank strategy gets none of it.
 */

import { blankV3Document, documentForEditing, type V3Document, type V3Expr, type V3OrderKey, type V3Query, type V3Rule } from "./v3Document";

/** The words agreed for the rule and for what the page says about it. */
export const STARTING_RULE_WORDS = {
  sentence: "Sell when the stock has left the Universe, or its RS rating is below 70. A day with no RS rating never sells it.",
  note: "This is a starting rule. You can delete it or write your own.",
  added: "RS rating was added to the Universe's columns because the sell rule reads it.",
  cannotAdd:
    "This strategy has no starting sell rule, because its Universe can't add the RS rating the rule reads. Write your own rule that sells.",
  left: "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
  order: "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
};

/** The same, when dollar volume is the order's second key: it is named by its served title, never by a word kept here. */
const orderThen = (title: string) =>
  `New stocks are bought in order of RS rating, then “${title}”, highest first. You can change this under Candidate order in Portfolio.`;

/** The most columns a query may return (Spec `Query.fields`). */
const MAX_COLUMNS = 200;
const RS = "rs_rating";
const DOLLAR_VOLUME = "adv20_dollar";

const row = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const reads = (expr: V3Expr | undefined, field: string) =>
  Boolean(expr && expr.type === "ref" && expr.ns === "row" && expr.field === field);

/**
 * `pos.is_open and is_known(row.rs_rating) and (not row.in_universe or row.rs_rating < 70)`, then
 * sell the whole position. A day with no RS rating fails `is_known`, so it never sells.
 */
export function startingSellRule(id: string): V3Rule {
  return {
    id,
    label: "Starting sell rule",
    when: {
      type: "all",
      items: [
        { type: "ref", ns: "pos", field: "is_open" },
        { type: "is_known", arg: row(RS) },
        {
          type: "any",
          items: [
            { type: "not", item: row("in_universe") },
            { type: "lt", left: row(RS), right: { type: "lit", value: 70 } },
          ],
        },
      ],
    },
    then: [{ type: "exit" }],
  };
}

const SHAPE = JSON.stringify([startingSellRule("").when, startingSellRule("").then]);

/** True while the rule still does exactly what the starting rule does; its id and label are the person's. */
export function isStartingSellRule(rule: Pick<V3Rule, "when" | "then">): boolean {
  return JSON.stringify([rule.when, rule.then]) === SHAPE;
}

/**
 * Whether the rule is shown in the starting rule's fixed sentence: it still does what the starting
 * rule does, and the Universe column it reads by name is still RS rating. Once that column reads
 * anything else, the fixed sentence would name the wrong thing, so the served sentence shows.
 */
export function saysStartingSentence(rule: Pick<V3Rule, "when" | "then">, universeFields: Record<string, V3Expr>): boolean {
  return isStartingSellRule(rule) && reads(universeFields[RS], RS);
}

/** Whether a draft begun from this screen is given dollar volume as its buying order's second key. */
export function startsWithDollarVolume(query: V3Query): boolean {
  const named = query.fields[RS];
  const rule = reads(named, RS) || (named === undefined && Object.keys(query.fields).length < MAX_COLUMNS);
  return rule && reads(query.fields[DOLLAR_VOLUME], DOLLAR_VOLUME);
}

export type ScreenStart = {
  doc: V3Document;
  /** Whether the draft has the starting sell rule. */
  rule: boolean;
  /** Whether RS rating was added to the Universe's columns for it. */
  rsAdded: boolean;
  /** What the page says about the start, in order. */
  notices: string[];
};

/**
 * A new draft named after the screen, with the screen's query as its Universe. The rule reads the
 * column named `rs_rating`: it is added when missing, and when it can't be (the name is taken by a
 * column that reads something else, or the query is full) the draft starts without the rule.
 * The screen's filters, order and limit are never changed.
 *
 * `rowTitles` is each row field's served title (`rowFieldTitles`). The notice names dollar volume
 * by it; with dollar volume in the order and no served title, the notice has no sentence on the order.
 */
export function draftFromScreen(name: string, query: V3Query, rowTitles: Map<string, string> = new Map()): ScreenStart {
  const fresh = blankV3Document(name);
  const named = query.fields[RS];
  const canAdd = named === undefined && Object.keys(query.fields).length < MAX_COLUMNS;
  const rule = reads(named, RS) || canAdd;
  if (!rule) {
    return {
      doc: documentForEditing({ ...fresh, universe: { ...fresh.universe, query } }),
      rule: false,
      rsAdded: false,
      notices: [STARTING_RULE_WORDS.cannotAdd, STARTING_RULE_WORDS.left],
    };
  }
  const rsAdded = named === undefined;
  const universeQuery = rsAdded ? { ...query, fields: { ...query.fields, [RS]: row(RS) } } : query;
  // The buying order (owner, 2026-12-22): RS rating high to low, then dollar volume high to low.
  // Dollar volume is used only when the screen already returns it: no column is added for it.
  const order: V3OrderKey[] = [{ expr: row(RS), direction: "desc" }];
  const thenDollarVolume = startsWithDollarVolume(query);
  if (thenDollarVolume) order.push({ expr: row(DOLLAR_VOLUME), direction: "desc" });
  const title = rowTitles.get(DOLLAR_VOLUME);
  const said = !thenDollarVolume ? STARTING_RULE_WORDS.order : title ? orderThen(title) : null;
  return {
    doc: documentForEditing({
      ...fresh,
      universe: { ...fresh.universe, query: universeQuery },
      portfolio: {
        ...fresh.portfolio,
        rules: [startingSellRule("p1")],
        allocation: { ...fresh.portfolio.allocation, order_by: order },
      },
    }),
    rule: true,
    rsAdded,
    notices: [...(rsAdded ? [STARTING_RULE_WORDS.added] : []), ...(said ? [said] : []), STARTING_RULE_WORDS.left],
  };
}
