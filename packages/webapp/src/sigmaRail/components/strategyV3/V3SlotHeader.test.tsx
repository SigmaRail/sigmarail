import { readFileSync } from "fs";
import { join } from "path";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { LearnProvider, useLearn } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3SlotHeader } from "./V3SlotHeader";
import { V3StrategyEditor } from "./V3StrategyEditor";
import type { V3Authoring, V3Document, V3SlotKey } from "./v3Document";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
// Generated from `sigmarail_spec.authoring_v3` by `tools/editing_fixtures.py`: the served slot table.
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const example = read<V3Document>(join(SPEC, "examples/v3/liquid-rs-leaders.json"));
const SLOTS: V3SlotKey[] = ["universe", "alpha", "portfolio", "risk", "execution"];
const served = (slot: V3SlotKey) => authoring.slots.find((s) => s.slot === slot)!;
const nsTitle = (ns: string) => authoring.namespaces!.find((t) => t.ns === ns)?.title;

function renderHeader(slot: V3SlotKey, options: { authoring?: V3Authoring; doc?: V3Document } = {}) {
  render(<V3SlotHeader slot={slot} authoring={options.authoring ?? authoring} doc={options.doc ?? example} />);
  return screen.getByTestId("slot-header");
}

describe("V3SlotHeader (ADR 0054 rule 1, ADR 0081, #656)", () => {
  it.each(SLOTS)("%s shows the four blocks in order", (slot) => {
    const header = renderHeader(slot);
    const blocks = [
      within(header).getByRole("region", { name: "What this slot decides" }),
      within(header).getByRole("region", { name: "What its rules can read" }),
      within(header).getByRole("region", { name: "Its actions" }),
      within(header).getByRole("complementary", { name: "What SigmaRail does on its own" }),
    ];
    for (let i = 1; i < blocks.length; i++) {
       
      expect(blocks[i - 1]!.compareDocumentPosition(blocks[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(served(slot).question).toBeTruthy();
    expect(within(blocks[0]!).getByText(served(slot).question!)).toBeTruthy();
    expect(blocks[0]!.textContent).toContain(served(slot).decision_unit);
  });

  it.each(SLOTS)("%s lists the served namespaces by their served titles", (slot) => {
    const header = renderHeader(slot);
    const chips = Array.from(header.querySelectorAll("[data-ns]"));
    expect(chips.map((c) => c.getAttribute("data-ns"))).toEqual(served(slot).namespaces);
    for (const chip of chips) {
      const ns = chip.getAttribute("data-ns")!;
      expect(nsTitle(ns)).toBeDefined();
      expect(chip.textContent).toBe(nsTitle(ns));
    }
  });

  it.each(SLOTS)("%s hints how to add Universe fields", (slot) => {
    const hint = within(renderHeader(slot)).getByTestId("universe-fields-hint");
    expect(hint.textContent).toContain("add it under Returned fields");
    expect(hint.textContent).toContain(slot === "universe" ? "in the query above" : "on the Universe tab");
    for (const name of Object.keys(example.universe.query!.fields).slice(0, 8)) {
      expect(hint.textContent).toContain(name);
    }
  });

  it.each(SLOTS)("%s lists the served actions and what no match means", (slot) => {
    const header = renderHeader(slot);
    const actions = within(header).getByRole("region", { name: "Its actions" });
    expect(Array.from(actions.querySelectorAll("code")).map((c) => c.textContent)).toEqual(served(slot).actions);
    const noMatch = within(header).getByTestId("no-match");
    expect(noMatch.textContent).toContain(served(slot).no_match);
    if (slot === "execution") {
      expect(noMatch.getAttribute("data-stops-run")).toBe("true");
      expect(noMatch.className).toContain("text-danger");
      expect(noMatch.textContent).toContain("The run stops.");
    } else {
      expect(noMatch.getAttribute("data-stops-run")).toBeNull();
      expect(noMatch.className).not.toContain("text-danger");
      expect(noMatch.textContent).not.toContain("The run stops");
    }
  });

  it.each(SLOTS)("%s lists every served fixed behaviour, without record citations", (slot) => {
    const box = within(renderHeader(slot)).getByRole("complementary", { name: "What SigmaRail does on its own" });
    // One line, with the count; without Learn it opens the list in place (#715 C7).
    const line = within(box).getByTestId("fixed-line");
    expect(line.textContent).toContain(`What SigmaRail does on its own (${served(slot).fixed!.length})`);
    expect(within(box).queryAllByRole("listitem")).toHaveLength(0);
    fireEvent.click(line);
    const items = within(box).getAllByRole("listitem");
    const fixed = served(slot).fixed!;
    expect(fixed.length).toBeGreaterThan(0);
    expect(items).toHaveLength(fixed.length);
    items.forEach((item, i) => {
      const fact = fixed[i]!;
      expect(item.textContent).toBe(fact.text);
      expect(fact.records.length).toBeGreaterThan(0);
      expect(within(item).queryByRole("link")).toBeNull();
    });
  });

  it("titles each action chip with its served meaning, not the developer docstring (#688 review)", () => {
    const actions = authoring.actions.map((a) => (a.type === "insight" ? { ...a, doc: "raw docstring (ADR 0040)", meaning: "Served meaning." } : a));
    renderHeader("alpha", { authoring: { ...authoring, actions } });
    expect(screen.getByText("insight", { selector: "code" }).getAttribute("title")).toBe("Served meaning.");
  });

  it("serves no Studio copy: a changed question and fixed list render as served", () => {
    const changed: V3Authoring = {
      ...authoring,
      slots: authoring.slots.map((s) =>
        s.slot === "risk" ? { ...s, question: "Served question?", fixed: [{ id: "x", text: "Served fixed.", records: ["0081"] }] } : s,
      ),
    };
    const header = renderHeader("risk", { authoring: changed });
    expect(within(header).getByText("Served question?")).toBeTruthy();
    fireEvent.click(within(header).getByTestId("fixed-line"));
    expect(within(header).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Served fixed."]);
  });

  it("with Learn, the one line turns Learn on and opens the slot's topic instead (#715 C7)", () => {
    const content = learnContentFromSpec(specTeachingFromAuthoring(authoring));
    let opened: string | undefined;
    let on = false;
    function Probe() {
      const learn = useLearn();
      opened = learn?.entry?.topic;
      on = Boolean(learn?.enabled);
      return null;
    }
    render(
      <LearnProvider content={content} storage={null} initialEnabled={false}>
        <V3SlotHeader slot="risk" authoring={authoring} doc={example} />
        <Probe />
      </LearnProvider>,
    );
    const line = screen.getByTestId("fixed-line");
    expect(line.textContent).toMatch(/›$/);
    fireEvent.click(line);
    expect(on).toBe(true);
    expect(opened).toBe("slot:risk");
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("leaves out the question and fixed box when an older server sends neither", () => {
    const older: V3Authoring = {
      ...authoring,
      slots: authoring.slots.map(({ question: _q, fixed: _f, ...s }) => s),
    };
    const header = renderHeader("alpha", { authoring: older });
    expect(within(header).queryByRole("complementary", { name: "What SigmaRail does on its own" })).toBeNull();
  });

  it("renders whatever the served slot table holds", () => {
    const changed: V3Authoring = {
      ...authoring,
      slots: authoring.slots.map((s) =>
        s.slot === "alpha"
          ? { ...s, namespaces: [...s.namespaces, "newns"], actions: ["insight", "other"], no_match: "served text" }
          : s,
      ),
    };
    const header = renderHeader("alpha", { authoring: changed });
    expect(header.querySelector('[data-ns="newns"]')!.textContent).toBe("newns");
    expect(Array.from(within(header).getByRole("region", { name: "Its actions" }).querySelectorAll("code")).map((c) => c.textContent))
      .toEqual(["insight", "other"]);
    expect(within(header).getByTestId("no-match").textContent).toContain("served text");
  });

  it("leaves out the Universe fields hint where rules can't read row", () => {
    const changed: V3Authoring = {
      ...authoring,
      slots: authoring.slots.map((s) => (s.slot === "risk" ? { ...s, namespaces: s.namespaces.filter((n) => n !== "row") } : s)),
    };
    expect(within(renderHeader("risk", { authoring: changed })).queryByTestId("universe-fields-hint")).toBeNull();
  });
});

describe("V3StrategyEditor slot headers (#625)", () => {
  it.each(SLOTS)("the %s tab opens with its header", (slot) => {
    render(
      <V3StrategyEditor
        doc={example}
        onChange={() => undefined}
        authoring={authoring}
        diagnostics={[]}
        activeTab={slot}
        onTabChange={() => undefined}
      />,
    );
    const header = screen.getByTestId("slot-header");
    expect(header.getAttribute("aria-label")).toBe(`${slot} slot`);
    expect(within(header).getByText(served(slot).question!)).toBeTruthy();
    // The header comes before everything else in the tab.
    expect(header.parentElement!.firstElementChild).toBe(header);
  });

  it("shows no slot header on Settings", () => {
    render(
      <V3StrategyEditor
        doc={example}
        onChange={() => undefined}
        authoring={authoring}
        diagnostics={[]}
        activeTab="settings"
        onTabChange={() => undefined}
      />,
    );
    expect(screen.queryByTestId("slot-header")).toBeNull();
  });
});
