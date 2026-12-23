import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode, useState } from "react";
import { Learnable } from "./Learnable";
import { LearnButton } from "./LearnButton";
import { LearnProvider, useLearn } from "./LearnProvider";
import { LearnSurface } from "./LearnSurface";
import { learnContentFromSpec, type SpecTeaching } from "./specContent";
import type { LearnTour } from "./types";

// Test-only text in the Spec's shapes; not product copy.
const SPEC: SpecTeaching = {
  slots: [{ slot: "risk", title: "Risk", question: "Q-risk", fixed: [] }],
  glossary: [
    { id: "priority", term: "Priority", definition: "D-priority", records: ["0006"], see_also: ["once"] },
    { id: "once", term: "Once", definition: "D-once", records: ["0012"] },
  ],
};
const CONTENT = learnContentFromSpec(SPEC);
const TOUR: LearnTour = {
  id: "walk",
  steps: [
    { target: "slot:risk", topic: "slot:risk" },
    { target: "field:priority", topic: "glossary:priority" },
    { target: "field:once", topic: "glossary:once" },
  ],
};

class MemoryStore {
  data = new Map<string, string>();
  getItem = (k: string) => this.data.get(k) ?? null;
  setItem = (k: string, v: string) => void this.data.set(k, v);
  removeItem = (k: string) => void this.data.delete(k);
}

/** A viewport whose width a test can change; listeners hear it as a resize or rotation would. */
let narrow = true;
const listeners = new Set<() => void>();
function setNarrow(next: boolean) {
  narrow = next;
  act(() => listeners.forEach((fn) => fn()));
}
const original = window.matchMedia;
beforeEach(() => {
  narrow = true;
  listeners.clear();
  window.matchMedia = ((query: string) => ({
    get matches() {
      return query === "(max-width: 899px)" ? narrow : false;
    },
    media: query,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  })) as unknown as typeof window.matchMedia;
});
afterEach(() => {
  window.matchMedia = original;
  jest.useRealTimers();
});

function Explain() {
  const learn = useLearn();
  return (
    <button type="button" data-learn-pass="" onClick={(e) => learn?.explain("glossary:once", undefined, e.currentTarget)}>
      What once means
    </button>
  );
}

function Page() {
  const [saved, setSaved] = useState(0);
  const [kind, setKind] = useState("a");
  return (
    <div>
      <Learnable topic="slot:risk" value="5 rules">
        <span>Risk</span>
      </Learnable>
      <Learnable topic="glossary:priority" id="field:priority" value="40">
        <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="a">a</option>
          <option value="b">b</option>
        </select>
      </Learnable>
      <Learnable topic="glossary:once" id="field:once">
        <span>once</span>
      </Learnable>
      <button type="button" onClick={() => setSaved((n) => n + 1)}>
        Save {saved}
      </button>
      <Explain />
    </div>
  );
}

function Harness({ store = new MemoryStore(), tours = [TOUR] }: { store?: MemoryStore; tours?: LearnTour[] }) {
  return (
    <LearnProvider content={CONTENT} tours={tours} userId="u1" storage={store}>
      <div data-testid="app">
        <LearnButton />
        <LearnSurface>
          <Page />
        </LearnSurface>
      </div>
    </LearnProvider>
  );
}

const learnButton = () => screen.getByRole("button", { name: /^Learn/ });
const modal = () => screen.queryByRole("dialog");

/** Nothing the modal set up is left behind (#849 item 18). */
function expectClean() {
  expect(document.querySelector("[data-learn-modal-root]")).toBeNull();
  expect(document.querySelectorAll("[inert]")).toHaveLength(0);
  expect(document.body.style.overflow).toBe("");
  expect(document.body.style.position).toBe("");
  expect(document.body.style.top).toBe("");
}

/** The modal's history entry, while it is the current one. */
const modalEntry = () => (window.history.state ?? {}).learnModal as string | undefined;

/** The modal's entry is popped once it has gone (it waits one task). */
async function expectEntryPopped() {
  await waitFor(() => expect(modalEntry()).toBeUndefined());
}

describe("Learn below 900px (#849)", () => {
  it("Learn on shows the bar, not a sidecar, and the button shows pressed", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    expect(learnButton()).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByTestId("learn-sidecar")).toBeNull();
    expect(screen.getByTestId("learn-bar")).toHaveTextContent("tap anything to see what it means");
    expect(modal()).toBeNull();
  });

  it("the bar starts where the left menu ends, and at the screen's edge on a phone, which has no menu (#1402)", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    const bar = screen.getByTestId("learn-bar");
    // The menu is 4.5rem wide from 768 px up.
    expect(bar).toHaveClass("fixed", "left-0", "right-0", "md:left-[4.5rem]");
    expect(bar).not.toHaveClass("inset-x-0");
  });

  it("a tap on a target opens its topic in a dialog labelled by the title, focused", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByText("Risk"));
    const dialog = screen.getByRole("dialog", { name: "Risk" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(document.activeElement).toBe(within(dialog).getByRole("heading", { name: "Risk" }));
    expect(within(dialog).getByTestId("learn-value")).toHaveTextContent("5 rules");
    expect(screen.getByTestId("app").closest("[inert]")).not.toBeNull();
  });

  it("Escape closes only the modal; a second Escape turns Learn off", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    const target = screen.getByText("Once".toLowerCase());
    fireEvent.click(target);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(modal()).toBeNull();
    expectClean();
    expect(screen.getByTestId("learn-bar")).toBeInTheDocument();
    expect(document.activeElement).toBe(target.closest("[data-learn]"));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByTestId("learn-bar")).toBeNull();
    expect(learnButton()).toHaveAttribute("aria-pressed", "false");
  });

  it("opening pushes one history entry of its own, without the router's state", () => {
    window.history.replaceState({ usr: null, key: "router", idx: 3 }, "");
    render(<Harness />);
    fireEvent.click(learnButton());
    const before = window.history.length;
    fireEvent.click(screen.getByText("Risk"));
    expect(window.history.length).toBe(before + 1);
    expect(window.history.state).toEqual({ learnModal: expect.any(String) });
  });

  const open = () => {
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByText("Risk"));
  };
  const startTour = () => {
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Tour" }));
  };

  it.each<[string, () => void, () => void, boolean]>([
    ["×", open, () => fireEvent.click(screen.getByRole("button", { name: "Close" })), true],
    ["the backdrop", open, () => fireEvent.click(screen.getByTestId("learn-modal-backdrop")), true],
    ["Escape", open, () => fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" }), true],
    ["Done", open, () => fireEvent.click(screen.getByRole("button", { name: "Done" })), false],
    ["Skip tour", startTour, () => fireEvent.click(screen.getByRole("button", { name: "Skip tour" })), true],
    [
      "the tour's Finish",
      startTour,
      () => {
        for (let i = 0; i < 2; i++) fireEvent.click(screen.getByRole("button", { name: "Next" }));
        fireEvent.click(screen.getByRole("button", { name: "Finish" }));
      },
      true,
    ],
    ["crossing to 900px", open, () => setNarrow(false), true],
  ])("closing by %s pops its history entry and leaves nothing behind", async (_, start, closeIt, learnOn) => {
    render(<Harness />);
    start();
    expect(modalEntry()).toBeDefined();
    closeIt();
    expect(modal()).toBeNull();
    expectClean();
    await expectEntryPopped();
    expect(learnButton().getAttribute(narrow ? "aria-pressed" : "aria-expanded")).toBe(String(learnOn));
  });

  it("Back closes the modal only: the page stays and Learn stays on", async () => {
    render(<Harness />);
    open();
    const path = window.location.pathname;
    act(() => window.history.back());
    await waitFor(() => expect(modal()).toBeNull());
    expect(window.location.pathname).toBe(path);
    expect(modalEntry()).toBeUndefined();
    expect(screen.getByTestId("learn-bar")).toBeInTheDocument();
    expectClean();
  });

  it("unmounting with the modal open pops its entry", async () => {
    const { unmount } = render(<Harness />);
    open();
    unmount();
    expectClean();
    await expectEntryPopped();
  });

  it("Escape with focus on the body closes the modal, not Learn", () => {
    render(<Harness />);
    open();
    (document.activeElement as HTMLElement | null)?.blur();
    expect(document.activeElement).toBe(document.body);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(modal()).toBeNull();
    expect(screen.getByTestId("learn-bar")).toBeInTheDocument();
  });

  it("Skip tour returns focus to the bar's page, and a later tap opens a fresh modal", () => {
    render(<Harness />);
    startTour();
    fireEvent.click(screen.getByRole("button", { name: "Skip tour" }));
    expect(modal()).toBeNull();
    fireEvent.click(screen.getByText("once"));
    expect(screen.getByRole("dialog", { name: "Once" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back to the previous explanation" })).toBeDisabled();
  });

  it("focus goes back to a control inside a target that can't take focus itself", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    const select = screen.getByLabelText("Kind");
    fireEvent.click(select);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(document.activeElement).toBe(select);
  });

  it("turning Learn off leaves nothing behind", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByTestId("learn-bar")).toBeNull();
    expectClean();
  });

  it("a paused control says so in the bar, not near the control", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Save 0" }));
    expect(screen.getByRole("button", { name: "Save 0" })).toBeInTheDocument();
    expect(screen.getByTestId("learn-bar")).toHaveTextContent("“Save 0” is paused. Tap Done to use it.");
    // The whole hint reads, on as many lines as it needs, and Done keeps its size beside it (#1402).
    expect(screen.getByTestId("learn-held")).not.toHaveClass("truncate");
    expect(screen.getByTestId("learn-held")).toHaveClass("[overflow-wrap:anywhere]");
    expect(screen.getByRole("button", { name: "Done" })).toHaveClass("shrink-0");
  });

  it("with Learn off a tap edits, and an explain control opens the modal without turning Learn on", () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "b" } });
    expect(screen.getByLabelText("Kind")).toHaveValue("b");
    expect(modal()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "What once means" }));
    expect(screen.getByRole("dialog", { name: "Once" })).toBeInTheDocument();
    expect(screen.queryByTestId("learn-bar")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(learnButton()).toHaveAttribute("aria-pressed", "false");
    expectClean();
  });

  it("a related topic opens in the same modal, and ← goes back", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByLabelText("Kind"));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Once" }));
    expect(screen.getByRole("dialog", { name: "Once" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous explanation" }));
    expect(screen.getByRole("dialog", { name: "Priority" })).toBeInTheDocument();
    // 44px touch targets: one height class each, so none competes (#849 review).
    for (const name of ["Back to the previous explanation", "Forward to the next explanation", "Close"]) {
      const classes = screen.getByRole("button", { name }).className.split(/\s+/);
      expect(classes.filter((c) => /^h-\d/.test(c))).toEqual(["h-11"]);
      expect(classes).toContain("w-11");
    }
  });
});

describe("the tour below 900px (#849)", () => {
  it("runs in the modal; × pauses it and Resume reopens the same step", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Tour" }));
    expect(screen.getByRole("dialog", { name: "Risk" })).toHaveTextContent("Step 1 of 3");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByRole("dialog", { name: "Priority" })).toHaveTextContent("Step 2 of 3");
    fireEvent.click(screen.getByRole("button", { name: "Pause the tour" }));
    expect(modal()).toBeNull();
    expectClean();
    fireEvent.click(screen.getByRole("button", { name: "Resume tour (step 2 of 3)" }));
    expect(screen.getByRole("dialog", { name: "Priority" })).toBeInTheDocument();
  });

  it("finishing closes the modal and leaves Learn on", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Tour" }));
    for (let i = 0; i < 2; i++) fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    expect(modal()).toBeNull();
    expect(screen.getByTestId("learn-bar")).toBeInTheDocument();
    expectClean();
  });

  it("Resume reopens the same topic when the page offers more steps (item 16)", () => {
    const store = new MemoryStore();
    const { unmount } = render(<Harness store={store} />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Tour" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Pause the tour" }));
    unmount();
    const longer: LearnTour = { ...TOUR, steps: [{ target: "extra", topic: "glossary:once" }, ...TOUR.steps] };
    render(<Harness store={store} tours={[longer]} />);
    fireEvent.click(screen.getByRole("button", { name: "Resume tour (step 3 of 4)" }));
    expect(screen.getByRole("dialog", { name: "Priority" })).toBeInTheDocument();
  });
});

describe("crossing 900px (#849 item 17)", () => {
  it("narrow → wide: the open modal becomes the sidecar with the same topic and history", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByLabelText("Kind"));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Once" }));
    setNarrow(false);
    expect(modal()).toBeNull();
    expectClean();
    const sidecar = screen.getByTestId("learn-sidecar");
    expect(within(sidecar).getByRole("heading", { name: "Once" })).toBe(document.activeElement);
    expect(within(sidecar).getByRole("button", { name: "Back to the previous explanation" })).toBeEnabled();
  });

  it("wide → narrow: the sidecar's topic opens in the modal, focused", () => {
    narrow = false;
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByText("Risk"));
    setNarrow(true);
    expect(screen.queryByTestId("learn-sidecar")).toBeNull();
    expect(screen.getByTestId("learn-bar")).toBeInTheDocument();
    const dialog = screen.getByRole("dialog", { name: "Risk" });
    expect(document.activeElement).toBe(within(dialog).getByRole("heading", { name: "Risk" }));
  });

  it("a tour keeps its step across both ways", () => {
    render(<Harness />);
    fireEvent.click(learnButton());
    fireEvent.click(screen.getByRole("button", { name: "Tour" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    setNarrow(false);
    expect(screen.getByTestId("learn-sidecar")).toHaveTextContent("step 2 of 3");
    expectClean();
    setNarrow(true);
    expect(screen.getByRole("dialog", { name: "Priority" })).toHaveTextContent("Step 2 of 3");
  });

  it("an explain-control modal opened with Learn off becomes the sidecar, Learn on", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "What once means" }));
    setNarrow(false);
    expect(within(screen.getByTestId("learn-sidecar")).getByRole("heading", { name: "Once" })).toBeInTheDocument();
    expectClean();
  });
});

describe("crossing into a tour on a phone, with React's development double mount (#849 review)", () => {
  it("wide → narrow mid-tour opens one sheet that stays open", async () => {
    narrow = false;
    render(
      <StrictMode>
        <Harness />
      </StrictMode>,
    );
    fireEvent.click(learnButton());
    fireEvent.click(within(screen.getByTestId("learn-sidecar")).getByRole("button", { name: /Take the tour|Resume tour/ }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    setNarrow(true);
    // Past the task in which an unmounted modal pops its history entry.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(screen.getByRole("dialog", { name: "Priority" })).toHaveTextContent("Step 2 of 3");
    expect(modalEntry()).toBeDefined();
    act(() => void window.dispatchEvent(new PopStateEvent("popstate", { state: window.history.state })));
    expect(modal()).not.toBeNull();
  });
});
