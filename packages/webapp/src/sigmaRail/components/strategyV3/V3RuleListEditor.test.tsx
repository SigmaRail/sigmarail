import { readFileSync } from "fs";
import { join } from "path";
import { render, screen } from "@testing-library/react";
import { V3RuleListEditor } from "./V3RuleListEditor";
import { startingSellRule, STARTING_RULE_WORDS } from "./startingRule";
import { blankV3Document, type V3Action, type V3Authoring, type V3Diagnostic, type V3Expr } from "./v3Document";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
// Generated from `sigmarail_spec.authoring_v3` by `tools/editing_fixtures.py`.
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;

const lit = (value: unknown): V3Expr => ({ type: "lit", value });
const INSIGHT: V3Action = { type: "insight", direction: "up", period_days: lit(5), confidence: lit(7), setup: "breakout" };
const FIELD = "alpha.rules[id=a1].then[0]";

/** Alpha's one rule, `a1`, with the given actions and Check's problems. */
function renderRule(diagnostics: V3Diagnostic[], then: V3Action[] = [INSIGHT]) {
  const doc = blankV3Document("Leaders");
  const rules = [{ id: "a1", label: "Breakout", when: lit(true), then }];
  render(
    <V3RuleListEditor
      slot="alpha"
      rules={rules}
      onChange={() => undefined}
      authoring={authoring}
      doc={{ ...doc, alpha: { ...doc.alpha, rules } }}
      diagnostics={diagnostics}
      path="alpha.rules"
    />,
  );
}

/** The one place a message shows, and the action card it is in, if any. */
function shown(message: string) {
  const places = screen.getAllByText(message);
  expect(places).toHaveLength(1);
  return { place: places[0]!, inCard: places[0]!.closest("[data-action-card]") !== null };
}

describe("a Check problem on one field of an action (#1371)", () => {
  it("shows beside an expression field, once", () => {
    const message = "Confidence must be between 0 and 1.";
    renderRule([{ code: "confidence_range", path: `${FIELD}.confidence`, message }]);
    const { place, inCard } = shown(message);
    expect(inCard).toBe(true);
    expect(place).toHaveAttribute("data-diagnostic-path", `${FIELD}.confidence`);
    expect(place.textContent).toBe(message);
  });

  it("shows beside a text field, once", () => {
    const message = "A setup name is at most 40 characters.";
    renderRule([{ code: "schema", path: `${FIELD}.setup`, message }]);
    const { place, inCard } = shown(message);
    expect(inCard).toBe(true);
    expect(place).toHaveAttribute("data-diagnostic-path", `${FIELD}.setup`);
  });

  it("shows beside an expression field that isn't set yet", () => {
    const message = "Weight is needed here.";
    renderRule([{ code: "schema", path: `${FIELD}.weight`, message }]);
    expect(shown(message).inCard).toBe(true);
  });

  it("keeps a choice field's problem beside it, once (guard: passed before)", () => {
    const message = "An insight needs a direction.";
    renderRule([{ code: "schema", path: `${FIELD}.direction`, message }]);
    expect(shown(message).inCard).toBe(true);
  });

  it("shows under the rule when the card doesn't draw the field", () => {
    const message = "An insight has no field named magnitude.";
    renderRule([{ code: "schema", path: `${FIELD}.magnitude`, message }]);
    const { place, inCard } = shown(message);
    expect(inCard).toBe(false);
    expect(place.closest("article")).toHaveAttribute("aria-label", "Rule a1");
  });

  it("shows under the rule when the slot doesn't allow the action, so none of its fields are drawn", () => {
    const message = "Weight must be a number.";
    renderRule([{ code: "schema", path: `${FIELD}.weight`, message }], [{ type: "target_weight", weight: lit(0.1) }]);
    expect(shown(message).inCard).toBe(false);
  });

  it("goes with its own action when a rule has two", () => {
    const message = "Confidence must be between 0 and 1.";
    renderRule([{ code: "confidence_range", path: "alpha.rules[id=a1].then[1].confidence", message }], [INSIGHT, INSIGHT]);
    const cards = [...document.querySelectorAll("[data-action-card]")];
    expect(cards).toHaveLength(2);
    expect(shown(message).place.closest("[data-action-card]")).toBe(cards[1]);
  });
});

describe("the starting sell rule's fixed sentence (#431)", () => {
  const SERVED = "Sells when the position is open and the served sentence says so.";
  /** Portfolio's one rule is the starting rule; the Universe column named rs_rating reads `column`. */
  function renderStartingRule(column: V3Expr | undefined) {
    const doc = blankV3Document("Leaders");
    const rules = [startingSellRule("p1")];
    const fields = { ticker: { type: "ref", ns: "row", field: "ticker" } as V3Expr, ...(column ? { rs_rating: column } : {}) };
    render(
      <V3RuleListEditor
        slot="portfolio"
        rules={rules}
        onChange={() => undefined}
        authoring={authoring}
        doc={{ ...doc, universe: { ...doc.universe, query: { ...doc.universe.query, fields } }, portfolio: { ...doc.portfolio, rules } }}
        diagnostics={[]}
        path="portfolio.rules"
        descriptions={{ "portfolio.rule.p1": SERVED }}
      />,
    );
    return screen.getByTestId("rule-description").textContent;
  }

  it("shows while the Universe column it reads is still RS rating", () => {
    expect(renderStartingRule({ type: "ref", ns: "row", field: "rs_rating" })).toBe(
      "Sell when the stock has left the Universe, or its RS rating is below 70. A day with no RS rating never sells it.",
    );
    expect(STARTING_RULE_WORDS.sentence).toBe(screen.getByTestId("rule-description").textContent);
  });

  it.each([
    ["reads another field", { type: "ref", ns: "row", field: "rsi_14" } as V3Expr],
    ["is a calculation", { type: "mul", left: { type: "ref", ns: "row", field: "rs_rating" }, right: lit(2) } as unknown as V3Expr],
    ["is gone", undefined],
  ])("gives way to the served sentence once that column %s", (_what, column) => {
    expect(renderStartingRule(column)).toBe(SERVED);
    expect(screen.queryByTestId("starting-rule-note")).toBeNull();
  });
});
