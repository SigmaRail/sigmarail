import { readFileSync } from "fs";
import { join } from "path";
import { fireEvent, render, screen } from "@testing-library/react";
import { LearnProvider, useLearn } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3SlotTitle } from "./V3SlotTitle";
import { V3StrategyEditor } from "./V3StrategyEditor";
import type { V3Authoring, V3Document, V3SlotKey } from "./v3Document";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const authoring = read<V3Authoring>(join(SPEC, "tests/fixtures/editing/authoring.json"));
const example = read<V3Document>(join(SPEC, "examples/v3/liquid-rs-leaders.json"));
const SLOTS: V3SlotKey[] = ["universe", "alpha", "portfolio", "risk", "execution"];
const content = learnContentFromSpec(specTeachingFromAuthoring(authoring));

function withLearn(node: React.ReactNode) {
  const seen: { topic?: string; on: boolean } = { on: false };
  function Probe() {
    const learn = useLearn();
    seen.topic = learn?.entry?.topic;
    seen.on = Boolean(learn?.enabled);
    return null;
  }
  render(
    <LearnProvider content={content} storage={null} initialEnabled={false}>
      {node}
      <Probe />
    </LearnProvider>,
  );
  return seen;
}

describe("V3SlotTitle: one title row per slot page (#810)", () => {
  it.each(SLOTS)("%s: the slot name and the Learn ? both open the slot's topic", (slot) => {
    const seen = withLearn(<V3SlotTitle slot={slot} authoring={authoring} />);
    const row = screen.getByTestId("slot-title");
    const name = row.querySelector("h2 button") as HTMLButtonElement;
    expect(name.closest(`[data-learn-id="slot:${slot}"]`)).not.toBeNull();
    fireEvent.click(name);
    expect(seen.on).toBe(true);
    expect(seen.topic).toBe(`slot:${slot}`);
    const help = screen.getByRole("button", { name: /^Learn: what .+ does$/ });
    expect(help.hasAttribute("data-learn-pass")).toBe(true);
  });

  it("without Learn, shows the name as plain text", () => {
    render(<V3SlotTitle slot="risk" authoring={authoring} />);
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("Risk");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each(SLOTS)("%s page keeps no header text: no question, read chips, actions or fixed list", (slot) => {
    const { container } = render(
      <V3StrategyEditor
        doc={example}
        onChange={() => {}}
        authoring={authoring}
        diagnostics={[]}
        activeTab={slot}
        onTabChange={() => {}}
      />,
    );
    expect(screen.getByTestId("slot-title")).toBeTruthy();
    const question = authoring.slots.find((s) => s.slot === slot)!.question!;
    expect(container.textContent).not.toContain(question);
    expect(container.querySelector("[data-ns]")).toBeNull();
    expect(container.textContent).not.toContain("What SigmaRail does on its own");
    expect(container.textContent).not.toContain("When no rule matches");
    expect(container.textContent).not.toContain("Rules can read");
  });

  it("Universe's query reads Screen for, Sort by, Keep the top, with the raw names on hover; no Return list (#833)", () => {
    render(
      <V3StrategyEditor doc={example} onChange={() => {}} authoring={authoring} diagnostics={[]} activeTab="universe" onTabChange={() => {}} />,
    );
    for (const [label, raw] of [["Screen for", "where"], ["Sort by", "order_by"], ["Keep the top", "limit"]]) {
      expect(screen.getByText(label, { selector: "span" }).getAttribute("title")).toBe(raw);
    }
    expect(screen.queryByText("Return", { selector: "span" })).toBeNull();
  });

  it("the note under Keep the top is the served summary and opens its topic", () => {
    const summary = authoring.slots.find((s) => s.slot === "universe")!.profile!.capabilities.find((c) => c.id === "sort_keep_top")!.summary!;
    const seen = withLearn(
      <V3StrategyEditor doc={example} onChange={() => {}} authoring={authoring} diagnostics={[]} activeTab="universe" onTabChange={() => {}} />,
    );
    const note = screen.getByTestId("query-limit-note");
    expect(note.textContent).toBe(summary);
    fireEvent.click(note.querySelector("button")!);
    expect(seen.topic).toBe("slot:universe.sort_keep_top");
  });
});
