import { readFileSync } from "fs";
import { join } from "path";

import { blankV3Document, type V3Expr, type V3Query } from "./v3Document";
import { draftFromScreen, isStartingSellRule, saysStartingSentence, startingSellRule, STARTING_RULE_WORDS, startsWithDollarVolume } from "./startingRule";

const ROOT = join(__dirname, "../../../../../..");
const json = (path: string) => JSON.parse(readFileSync(join(ROOT, path), "utf-8"));
/** The rule and the column limit the runtime's test reads too (tests/test_v3_starting_sell_rule_runtime.py). */
const SHARED = json("tests/fixtures/starting_sell_rule.json");
const SCREEN_DRAFT = json("tests/fixtures/starting_screen_draft.json");
const AUTHORING = json("packages/sigmarail-spec/tests/fixtures/editing/authoring.json");

const row = (field: string): V3Expr => ({ type: "ref", ns: "row", field });

function screen(fields: Record<string, V3Expr>): V3Query {
  return {
    type: "query",
    version: 3,
    from: "screener",
    fields,
    where: { type: "gte", left: row("close"), right: { type: "lit", value: 10 } },
    order_by: [{ expr: row("close"), direction: "desc" }],
    limit: { type: "lit", value: 50 },
  };
}

describe("the starting sell rule (#431)", () => {
  it("is stored as: position open, RS rating known, and out of the Universe or rated below 70; then sell everything", () => {
    expect(startingSellRule("p1")).toEqual({
      id: "p1",
      label: "Starting sell rule",
      when: {
        type: "all",
        items: [
          { type: "ref", ns: "pos", field: "is_open" },
          { type: "is_known", arg: { type: "ref", ns: "row", field: "rs_rating" } },
          {
            type: "any",
            items: [
              { type: "not", item: { type: "ref", ns: "row", field: "in_universe" } },
              { type: "lt", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 70 } },
            ],
          },
        ],
      },
      then: [{ type: "exit" }],
    });
  });

  it("is known by what it does, whatever its id and label; an edited one is an ordinary rule", () => {
    const rule = startingSellRule("p1");
    expect(isStartingSellRule({ ...rule, id: "p7", label: "Mine" })).toBe(true);
    expect(isStartingSellRule({ ...rule, then: [{ type: "exit" }, { type: "cooldown", sessions: 5 }] })).toBe(false);
    const edited = structuredClone(rule) as typeof rule & { when: { items: { items: { right: { value: number } }[] }[] } };
    edited.when.items[2]!.items[1]!.right.value = 60;
    expect(isStartingSellRule(edited)).toBe(false);
  });

  it("says its fixed sentence only while the Universe column named rs_rating reads RS rating", () => {
    const rule = startingSellRule("p1");
    const ref = (field: string) => ({ type: "ref", ns: "row", field }) as const;
    expect(saysStartingSentence(rule, { ticker: ref("ticker"), rs_rating: ref("rs_rating") })).toBe(true);
    expect(saysStartingSentence(rule, { ticker: ref("ticker"), rs_rating: ref("rsi_14") })).toBe(false);
    expect(saysStartingSentence(rule, { ticker: ref("ticker") })).toBe(false);
    expect(saysStartingSentence({ ...rule, then: [] }, { rs_rating: ref("rs_rating") })).toBe(false);
  });

  it("has the agreed words", () => {
    expect(STARTING_RULE_WORDS).toEqual({
      sentence: "Sell when the stock has left the Universe, or its RS rating is below 70. A day with no RS rating never sells it.",
      note: "This is a starting rule. You can delete it or write your own.",
      added: "RS rating was added to the Universe's columns because the sell rule reads it.",
      cannotAdd:
        "This strategy has no starting sell rule, because its Universe can't add the RS rating the rule reads. Write your own rule that sells.",
      left: "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
      order: "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
    });
  });
});

describe("a draft begun from a screen (#431)", () => {
  it("is named after the screen, keeps its query, and has the starting rule as its only rule", () => {
    const query = screen({ ticker: row("ticker"), rs_rating: row("rs_rating") });
    const start = draftFromScreen("New highs", query);
    expect(start.rule).toBe(true);
    expect(start.rsAdded).toBe(false);
    expect(start.doc.name).toBe("New highs");
    expect(start.doc.universe.query).toEqual(query);
    expect(start.doc.portfolio.rules).toEqual([startingSellRule("p1")]);
    expect(start.doc.universe.rules).toEqual([]);
    expect(start.doc.alpha.rules).toEqual([]);
    expect(start.doc.execution.rules).toEqual([]);
    expect(start.notices).toEqual([
      "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
      "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    ]);
  });

  it("adds RS rating as the last column when it is missing, and changes nothing else in the query", () => {
    const query = screen({ ticker: row("ticker"), close: row("close") });
    const start = draftFromScreen("Cheap", query);
    expect(start.rsAdded).toBe(true);
    expect(Object.keys(start.doc.universe.query!.fields)).toEqual(["ticker", "close", "rs_rating"]);
    expect(start.doc.universe.query).toEqual({ ...query, fields: { ...query.fields, rs_rating: row("rs_rating") } });
    expect(start.doc.portfolio.rules).toEqual([startingSellRule("p1")]);
    expect(start.notices).toEqual([
      "RS rating was added to the Universe's columns because the sell rule reads it.",
      "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
      "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    ]);
    // The screen handed over is not changed.
    expect(Object.keys(query.fields)).toEqual(["ticker", "close"]);
  });

  it("starts without the rule when another column already has the name rs_rating", () => {
    const query = screen({ ticker: row("ticker"), rs_rating: row("rs_rating_1m") });
    const start = draftFromScreen("Renamed", query);
    expect(start.rule).toBe(false);
    expect(start.rsAdded).toBe(false);
    expect(start.doc.universe.query).toEqual(query);
    expect(start.doc.portfolio.rules).toEqual([]);
    expect(start.doc.portfolio.allocation?.order_by).toEqual([]);
    expect(start.notices).toEqual([
      "This strategy has no starting sell rule, because its Universe can't add the RS rating the rule reads. Write your own rule that sells.",
      "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    ]);
  });

  it("starts without the rule when the Universe already has 200 columns, and with it at 199", () => {
    const columns = (n: number) => Object.fromEntries(Array.from({ length: n }, (_, i) => [`c${i}`, row("close")]));
    const full = draftFromScreen("Wide", screen(columns(200)));
    expect(full.rule).toBe(false);
    expect(Object.keys(full.doc.universe.query!.fields)).toHaveLength(200);
    expect(full.doc.portfolio.rules).toEqual([]);
    const room = draftFromScreen("Wide", screen(columns(199)));
    expect(room.rule).toBe(true);
    expect(Object.keys(room.doc.universe.query!.fields)).toHaveLength(200);
  });

  it("builds exactly the rule the runtime's test runs", () => {
    expect(startingSellRule("p1")).toEqual(SHARED.rule);
  });

  it("stops adding the column at the limit the runtime's test checks against the Spec", () => {
    expect(SHARED.max_columns).toBe(200);
    const columns = (n: number) => Object.fromEntries(Array.from({ length: n }, (_, i) => [`c${i}`, row("close")]));
    expect(draftFromScreen("Wide", screen(columns(SHARED.max_columns))).rule).toBe(false);
    expect(draftFromScreen("Wide", screen(columns(SHARED.max_columns - 1))).rule).toBe(true);
  });

  it("calls the field RS rating, the Spec's own word for it where it describes the buying order", () => {
    const order = AUTHORING.allocation.fields.find((field: { name: string }) => field.name === "order_by");
    expect(order.summary).toBe("Who gets the money first when there are more candidates than room, such as RS rating, highest first.");
    expect(AUTHORING.fields.find((field: { name: string }) => field.name === "rs_rating").title).toBe(
      "Relative strength rating (percentile 0-100)",
    );
    const { note, left, ...naming } = STARTING_RULE_WORDS;
    expect(Object.values(naming).filter((text) => !text.includes("RS rating"))).toEqual([]);
    expect(STARTING_RULE_WORDS.order).toContain("RS rating, highest first");
  });

  it("gives a screen that looks back over past sessions the rule like any other", () => {
    const query = { ...screen({ ticker: row("ticker") }), lookback: { sessions: 5 } } as V3Query;
    const start = draftFromScreen("Looks back", query);
    expect(start.rule).toBe(true);
    expect(start.doc.universe.query).toEqual({ ...query, fields: { ticker: row("ticker"), rs_rating: row("rs_rating") } });
  });

  it("sets the buying order to RS rating high to low, then dollar volume when the screen has that column", () => {
    const withAdv = draftFromScreen("A", screen({ ticker: row("ticker"), adv20_dollar: row("adv20_dollar") }));
    expect(withAdv.doc.portfolio.allocation?.order_by).toEqual([
      { expr: row("rs_rating"), direction: "desc" },
      { expr: row("adv20_dollar"), direction: "desc" },
    ]);
    const without = draftFromScreen("B", screen({ ticker: row("ticker") }));
    expect(without.doc.portfolio.allocation?.order_by).toEqual([{ expr: row("rs_rating"), direction: "desc" }]);
    // No column is added for the order: only RS rating, which the rule reads.
    expect(Object.keys(without.doc.universe.query!.fields)).toEqual(["ticker", "rs_rating"]);
  });

  it("says the buying order it gave, naming dollar volume by the title it is handed", () => {
    const titles = new Map([["adv20_dollar", "Average daily dollar volume, 20 sessions (USD)"]]);
    const both = screen({ ticker: row("ticker"), rs_rating: row("rs_rating"), adv20_dollar: row("adv20_dollar") });
    expect(startsWithDollarVolume(both)).toBe(true);
    expect(draftFromScreen("A", both, titles).notices).toEqual([
      "New stocks are bought in order of RS rating, then \"Average daily dollar volume, 20 sessions (USD)\", highest first. You can change this under Candidate order in Portfolio.",
      "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    ]);
    // A column named adv20_dollar that reads something else isn't in the order, so the sentence doesn't name it.
    const renamed = screen({ ticker: row("ticker"), rs_rating: row("rs_rating"), adv20_dollar: row("close") });
    expect(startsWithDollarVolume(renamed)).toBe(false);
    expect(draftFromScreen("B", renamed, titles).notices).toEqual([
      "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
      "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    ]);
  });

  it("says nothing about the order when dollar volume is in it and its title isn't served", () => {
    const both = screen({ ticker: row("ticker"), rs_rating: row("rs_rating"), adv20_dollar: row("adv20_dollar") });
    const start = draftFromScreen("A", both);
    expect(start.doc.portfolio.allocation?.order_by).toHaveLength(2);
    expect(start.notices).toEqual(["Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution)."]);
  });

  it("says nothing about a buying order when the draft was given none", () => {
    const start = draftFromScreen("Renamed", screen({ ticker: row("ticker"), rs_rating: row("rs_rating_1m"), adv20_dollar: row("adv20_dollar") }));
    expect(start.doc.portfolio.allocation?.order_by).toEqual([]);
    expect(startsWithDollarVolume(screen({ ticker: row("ticker"), rs_rating: row("rs_rating_1m"), adv20_dollar: row("adv20_dollar") }))).toBe(false);
    expect(start.notices.join(" ")).not.toContain("New stocks are bought");
    expect(start.notices).toHaveLength(2);
  });

  it("leaves a blank strategy with no rules and no buying order", () => {
    const blank = blankV3Document("Untitled strategy");
    expect([blank.universe.rules, blank.alpha.rules, blank.portfolio.rules, blank.execution.rules]).toEqual([[], [], [], []]);
    expect(blank.portfolio.allocation?.order_by).toEqual([]);
  });
});

it("the draft built from a screen that returns RS rating is the one validation is run on", () => {
  // tests/test_v3_starting_sell_rule_runtime.py reads the same file and checks what Check still asks of it.
  const start = draftFromScreen(SCREEN_DRAFT.screen.name, SCREEN_DRAFT.screen.query);
  expect(start.doc).toEqual(SCREEN_DRAFT.draft);
  expect(start.notices).toEqual([
    "New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio.",
    "Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
  ]);
});
