import { render } from "@testing-library/react";
import { readFileSync } from "fs";
import { join } from "path";
import { checkParts } from "../components/strategyV3/V3ExprEditor";
import { V3StrategyEditor } from "../components/strategyV3/V3StrategyEditor";
import { documentForEditing, type V3Authoring, type V3Document } from "../components/strategyV3/v3Document";
import { slotTeachingFromFacts } from "../components/strategyV3/v3SlotFacts";
import { LearnProvider } from "./LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "./specContent";

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const doc = documentForEditing(read<V3Document>(join(SPEC, "examples/v3/trend-template-breakout.json")));
const exprText = read<Record<string, Record<string, string>>>(join(SPEC, "tests/fixtures/editing/describe-expressions.json"))["trend-template-breakout"]!;

// What the running Studio serves: authoring's field and action text, and the slot topics.
const SERVED = learnContentFromSpec({ ...specTeachingFromAuthoring(authoring), slots: slotTeachingFromFacts() });
// Test-only glossary text (ADR 0083's shape), standing in for #682.
const GLOSSARY = ["slot", "rule", "condition", "action", "priority", "once", "check"].map((id) => ({ id, term: id, definition: `D-${id}`, records: [] }));
const WITH_GLOSSARY = learnContentFromSpec({ ...specTeachingFromAuthoring(authoring), slots: slotTeachingFromFacts(), glossary: GLOSSARY });

function renderRisk(enabled: boolean, content = WITH_GLOSSARY) {
  return render(
    <LearnProvider content={content} storage={null} initialEnabled={enabled}>
      <V3StrategyEditor doc={doc} onChange={() => undefined} authoring={authoring} diagnostics={[]} activeTab="risk" onTabChange={() => undefined} expressionDescriptions={exprText} />
    </LearnProvider>,
  );
}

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

  it("with Learn off, shows a condition as its sentence; with Learn on, each check is a target", () => {
    const off = renderRisk(false);
    expect(off.container.querySelector('[data-learn="glossary:check"]')).toBeNull();
    off.unmount();
    const on = renderRisk(true);
    const checks = [...on.container.querySelectorAll('[data-learn="glossary:check"]')]
      .filter((e) => e.getAttribute("data-learn-id")!.startsWith("risk.rules[id=r0]"))
      .map((e) => e.getAttribute("data-learn-value"));
    expect(checks).toEqual(["position stop is known", "position last_price is below position stop"]);
  });

  it("on a saved strategy, with only what the Studio serves, slot tabs, fields and actions are targets with text", () => {
    const { container } = renderRisk(true, SERVED);
    expect(SERVED.topics["slot:risk"]!.line).toBe("Which open positions should be cut or protected, and should new entries pause?");
    expect(container.querySelector('[data-learn="slot:risk"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="field:pos.stop"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="action:set_stop"]')).not.toBeNull();
    expect(container.querySelector('[data-learn="namespace:pos"]')).not.toBeNull();
    for (const topic of ["field:pos.stop", "action:set_stop", "namespace:pos"]) expect(SERVED.topics[topic]!.definition).toBeTruthy();
    // No glossary is served yet (#682), so those parts make no target.
    expect(container.querySelector('[data-learn^="glossary:"]')).toBeNull();
  });

  it("splits a sentence into checks only when the parts match", () => {
    expect(checkParts("a and b", "all", 2)).toEqual(["a", "b"]);
    expect(checkParts("a or b", "any", 2)).toEqual(["a", "b"]);
    expect(checkParts("a and b and c", "all", 2)).toBeNull();
    expect(checkParts(undefined, "all", 2)).toBeNull();
  });
});
