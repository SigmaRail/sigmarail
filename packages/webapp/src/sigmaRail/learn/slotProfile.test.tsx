import { readFileSync } from "fs";
import { join } from "path";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { V3Authoring, V3SlotKey } from "../components/strategyV3/v3Document";
import { LearnProvider, useLearn } from "./LearnProvider";
import { LearnSidecar } from "./LearnSidecar";
import { SpecText } from "./SpecText";
import { learnContentFromSpec, specTeachingFromAuthoring } from "./specContent";

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;
const content = learnContentFromSpec(specTeachingFromAuthoring(authoring));
const SLOTS: V3SlotKey[] = ["universe", "alpha", "portfolio", "risk", "execution"];
const profile = (slot: V3SlotKey) => authoring.slots.find((s) => s.slot === slot)!.profile!;

describe("slot profiles as Learn topics (#810)", () => {
  it.each(SLOTS)("%s: What <slot> does links its own topics in teaching order", (slot) => {
    const p = profile(slot);
    const home = content.topics[`slot:${slot}`]!;
    expect(home.title).toBe(p.titles!.does);
    expect(home.line).toBe(authoring.slots.find((s) => s.slot === slot)!.question);
    expect(home.definition).toBe(p.does);
    expect(home.fixed).toBeUndefined();
    expect(home.ownTopics).toBe(true);
    expect(home.related).toEqual([
      `slot:${slot}.inputs`,
      ...p.capabilities.map((c) => `slot:${slot}.${c.id}`),
      ...p.outputs.map((o) => `slot:${slot}.${o.id}`),
      `slot:${slot}.rules_run`,
    ]);
    for (const id of home.related) expect(content.topics[id]).toBeDefined();
    const rulesRun = content.topics[`slot:${slot}.rules_run`]!;
    expect(rulesRun.title).toBe(p.titles!.rules_run);
    expect(rulesRun.definition).toBe(`${p.rules_run}\n\n${p.rules_run_shared}`);
    // "What your rules can use" names no internal group label (#810 topic list, done when).
    const inputs = content.topics[`slot:${slot}.inputs`]!;
    expect(inputs.title).toBe(p.titles!.inputs);
    expect(inputs.definition).not.toMatch(/\b(Definition|Parameter|Regime|Row|Namespace)\b:/);
  });

  it("a topic that cites a run carries the run note; others don't", () => {
    const p = profile("universe");
    const cited = p.capabilities.find((c) => c.run)!;
    const plain = p.capabilities.find((c) => !c.run)!;
    expect(content.topics[`slot:universe.${cited.id}`]!.note).toBe(p.run_note);
    expect(content.topics[`slot:universe.${plain.id}`]!.note).toBeUndefined();
    expect(p.run_note).toMatch(/behaved as written/);
  });

  it("the sidecar lists the slot's topics and opens one", () => {
    let api: ReturnType<typeof useLearn> = null;
    function Grab() {
      api = useLearn();
      return null;
    }
    render(
      <LearnProvider content={content} storage={null} initialEnabled>
        <Grab />
        <LearnSidecar />
      </LearnProvider>,
    );
    // Open the slot topic through the API, as the title row does.
    act(() => api!.open("slot:universe"));
    const topics = screen.getByRole("region", { name: "Topics" });
    const first = within(topics).getAllByRole("button")[0]!;
    expect(first.textContent).toBe("What your rules can use");
    fireEvent.click(within(topics).getByRole("button", { name: "Sort and keep the top" }));
    expect(screen.getByTestId("learn-note")).toHaveTextContent("behaved as written");
    // How rules run: the slot's own line, then the shared body, both as served (#827 review 2).
    act(() => api!.open("slot:risk.rules_run"));
    const risk = profile("risk");
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe(risk.titles!.rules_run);
    const body = screen.getByTestId("learn-definition").textContent!;
    const plain = (md: string) => md.replace(/\*\*|`|\*/g, "").replace(/\n+(- )?/g, "");
    expect(body.replace(/\s+/g, "")).toContain(plain(risk.rules_run).replace(/\s+/g, ""));
    expect(body.replace(/\s+/g, "").indexOf(plain(risk.rules_run_shared!).replace(/\s+/g, "").slice(0, 40))).toBeGreaterThan(0);
    // A summary's code marks render as code, not as backquotes (#810 learning designer).
    act(() => api!.open("slot:alpha.flag_life"));
    const line = screen.getByTestId("learn-line");
    expect(line.textContent).not.toContain("`");
    expect(line.querySelector("code")!.textContent).toBe("period_days");
  });
});

describe("back-quoted words in the slot help (#1436)", () => {
  const slotTopics = Object.keys(content.topics).filter((id) => id.startsWith("slot:"));

  function openTopic(id: string) {
    let api: ReturnType<typeof useLearn> = null;
    function Grab() {
      api = useLearn();
      return null;
    }
    const view = render(
      <LearnProvider content={content} storage={null} initialEnabled>
        <Grab />
        <LearnSidecar />
      </LearnProvider>,
    );
    act(() => api!.open(id));
    return view;
  }
  const codeIn = (id: string) => [...screen.getByTestId(id).querySelectorAll("strong code")].map((code) => code.textContent);

  it("Buy once, then let it run: the guard is in code type inside its bold sentence", () => {
    openTopic("slot:portfolio.buy_once");
    expect(codeIn("learn-definition")).toEqual(["not pos.is_open"]);
  });

  it("The attached stop: the order types are in code type inside their bold sentence", () => {
    openTopic("slot:execution.attached_stop");
    expect(codeIn("learn-definition")).toEqual(["stop", "stop_limit"]);
  });

  it("no topic of any slot shows a back quote", () => {
    expect(new Set(slotTopics.map((id) => id.split(/[:.]/)[1]))).toEqual(new Set(SLOTS));
    const quoted = slotTopics.filter((id) => {
      const { container, unmount } = openTopic(id);
      const shows = container.ownerDocument.body.textContent!.includes("`");
      unmount();
      return shows;
    });
    expect(quoted).toEqual([]);
  });
});

describe("SpecText", () => {
  it("renders paragraphs, lists, bold, italic and code, and no HTML", () => {
    const { container } = render(
      <SpecText text={"Lead **bold** and `code`:\n- one *n*\n- two\n\nNext <b>x</b>"} />,
    );
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelector("strong")!.textContent).toBe("bold");
    expect(container.querySelector("code")!.textContent).toBe("code");
    expect(container.querySelector("em")!.textContent).toBe("n");
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain("Next <b>x</b>");
  });
});

