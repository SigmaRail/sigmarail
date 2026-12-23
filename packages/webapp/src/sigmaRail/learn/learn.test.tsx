import { fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "fs";
import { join } from "path";
import { useState } from "react";
import { Learnable } from "./Learnable";
import { LearnProvider, useLearn } from "./LearnProvider";
import { LearnSurface } from "./LearnSurface";
import { LearnButton } from "./LearnButton";
import { findTopic, learnContentFromSpec, mergeLearnContent, specTeachingFromAuthoring, type SpecTeaching } from "./specContent";
import { exampleWalkTour, exampleWalkTours, toursWithText } from "./tours";
import type { LearnTour } from "./types";
import type { V3Authoring } from "../components/strategyV3/v3Document";

// Test-only text in the Spec's shapes (ADR 0081–0083); not product copy.
const SPEC: SpecTeaching = {
  slots: [{ slot: "risk", title: "Risk", question: "Q-risk", fixed: [{ id: "f1", text: "F-risk", records: ["0081"] }] }],
  glossary: [
    { id: "priority", term: "Priority", definition: "D-priority", records: ["0006"], see_also: ["once"], example: "E-priority" },
    { id: "once", term: "Once", definition: "D-once", records: ["0012"] },
    { id: "rule", term: "Rule", definition: "D-rule", records: [] },
  ],
  fields: [{ ns: "pos", name: "r", title: "Return in R", unit: "ratio", meaning: "M-r", records: ["0012"] }],
};
const CONTENT = learnContentFromSpec(SPEC);

const TOUR: LearnTour = {
  id: "walk",
  steps: [
    { route: "a", target: "slot:risk", topic: "slot:risk" },
    { route: "b", target: "rule:r0.priority", topic: "glossary:priority" },
    { route: "b", target: "glossary:once", topic: "glossary:once" },
  ],
};

class MemoryStore {
  data = new Map<string, string>();
  getItem = (k: string) => this.data.get(k) ?? null;
  setItem = (k: string, v: string) => void this.data.set(k, v);
  removeItem = (k: string) => void this.data.delete(k);
}

function Page({ route }: { route: string }) {
  const [clicks, setClicks] = useState(0);
  return route === "a" ? (
    <Learnable topic="slot:risk" value="5 rules">
      <button type="button" onClick={() => setClicks((n) => n + 1)}>
        Risk tab {clicks}
      </button>
    </Learnable>
  ) : (
    <Learnable topic="glossary:rule" id="rule:r0">
      <article aria-label="Rule r0">
        <Learnable topic="glossary:priority" id="rule:r0.priority" value="40">
          <label>
            priority <input aria-label="Rule priority" defaultValue="40" />
          </label>
        </Learnable>
        <Learnable topic="glossary:once" value="none">
          <span>once</span>
        </Learnable>
        <Learnable topic="glossary:test" id="rule:r0.when[0]">
          <span>unserved check</span>
        </Learnable>
      </article>
    </Learnable>
  );
}

function Harness({ store, user = "u1", initialEnabled }: { store: MemoryStore; user?: string; initialEnabled?: boolean }) {
  const [route, setRoute] = useState("a");
  return (
    <LearnProvider content={CONTENT} tours={[TOUR]} userId={user} route={route} navigate={setRoute} storage={store} initialEnabled={initialEnabled}>
      <LearnButton />
      <LearnSurface>
        <Page route={route} />
      </LearnSurface>
      <RouteProbe route={route} />
    </LearnProvider>
  );
}

function RouteProbe({ route }: { route: string }) {
  const learn = useLearn();
  return <output data-testid="probe">{`${route}|${learn?.entry?.topic ?? ""}|${learn?.entry?.value ?? ""}`}</output>;
}

const learnButton = () => screen.getByRole("button", { name: "Learn" });
const closeLearn = () => fireEvent.click(within(sidecar()!).getByRole("button", { name: "Close Learn" }));
/** Opens Learn and starts the tour from the intro. */
const takeTour = () => {
  if (learnButton().getAttribute("aria-expanded") !== "true") fireEvent.click(learnButton());
  fireEvent.click(screen.getByRole("button", { name: "Take the tour" }));
};
const sidecar = () => screen.queryByTestId("learn-sidecar");

describe("Spec content (ADR 0081–0083 shapes)", () => {
  it("builds slot, glossary and field topics with records and related links", () => {
    expect(CONTENT.topics["slot:risk"]).toMatchObject({ title: "Risk", line: "Q-risk", records: ["0081"] });
    expect(CONTENT.topics["slot:risk"]!.fixed).toEqual([{ id: "f1", text: "F-risk", records: ["0081"] }]);
    expect(CONTENT.topics["glossary:priority"]).toMatchObject({ definition: "D-priority", example: "E-priority", related: ["glossary:once"] });
    expect(CONTENT.topics["field:pos.r"]).toMatchObject({ title: "Return in R", definition: "M-r", line: "Unit: ratio" });
  });

  it("reads the field and action text the authoring payload serves today, and later content wins", () => {
    const authoring = {
      fields: [{ ns: "pos", name: "r", type: "number", basis: "none", description: "served meaning" }],
      actions: [{ type: "set_stop", fields: [], terminal: false, doc: "served doc" }],
    } as unknown as V3Authoring;
    const served = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(served.topics["field:pos.r"]!.definition).toBe("served meaning");
    expect(served.topics["action:set_stop"]!.definition).toBe("served doc");
    expect(mergeLearnContent(served, CONTENT).topics["field:pos.r"]!.title).toBe("Return in R");
  });

  it("reads the titles, units and meanings authoring serves (ADR 0082)", () => {
    const authoring = {
      namespaces: [{ ns: "pos", title: "Position", meaning: "M-pos" }],
      fields: [{ ns: "pos", name: "stop", type: "number", basis: "raw", description: "old", title: "Stop", unit: "price", meaning: "M-stop" }],
      actions: [
        {
          type: "set_stop",
          terminal: false,
          doc: "old doc",
          title: "Set the stop",
          meaning: "M-set_stop",
          fields: [{ name: "price", required: true, kind: "expr", title: "Stop price", unit: "price", meaning: "M-price" }],
        },
      ],
    } as unknown as V3Authoring;
    const { topics } = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(topics["namespace:pos"]).toMatchObject({ title: "Position", definition: "M-pos" });
    expect(topics["field:pos.stop"]).toMatchObject({ title: "Stop", line: "Unit: price", definition: "M-stop" });
    expect(topics["action:set_stop"]).toMatchObject({ title: "Set the stop", definition: "M-set_stop" });
    expect(topics["action:set_stop.price"]).toMatchObject({ title: "Stop price", definition: "M-price", related: ["action:set_stop"] });
  });

  it("makes a topic for each served Risk mode", () => {
    const spec = specTeachingFromAuthoring({
      fields: [],
      actions: [],
      allocation: { fields: [] },
      schedule: { fields: [] },
      param: { fields: [] },
      risk_modes: ["none", "rules"],
      risk_mode_text: { none: { title: "No Risk rules", meaning: "M-none" }, rules: { title: "Risk rules", meaning: "M-rules" } },
    } as unknown as V3Authoring);
    const { topics } = learnContentFromSpec(spec);
    expect(topics["model:risk_mode.none"]).toMatchObject({ title: "No Risk rules", definition: "M-none" });
    expect(topics["model:risk_mode.rules"]).toMatchObject({ title: "Risk rules" });
  });

  it("links a field or action back to each glossary entry that names it", () => {
    const { topics } = learnContentFromSpec({
      actions: [{ type: "target_quantity", title: "Target a share count", meaning: "M" }],
      fields: [{ ns: "acct", name: "equity", meaning: "E" }],
      glossary: [{ id: "position_sizing", term: "Position sizing", definition: "D", records: [], fields: ["target_quantity", "acct.equity", "row.missing"] }],
    });
    expect(topics["action:target_quantity"]!.related).toEqual(["glossary:position_sizing"]);
    expect(topics["field:acct.equity"]!.related).toEqual(["glossary:position_sizing"]);
  });

  it("makes a group field's topic from its suffix's text, reading {by} as the group field (P-2)", () => {
    const authoring = {
      fields: [],
      actions: [],
      group_fields: {
        ns: "grp",
        suffixes: ["positions", "weight"],
        suffix_text: {
          positions: { title: "Holdings in the group ({by})", unit: "count", meaning: "How many in this symbol's {by} group." },
          weight: { title: "Group weight ({by})", unit: "fraction", meaning: "W-{by}" },
        },
      },
    } as unknown as V3Authoring;
    const content = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(findTopic(content, "field:grp.sector_positions")).toMatchObject({
      title: "Holdings in the group (sector)",
      line: "Unit: count",
      definition: "How many in this symbol's sector group.",
    });
    expect(findTopic(content, "field:grp.industry_group_weight")).toMatchObject({ title: "Group weight (industry_group)", definition: "W-industry_group" });
    expect(findTopic(content, "field:grp.positions")).toBeUndefined();
    expect(findTopic(content, "field:pos.weight")).toBeUndefined();
  });

  it("reads the served model field text: allocation, schedule, param and rule", () => {
    const authoring = {
      fields: [],
      actions: [],
      allocation: {
        fields: [
          { name: "max_positions", required: true, kind: "expr", title: "Most positions", unit: "count", meaning: "M-max" },
          { name: "overflow", required: true, kind: "enum", title: "Overflow", unit: "text", meaning: "M-over" },
          { name: "bare", required: false, kind: "expr" },
        ],
      },
      schedule: { fields: [{ name: "minutes", required: true, kind: "expr", title: "Minutes", meaning: "M-min" }] },
      param: { fields: [] },
    } as unknown as V3Authoring;
    const { topics } = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(topics["model:allocation.max_positions"]).toMatchObject({ title: "Most positions", line: "Unit: count", definition: "M-max" });
    expect(topics["model:schedule.minutes"]).toMatchObject({ title: "Minutes", definition: "M-min" });
  });

  it("gives each served decide value a topic of its own (ADR 0096, #816)", () => {
    const authoring = JSON.parse(
      readFileSync(join(__dirname, "../../../../sigmarail-spec/tests/fixtures/editing/authoring.json"), "utf-8"),
    ) as V3Authoring;
    const decide = authoring.schedule.fields.find((f) => f.name === "decide")!;
    const { topics } = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    for (const text of decide.value_text!) {
      expect(topics[`model:schedule_decide.${text.value}`]).toMatchObject({ title: text.title, definition: text.meaning });
    }
    expect(topics["model:allocation.overflow"]!.line).toBeUndefined();
    expect(topics["model:allocation.bare"]).toBeUndefined();
  });

  it("makes a node topic from served node text, linked to the other members of its group (ADR 0088, #730)", () => {
    const authoring = {
      fields: [],
      actions: [],
      nodes: [
        { type: "gt", returns: "bool", fields: [], label: "is above", title: "T-gt", meaning: "M-gt", example: "E-gt", group: "compare" },
        { type: "gte", returns: "bool", fields: [], title: "T-gte", meaning: "M-gte", group: "compare" },
        { type: "all", returns: "bool", fields: [], title: "T-all", meaning: "M-all", group: "combine" },
        { type: "lt", returns: "bool", fields: [], title: "T-lt", meaning: "M-lt", group: "compare" },
        { type: "abs", returns: "number", fields: [] },
      ],
      node_groups: [
        { id: "compare", title: "G-compare", meaning: "GM-compare" },
        { id: "combine", title: "G-combine", meaning: "GM-combine" },
      ],
    } as unknown as V3Authoring;
    const { topics } = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(topics["node:gt"]).toEqual({
      id: "node:gt",
      title: "T-gt",
      definition: "M-gt",
      example: "E-gt",
      group: { title: "G-compare", meaning: "GM-compare" },
      records: [],
      related: ["node:gte", "node:lt"],
    });
    expect(topics["node:all"]!.related).toEqual([]);
    // A node an older server sends no text for has a topic with nothing to show, so it is no target.
    expect(topics["node:abs"]).toMatchObject({ title: "abs", related: [] });
    expect(topics["node:abs"]!.definition).toBeUndefined();
  });

  it("lists a node's siblings under its group's title and meaning in the sidecar (#730)", () => {
    const content = learnContentFromSpec({
      nodes: [
        { type: "gt", title: "T-gt", meaning: "M-gt", group: "compare" },
        { type: "lt", title: "T-lt", meaning: "M-lt", group: "compare" },
      ],
      nodeGroups: [{ id: "compare", title: "G-compare", meaning: "GM-compare" }],
    });
    render(
      <LearnProvider content={content} storage={null} initialEnabled>
        <LearnSurface>
          <Learnable topic="node:gt">
            <button type="button">picker</button>
          </Learnable>
        </LearnSurface>
      </LearnProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "picker" }));
    const panel = within(sidecar()!);
    expect(panel.getByRole("heading", { name: "T-gt" })).toBeTruthy();
    const group = panel.getByRole("region", { name: "G-compare" });
    expect(within(group).getByTestId("learn-group").textContent).toBe("GM-compare");
    fireEvent.click(within(group).getByRole("button", { name: "T-lt" }));
    expect(within(sidecar()!).getByRole("heading", { name: "T-lt" })).toBeTruthy();
    expect(within(sidecar()!).queryByRole("region", { name: "Related" })).toBeNull();
  });

  it("reads each slot's question and fixed behaviours from authoring, and makes no topic for a slot it serves none for (ADR 0081)", () => {
    const authoring = {
      slots: [
        { slot: "risk", question: "Q-risk", fixed: [{ id: "f1", text: "T-f1", records: ["0013"] }, { id: "f2", text: "T-f2", records: ["0081", "0013"] }] },
        { slot: "alpha" },
      ],
      fields: [],
      actions: [],
    } as unknown as V3Authoring;
    const { topics } = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    expect(topics["slot:risk"]).toMatchObject({
      title: "Risk",
      line: "Q-risk",
      fixed: [{ id: "f1", text: "T-f1", records: ["0013"] }, { id: "f2", text: "T-f2", records: ["0081", "0013"] }],
      records: ["0013", "0081"],
    });
    expect(topics["slot:alpha"]).toBeUndefined();
  });
});

describe("LearnProvider", () => {
  it("starts off; the Learn button opens the sidecar, the ✕ closes it, and the setting is kept per user", () => {
    const store = new MemoryStore();
    const { unmount } = render(<Harness store={store} />);
    expect(learnButton().getAttribute("aria-expanded")).toBe("false");
    expect(sidecar()).toBeNull();
    fireEvent.click(learnButton());
    expect(learnButton().getAttribute("aria-expanded")).toBe("true");
    expect(sidecar()).not.toBeNull();
    // Pressing it again keeps Learn on; only the ✕ turns it off.
    fireEvent.click(learnButton());
    expect(learnButton().getAttribute("aria-expanded")).toBe("true");
    unmount();

    const again = render(<Harness store={store} />);
    expect(learnButton().getAttribute("aria-expanded")).toBe("true");
    expect(store.getItem("sr-learn:u1:on")).toBe("on");
    expect(store.getItem("sr-learn:u2:on")).toBeNull();
    closeLearn();
    expect(sidecar()).toBeNull();
    expect(learnButton().getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(learnButton());
    expect(store.getItem("sr-learn:u1:on")).toBe("off");
    again.unmount();
  });

  it("shows the intro the first time, and after that behind the header's ?", () => {
    const store = new MemoryStore();
    const { unmount } = render(<Harness store={store} />);
    fireEvent.click(learnButton());
    const panel = () => within(sidecar()!);
    expect(panel().getByTestId("learn-intro").textContent).toContain("press F1");
    expect(panel().queryByRole("button", { name: "How Learn works" })).toBeNull();
    expect(store.getItem("sr-learn:u1:intro")).toBe("seen");
    // A topic replaces the intro, and the ? keeps it one hover away.
    fireEvent.click(screen.getByRole("button", { name: /Risk tab/ }));
    expect(panel().getByRole("heading", { name: "Risk" })).toBeTruthy();
    const help = panel().getByRole("button", { name: "How Learn works" });
    expect(document.getElementById(help.getAttribute("aria-describedby")!)!.textContent).toContain("press F1");
    unmount();
    // Opened again with no topic: one line and the ?, not the intro.
    const again = render(<Harness store={store} />);
    expect(within(sidecar()!).queryByTestId("learn-intro")).not.toBeNull(); // only inside the ? tooltip
    expect(within(sidecar()!).getByTestId("learn-empty")).toBeTruthy();
    expect(within(sidecar()!).getByRole("button", { name: "How Learn works" })).toBeTruthy();
    expect(within(sidecar()!).getAllByTestId("learn-intro")).toHaveLength(1);
    again.unmount();
    // No instructions anywhere on the page itself.
    render(<Harness store={new MemoryStore()} />);
    expect(screen.queryByText(/F1/)).toBeNull();
  });

  it("keeps Back and Forward history of opened topics", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    fireEvent.click(screen.getByRole("button", { name: /Risk tab/ }));
    const panel = () => within(sidecar()!);
    expect(panel().getByRole("heading", { name: "Risk" })).toBeTruthy();
    fireEvent.click(panel().getByRole("button", { name: /Forward/ }));
    expect(panel().getByRole("button", { name: /Back to/ })).toHaveProperty("disabled", true);
  });
});

describe("Learnable targets", () => {
  it("outside Learn mode, a click does what the control does and opens nothing", () => {
    render(<Harness store={new MemoryStore()} />);
    fireEvent.click(screen.getByRole("button", { name: /Risk tab 0/ }));
    expect(screen.getByRole("button", { name: /Risk tab 1/ })).toBeTruthy();
    expect(sidecar()).toBeNull();
    expect(screen.getByRole("button", { name: /Risk tab/ }).getAttribute("data-learn")).toBe("slot:risk");
  });

  it("in Learn mode, a click opens the topic in the sidecar and doesn't run the control", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    fireEvent.click(screen.getByRole("button", { name: /Risk tab 0/ }));
    expect(screen.getByRole("button", { name: /Risk tab 0/ })).toBeTruthy();
    const panel = within(sidecar()!);
    expect(panel.getByRole("heading", { name: "Risk" })).toBeTruthy();
    expect(panel.getByTestId("learn-line").textContent).toBe("Q-risk");
    expect(panel.getByTestId("learn-value").textContent).toContain("5 rules");
    expect(panel.getByText("F-risk")).toBeTruthy();
    expect(panel.getByTestId("learn-source").textContent).toContain("ADR 0081");
  });

  it("in Learn mode, page controls only read, menus don't open, and navigation still works (#712)", () => {
    const save = jest.fn();
    const menu = jest.fn();
    const nav = jest.fn();
    render(
      <LearnProvider content={CONTENT} storage={new MemoryStore()} initialEnabled>
        <LearnSurface>
          <header data-learn-pass="">
            <LearnButton />
            <button type="button" onClick={nav}>
              Go back
            </button>
          </header>
          <button type="button" onClick={save}>
            Save
          </button>
          <button type="button" aria-haspopup="menu" onPointerDown={menu} onKeyDown={(e) => e.key === "Enter" && menu()}>
            More actions
          </button>
          <input type="checkbox" aria-label="Only runs with orders" />
        </LearnSurface>
      </LearnProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(save).not.toHaveBeenCalled();
    // It says why, rather than silently doing nothing.
    expect(screen.getByRole("status").textContent).toBe("Learn is on, so “Save” is paused. Close Learn (✕ or Esc) to use it.");
    const more = screen.getByRole("button", { name: "More actions" });
    fireEvent.pointerDown(more);
    fireEvent.keyDown(more, { key: "Enter" });
    expect(menu).not.toHaveBeenCalled();
    const box = screen.getByRole("checkbox", { name: "Only runs with orders" }) as HTMLInputElement;
    fireEvent.click(box);
    expect(box.checked).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    expect(nav).toHaveBeenCalledTimes(1);
  });

  it("shows the intro only once a visit, and the sidecar always has its heading (#712)", () => {
    render(<Harness store={new MemoryStore()} />);
    fireEvent.click(learnButton());
    expect(within(sidecar()!).getByRole("region", { name: "How Learn works" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take the tour" }));
    const heading = () => document.getElementById(sidecar()!.getAttribute("aria-labelledby")!);
    expect(heading()).not.toBeNull();
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Skip tour" }));
    // With the tour ended, the intro doesn't come back in this visit.
    expect(within(sidecar()!).queryByRole("region", { name: "How Learn works" })).toBeNull();
    expect(heading()).not.toBeNull();
  });

  it("closes with Escape while focus is still on the Learn button (#687 review)", () => {
    render(<Harness store={new MemoryStore()} />);
    learnButton().focus();
    fireEvent.click(learnButton());
    expect(sidecar()).not.toBeNull();
    expect(document.activeElement).toBe(learnButton());
    fireEvent.keyDown(learnButton(), { key: "Escape" });
    expect(sidecar()).toBeNull();
    expect(learnButton().getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(learnButton());
    // With Learn off, Escape on the button does nothing.
    fireEvent.keyDown(learnButton(), { key: "Escape" });
    expect(sidecar()).toBeNull();
  });

  it("closes with Escape right after load, when nothing has focus (#688 review)", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    expect(sidecar()).not.toBeNull();
    (document.activeElement as HTMLElement | null)?.blur();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(sidecar()).toBeNull();
  });

  it("closes with Escape from anywhere on the page, and ends a running tour", () => {
    render(<Harness store={new MemoryStore()} />);
    takeTour();
    expect(within(sidecar()!).getByText(/Tour · step 1 of/)).toBeTruthy();
    // Whichever page the step shows, focus a control on it.
    const control = screen.queryByRole("textbox", { name: "Rule priority" }) ?? screen.getByRole("button", { name: /Risk tab/ });
    control.focus();
    fireEvent.keyDown(control, { key: "Escape" });
    expect(sidecar()).toBeNull();
    fireEvent.click(learnButton());
    expect(within(sidecar()!).queryByText(/Tour · step/)).toBeNull();
  });

  it("opens the innermost target, follows related links, and closes with Escape", () => {
    const store = new MemoryStore();
    render(<Harness store={store} initialEnabled />);
    takeTour();
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Next" }));
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Skip tour" }));
    fireEvent.click(screen.getByRole("textbox", { name: "Rule priority" }));
    const panel = within(sidecar()!);
    expect(panel.getByRole("heading", { name: "Priority" })).toBeTruthy();
    expect(panel.getByTestId("learn-value").textContent).toContain("40");
    expect(panel.getByTestId("learn-example").textContent).toBe("E-priority");
    fireEvent.click(panel.getByRole("button", { name: "Once" }));
    expect(within(sidecar()!).getByRole("heading", { name: "Once" })).toBeTruthy();
    fireEvent.click(within(sidecar()!).getByRole("button", { name: /Back to/ }));
    expect(within(sidecar()!).getByRole("heading", { name: "Priority" })).toBeTruthy();
    fireEvent.keyDown(within(sidecar()!).getByRole("button", { name: "Close Learn" }), { key: "Escape" });
    expect(sidecar()).toBeNull();
  });

  it("gives a non-focusable target a tab stop in Learn mode and opens it with Enter or F1", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    takeTour();
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Next" }));
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Skip tour" }));
    const article = screen.getByRole("article", { name: "Rule r0" });
    expect(article.getAttribute("tabindex")).toBe("0");
    fireEvent.keyDown(article, { key: "Enter" });
    expect(screen.getByTestId("probe").textContent).toBe("b|glossary:rule|");
    const input = screen.getByRole("textbox", { name: "Rule priority" });
    input.focus();
    fireEvent.keyDown(input, { key: "F1" });
    expect(screen.getByTestId("probe").textContent).toBe("b|glossary:priority|40");
    // Focus moves into the sidecar, and Escape gives it back to the control.
    expect(document.activeElement).toBe(within(sidecar()!).getByRole("heading", { name: "Priority" }));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(sidecar()).toBeNull();
    expect(document.activeElement).toBe(input);
  });

  it("in Learn mode typing doesn't edit; with Learn off it does", () => {
    const { unmount } = render(<Harness store={new MemoryStore()} initialEnabled />);
    const typed = (el: Element) => {
      const event = new Event("beforeinput", { bubbles: true, cancelable: true });
      el.dispatchEvent(event);
      return !event.defaultPrevented;
    };
    expect(typed(screen.getByRole("button", { name: /Risk tab/ }))).toBe(false);
    unmount();
    render(<Harness store={new MemoryStore()} />);
    expect(typed(screen.getByRole("button", { name: /Risk tab/ }))).toBe(true);
  });

  it("shows the notice, not a blank panel, when a tour step's topic has no text", () => {
    const content = learnContentFromSpec({ fields: [{ ns: "pos", name: "stop" }] });
    const tour: LearnTour = { id: "t", steps: [{ target: "stop", topic: "field:pos.stop" }] };
    render(
      <LearnProvider content={content} tours={[tour]} storage={null} initialEnabled>
        <LearnButton />
        <LearnSurface>
          <span data-learn-id="stop">stop</span>
        </LearnSurface>
      </LearnProvider>,
    );
    takeTour();
    expect(screen.getByTestId("learn-missing")).toBeTruthy();
  });

  it("forgets a saved step the tour no longer has", () => {
    const store = new MemoryStore();
    store.setItem("sr-learn:u1:tour:walk", "18");
    render(<Harness store={store} />);
    fireEvent.click(learnButton());
    expect(screen.getByRole("button", { name: "Take the tour" })).toBeTruthy();
  });

  it("makes no target for a topic with no served text, but keeps its tour anchor", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    takeTour();
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Next" }));
    fireEvent.click(within(sidecar()!).getByRole("button", { name: "Skip tour" }));
    const unserved = screen.getByText("unserved check");
    expect(unserved.hasAttribute("data-learn")).toBe(false);
    expect(unserved.getAttribute("data-learn-id")).toBe("rule:r0.when[0]");
    fireEvent.click(unserved);
    // The click falls through to the rule around it, which has text.
    expect(screen.getByTestId("probe").textContent).toBe("b|glossary:rule|");
  });

  it("says so on hover: every target shows a label in Learn mode, none with Learn off", () => {
    render(<Harness store={new MemoryStore()} initialEnabled />);
    fireEvent.mouseOver(screen.getByRole("button", { name: /Risk tab/ }));
    expect(screen.getByTestId("learn-hover-label").textContent).toBe("Click to explain: Risk");
    closeLearn();
    expect(screen.queryByTestId("learn-hover-label")).toBeNull();
  });
});

describe("Tours", () => {
  it("walks the example in 29 steps with a run and the form, and ends at Run backtest without them (#715 C2, #918)", () => {
    const strategy = (tab: string) => `s/${tab}`;
    const full = exampleWalkTour({ home: "home", strategy, results: "results", trades: "trades", runForm: "s/execution?backtest=new" });
    expect(full.steps).toHaveLength(29);
    expect(full.steps.map((s) => s.topic).slice(14, 20)).toEqual(["glossary:stop", "glossary:unknown", "action:set_stop", "glossary:priority", "glossary:r", "glossary:once"]);
    const noRun = exampleWalkTour({ home: "home", strategy });
    expect(noRun.steps).toHaveLength(23);
    expect(noRun.steps.at(-1)!.target).toBe("strategy:run-backtest");
  });

  it("teaches the decision third, in Settings, and goes from Save through Run backtest to the form before any result (#918)", () => {
    const strategy = (tab: string) => `s/${tab}`;
    const steps = exampleWalkTour({ home: "home", strategy, results: "results", trades: "trades", runForm: "form" }).steps;
    expect(steps[2]).toEqual({ route: "s/settings", target: "settings:when-it-trades", topic: "glossary:decision" });
    expect(steps.filter((s) => s.topic === "glossary:decision")).toHaveLength(1);
    expect(steps.slice(21, 25).map((s) => s.target)).toEqual(["strategy:save", "strategy:run-backtest", "backtest-form", "model:run.costs"]);
    // The results land on a run made earlier, and the step says so (#918).
    expect(steps[24]!.note).toBe("This is the example's run of these settings, made earlier.");
    expect(steps[23]).toEqual({ route: "form", target: "backtest-form", topic: "glossary:run_backtest" });
  });

  it("skips a step whose topic has no served text, keeping the rest in order", () => {
    const tour: LearnTour = {
      id: "t",
      steps: [
        { target: "a", topic: "glossary:has" },
        { target: "b", topic: "glossary:missing" },
        { target: "c", topic: "glossary:also" },
      ],
    };
    const content = learnContentFromSpec({
      glossary: [
        { id: "has", term: "Has", definition: "D", records: [] },
        { id: "also", term: "Also", definition: "D", records: [] },
      ],
    });
    expect(toursWithText([tour], content)[0]!.steps.map((s) => s.target)).toEqual(["a", "c"]);
    expect(toursWithText([tour], { topics: {} })).toEqual([]);
  });

  it("offers the walk only once its text and run lookup settle, so every page has the same steps (#848)", () => {
    const routes = { home: "home", strategy: (tab: string) => `s/${tab}`, results: "results", trades: "trades" };
    const glossaryOnly = learnContentFromSpec({ glossary: [{ id: "strategy", term: "Strategy", definition: "D", records: [] }] });
    // While anything is loading there is no tour at all, never a shorter one.
    expect(exampleWalkTours(routes, glossaryOnly, false)).toEqual([]);
    expect(exampleWalkTours({ home: "home", strategy: routes.strategy }, glossaryOnly, false)).toEqual([]);
    // Settled, the same inputs give the same steps wherever it is built.
    const a = exampleWalkTours(routes, glossaryOnly, true);
    const b = exampleWalkTours({ ...routes }, glossaryOnly, true);
    expect(a.map((t) => t.steps)).toEqual(b.map((t) => t.steps));
    expect(a[0]!.steps.map((step) => step.topic)).toEqual(["glossary:strategy"]);
  });

  it("moves the spotlight and the route with Next and Back, and fills the step's value", () => {
    render(<Harness store={new MemoryStore()} />);
    takeTour();
    expect(learnButton().getAttribute("aria-expanded")).toBe("true");
    const tour = () => within(screen.getByTestId("learn-tour"));
    expect(tour().getByText("Tour · step 1 of 3")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Risk tab/ }).hasAttribute("data-learn-spot")).toBe(true);
    expect(screen.getByTestId("probe").textContent).toBe("a|slot:risk|5 rules");

    fireEvent.click(tour().getByRole("button", { name: "Next" }));
    expect(tour().getByText("Tour · step 2 of 3")).toBeTruthy();
    expect(screen.getByTestId("probe").textContent).toBe("b|glossary:priority|40");
    const priority = screen.getByRole("textbox", { name: "Rule priority" }).closest("label")!;
    expect(priority.hasAttribute("data-learn-spot")).toBe(true);

    fireEvent.click(tour().getByRole("button", { name: "Back" }));
    expect(screen.getByTestId("probe").textContent).toBe("a|slot:risk|5 rules");
    expect(priority.isConnected).toBe(false);
  });

  it("can be skipped and resumed at the same step, and forgets progress once finished", () => {
    const store = new MemoryStore();
    const { unmount } = render(<Harness store={store} />);
    takeTour();
    fireEvent.click(within(screen.getByTestId("learn-tour")).getByRole("button", { name: "Next" }));
    fireEvent.click(within(screen.getByTestId("learn-tour")).getByRole("button", { name: "Skip tour" }));
    expect(screen.queryByTestId("learn-tour")).toBeNull();
    unmount();

    render(<Harness store={store} />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Resume tour (step 2 of 3)" }));
    const tour = () => within(screen.getByTestId("learn-tour"));
    expect(tour().getByText("Tour · step 2 of 3")).toBeTruthy();
    expect(screen.getByTestId("probe").textContent).toBe("b|glossary:priority|40");
    fireEvent.click(tour().getByRole("button", { name: "Next" }));
    fireEvent.click(tour().getByRole("button", { name: "Finish" }));
    expect(screen.queryByTestId("learn-tour")).toBeNull();
    expect(screen.getByRole("button", { name: "Take the tour" })).toBeTruthy();
    expect(store.getItem("sr-learn:u1:tour:walk")).toBeNull();
  });

  it("closing Learn ends the tour and leaves the normal UI", () => {
    render(<Harness store={new MemoryStore()} />);
    takeTour();
    closeLearn();
    expect(sidecar()).toBeNull();
    expect(screen.getByTestId("learn-main").getAttribute("data-learn-surface")).toBe("off");
    expect(screen.getByRole("button", { name: /Risk tab/ }).hasAttribute("data-learn-spot")).toBe(false);
  });
});


describe("where the hint for a paused control sits (#1402)", () => {
  const box = (left: number, top: number, width: number, height: number) =>
    ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top }) as DOMRect;
  const [innerWidth, innerHeight] = [window.innerWidth, window.innerHeight];

  /** A 1000 × 700 window; the page ends at 648, where the Learn panel starts; the hint is 320 × 50. */
  function holdAt(control: DOMRect, main = box(0, 0, 648, 700)) {
    Object.assign(window, { innerWidth: 1000, innerHeight: 700 });
    jest.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      if (this.getAttribute("data-testid") === "learn-held") return box(0, 0, 320, 50);
      if (this.getAttribute("data-testid") === "learn-main") return main;
      return this.textContent === "Save" ? control : box(0, 0, 0, 0);
    });
    render(
      <LearnProvider content={CONTENT} storage={new MemoryStore()} initialEnabled>
        <LearnSurface>
          <button type="button">Save</button>
        </LearnSurface>
      </LearnProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const { top, left } = screen.getByTestId("learn-held").style;
    return { top, left };
  }
  afterEach(() => {
    jest.restoreAllMocks();
    Object.assign(window, { innerWidth, innerHeight });
  });

  it.each([
    ["6 px below the control", box(100, 200, 80, 30), { top: "236px", left: "100px" }],
    // 606 + 30 + 6 + 50 = 692, 8 px from the bottom edge: the last place that fits below.
    ["still below when it just fits", box(100, 606, 80, 30), { top: "642px", left: "100px" }],
    ["6 px above when it doesn't fit below", box(100, 607, 80, 30), { top: "551px", left: "100px" }],
    // Neither side has room round a control 660 px high: held 8 px inside the bottom edge.
    ["inside the window when neither side has room", box(100, 20, 80, 660), { top: "642px", left: "100px" }],
    // 648 - 8 - 320 = 320.
    ["8 px from the Learn panel", box(560, 200, 80, 30), { top: "236px", left: "320px" }],
    ["8 px from the left edge", box(0, 200, 80, 30), { top: "236px", left: "8px" }],
  ])("%s", (_where, control, place) => {
    expect(holdAt(control)).toEqual(place);
  });
});
