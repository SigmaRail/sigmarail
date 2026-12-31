import { readFileSync, readdirSync } from "fs";
import { join } from "path";
import { fireEvent, render as renderBare, screen, waitFor, within, type RenderOptions } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement, ReactNode } from "react";
import { printExpression } from "../../api/expressionText";
import { V3ConflictPanel } from "./V3ConflictPanel";
import { nodeChoiceLabel, V3ExprEditor } from "./V3ExprEditor";
import { V3StrategyEditor } from "./V3StrategyEditor";
import { blankV3Document, documentForEditing, documentForSave, problemCount, type V3Authoring, type V3Document } from "./v3Document";
import { V3DiagnosticList } from "./V3DiagnosticList";
import { draftFromScreen } from "./startingRule";
import { forgetStartingRuleNote } from "./V3RuleListEditor";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const EXAMPLES = join(SPEC, "examples/v3");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;

// Generated from `sigmarail_spec.authoring_v3` by `tools/editing_fixtures.py`.
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const descriptions = read<Record<string, Record<string, string>>>(join(SPEC, "tests/fixtures/editing/describe-rules.json"));
// Spec `describe_expressions`, keyed by the editor's path (issue #152).
const exprDescriptions = read<Record<string, Record<string, string>>>(
  join(SPEC, "tests/fixtures/editing/describe-expressions.json"),
);
const exampleNames = readdirSync(EXAMPLES)
  .filter((f) => f.endsWith(".json") && f !== "manifest.json")
  .map((f) => f.replace(/\.json$/, ""));
const example = (name: string) => read<V3Document>(join(EXAMPLES, `${name}.json`));
/** Universe's condition charts read through React Query (#1143): each render gets its own client. */
function render(ui: ReactElement, options?: RenderOptions) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return renderBare(ui, { wrapper, ...options });
}

const TABS = ["universe", "alpha", "portfolio", "risk", "execution", "settings"];

function renderEditor(doc: V3Document, props: Partial<Parameters<typeof V3StrategyEditor>[0]> = {}) {
  const onChange = jest.fn<void, [V3Document]>();
  const utils = render(
    <V3StrategyEditor
      doc={doc}
      onChange={onChange}
      authoring={authoring}
      diagnostics={[]}
      activeTab="alpha"
      onTabChange={() => undefined}
      {...props}
    />,
  );
  return { ...utils, onChange };
}

// The Expression editor dialog asks the server to print a condition (ADR 0107 rule 7); the
// network is the only thing mocked.
jest.mock("../../api/expressionText", () => ({
  ...jest.requireActual("../../api/expressionText"),
  parseExpression: jest.fn(() => new Promise(() => undefined)),
  printExpression: jest.fn(async () => ({ writable: true, text: 'st.category == "etf"', reason: null })),
}));

const lastChange = (onChange: jest.Mock<void, [V3Document]>) => onChange.mock.calls[onChange.mock.calls.length - 1]![0];

describe("V3StrategyEditor (design section 6.5)", () => {
  it.each(exampleNames)("%s loads into every tab and saves back unchanged", (name) => {
    const doc = example(name);
    const editable = documentForEditing(doc);
    for (const tab of TABS) {
      const { unmount, onChange } = renderEditor(editable, { activeTab: tab });
      expect(onChange).not.toHaveBeenCalled();
      unmount();
    }
    expect(documentForSave(editable)).toEqual(doc);
  });

  it.each([
    [1, "1 problem"],
    [2, "2 problems"],
  ])("with %i problem(s), the folded query and the tab's name say so (#1396)", async (n, words) => {
    const diagnostics = Array.from({ length: n }, (_, i) => ({ code: "x", path: `universe.query.where.items[${i}]`, message: `Problem ${i}` }));
    renderEditor(example("liquid-rs-leaders"), { activeTab: "universe", diagnostics });
    expect(screen.getByRole("tab", { name: `Universe ${words}` })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Query" }));
    expect(within(screen.getByTestId("query-summary")).getByText(/problem/).textContent).toBe(words);
  });

  it("with no problems, neither the folded query nor a tab has a badge (#1396)", async () => {
    renderEditor(example("liquid-rs-leaders"), { activeTab: "universe" });
    await userEvent.click(screen.getByRole("button", { name: "Query" }));
    expect(screen.getByTestId("query-summary").textContent).not.toMatch(/problem/);
    expect(screen.getAllByRole("tab").map((tab) => tab.querySelector("[aria-label]"))).toEqual([null, null, null, null, null, null]);
  });

  it("shows each rule's description", () => {
    renderEditor(example("liquid-rs-leaders"), {
      activeTab: "portfolio",
      ruleDescriptions: Object.fromEntries(
        Object.entries(descriptions["liquid-rs-leaders"]!).filter(([key]) => key.startsWith("portfolio.")),
      ),
    });
    const card = screen.getByRole("article", { name: "Rule p1" });
    // The sentence shows each parameter's value beside its name (#671).
    expect(within(card).getByTestId("rule-description").textContent).toBe(
      descriptions["liquid-rs-leaders"]!["portfolio.rule.p1"]!.replace("parameter exit_rs", "parameter exit_rs (70)"),
    );
  });

  it("labels a definition in a rule's sentence, and its formula can be read there (#671)", async () => {
    renderEditor(example("trend-template-breakout"), {
      activeTab: "risk",
      ruleDescriptions: descriptions["trend-template-breakout"],
      expressionDescriptions: exprDescriptions["trend-template-breakout"],
    });
    const sentence = within(screen.getByRole("article", { name: "Rule r1" })).getByTestId("rule-description");
    expect(sentence.textContent).toBe("when not (Current stop is known): set the stop at Average entry price - definition stop_distance");
    await userEvent.click(within(sentence).getByRole("button", { name: "definition stop_distance" }));
    expect(sentence.textContent).toBe(
      "when not (Current stop is known): set the stop at Average entry price - definition stop_distance (Average entry price × ((Average true range, 14 days, as a percent of close (percent) × parameter stop_atr (2)) / 100))",
    );
    // A rule that reads no definition has none labelled.
    expect(within(screen.getByRole("article", { name: "Rule r2" })).queryByTestId("def-inline")).toBeNull();
  });

  describe("the starting sell rule (#431)", () => {
    const started = () => draftFromScreen("New highs", example("liquid-rs-leaders").universe.query!).doc;
    beforeEach(() => {
      window.localStorage.clear();
      forgetStartingRuleNote();
    });

    it("reads as the agreed sentence, with the note that it is a starting rule, and can be deleted", async () => {
      const { onChange } = renderEditor(started(), {
        activeTab: "portfolio",
        // The served sentence, which the agreed one stands in for.
        ruleDescriptions: { "portfolio.rule.p1": "when Position open and …: sell all of the position" },
      });
      const card = screen.getByRole("article", { name: "Rule p1" });
      expect(within(card).getByTestId("rule-description").textContent).toBe(
        "Sell when the stock has left the Universe, or its RS rating is below 70. A day with no RS rating never sells it.",
      );
      expect(within(card).getByTestId("starting-rule-note").textContent).toBe("This is a starting rule. You can delete it or write your own.");
      await userEvent.click(within(card).getByRole("button", { name: "Delete rule" }));
      expect(lastChange(onChange).portfolio.rules).toEqual([]);
    });

    it("keeps the note behind a question mark once it has been shown in this browser", async () => {
      window.localStorage.setItem("sigmarail.starting-rule-note-shown", "1");
      forgetStartingRuleNote();
      renderEditor(started(), { activeTab: "portfolio" });
      const card = screen.getByRole("article", { name: "Rule p1" });
      expect(within(card).queryByTestId("starting-rule-note")).toBeNull();
      const about = within(card).getByRole("button", { name: "About this starting rule" });
      expect(about).toHaveTextContent("?");
      expect(about).toHaveAttribute("aria-expanded", "false");
      await userEvent.click(about);
      expect(within(card).getByTestId("starting-rule-note").textContent).toBe("This is a starting rule. You can delete it or write your own.");
    });

    it("reads an edited rule by the served sentence, with no note", () => {
      const doc = started();
      doc.portfolio.rules[0]!.then = [{ type: "exit" }, { type: "cooldown", sessions: 5 }] as never;
      renderEditor(doc, { activeTab: "portfolio", ruleDescriptions: { "portfolio.rule.p1": "the served sentence" } });
      const card = screen.getByRole("article", { name: "Rule p1" });
      expect(within(card).getByTestId("rule-description").textContent).toBe("the served sentence");
      expect(within(card).queryByTestId("starting-rule-note")).toBeNull();
      expect(within(card).queryByRole("button", { name: "About this starting rule" })).toBeNull();
    });
  });

  it("shows diagnostics on the rule they name by id", () => {
    renderEditor(example("liquid-rs-leaders"), {
      activeTab: "portfolio",
      diagnostics: [{ code: "schema", path: "portfolio.rules[id=p2].then", message: "needs an action", rule_id: "p2" }],
    });
    expect(within(screen.getByRole("article", { name: "Rule p2" })).getByText(/needs an action/)).toBeTruthy();
    expect(within(screen.getByRole("article", { name: "Rule p1" })).queryByText(/needs an action/)).toBeNull();
  });

  it("edits priority, and drops it at the default", () => {
    const doc = example("liquid-rs-leaders");
    const { onChange } = renderEditor(doc, { activeTab: "portfolio" });
    const card = screen.getByRole("article", { name: "Rule p2" });
    const priority = within(card).getByLabelText("Rule priority") as HTMLInputElement;
    expect(priority.value).toBe("0");
    fireEvent.change(priority, { target: { value: "5" } });
    expect(lastChange(onChange).portfolio.rules[1]!.priority).toBe(5);

    const p1 = within(screen.getByRole("article", { name: "Rule p1" })).getByLabelText("Rule priority");
    expect((p1 as HTMLInputElement).value).toBe("10");
    fireEvent.change(p1, { target: { value: "0" } });
    expect("priority" in lastChange(onChange).portfolio.rules[0]!).toBe(false);
  });

  it("names an insight's setup, with the rule id as the default (ADR 0040)", () => {
    const doc = example("liquid-rs-leaders");
    const { onChange } = renderEditor(doc, { activeTab: "alpha" });
    const rule = doc.alpha.rules[0]!;
    const card = screen.getByRole("article", { name: `Rule ${rule.id}` });
    const setup = within(card).getByLabelText("Setup name") as HTMLInputElement;
    expect(setup.value).toBe("");
    expect(setup.placeholder).toBe(rule.id);
    fireEvent.change(setup, { target: { value: "breakout" } });
    expect(lastChange(onChange).alpha.rules[0]!.then[0]!.setup).toBe("breakout");
  });

  it("offers once scopes from the Spec and clears them with none", () => {
    const doc = example("liquid-rs-leaders");
    const first = renderEditor(doc, { activeTab: "alpha" });
    const once = screen.getByLabelText("Rule once") as HTMLSelectElement;
    expect(Array.from(once.options).map((o) => o.value)).toEqual(["", "symbol", "position", "strategy"]);
    fireEvent.change(once, { target: { value: "position" } });
    const withOnce = lastChange(first.onChange);
    expect(withOnce.alpha.rules[0]!.once).toBe("position");
    first.unmount();

    const second = renderEditor(withOnce, { activeTab: "alpha" });
    expect((screen.getByLabelText("Rule once") as HTMLSelectElement).value).toBe("position");
    fireEvent.change(screen.getByLabelText("Rule once"), { target: { value: "" } });
    expect("once" in lastChange(second.onChange).alpha.rules[0]!).toBe(false);
  });

  it("highlights rules another author changed", () => {
    renderEditor(example("liquid-rs-leaders"), {
      activeTab: "portfolio",
      highlighted: new Set(["portfolio.rule.p2"]),
    });
    expect(screen.getByRole("article", { name: "Rule p2" }).getAttribute("data-changed-elsewhere")).toBe("true");
    expect(screen.getByRole("article", { name: "Rule p1" }).getAttribute("data-changed-elsewhere")).toBeNull();
  });

  it("opens a document saved without a query and starts one", () => {
    const doc = example("spy-buy-and-hold");
    const blank = { ...doc, universe: { ...doc.universe, query: null } };
    const { onChange } = renderEditor(blank, { activeTab: "universe" });
    fireEvent.click(screen.getByRole("button", { name: "Start query" }));
    expect(lastChange(onChange).universe.query?.from).toBe("screener");
  });
});

describe("collapsed expressions (issue #152)", () => {
  const at = (container: HTMLElement, path: string) => container.querySelector(`[data-path="${path}"]`);

  it("shows each condition as its Spec description and opens it in the Expression editor dialog", async () => {
    const name = "etf-momentum-rotation";
    const { container } = renderEditor(example(name), {
      activeTab: "universe",
      expressionDescriptions: exprDescriptions[name],
    });
    // A top-level `all` reads one condition per row, each its part of the sentence (#833, #1091).
    const sentence = (path: string) =>
      container.querySelector(`[data-condition-path="${path}"] [data-testid="query-condition-text"]`)?.textContent;
    // Row fields read by their served plain names (#831).
    expect(sentence("universe.query.where.items[0]")).toBe('Security type (category) equals "etf"');
    expect(sentence("universe.query.where.items[1]")).toBe("Average daily dollar volume, 20 sessions (USD) is at least 50,000,000");
    const edit = screen.getByRole("button", { name: "Edit condition 1" });
    expect(edit.getAttribute("data-path")).toBe("universe.query.where.items[0]:open");
    // No inline form for a Universe condition: it is edited as text in the dialog (ADR 0107 rule 7).
    expect(at(container, "universe.query.where.items[0]")).toBeNull();
    expect(screen.getByTestId("query-keep-text").textContent).toBe("top 20");

    fireEvent.click(edit);
    const dialog = screen.getByRole("dialog", { name: "Edit condition 1" });
    expect(jest.mocked(printExpression)).toHaveBeenLastCalledWith(example(name).universe.query!.where!.items[0], expect.anything());
    await waitFor(() => expect((within(dialog).getByLabelText("Condition") as HTMLTextAreaElement).value).toBe('st.category == "etf"'));
    expect(at(container, "universe.query.where.items[0]")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows a stand-in until the description arrives", () => {
    const { container } = renderEditor(example("spy-buy-and-hold"), { activeTab: "universe" });
    const row = container.querySelector('[data-condition-path="universe.query.where"]');
    expect(row?.querySelector('[data-testid="query-condition-text"]')?.textContent).toBe("Ticker (text) equals SPY"); // in words, never the node type (#1004)
    expect(at(container, "universe.query.fields.ticker:open")).toBeNull(); // ticker is always returned
  });

  it("starts an empty filter from + Condition in the dialog, writing nothing until Save", () => {
    const doc = example("spy-buy-and-hold");
    const blank = { ...doc, universe: { ...doc.universe, query: { ...doc.universe.query!, where: null } } };
    const { container, onChange } = renderEditor(blank, { activeTab: "universe" });
    // An empty filter starts from + Condition (#836); a new condition opens empty as text.
    fireEvent.click(at(container, "universe.query.where.items:add") as HTMLButtonElement);
    const dialog = screen.getByRole("dialog", { name: "New condition" });
    expect((within(dialog).getByLabelText("Condition") as HTMLTextAreaElement).value).toBe("");
    expect((within(dialog).getByRole("button", { name: "Save condition" }) as HTMLButtonElement).disabled).toBe(true);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("remembers what is open across tabs", () => {
    const name = "liquid-rs-leaders";
    const props = { expressionDescriptions: exprDescriptions[name], onTabChange: () => undefined };
    const { container, rerender, onChange } = renderEditor(example(name), { ...props, activeTab: "alpha" });
    fireEvent.click(at(container, "alpha.rules[id=a1].when:open") as HTMLButtonElement);
    const again = (tab: string) =>
      rerender(<V3StrategyEditor doc={example(name)} onChange={onChange} authoring={authoring} diagnostics={[]}
        activeTab={tab} {...props} />);
    again("universe");
    again("alpha");
    expect(at(container, "alpha.rules[id=a1].when")).not.toBeNull();
    expect(at(container, "alpha.rules[id=a1].when:open")).toBeNull();
  });

  it("folds the whole Universe query to one line", () => {
    const name = "liquid-rs-leaders";
    const { container } = renderEditor(example(name), {
      activeTab: "universe",
      expressionDescriptions: exprDescriptions[name],
    });
    const toggle = at(container, "universe.query:toggle") as HTMLButtonElement;
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(toggle);
    expect(at(container, "universe.query.where:open")).toBeNull();
    expect(screen.getByTestId("query-summary").textContent).toBe(
      "where liquid and Relative strength rating (percentile 0-100) is at least 50; " +
        "order by Relative strength rating (percentile 0-100) desc, Ticker (text) asc",
    );
    // The Universe rules below the query stay on screen.
    expect(screen.getByRole("article", { name: "Rule u1" })).toBeTruthy();
  });
});

describe("the node picker's served text (ADR 0088 rule 3, #730)", () => {
  const doc = example("liquid-rs-leaders");
  const node = (type: string) => authoring.nodes.find((n) => n.type === type)!;

  it("lists each node by its title, with the Spec's symbol after it only where that reads differently", () => {
    expect(nodeChoiceLabel(node("gte"))).toBe(node("gte").title);
    expect(nodeChoiceLabel(node("add"))).toBe(`${node("add").title} (${node("add").label})`);
    expect(nodeChoiceLabel(node("lag"))).toBe(node("lag").title);
    // An older server: its word, else the exact name marked (#1004).
    expect(nodeChoiceLabel({ ...node("add"), title: undefined })).toBe(node("add").label);
  });

  it("reads the chosen node's meaning on one line under the picker, with the whole meaning and its example on hover", () => {
    const { container } = render(
      <V3ExprEditor
        value={{ type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 80 } }}
        onChange={() => undefined}
        expect="bool"
        namespaces={["row"]}
        authoring={authoring}
        doc={doc}
      />,
    );
    const caption = screen.getByTestId("node-description");
    expect(caption.textContent).toBe(node("gte").meaning);
    expect(caption.getAttribute("title")).toBe(`${node("gte").meaning}\n${node("gte").example}`);
    expect(caption.className).toContain("truncate");
    const option = [...container.querySelectorAll("option")].find((o) => o.value === "gte")!;
    expect(option.getAttribute("title")).toBe(`${node("gte").meaning}\n${node("gte").example}\nExact name: gte`);
  });
});

describe("V3ConflictPanel (design section 6.3)", () => {
  it("lists each conflict with Keep mine and Take theirs", () => {
    const onResolve = jest.fn();
    const conflict = {
      key: "alpha.rule.a1",
      base: { label: "Base" },
      mine: { label: "Mine" },
      theirs: { label: "Theirs" },
    };
    render(<V3ConflictPanel conflicts={[conflict]} onResolve={onResolve} />);
    expect(screen.getByText("Alpha rule “a1”")).toBeTruthy();
    expect(screen.getByText(/mine: “Mine” · theirs: “Theirs”/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    expect(onResolve).toHaveBeenCalledWith(conflict, "mine");
    fireEvent.click(screen.getByRole("button", { name: "Take theirs" }));
    expect(onResolve).toHaveBeenLastCalledWith(conflict, "theirs");
  });
});

describe("when it trades (ADR 0096, #816)", () => {
  const decide = authoring.schedule.fields.find((f) => f.name === "decide")!;
  const titleOf = (value: string) => decide.value_text!.find((t) => t.value === value)!.title!;

  it("a new strategy trades at the close, with no minutes", () => {
    expect(blankV3Document("x").schedule).toEqual({ decide: "at_close" });
  });

  it("shows each served mode by its served title; minutes only at the open", () => {
    const doc = example("liquid-rs-leaders");
    expect(doc.schedule.decide).toBe("at_close");
    const { onChange } = renderEditor(doc, { activeTab: "settings" });
    const close = screen.getByRole("radio", { name: titleOf("at_close") });
    const open = screen.getByRole("radio", { name: titleOf("before_open") });
    expect(close).toBeChecked();
    expect(screen.queryByLabelText("Minutes before the open")).toBeNull();
    fireEvent.click(open);
    expect(lastChange(onChange).schedule).toEqual({ decide: "before_open", minutes: 30 });
  });

  it("switching to the close drops the minutes, which Check refuses there", () => {
    const doc = example("trend-template-breakout");
    expect(doc.schedule).toMatchObject({ decide: "before_open", minutes: 30 });
    const { onChange } = renderEditor(doc, { activeTab: "settings" });
    expect(screen.getByLabelText("Minutes before the open")).toHaveValue(30);
    fireEvent.click(screen.getByRole("radio", { name: titleOf("at_close") }));
    expect(lastChange(onChange).schedule).toEqual({ decide: "at_close" });
  });
});

describe("the chosen timing's decision timeline beside When it trades (ADR 0101, #946)", () => {
  // The authoring read adds the Spec's timelines (backend authoring_guide); the editing fixture has none.
  const timelines = read<{ timelines: NonNullable<V3Authoring["decision_timeline"]> }>(
    join(SPEC, "src/sigmarail_spec/data/strategy/decision-timeline.json"),
  ).timelines;

  it("shows the timeline for the chosen decide value, and follows a change of timing", () => {
    const doc = example("liquid-rs-leaders");
    const { rerender } = renderEditor(doc, { activeTab: "settings", authoring: { ...authoring, decision_timeline: timelines } });
    expect(screen.getByTestId("decision-timeline")).toHaveTextContent(`Decision timeline: ${timelines.at_close.title}`);
    rerender(
      <V3StrategyEditor
        doc={{ ...doc, schedule: { decide: "before_open", minutes: 30 } }}
        onChange={() => undefined}
        authoring={{ ...authoring, decision_timeline: timelines }}
        diagnostics={[]}
        activeTab="settings"
        onTabChange={() => undefined}
      />,
    );
    expect(screen.getByTestId("decision-timeline")).toHaveTextContent(`Decision timeline: ${timelines.before_open.title}`);
  });

  it("shows none from an older server that serves no timeline", () => {
    renderEditor(example("liquid-rs-leaders"), { activeTab: "settings" });
    expect(screen.queryByTestId("decision-timeline")).toBeNull();
  });
});

describe("a decide value the server doesn't list (ADR 0096)", () => {
  it("shows as stored, mapped to neither mode", () => {
    const doc = { ...example("liquid-rs-leaders"), schedule: { decide: "at_noon" } } as V3Document;
    renderEditor(doc, { activeTab: "settings" });
    expect(screen.getByRole("radio", { name: "at_noon" })).toBeChecked();
    expect(screen.getAllByRole("radio", { checked: true })).toHaveLength(1);
  });
});

describe("an execution order offers only the pairs its schedule places (#839)", () => {
  const orders = authoring.schedule.orders!;
  const optionsOf = (label: string) =>
    Array.from((screen.getByLabelText(label) as HTMLSelectElement).options).map((o) => o.value);
  const sessionsFor = (decide: string, type: string) =>
    orders[decide]!.filter((p) => p.order_type === type).map((p) => p.session).sort();

  it("under Trade at the open, a market order isn't offered the close", () => {
    renderEditor(example("trend-template-breakout"), { activeTab: "execution" });
    expect(optionsOf("When it works").sort()).toEqual(sessionsFor("before_open", "market"));
    expect(optionsOf("When it works")).not.toContain("close");
  });

  it("under Trade at the close, the same order is offered the close", () => {
    renderEditor(example("liquid-rs-leaders"), { activeTab: "execution" });
    expect(optionsOf("When it works").sort()).toEqual(sessionsFor("at_close", "market"));
    expect(optionsOf("When it works")).toContain("close");
  });

  it("a new type takes a session the runtime places for it", () => {
    const { onChange } = renderEditor(example("liquid-rs-leaders"), { activeTab: "execution" });
    fireEvent.change(screen.getByLabelText("Order type"), { target: { value: "limit" } });
    const order = lastChange(onChange).execution.rules[0]!.then[0]!;
    expect(order).toMatchObject({ order_type: "limit", session: sessionsFor("at_close", "limit")[0] });
  });

  it("a stored close under the open shows as stored, with the served message beside it and no path", () => {
    const doc = example("trend-template-breakout");
    doc.execution.rules[0]!.then[0]!.session = "close";
    const path = "execution.rules[id=e1].then[0].session";
    const message = "A market order at the close needs Trade at the close. Choose it in Settings, or pick the open.";
    renderEditor(doc, { activeTab: "execution", diagnostics: [{ path, code: "runtime_order", message }] });
    expect(screen.getByLabelText("When it works")).toHaveValue("close");
    const alert = screen.getByText(message);
    expect(alert.textContent).toBe(message);
    expect(screen.queryByText(path)).toBeNull();
    expect(screen.getAllByText(message)).toHaveLength(1);
  });
});

describe("Check messages read as plain text (#845)", () => {
  it("shows the served message alone, with the document path only as data-diagnostic-path", () => {
    const doc = example("trend-template-breakout");
    const path = "execution.rules[id=e1].then[0]";
    const message = "a limit order needs a limit price";
    renderEditor(doc, { activeTab: "execution", diagnostics: [{ path, code: "order_limit", message }] });
    const item = screen.getByText(message);
    expect(item.textContent).toBe(message);
    expect(item).toHaveAttribute("data-diagnostic-path", path);
    expect(screen.queryByText(path, { exact: false })).toBeNull();
    // A screen reader reads the message, not the path: no title anywhere (#851 review).
    expect(item.querySelector("[title]")).toBeNull();
    expect(item).not.toHaveAttribute("title");
  });

  it("a field's own message keeps its path as data-diagnostic-path too", () => {
    const doc = example("trend-template-breakout");
    doc.execution.rules[0]!.then[0]!.session = "close";
    const path = "execution.rules[id=e1].then[0].session";
    const message = "A market order at the close needs Trade at the close. Choose it in Settings, or pick the open.";
    renderEditor(doc, { activeTab: "execution", diagnostics: [{ path, code: "runtime_order", message }] });
    expect(screen.getByText(message)).toHaveAttribute("data-diagnostic-path", path);
    expect(screen.getByText(message)).not.toHaveAttribute("title");
    // data-path stays unique to the field, which the editor driver locates by it (#851 e2e).
    expect(document.querySelectorAll(`[data-path="${path}"]`)).toHaveLength(1);
  });
});

describe("served field words (#864) and the number box (#863)", () => {
  it("labels allocation fields by title, shows 0.25 as 25% of equity, and choices by title", () => {
    const doc = blankV3Document("Words");
    doc.portfolio.allocation = { ...doc.portfolio.allocation, max_weight: { type: "lit", value: 0.25 } } as typeof doc.portfolio.allocation;
    render(<V3StrategyEditor doc={doc} onChange={jest.fn()} authoring={authoring} diagnostics={[]} activeTab="portfolio" onTabChange={jest.fn()} />);
    expect(screen.getByText("Largest position")).toBeTruthy();
    expect(screen.getByTestId("allocation-hint-max_weight")).toHaveTextContent("= 25% of equity");
    const overflow = screen.getByLabelText("When buys don't fit") as HTMLSelectElement;
    expect(Array.from(overflow.options).map((o) => o.textContent)).toEqual(["Choose…", "Skip", "Scale down"]);
    expect(screen.queryByText("max_weight")).toBeNull();
  });

  it("offers an empty required number as a number box, the expression menu second", () => {
    const onChange = jest.fn();
    render(<V3StrategyEditor doc={blankV3Document("Box")} onChange={onChange} authoring={authoring} diagnostics={[]} activeTab="portfolio" onTabChange={jest.fn()} />);
    const box = screen.getByLabelText("Most positions: number");
    fireEvent.change(box, { target: { value: "10" } });
    fireEvent.blur(box);
    const next = onChange.mock.calls.at(-1)![0] as V3Document;
    expect(next.portfolio.allocation.max_positions).toEqual({ type: "lit", value: 10 });
  });
});

describe("problem groups (#863)", () => {
  const groups = [{ path: "portfolio.allocation", code: "missing_value", title: "Set the five limits" }];
  const missing = ["max_positions", "max_weight", "max_exposure", "cash_buffer", "overflow"].map((f) => ({
    code: "missing_value",
    path: `portfolio.allocation.${f}`,
    message: `Set ${f}`,
  }));
  it("counts the five missing limits as one thing to do", () => {
    expect(problemCount([...missing, { code: "x", path: "alpha", message: "Add a rule" }], groups)).toBe(2);
    expect(problemCount(missing, [])).toBe(5);
  });
  it("lists them under the served title", () => {
    render(<V3DiagnosticList diagnostics={missing} groups={groups} />);
    const group = screen.getByTestId("problem-group");
    expect(group).toHaveTextContent("Set the five limits");
    expect(within(group).getAllByRole("listitem")).toHaveLength(5);
  });
});

describe("served names, never raw identifiers (#1004)", () => {
  const at = (container: HTMLElement, path: string) => container.querySelector(`[data-path="${path}"]`);
  const optionTexts = (select: Element | null) => Array.from(select?.querySelectorAll("option") ?? []).map((o) => o.textContent);

  it("heads each rule action by its served title, with the exact name on hover", () => {
    const { container } = renderEditor(example("trend-template-breakout"), { activeTab: "risk" });
    const head = screen.getAllByText("Sell part of the position")[0]!;
    expect(head).toHaveAttribute("title", "Exact name: exit_fraction");
    expect(screen.getAllByText("Start a cooldown").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Remove Sell part of the position" }).length).toBeGreaterThan(0);
    expect(container.textContent).not.toMatch(/exit_fraction|set_stop|cooldown\b/);
    const add = screen.getAllByRole("combobox", { name: "Add action" })[0]!;
    expect(optionTexts(add)).toContain("Set the stop");
    expect(optionTexts(add)).not.toContain("set_stop");
  });

  it("lists nodes and fields by their served words; two fields with one title read apart", async () => {
    // The structured editor still edits rules, sort and limit; it reads a condition the same way.
    const doc = example("etf-momentum-rotation");
    const { container } = render(
      <V3ExprEditor
        value={doc.universe.query!.where!.items![1]!}
        onChange={() => undefined}
        path="universe.query.where.items[1]"
        expect="bool"
        namespaces={["row", "param", "def"]}
        authoring={authoring}
        doc={documentForEditing(doc)}
      />,
    );
    const nodes = optionTexts(at(container, "universe.query.where.items[1]"));
    expect(nodes).toContain("Is at least");
    expect(nodes).toContain("Value some sessions ago");
    expect(nodes).not.toContain("gte");
    const user = userEvent.setup();
    await user.click(within(at(container, "universe.query.where.items[1].left:field") as HTMLElement).getByRole("button"));
    const search = screen.getByRole("combobox", { name: "Find a field" });
    const listed = () => screen.getAllByRole("option").filter((option) => option.tagName !== "OPTION").map((option) => option.textContent);
    await user.type(search, "relative strength rating");
    expect(listed()).toContain("Relative strength rating (percentile 0-100)");
    await user.clear(search);
    await user.type(search, "close distance from the 50-day moving average (fraction)");
    expect(listed().slice(0, 2).sort()).toEqual([
      "Close distance from the 50-day moving average (fraction)price_vs_sma50d",
      "Close distance from the 50-day moving average (fraction)sma50d_trend",
    ]);
  });
});
