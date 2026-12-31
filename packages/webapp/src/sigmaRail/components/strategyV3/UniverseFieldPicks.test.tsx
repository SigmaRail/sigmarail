import { readFileSync } from "fs";
import { join } from "path";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { LearnProvider } from "../../learn/LearnProvider";
import { learnContentFromSpec, specTeachingFromAuthoring } from "../../learn/specContent";
import { V3StrategyEditor } from "./V3StrategyEditor";
import type { V3Authoring, V3Diagnostic, V3Document, V3Expr } from "./v3Document";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(join(SPEC, path), "utf-8")) as T;
const authoring = read<V3Authoring>("tests/fixtures/editing/authoring.json");
const example = read<V3Document>("examples/v3/liquid-rs-leaders.json");

const LEARN = learnContentFromSpec(specTeachingFromAuthoring(authoring));

const row = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const ABOVE_50 = "Close above the 50-day moving average (yes/no)";
const ABOVE_20 = "Close above the 20-day moving average (yes/no)";
const ABOVE_200 = "Close above the 200-day moving average (yes/no)";
const HINT = /^Picking one of these also adds it/;

/** The strategy with the long rule reading `when`. */
const withRule = (when: V3Expr, doc = leaders): V3Document => ({
  ...doc,
  alpha: { rules: [{ ...doc.alpha.rules![0]!, when }] },
});
/** The example with one field as its long rule's whole condition, whatever the example's own rule says. */
const leaders: V3Document = withRule(row("price_above_sma200d"), example);
const withFields = (doc: V3Document, fields: Record<string, V3Expr>): V3Document => ({
  ...doc,
  universe: { ...doc.universe, query: { ...doc.universe.query!, fields } },
});

type Options = { tab?: string; diagnostics?: V3Diagnostic[] | ((doc: V3Document) => V3Diagnostic[]); learn?: boolean };

/** The editor over a draft that keeps its edits, as the page holds it. */
function open(start: V3Document, { tab = "alpha", diagnostics = [], learn = false }: Options = {}) {
  const edits: V3Document[] = [];
  let set: { doc: (doc: V3Document) => void; tab: (tab: string) => void; saves: (n: number) => void };
  function Page() {
    const [doc, setDoc] = useState(start);
    const [activeTab, setTab] = useState(tab);
    const [saves, setSaves] = useState(0);
    set = { doc: setDoc, tab: setTab, saves: setSaves };
    const editor = (
      <V3StrategyEditor
        doc={doc}
        onChange={(next) => {
          edits.push(next);
          setDoc(next);
        }}
        authoring={authoring}
        diagnostics={typeof diagnostics === "function" ? diagnostics(doc) : diagnostics}
        activeTab={activeTab}
        onTabChange={setTab}
        saves={saves}
      />
    );
    return learn ? (
      <LearnProvider content={LEARN} userId="u1">
        {editor}
      </LearnProvider>
    ) : (
      editor
    );
  }
  const utils = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Page />
    </QueryClientProvider>
  );
  return {
    ...utils,
    edits,
    user: userEvent.setup(),
    /** An edit made elsewhere in the draft. */
    edit: (change: (doc: V3Document) => V3Document) => act(() => set.doc(change(edits[edits.length - 1] ?? start))),
    showTab: (name: string) => act(() => set.tab(name)),
    save: () => act(() => set.saves(1)),
  };
}

type User = ReturnType<typeof userEvent.setup>;

const place = (path: string) =>
  [...document.querySelectorAll<HTMLElement>("[data-path]")].find((e) => e.dataset.path === path)!;
const fieldAt = (path: string) => within(place(`${path}:field`)).getByRole("button");
const WHEN = "alpha.rules[id=a1].when";

/** Opens the list of the field at `path`, first opening its rule's expression at `root`. */
async function openList(user: User, path = WHEN, root = path) {
  const closed = place(`${root}:open`);
  if (closed) await user.click(closed);
  await user.click(fieldAt(path));
}
/** The picker's options; the rule card's plain dropdowns have options too. */
const options = () => screen.getAllByRole("option").filter((option) => option.tagName !== "OPTION");
const titleOf = (option: HTMLElement) => option.querySelector("span span")!.textContent;
async function choose(user: User, title: string, search = title) {
  await user.click(screen.getByRole("combobox", { name: "Find a field" }));
  // Pasted, not typed: each key redraws the whole list, which on CI ran past the test's time limit.
  await user.paste(search);
  await user.click(options().find((option) => titleOf(option) === title)!);
}
async function pick(user: User, title: string, path = WHEN, root = path) {
  await openList(user, path, root);
  await choose(user, title);
}
const group = (name: RegExp) => screen.getByRole("group", { name });
const titles = (within_: HTMLElement) => within(within_).getAllByRole("option").map(titleOf);
const undo = (title: string) => screen.queryByRole("button", { name: `Undo adding ${title} to Universe` });

beforeEach(() => window.localStorage.clear());

describe("picking a field a rule can't read yet", () => {
  it("fills the rule and returns the field from Universe in one edit, leaving the screen alone", async () => {
    const { user, edits } = open(leaders);
    await pick(user, ABOVE_50);
    expect(edits).toEqual([
      withFields(withRule(row("price_above_sma50d")), {
        ...leaders.universe.query!.fields,
        price_above_sma50d: row("price_above_sma50d"),
      }),
    ]);
    expect(screen.getByText(`Added ${ABOVE_50} to Universe.`)).toHaveAttribute("role", "status");
  });

  it("then lists it as returned, and not as one to add", async () => {
    const { user } = open(leaders);
    await pick(user, ABOVE_50);
    await openList(user);
    expect(titles(group(/^In your Universe/))).toEqual([ABOVE_200, ABOVE_50]);
    expect(titles(group(/^Add to Universe/))).not.toContain(ABOVE_50);
  });

  it("changes the rule alone, with no notice, for a field Universe already returns", async () => {
    const { user, edits } = open(withRule(row("in_universe")));
    await pick(user, ABOVE_200);
    expect(edits).toEqual([leaders]);
    expect(undo(ABOVE_200)).toBeNull();
  });

  it("reads a returned column by the author's name", async () => {
    const start = withFields(leaders, { ...leaders.universe.query!.fields, above_50: row("price_above_sma50d") });
    const { user, edits } = open(start);
    await openList(user);
    await choose(user, "above_50", ABOVE_50);
    expect(edits).toEqual([withRule(row("above_50"), start)]);
  });

  it("offers a rule only fields that hold what it needs", async () => {
    const { user } = open(leaders);
    await openList(user);
    // 40 stored yes/no fields less in_universe, which isn't stored; one is returned.
    const yesNo = authoring.fields.filter((f) => f.ns === "row" && f.type === "bool" && f.name !== "in_universe");
    expect(titles(group(/^Add to Universe/)).length).toBe(yesNo.length - 1);
    expect(titles(group(/^In your Universe/))).toEqual([ABOVE_200]);
  });

  it("shows a name nothing has any more as it was typed", async () => {
    const { user } = open(withRule(row("gone_field")));
    await user.click(place(`${WHEN}:open`));
    expect(fieldAt(WHEN)).toHaveAccessibleName("Condition: gone_field");
  });
});

describe("the screen itself", () => {
  it("reads every stored field, with nothing to add", async () => {
    const start = withFields(leaders, {
      ...leaders.universe.query!.fields,
      trend: { type: "not", item: row("price_above_sma200d") },
    });
    const { user, edits } = open(start, { tab: "universe" });
    const path = "universe.query.order_by[0].expr";
    await user.click(screen.getByRole("button", { name: "Edit sort order" }));
    await openList(user, path);
    expect(titles(group(/^Fields/))).toContain(ABOVE_50);
    expect(screen.queryByText(/^Add to Universe/)).toBeNull();
    await choose(user, ABOVE_50);
    expect(edits.length).toBe(1);
    expect(edits[0]!.universe.query!.order_by![0]!.expr).toEqual(row("price_above_sma50d"));
    expect(edits[0]!.universe.query!.fields).toEqual(start.universe.query!.fields);
    expect(document.body.textContent).not.toMatch(/Added .* to Universe\./);
  });
});

describe("Undo", () => {
  it("puts both parts back in one edit, says so and returns to the field", async () => {
    const { user, edits } = open(leaders);
    await pick(user, ABOVE_50);
    await user.click(undo(ABOVE_50)!);
    expect(edits.length).toBe(2);
    expect(edits[1]).toEqual(leaders);
    expect(screen.getByText(`Removed ${ABOVE_50} from Universe. This rule is back as it was.`)).toBeVisible();
    expect(fieldAt(WHEN)).toHaveFocus();
  });

  it("is not undone by the next edit", async () => {
    const { user, edits } = open(leaders);
    await pick(user, ABOVE_50);
    await user.click(undo(ABOVE_50)!);
    // Universe already returns this one, so the pick is an ordinary edit.
    await pick(user, ABOVE_200);
    expect(edits.length).toBe(3);
    expect(edits[2]!.universe.query!.fields).toEqual(leaders.universe.query!.fields);
  });

  it("leaves later edits elsewhere alone", async () => {
    const { user, edits, edit } = open(leaders);
    await pick(user, ABOVE_50);
    edit((doc) => ({ ...doc, name: "Renamed" }));
    await user.click(undo(ABOVE_50)!);
    // `edit` starts from the last edit, so only the name differs from the start.
    expect(edits[1]).toEqual({ ...leaders, name: "Renamed" });
  });

  it("stays while another slot is open", async () => {
    const { user, showTab } = open(leaders);
    await pick(user, ABOVE_50);
    showTab("risk");
    expect(undo(ABOVE_50)).toBeNull();
    showTab("alpha");
    expect(undo(ABOVE_50)).toBeVisible();
  });

  it.each<[string, (doc: V3Document) => V3Document]>([
    ["the rule's field changes", (doc) => withRule(row("price_above_sma200d"), doc)],
    [
      "the added field is computed instead",
      (doc) => withFields(doc, { ...doc.universe.query!.fields, price_above_sma50d: { type: "lit", value: true } }),
    ],
    ["the added field is taken out", (doc) => withFields(doc, leaders.universe.query!.fields)],
    [
      "another rule reads it",
      (doc) => ({
        ...doc,
        universe: { ...doc.universe, rules: [{ ...doc.universe.rules![0]!, when: row("price_above_sma50d") }] },
      }),
    ],
  ])("goes for good when %s", async (_, change) => {
    const { user, edits, edit } = open(leaders);
    await pick(user, ABOVE_50);
    expect(undo(ABOVE_50)).toBeVisible();
    edit(change);
    expect(undo(ABOVE_50)).toBeNull();
    edit(() => edits[0]!);
    expect(undo(ABOVE_50)).toBeNull();
    expect(edits.length).toBe(1);
  });

  it("goes when the strategy is saved", async () => {
    const { user, save } = open(leaders);
    await pick(user, ABOVE_50);
    expect(undo(ABOVE_50)).toBeVisible();
    save();
    expect(undo(ABOVE_50)).toBeNull();
    expect(screen.queryByText(/^Added /)).toBeNull();
  });

  it("is the second pick's after a second pick, which keeps the first field", async () => {
    const start = withRule({ type: "all", items: [row("price_above_sma200d"), row("price_above_sma200d")] });
    const { user, edits } = open(start);
    await pick(user, ABOVE_50, `${WHEN}.items[0]`, WHEN);
    await pick(user, ABOVE_20, `${WHEN}.items[1]`, WHEN);
    expect(undo(ABOVE_50)).toBeNull();
    await user.click(undo(ABOVE_20)!);
    expect(edits.length).toBe(3);
    expect(edits[2]).toEqual(edits[0]);
  });
});

describe("where the notice shows", () => {
  const TWO = withRule({
    type: "all",
    items: [row("price_above_sma200d"), { type: "not", item: row("price_above_sma200d") }],
  });

  it("is once, under the condition the pick was made in", async () => {
    const { user } = open(TWO);
    await pick(user, ABOVE_50, `${WHEN}.items[1].item`, WHEN);
    const notices = screen.getAllByText(`Added ${ABOVE_50} to Universe.`);
    expect(notices.length).toBe(1);
    const after = (e: HTMLElement) =>
      Boolean(e.compareDocumentPosition(notices[0]!) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(after(fieldAt(`${WHEN}.items[1].item`))).toBe(true);
    expect(after(screen.getByRole("button", { name: "+ add condition" }))).toBe(false);
  });

  it("is under the rule's sentence once its editor is closed, and Undo returns there", async () => {
    const { user, edits } = open(TWO);
    await pick(user, ABOVE_50, `${WHEN}.items[1].item`, WHEN);
    await user.click(place(`${WHEN}:close`));
    await user.click(undo(ABOVE_50)!);
    expect(edits[1]).toEqual(TWO);
    expect(place(`${WHEN}:open`)).toHaveFocus();
  });

  it("carries the problem Check reports for the added field", async () => {
    const problem = "This field can't be used here.";
    const { user } = open(leaders, {
      diagnostics: [
        {
          severity: "error",
          code: "x",
          path: "universe.query.fields.price_above_sma50d",
          message: problem,
        } as V3Diagnostic,
      ],
    });
    expect(screen.queryByText(problem)).toBeNull();
    await pick(user, ABOVE_50);
    expect(screen.getAllByText(problem).length).toBe(1);
    await user.click(undo(ABOVE_50)!);
    expect(screen.queryByText(problem)).toBeNull();
  });
});

describe("Done, under an open expression", () => {
  // jsdom lays nothing out: this holds the classes that make it 44 px high below 1024 px wide.
  it("is a 44 px target below 1024 px wide", async () => {
    const { user } = open(leaders);
    await user.click(place(`${WHEN}:open`));
    const done = place(`${WHEN}:close`);
    expect(done).toHaveTextContent(/^Done$/);
    expect(done.className.split(" ")).toEqual(expect.arrayContaining(["max-[1024px]:min-h-11", "max-[1024px]:min-w-11"]));
  });
});

describe("when a field can't be added", () => {
  it("goes to Universe from the reason", async () => {
    const start = { ...leaders, universe: { ...leaders.universe, query: null } } as unknown as V3Document;
    const { user } = open(start);
    await openList(user);
    expect(screen.getByText("Pick a screen in Universe first. Fields are added to the screen.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Go to Universe" }));
    const tab = screen.getByRole("tab", { name: /Universe/ });
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(tab).toHaveFocus();
  });
});

describe("the first-time explanation", () => {
  it("shows until this person adds a field, and stays away after a reload", async () => {
    const first = open(leaders, { learn: true });
    await openList(first.user);
    expect(screen.getByText(HINT)).toBeVisible();
    await first.user.keyboard("{Escape}");
    await pick(first.user, ABOVE_50);
    first.unmount();
    const { user } = open(leaders, { learn: true });
    await openList(user);
    expect(screen.queryByText(HINT)).toBeNull();
  });
});

describe("a screen that looks back over past sessions", () => {
  const STAGE_2 = "Stage 2 advancing (yes/no)";
  const problemOf = (title: string) =>
    `Universe can't use ${title} while it also looks back over past sessions. Remove the field, or remove what looks back: a condition, a computed column or the sort order.`;
  /** The fields used here that the main price table doesn't hold. */
  const ELSEWHERE: Record<string, string> = {
    is_stage_2_advancing: STAGE_2,
    arq_de: "Debt to equity, quarter as reported (ratio)",
  };
  const FIVE_AGO: V3Expr = { type: "lag", expr: row("rs_rating"), sessions: { type: "lit", value: 5 } };

  /** What Check reports for this: each returned field of another table, once something looks back. */
  const check = ({ universe }: V3Document): V3Diagnostic[] => {
    const fields = Object.entries(universe.query!.fields);
    if (!fields.some(([, expr]) => expr!.type === "lag")) return [];
    return fields.flatMap(([name, expr]) => {
      const title = expr!.type === "ref" && ELSEWHERE[String(expr!.field)];
      return title
        ? [
            {
              code: "unsupported_look_back",
              path: `universe.query.fields.${name}`,
              message: problemOf(title),
              rule_id: null,
            },
          ]
        : [];
    });
  };
  const backwards = (more: Record<string, V3Expr> = {}) =>
    withFields(leaders, { ...leaders.universe.query!.fields, rs_five_ago: FIVE_AGO, ...more });
  const tabNamed = (name: RegExp) => screen.getByRole("tab", { name });

  it("shows the problem a pick causes beside its notice, with the way to Universe", async () => {
    const { user } = open(backwards(), { diagnostics: check });
    await pick(user, STAGE_2);
    const problem = screen.getByText(problemOf(STAGE_2));
    expect(problem.closest(".border-l-amber-700")).toHaveTextContent(`${problemOf(STAGE_2)} Go to Universe`);
    expect(screen.getByText(`Added ${STAGE_2} to Universe.`)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Go to Universe" }));
    expect(tabNamed(/^Universe/)).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByText(problemOf(STAGE_2)).length).toBe(1);
  });

  it("brings the added field's problem into view after Go to Universe", async () => {
    const scrolled: { path: string | undefined; text: string | null; how: unknown }[] = [];
    const scrollIntoView = jest.fn(function (this: HTMLElement, how: unknown) {
      scrolled.push({ path: this.dataset.diagnosticPath, text: this.textContent, how });
    });
    const before = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = scrollIntoView;
    try {
      // Debt to equity was there before the pick; its problem is not the one to show.
      const { user } = open(backwards({ arq_de: row("arq_de") }), { diagnostics: check });
      await pick(user, STAGE_2);
      scrolled.length = 0;
      await user.click(screen.getByRole("button", { name: "Go to Universe" }));
      await waitFor(() => expect(scrolled).toHaveLength(1));
      expect(scrolled).toEqual([
        { path: "universe.query.fields.is_stage_2_advancing", text: problemOf(STAGE_2), how: { block: "center" } },
      ]);
    } finally {
      HTMLElement.prototype.scrollIntoView = before;
    }
  });

  it("stops looking for the problem once the editor is gone", async () => {
    const scrolled: (string | undefined)[] = [];
    const before = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) {
      scrolled.push(this.dataset.diagnosticPath);
    };
    const frames = new Map<number, FrameRequestCallback>();
    let asked = 0;
    const later = jest.spyOn(window, "requestAnimationFrame").mockImplementation((frame) => {
      frames.set(++asked, frame);
      return asked;
    });
    const cancel = jest.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => void frames.delete(id));
    const other = document.createElement("div");
    other.dataset.diagnosticPath = "universe.query.fields.is_stage_2_advancing";
    try {
      const { user, unmount } = open(backwards(), { diagnostics: check });
      await pick(user, STAGE_2);
      frames.clear();
      scrolled.length = 0;
      await user.click(screen.getByRole("button", { name: "Go to Universe" }));
      expect(frames.size).toBeGreaterThan(0);
      unmount();
      // The next editor shows the same field's problem.
      document.body.append(other);
      [...frames.values()].forEach((frame) => frame(0));
      expect(scrolled).toEqual([]);
    } finally {
      other.remove();
      later.mockRestore();
      cancel.mockRestore();
      HTMLElement.prototype.scrollIntoView = before;
    }
  });

  it("unfolds a folded Query to show the problem, without an edit", async () => {
    const scrolled: (string | undefined)[] = [];
    const before = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) {
      scrolled.push(this.dataset.diagnosticPath);
    };
    try {
      const { user, edits, showTab } = open(backwards(), { tab: "universe", diagnostics: check });
      await user.click(place("universe.query:toggle"));
      expect(place("universe.query:toggle")).toHaveAttribute("aria-expanded", "false");
      showTab("alpha");
      await pick(user, STAGE_2);
      const picked = [...edits];
      expect(picked.length).toBe(1);
      await user.click(screen.getByRole("button", { name: "Go to Universe" }));
      await waitFor(() => expect(scrolled).toEqual(["universe.query.fields.is_stage_2_advancing"]));
      expect(place("universe.query:toggle")).toHaveAttribute("aria-expanded", "true");
      expect(screen.queryByTestId("query-summary")).toBeNull();
      expect(edits).toEqual(picked);
    } finally {
      HTMLElement.prototype.scrollIntoView = before;
    }
  });

  it("leaves a folded Query folded when Go to Universe has no problem to show", async () => {
    const start = { ...leaders, universe: { ...leaders.universe, query: null } } as unknown as V3Document;
    const { user, edit, showTab } = open(leaders, { tab: "universe" });
    await user.click(place("universe.query:toggle"));
    edit(() => start);
    showTab("alpha");
    await openList(user);
    await user.click(screen.getByRole("button", { name: "Go to Universe" }));
    edit(() => leaders);
    expect(place("universe.query:toggle")).toHaveAttribute("aria-expanded", "false");
  });

  it("leaves out of the notice a problem that was there before the pick", async () => {
    const { user } = open(backwards({ arq_de: row("arq_de") }), { diagnostics: check });
    await pick(user, ABOVE_50);
    expect(screen.getByText(`Added ${ABOVE_50} to Universe.`)).toBeVisible();
    expect(screen.queryByText(/looks back/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Go to Universe" })).toBeNull();
  });

  it("shows only the pick's own problem beside one that was there before", async () => {
    const { user } = open(backwards({ arq_de: row("arq_de") }), { diagnostics: check });
    await pick(user, STAGE_2);
    expect(screen.getAllByText(/looks back/).map((e) => e.textContent)).toEqual([problemOf(STAGE_2)]);
  });

  it("clears the notice and the problem with Undo", async () => {
    const { user, showTab } = open(backwards(), { diagnostics: check });
    await pick(user, STAGE_2);
    await user.click(undo(STAGE_2)!);
    expect(screen.queryByText(`Added ${STAGE_2} to Universe.`)).toBeNull();
    expect(screen.queryByText(/looks back/)).toBeNull();
    showTab("universe");
    expect(screen.queryByText(/looks back/)).toBeNull();
    expect(tabNamed(/^Universe/)).not.toHaveTextContent("problem");
  });

  it("counts the problem once, on Universe's tab", async () => {
    const { user } = open(backwards(), { diagnostics: check });
    const [universe, alpha] = [tabNamed(/^Universe/).textContent, tabNamed(/^Alpha/).textContent];
    await pick(user, STAGE_2);
    expect(tabNamed(/^Universe/).textContent).toBe(`${universe}1`);
    expect(tabNamed(/^Alpha/).textContent).toBe(alpha);
  });

  it("adds nothing to an ordinary pick", async () => {
    const { user } = open(leaders, { diagnostics: check });
    await pick(user, STAGE_2);
    expect(screen.getByText(`Added ${STAGE_2} to Universe.`)).toBeVisible();
    expect(screen.queryByText(/looks back/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Go to Universe" })).toBeNull();
  });

  it("names the column in Universe when the author named it, and shows no notice for picking it", async () => {
    const { user, showTab } = open(backwards({ advancing: row("is_stage_2_advancing") }), { diagnostics: check });
    await openList(user);
    await choose(user, "advancing", STAGE_2);
    expect(screen.queryByText(/looks back/)).toBeNull();
    showTab("universe");
    const shown = screen.getByText(problemOf(STAGE_2)).closest<HTMLElement>('[role="alert"]')!;
    expect(shown).toHaveTextContent(`advancing${problemOf(STAGE_2)}`);
  });
});
