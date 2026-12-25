/**
 * What one change's rows read, row by row of the three tables agreed on the panel's issue: an
 * added rule's place in the rule order, a rule that can't be described, and an empty strategy
 * name. Each test reads the words a person sees under the change.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrategyChangePanel } from "./StrategyChangePanel";
import type { PanelHost } from "./panelHost";
import { SAMPLE_REQUEST, SAMPLE_RISK_MODE_CHANGE, sampleHost } from "./samples";
import type { Described, EditOperation, TrialChange } from "./trialAnswer";

type Entry = Omit<TrialChange, "operation_indexes">;

/** The panel on a proposal whose operation at each position makes the entry at that position. */
async function show(entries: Entry[], operations: EditOperation[] = entries.map((_, n) => ({ op: "sample", n }))) {
  const host: PanelHost = {
    callTool(_tool, args) {
      const sent = (args.operations as EditOperation[]).map((operation) => operations.findIndex((o) => o.n === operation.n));
      const changes = entries.flatMap((entry, at) => (sent.includes(at) ? [{ ...entry, operation_indexes: [sent.indexOf(at)] }] : []));
      const value = { ok: true, saved: false, name: "Momentum 20", base_hash: "hash-1", after_hash: "hash-2", operations: args.operations, changes };
      return Promise.resolve({ kind: "answer", value });
    },
    tellAssistant: () => undefined,
  };
  render(
    <StrategyChangePanel
      request={{ tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: "hash-1", operations }}
      host={host}
    />,
  );
  await screen.findByText(`${entries.length} of ${entries.length === 1 ? "1 change" : `${entries.length} changes`} ticked`);
}

/** The rows of one change as read: its headline, then each row under it, a label and its value a space apart. */
function rows(item: string): string[] {
  const line = screen.getByTestId(`change-${item}`);
  const body = line.querySelector("[id] ~ div > div, label ~ div > div")!;
  const under = Array.from(body.children)
    .filter((row) => !row.hasAttribute("data-testid"))
    .map((row) => (row.children.length ? Array.from(row.children).map((part) => part.textContent).join(" ") : row.textContent ?? ""));
  return [line.querySelector("label span")!.textContent ?? "", ...under];
}

const ITEM = "alpha.rule.buy-above-average";
const STORED = { id: "buy-above-average", when: "close > avg50", then: "buy" };
const STORED_TEXT = '{"id":"buy-above-average","when":"close > avg50","then":"buy"}';
const OLD = { id: "buy-above-average", when: "close > avg20", then: "buy" };
const OLD_TEXT = '{"id":"buy-above-average","when":"close > avg20","then":"buy"}';
const DESCRIPTION = "Buy when the close is above its 50-day average.";
const OLD_DESCRIPTION = "Buy when the close is above its 20-day average.";
const ORDER = "exit-20, then buy-above-average, then limit-entry";
const NONE = "No description is available for this change.";

const own = (before: string | null, after: string | null): Described => ({ path: ITEM, before, after });
const order = (after: string | null, before: string | null = null): Described => ({ path: "alpha.order", before, after });

const added = (described: Described[], over: Partial<Entry> = {}): Entry => ({
  item: ITEM, change: "added", title: "buy-above-average", unit: null, display: null, before: null, after: STORED, described, ...over,
});
const removed = (described: Described[], over: Partial<Entry> = {}): Entry => ({
  item: ITEM, change: "removed", title: "buy-above-average", unit: null, display: null, before: STORED, after: null, described, ...over,
});
const changed = (described: Described[], over: Partial<Entry> = {}): Entry => ({
  item: ITEM, change: "changed", title: "buy-above-average", unit: null, display: null, before: OLD, after: STORED, described, ...over,
});

describe("an added rule's place in the rule order", () => {
  it("names the rule and gives the order as served, under the headline", async () => {
    await show([added([own(null, DESCRIPTION), order(ORDER)])]);
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`, `“buy-above-average” in the rule order: ${ORDER}`]);
    // The order is no part of the checkbox's name.
    expect(screen.getByRole("checkbox")).toHaveAccessibleName(`Include: Alpha, Added: ${DESCRIPTION}`);
  });

  it("puts the row under the row that says no description is available", async () => {
    await show([added([own(null, null), order(ORDER)])]);
    expect(rows(ITEM)).toEqual([
      "Added: buy-above-average", NONE, `Now: ${STORED_TEXT}`, `“buy-above-average” in the rule order: ${ORDER}`,
    ]);
  });

  it.each([
    ["the slot's only rule, so no order line is served", [own(null, DESCRIPTION)]],
    ["an order line whose after side is null", [own(null, DESCRIPTION), order(null)]],
    ["an order line whose after side is empty", [own(null, DESCRIPTION), order("")]],
    ["an order line whose after side is only spaces", [own(null, DESCRIPTION), order("   ")]],
  ])("shows no row for %s", async (_case, described) => {
    await show([added(described)]);
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`]);
  });

  it("is labelled Rule order: when the entry has no title", async () => {
    await show([added([own(null, DESCRIPTION), order(ORDER)], { title: null })]);
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`, `Rule order: ${ORDER}`]);
  });

  it("shows no row for a removed rule, whatever is served", async () => {
    await show([removed([own(DESCRIPTION, null), order(ORDER, ORDER)])]);
    expect(rows(ITEM)).toEqual([`Removed: ${DESCRIPTION}`]);
  });

  it("shows no row for a changed rule, whatever is served", async () => {
    await show([changed([own(OLD_DESCRIPTION, DESCRIPTION), order(ORDER, ORDER)])]);
    expect(rows(ITEM)).toEqual(["Changed: buy-above-average", `Was: ${OLD_DESCRIPTION}`, `Now: ${DESCRIPTION}`]);
  });

  it("gives each of several added rules the row with its own name and the same list", async () => {
    const second = "alpha.rule.add-on-strength";
    const list = "buy-above-average, then add-on-strength";
    await show([
      added([own(null, DESCRIPTION), order(list)]),
      added([{ path: second, before: null, after: "Buy more at a 20-session high." }, order(list)], { item: second, title: "Add on strength" }),
    ]);
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`, `“buy-above-average” in the rule order: ${list}`]);
    expect(rows(second)).toEqual(["Added: Buy more at a 20-session high.", `“Add on strength” in the rule order: ${list}`]);
  });

  it("keeps the row as last served once the checkbox is unticked", async () => {
    await show([added([own(null, DESCRIPTION), order(ORDER)])]);
    await userEvent.click(screen.getByRole("checkbox"));
    await screen.findByText("0 of 1 change ticked");
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`, `“buy-above-average” in the rule order: ${ORDER}`]);
  });
});

describe("a rule that can't be described", () => {
  it("added, with its description: the headline is the description, and nothing is under it", async () => {
    await show([added([own(null, DESCRIPTION)])]);
    expect(rows(ITEM)).toEqual([`Added: ${DESCRIPTION}`]);
  });

  it.each([
    ["a null description", [own(null, null)]],
    ["a description of only spaces", [own(null, "  ")]],
    ["no line of its own", []],
    ["only the slot's order line", [order("  ")]],
  ])("added, with %s: the headline is the title, over the stored rule", async (_case, described) => {
    await show([added(described)]);
    expect(rows(ITEM)).toEqual(["Added: buy-above-average", NONE, `Now: ${STORED_TEXT}`]);
  });

  it("folds a long stored rule under Show value", async () => {
    const long = { ...STORED, label: "Buy when the close is above its 50-day average and volume is rising" };
    await show([added([own(null, null)], { after: long })]);
    expect(rows(ITEM)).toEqual(["Added: buy-above-average", NONE, "Now: Show value"]);
    await userEvent.click(screen.getByRole("button", { name: "Show value" }));
    expect(rows(ITEM)[2]).toBe(`Now: ${JSON.stringify(long)}`);
  });

  it("removed, with its description: the headline is the description", async () => {
    await show([removed([own(DESCRIPTION, null)])]);
    expect(rows(ITEM)).toEqual([`Removed: ${DESCRIPTION}`]);
  });

  it("removed, without one: the headline is the title, over the stored rule", async () => {
    await show([removed([own(null, null)])]);
    expect(rows(ITEM)).toEqual(["Removed: buy-above-average", NONE, `Was: ${STORED_TEXT}`]);
  });

  it("changed, described on both sides: the title, then the two descriptions", async () => {
    await show([changed([own(OLD_DESCRIPTION, DESCRIPTION)])]);
    expect(rows(ITEM)).toEqual(["Changed: buy-above-average", `Was: ${OLD_DESCRIPTION}`, `Now: ${DESCRIPTION}`]);
  });

  it("changed, described on one side: the other side reads unknown", async () => {
    await show([changed([own(null, DESCRIPTION)])]);
    expect(rows(ITEM)).toEqual(["Changed: buy-above-average", "Was: unknown", `Now: ${DESCRIPTION}`]);
  });

  it("changed, described on neither side: the stored rule on each side, in place of unknown twice", async () => {
    await show([changed([own(null, " ")])]);
    expect(rows(ITEM)).toEqual(["Changed: buy-above-average", NONE, `Was: ${OLD_TEXT}`, `Now: ${STORED_TEXT}`]);
  });

  it("with no title either, the headline names the slot", async () => {
    await show([added([own(null, null)], { title: null })]);
    expect(rows(ITEM)).toEqual(["Added: a part of Alpha", NONE, `Now: ${STORED_TEXT}`]);
  });
});

describe("a strategy name that is empty", () => {
  const name = (before: string, after: string): Entry => ({
    item: "name", change: "changed", title: "Strategy name", unit: null, display: null, before, after, described: [],
  });
  /** The name's change with its checkbox unticked, so the after side is read and not typed in. */
  async function read(before: string, after: string) {
    await show([name(before, after)], [{ op: "set_name", value: after, n: 0 }]);
    await userEvent.click(screen.getByRole("checkbox"));
    await screen.findByText("0 of 1 change ticked");
    return rows("name");
  }

  it("empty before a name", async () => {
    expect(await read("", "Momentum 20")).toEqual(["Changed: Strategy name", "Was: Untitled strategy", "Now: Momentum 20"]);
  });

  it("a name before empty", async () => {
    expect(await read("Momentum 20", "")).toEqual(["Changed: Strategy name", "Was: Momentum 20", "Now: Untitled strategy"]);
  });

  it.each([["", "   "], ["   ", ""]])("empty and only spaces read the same on both sides", async (before, after) => {
    expect(await read(before, after)).toEqual(["Changed: Strategy name", "Was: Untitled strategy", "Now: Untitled strategy"]);
  });

  it.each([["Untitled strategy", ""], ["", "Untitled strategy"]])(
    "the name Untitled strategy and an empty one read the same on both sides",
    async (before, after) => {
      expect(await read(before, after)).toEqual(["Changed: Strategy name", "Was: Untitled strategy", "Now: Untitled strategy"]);
    },
  );

  it("a field for the after side holds the stored value, empty included", async () => {
    await show([name("Momentum 20", "")], [{ op: "set_name", value: "", n: 0 }]);
    expect(rows("name").slice(0, 2)).toEqual(["Changed: Strategy name", "Was: Momentum 20"]);
    expect(screen.getByRole("textbox", { name: "Strategy name, new value" })).toHaveValue("");
  });

  it("an empty name before a field reads Untitled strategy", async () => {
    await show([name("", "Momentum 20")], [{ op: "set_name", value: "Momentum 20", n: 0 }]);
    expect(rows("name").slice(0, 2)).toEqual(["Changed: Strategy name", "Was: Untitled strategy"]);
    expect(screen.getByRole("textbox", { name: "Strategy name, new value" })).toHaveValue("Momentum 20");
  });
});

describe("the sample answers, in the form the trial serves", () => {
  async function sample() {
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={sampleHost()} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
  }

  it("the schedule reads its time, with the minutes where it has them", async () => {
    await sample();
    await userEvent.click(screen.getByRole("checkbox", { name: "Include: Settings, Changed: When it trades" }));
    await screen.findByText("7 of 8 changes ticked");
    expect(rows("schedule")).toEqual([
      "Changed: When it trades", "Was: Trade at the open; Minutes before the open: 30", "Now: Trade at the close",
    ]);
  });

  it("a rule order reads the rules by name", async () => {
    await sample();
    expect(rows("execution.order")).toEqual(["Changed: Rule order", "Was: Market on open, then limit-entry", "Now: limit-entry, then Market on open"]);
  });

  it("each added rule gives the slot's order after every ticked change", async () => {
    await sample();
    const list = "buy-above-average, then add-on-strength";
    expect(rows("alpha.rule.buy-above-average")).toEqual([
      "Added: Buy when the close is above its 50-day average.", `“buy-above-average” in the rule order: ${list}`,
    ]);
    expect(rows("alpha.rule.add-on-strength")).toEqual([
      "Added: Buy more when the close is a 20-session high.", `“add-on-strength” in the rule order: ${list}`,
    ]);
    expect(rows("alpha.rule.exit-20")).toEqual(["Removed: Sell after 20 sessions."]);
  });

  it("the Risk mode reads the served title of each mode", async () => {
    await show([SAMPLE_RISK_MODE_CHANGE]);
    expect(rows("risk.mode")).toEqual(["Changed: Risk mode", "Was: Risk rules", "Now: No Risk rules"]);
  });
});
