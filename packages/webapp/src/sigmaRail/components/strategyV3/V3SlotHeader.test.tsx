import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "fs";
import { join } from "path";
import { V3SlotHeader } from "./V3SlotHeader";
import { V3StrategyEditor } from "./V3StrategyEditor";
import type { V3Authoring, V3Document, V3SlotKey } from "./v3Document";
import { FIXED_BEHAVIOUR, NAMESPACE_NAMES, SLOT_QUESTIONS } from "./v3SlotFacts";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
// Generated from `sigmarail_spec.authoring_v3` by `tools/editing_fixtures.py`: the served slot table.
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const example = read<V3Document>(join(SPEC, "examples/v3/liquid-rs-leaders.json"));
const SLOTS: V3SlotKey[] = ["universe", "alpha", "portfolio", "risk", "execution"];
const served = (slot: V3SlotKey) => authoring.slots.find((s) => s.slot === slot)!;

function renderHeader(slot: V3SlotKey, options: { authoring?: V3Authoring; doc?: V3Document } = {}) {
  render(<V3SlotHeader slot={slot} authoring={options.authoring ?? authoring} doc={options.doc ?? example} />);
  return screen.getByTestId("slot-header");
}

describe("V3SlotHeader (ADR 0054 rule 1, #625)", () => {
  it.each(SLOTS)("%s shows the four blocks in order", (slot) => {
    const header = renderHeader(slot);
    const blocks = [
      within(header).getByRole("region", { name: "What this slot decides" }),
      within(header).getByRole("region", { name: "What its rules can read" }),
      within(header).getByRole("region", { name: "Its actions" }),
      within(header).getByRole("complementary", { name: "What SigmaRail does on its own" }),
    ];
    for (let i = 1; i < blocks.length; i++) {
      // eslint-disable-next-line no-bitwise
      expect(blocks[i - 1]!.compareDocumentPosition(blocks[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(within(blocks[0]!).getByText(SLOT_QUESTIONS[slot])).toBeTruthy();
    expect(blocks[0]!.textContent).toContain(served(slot).decision_unit);
  });

  it.each(SLOTS)("%s lists the served namespaces in plain names", (slot) => {
    const header = renderHeader(slot);
    const chips = Array.from(header.querySelectorAll("[data-ns]"));
    expect(chips.map((c) => c.getAttribute("data-ns"))).toEqual(served(slot).namespaces);
    for (const chip of chips) {
      const ns = chip.getAttribute("data-ns")!;
      expect(NAMESPACE_NAMES[ns]).toBeDefined();
      expect(chip.textContent).toBe(NAMESPACE_NAMES[ns]);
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

  it.each(SLOTS)("%s names a record or 'no record yet' for every fixed item", (slot) => {
    const box = within(renderHeader(slot)).getByRole("complementary", { name: "What SigmaRail does on its own" });
    const items = within(box).getAllByRole("listitem");
    expect(items).toHaveLength(FIXED_BEHAVIOUR[slot].length);
    expect(items.length).toBeGreaterThan(0);
    items.forEach((item, i) => {
      const fact = FIXED_BEHAVIOUR[slot][i]!;
      expect(item.textContent).toContain(fact.text);
      if (fact.record) {
        const link = within(item).getByRole("link", { name: `(${fact.record.label})` });
        expect(link.getAttribute("href")).toBe(fact.record.href);
        expect(item.textContent).not.toContain("no record yet");
      } else {
        expect(item.textContent).toContain("(no record yet)");
      }
    });
  });

  it("links every record to a file that exists", () => {
    const root = join(__dirname, "../../../../../..");
    const records = SLOTS.flatMap((slot) => FIXED_BEHAVIOUR[slot].map((f) => f.record)).filter(Boolean);
    for (const record of records) {
      const path = record!.href.replace("https://github.com/SigmaRail/sigmarail/blob/main/", "").replace(/#.*$/, "");
      expect(() => readFileSync(join(root, path))).not.toThrow();
    }
  });

  it("states today's max_weight clip and links the change to #636 (ADR 0073)", () => {
    const box = within(renderHeader("portfolio")).getByRole("complementary", { name: "What SigmaRail does on its own" });
    const item = within(box).getByText(/A target above max_weight is cut to max_weight/).closest("li")!;
    expect(within(item).getByRole("link", { name: "(ADR 0073)" })).toBeTruthy();
    expect(within(item).getByRole("link", { name: /#636/ }).getAttribute("href")).toBe(
      "https://github.com/SigmaRail/sigmarail/issues/636",
    );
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
    expect(within(header).getByText(SLOT_QUESTIONS[slot])).toBeTruthy();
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
