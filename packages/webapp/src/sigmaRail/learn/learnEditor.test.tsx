import { fireEvent, render, screen, within } from "@testing-library/react";
import { useEffect } from "react";
import { readFileSync } from "fs";
import { join } from "path";
import { checkParts } from "../components/strategyV3/V3ExprEditor";
import { V3StrategyEditor } from "../components/strategyV3/V3StrategyEditor";
import { documentForEditing, type V3Authoring, type V3Document } from "../components/strategyV3/v3Document";
import { LearnProvider, useLearn } from "./LearnProvider";
import { LearnSurface } from "./LearnSurface";
import type { LearnTour } from "./types";
import { learnContentFromSpec, specTeachingFromAuthoring } from "./specContent";
import { exampleWalkTour } from "./tours";

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const doc = documentForEditing(read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json")));
const exprText = read<Record<string, Record<string, string>>>(join(SPEC, "tests/fixtures/editing/describe-expressions.json"))["trend-template-breakout"]!;

// What the running Studio serves: authoring's slot, field, action and namespace text.
const SERVED = learnContentFromSpec(specTeachingFromAuthoring(authoring));
// Test-only glossary text (ADR 0083's shape), standing in for #682.
const GLOSSARY = ["slot", "rule", "condition", "action", "priority", "once", "test"].map((id) => ({ id, term: id, definition: `D-${id}`, records: [] }));
const WITH_GLOSSARY = learnContentFromSpec({ ...specTeachingFromAuthoring(authoring), glossary: GLOSSARY });

type Tab = "universe" | "alpha" | "portfolio" | "risk" | "execution" | "settings";

function StartTour({ id, step }: { id: string; step: number }) {
  const learn = useLearn();
  const start = learn?.startTour;
  useEffect(() => start?.(id, step), [start, id, step]);
  return null;
}

function renderRisk(enabled: boolean, content = WITH_GLOSSARY, tab: Tab = "risk", tour?: { tour: LearnTour; step: number }) {
  return render(
    <LearnProvider content={content} tours={tour ? [tour.tour] : undefined} storage={null} initialEnabled={enabled}>
      {tour ? <StartTour id={tour.tour.id} step={tour.step} /> : null}
      <LearnSurface>
        <V3StrategyEditor doc={doc} onChange={() => undefined} authoring={authoring} diagnostics={[]} activeTab={tab} onTabChange={() => undefined} expressionDescriptions={exprText} />
      </LearnSurface>
    </LearnProvider>,
  );
}

const openButtons = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>('[data-path$=":open"]')];
/** Opens every collapsed expression, as a person clicking each one would. */
const openAll = (root: HTMLElement) => {
  for (let buttons = openButtons(root); buttons.length; buttons = openButtons(root)) fireEvent.click(buttons[0]!);
};

const learnIds = (root: HTMLElement) => [...root.querySelectorAll("[data-learn-id]")].map((e) => e.getAttribute("data-learn-id"));

describe("Learn targets on the strategy editor (#684)", () => {
  it("marks the slot tabs, each rule and each part of a rule", () => {
    const { container } = renderRisk(false);
    expect(container.querySelector('[data-learn="slot:risk"]')).not.toBeNull();
    expect(learnIds(container)).toEqual(
      expect.arrayContaining(["pipeline", "rule:r0", "rule:r0.when", "rule:r0.then", "rule:r0.then[0]", "rule:r0.priority", "rule:r2.once"]),
    );
    expect(container.querySelector('[data-learn-id="rule:r0.priority"]')!.getAttribute("data-learn-value")).toBe("r0 has priority 40");
  });

  it("shows a condition as its sentence with Learn on or off; clicking it in Learn mode opens it, and each test is a target (#810 review)", () => {
    const off = renderRisk(false);
    expect(off.container.querySelector('[data-learn="glossary:test"]')).toBeNull();
    const collapsed = openButtons(off.container).map((b) => b.getAttribute("data-path"));
    off.unmount();
    const on = renderRisk(true);
    expect(openButtons(on.container).map((b) => b.getAttribute("data-path"))).toEqual(collapsed);
    expect(on.container.querySelector('[data-learn="glossary:test"]')).toBeNull();
    fireEvent.click(on.container.querySelector('[data-path="risk.rules[id=r0].when:open"]')!);
    const checks = [...on.container.querySelectorAll('[data-learn="glossary:test"]')]
      .filter((e) => e.getAttribute("data-learn-id")!.startsWith("risk.rules[id=r0]"))
      .map((e) => e.getAttribute("data-learn-value"));
    expect(checks).toEqual(["Current stop is known", "Last close is below Current stop"]);
  });

  it("on a saved strategy, with only what the Studio serves, slot tabs, fields and actions are targets with text", () => {
    const { container } = renderRisk(true, SERVED);
    openAll(container);
    expect(SERVED.topics["slot:risk"]!.line).toBe(authoring.slots.find((s) => s.slot === "risk")!.question);
    expect(container.querySelector('[data-learn="slot:risk"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="field:pos.stop"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="action:set_stop"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="namespace:pos"]')).not.toBeNull();
    for (const topic of ["field:pos.stop", "action:set_stop", "namespace:pos"]) expect(SERVED.topics[topic]!.definition).toBeTruthy();
    // No glossary is served yet (#682), so those parts make no target.
    expect(container.querySelector('[data-learn^="glossary:"]')).toBeNull();
  });

  it("makes each operator picker a node topic; it opens beside the other members of its group (ADR 0088, #730)", () => {
    const { container } = renderRisk(true, SERVED);
    openAll(container);
    const picker = container.querySelector('[data-learn="node:lt"]')!;
    expect(picker.tagName).toBe("SELECT");
    expect(container.querySelector('[data-learn="node:is_known"]')).not.toBeNull();
    fireEvent.click(picker);
    const sidecar = within(screen.getByTestId("learn-sidecar"));
    const node = (type: string) => authoring.nodes.find((n) => n.type === type)!;
    const compare = authoring.node_groups!.find((g) => g.id === "compare")!;
    expect(sidecar.getByRole("heading", { name: node("lt").title })).toBeTruthy();
    expect(sidecar.getByTestId("learn-definition").textContent).toBe(node("lt").meaning);
    expect(sidecar.getByTestId("learn-example").textContent).toBe(node("lt").example);
    const siblings = within(sidecar.getByRole("region", { name: compare.title }));
    expect(siblings.getAllByRole("button").map((b) => b.textContent)).toEqual(
      authoring.nodes.filter((n) => n.group === "compare" && n.type !== "lt").map((n) => n.title),
    );
  });

  it("shows a formula's value as its description, not as … (#688 review)", () => {
    const { container } = renderRisk(true, WITH_GLOSSARY, "portfolio");
    const value = container.querySelector('[data-learn-id="rule:p1.then[0]"]')!.getAttribute("data-learn-value")!;
    expect(value).toContain(exprText["portfolio.rules[id=p1].then[0].quantity"]!);
    expect(value).not.toContain("…");
  });

  it("labels the two Risk modes with their served titles, each a Learn target", () => {
    const { container } = renderRisk(true, WITH_GLOSSARY, "risk");
    const text = (authoring as unknown as { risk_mode_text?: Record<string, { title?: string }> }).risk_mode_text;
    for (const mode of ["none", "rules"]) {
      const target = container.querySelector(`[data-learn="model:risk_mode.${mode}"]`);
      expect(target).not.toBeNull();
      if (text?.[mode]?.title) expect(target!.textContent).toContain(text[mode]!.title);
    }
  });

  it("gives the candidate order its value in words", () => {
    const { container } = renderRisk(true, WITH_GLOSSARY, "portfolio");
    expect(container.querySelector('[data-learn="model:allocation.order_by"]')?.getAttribute("data-learn-value")).toBe("Relative strength rating (percentile 0-100) descending, then ticker A–Z");
  });

  it("has a target for every step of the example walk that is on the strategy editor (#715 C2)", () => {
    const tour = exampleWalkTour({ home: "home", strategy: (tab) => `strategy/${tab}` });
    const glossary = [...new Set(tour.steps.map((step) => step.topic).filter((t) => t.startsWith("glossary:")))].map((t) => {
      const id = t.slice("glossary:".length);
      return { id, term: id, definition: `D-${id}`, records: [] };
    });
    // Model text isn't served yet; give it here so every step's topic has text.
    const models = tour.steps
      .map((step) => step.topic)
      .filter((t) => t.startsWith("model:"))
      .map((t) => {
        const [model, name] = t.slice("model:".length).split(".");
        return { model: model!, name: name!, meaning: `M-${t}` };
      });
    const content = learnContentFromSpec({ ...specTeachingFromAuthoring(authoring), glossary, models });
    const missing: string[] = [];
    for (const [index, step] of tour.steps.entries()) {
      if (!step.route?.startsWith("strategy/")) continue;
      // Save and Run backtest sit in the panel's header, not the editor; V3StrategyPanel's tests cover them (#918).
      if (step.target.startsWith("strategy:")) continue;
      const tab = step.route.slice("strategy/".length) as Tab;
      // The running step opens the condition it points inside; nothing else does.
      const { container, unmount } = renderRisk(true, content, tab, { tour, step: index });
      const esc = CSS.escape(step.target);
      if (!container.querySelector(`[data-learn-id="${esc}"], [data-learn="${esc}"]`)) missing.push(`${tab}: ${step.target}`);
      unmount();
    }
    expect(missing).toEqual([]);
  });

  it("splits a sentence into checks only when the parts match", () => {
    expect(checkParts("a and b", "all", 2)).toEqual(["a", "b"]);
    expect(checkParts("a or b", "any", 2)).toEqual(["a", "b"]);
    expect(checkParts("a and b and c", "all", 2)).toBeNull();
    expect(checkParts(undefined, "all", 2)).toBeNull();
  });
});

it("teaches the run's costs from the served run model (#855)", () => {
  const model = specTeachingFromAuthoring(authoring).models.find((m) => m.model === "run" && m.name === "costs");
  expect(model?.title).toBe("Run costs");
  expect(model?.unit).toBeUndefined();
  expect(model?.meaning).toMatch(/slippage/);
});
