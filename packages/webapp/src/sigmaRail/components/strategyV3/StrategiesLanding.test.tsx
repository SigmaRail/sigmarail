/**
 * Strategies with no strategy in the address: the last one reopened (#715 C1), or "How do you
 * want to begin?" (#431) with the served examples (#671). Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { fetchSavedScreens } from "../../api/screens";
import { fetchStrategyExamples, type StrategyExample } from "../../api/strategyExamples";
import { validateV3Document } from "../../api/strategyV3";
import { LearnProvider } from "../../learn/LearnProvider";
import { LearnSurface } from "../../learn/LearnSurface";
import { learnContentFromSpec } from "../../learn/specContent";
import { writeLastStrategy } from "../../lib/lastStrategy";
import { StrategiesLanding, type StrategiesLandingProps } from "./StrategiesLanding";
import { blankV3Document, documentForSave } from "./v3Document";

jest.mock("../../api/screens", () => ({ fetchSavedScreens: jest.fn() }));
jest.mock("../../api/strategyExamples", () => ({ fetchStrategyExamples: jest.fn() }));
jest.mock("../../api/strategyV3", () => ({ validateV3Document: jest.fn() }));
jest.mock("../workbench/SpecLibraryModal", () => ({
  SpecLibraryModal: ({ isOpen }: { isOpen: boolean }) => (isOpen ? <div role="dialog" aria-label="Strategy library" /> : null),
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const read = (path: string) => JSON.parse(readFileSync(join(SPEC, path), "utf-8"));
const MANIFEST: Array<{ id: string; description: string }> = read("examples/v3/manifest.json").examples;
const RULES = read("tests/fixtures/editing/describe-rules.json");
const EXPRESSIONS = read("tests/fixtures/editing/describe-expressions.json");
/** The five examples as the Spec serves them: its order, its names and its descriptions. */
const served = (): StrategyExample[] =>
  MANIFEST.map(({ id, description }) => {
    const document = read(`examples/v3/${id}.json`);
    return { id, name: document.name, description, document };
  });
const BREAKOUT = "Trend template breakout with a risk ladder";
const LEADERS = "Liquid relative-strength leaders";
const SCREEN_QUERY = { ...read("examples/v3/liquid-rs-leaders.json").universe.query };

const examples = fetchStrategyExamples as jest.Mock;
const screens = fetchSavedScreens as jest.Mock;

/** Learn's terms as the Spec serves them; the slots need only their titles here. */
const LEARN = learnContentFromSpec({
  slots: ["Universe", "Alpha", "Portfolio", "Risk", "Execution"].map((title) => ({
    slot: title.toLowerCase(),
    title,
    question: `What ${title} decides`,
    fixed: [],
  })),
  glossary: read("src/sigmarail_spec/data/glossary.json").entries,
});
/** The page with Learn on, as the app draws it. */
const learning = (page: ReactElement) => (
  <LearnProvider content={LEARN} storage={null} initialEnabled>
    <LearnSurface>{page}</LearnSurface>
  </LearnProvider>
);

function renderLanding(props: Partial<StrategiesLandingProps> = {}, wrap = (page: ReactElement) => page) {
  const handlers = {
    onOpen: jest.fn(),
    onRead: jest.fn(),
    onContinue: jest.fn(),
    // Nothing waits unless a test says so: the step goes ahead at once.
    beforeReplacingDraft: jest.fn((_from: "copy" | "blank", then: () => void) => then()),
    onOpenCopy: jest.fn(),
    onUseScreen: jest.fn(),
    onOpenScreener: jest.fn(),
    onStartBlank: jest.fn(),
  };
  const all = { draft: null, draftKnown: true, ...handlers, ...props };
  const client = new QueryClient();
  const tree = (now: StrategiesLandingProps) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        {wrap(<StrategiesLanding {...now} />)}
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(tree(all));
  return { ...handlers, ...view, again: (next: Partial<StrategiesLandingProps>) => view.rerender(tree({ ...all, ...next })) };
}

const card = (id: string) => screen.findByTestId(`example-${id}`);
/** A card's buttons are named for their example too ("Read it: SPY buy and hold"), so two cards' buttons differ. */
const press = (name: string, within_: HTMLElement = document.body) =>
  userEvent.click(within(within_).getByRole("button", { name: new RegExp(`^${name}(: .+)?$`) }));

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  examples.mockResolvedValue(served());
  screens.mockResolvedValue({ screens: [], unlisted: [], shared_catalog_available: true });
  (validateV3Document as jest.Mock).mockImplementation(async (doc: { name: string }) => {
    const id = MANIFEST.find((row) => read(`examples/v3/${row.id}.json`).name === doc.name)!.id;
    return { valid: true, diagnostics: [], rules: RULES[id], expressions: EXPRESSIONS[id] };
  });
});

describe("Strategies landing (#715 C1)", () => {
  it("reopens the strategy last opened, replacing this page in history", () => {
    writeLastStrategy("strat-1");
    const { onOpen, container } = renderLanding();
    expect(onOpen).toHaveBeenCalledWith("strat-1", { replace: true });
    // Nothing to see while it reopens: only the page's first heading, kept for a screen reader.
    expect(container.innerHTML).toBe('<h1 class="sr-only">Strategies</h1>');
    expect(examples).not.toHaveBeenCalled();
  });

  it("shows how to begin, not the last strategy, while a never-saved draft waits (#1402)", async () => {
    writeLastStrategy("strat-1");
    const draft = { doc: documentForSave(blankV3Document("Breakout 50")), savedAt: new Date(2026, 11, 7, 9, 5).toISOString() };
    const view = renderLanding({ draft });
    await card("spy-buy-and-hold");
    expect(screen.getAllByRole("heading", { level: 2 })[0]!.textContent).toBe("Continue your unsaved strategy");
    // Discarded here or in another tab while the page is open: the page stays.
    view.again({ draft: null });
    expect(screen.queryByTestId("begin-draft")).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "How do you want to begin?" })).toBeInTheDocument();
    expect(view.onOpen).not.toHaveBeenCalled();
    expect(view.onContinue).not.toHaveBeenCalled();
  });

  it("shows how to begin instead when New strategy asked for it (#431)", async () => {
    writeLastStrategy("strat-1");
    const { onOpen } = renderLanding({ choosing: true });
    expect(screen.getByRole("heading", { level: 1, name: "How do you want to begin?" })).toBeInTheDocument();
    await card("spy-buy-and-hold");
    expect(onOpen).not.toHaveBeenCalled();
  });
});

describe("How do you want to begin? (#431, #671)", () => {
  it("lists the examples, then a screen, then blank, and creates nothing", async () => {
    const handlers = renderLanding();
    await card("spy-buy-and-hold");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Start from a working example",
      "Start from one of your screens",
      "Start blank",
    ]);
    expect(screen.getByText("You can change everything later.")).toBeInTheDocument();
    expect(
      screen.getByText("Each one is complete and can be backtested as it is. They show how a strategy is written, not that it makes money."),
    ).toBeInTheDocument();
    expect(screen.getByTestId("begin-screen").textContent).toBe(
      "Start from one of your screensThe screen becomes the strategy's Universe, with a starting rule that sells and a starting order to buy in. You choose when to buy and how much.Choose a screen",
    );
    expect(screen.getByTestId("begin-blank").textContent).toBe(
      "Start blankNo slot has a rule yet, so you write every one, including one that sells.Start blank",
    );
    for (const called of [handlers.onOpen, handlers.onOpenCopy, handlers.onUseScreen, handlers.onStartBlank, handlers.onContinue])
      expect(called).not.toHaveBeenCalled();
    expect(screen.queryByTestId("begin-draft")).toBeNull();
  });

  it("orders the cards Studio's way, with an example it doesn't know last", async () => {
    const [spy, ...rest] = served();
    examples.mockResolvedValue([{ ...spy!, id: "new-one", name: "A new one", description: "Served after Studio was built." }, spy, ...rest]);
    renderLanding();
    await card("new-one");
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "ETF momentum rotation",
      LEADERS,
      "Pullback in an uptrend",
      BREAKOUT,
      "SPY buy and hold",
      "A new one",
    ]);
    // Only what was served: Studio has no facts of its own for it.
    expect((await card("new-one")).textContent).toBe("A new oneServed after Studio was built.Read itCopy and edit");
  });

  it("shows the served name and description with what it buys first, when it sells and when it trades", async () => {
    renderLanding();
    expect((await card("liquid-rs-leaders")).textContent).toBe(
      LEADERS +
        "Holds up to 10 common stocks, bought above their 200-day average with a relative strength (RS) rating of 80 or more, from those priced at $10 or more and heavily traded, and sells one when it leaves that group or its rating falls below 70." +
        "Buys firstHighest RS rating" +
        "Sells whenIt is rated below 70, is priced below $10, or is no longer heavily traded" +
        "TradesAt the close" +
        "Read itCopy and edit",
    );
  });

  it("says the examples are loading, and a screen or blank can be chosen meanwhile", async () => {
    examples.mockReturnValue(new Promise(() => {}));
    const { onStartBlank } = renderLanding();
    expect(screen.getByRole("status").textContent).toBe("Loading the examples.");
    expect(screen.queryByRole("list")).toBeNull();
    await press("Start blank");
    expect(onStartBlank).toHaveBeenCalledTimes(1);
    await press("Choose a screen");
    expect(await screen.findByRole("dialog", { name: "Choose a screen" })).toBeInTheDocument();
  });

  it("says the examples couldn't be loaded, and Try again loads them", async () => {
    examples.mockRejectedValueOnce(new Error("boom"));
    const { onStartBlank } = renderLanding();
    const failed = await screen.findByRole("alert");
    expect(failed.textContent).toBe("The examples couldn't be loaded. You can still start from a screen or blank.Try again");
    expect(screen.queryByRole("list")).toBeNull();
    await press("Start blank");
    expect(onStartBlank).toHaveBeenCalledTimes(1);
    await press("Try again", failed);
    await card("spy-buy-and-hold");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(examples).toHaveBeenCalledTimes(2);
  });

  it("Open a saved strategy opens the Strategy library", async () => {
    renderLanding();
    await press("Open a saved strategy");
    expect(screen.getByRole("dialog", { name: "Strategy library" })).toBeInTheDocument();
  });

  it("shows a never-saved draft first, with its name and when it last changed", async () => {
    const draft = { doc: documentForSave(blankV3Document("Breakout 50")), savedAt: new Date(2026, 11, 7, 9, 5).toISOString() };
    const { onContinue } = renderLanding({ draft });
    const waiting = screen.getByTestId("begin-draft");
    expect(waiting.textContent).toBe(
      'Continue your unsaved strategy“Breakout 50” was last changed at 7 Dec 2026, 09:05 and hasn\'t been saved.Continue',
    );
    expect(screen.getAllByRole("heading", { level: 2 })[0]!.textContent).toBe("Continue your unsaved strategy");
    await press("Continue", waiting);
    expect(onContinue).toHaveBeenCalledTimes(1);
  });

  it("Start blank asks before a waiting draft is replaced, and starts only on the answer", async () => {
    let agree = () => {};
    const beforeReplacingDraft = jest.fn((_from: "copy" | "blank", then: () => void) => void (agree = then));
    const { onStartBlank } = renderLanding({ beforeReplacingDraft });
    await press("Start blank");
    expect(beforeReplacingDraft).toHaveBeenCalledWith("blank", expect.any(Function));
    expect(onStartBlank).not.toHaveBeenCalled();
    agree();
    expect(onStartBlank).toHaveBeenCalledTimes(1);
  });
});

describe("where focus goes on New strategy (#1412)", () => {
  const heading = () => screen.getByRole("heading", { level: 1, name: "How do you want to begin?" });

  it("the page's heading at once; Tab goes on to its first control, and a slow examples answer leaves focus there", async () => {
    let serve: (answer: StrategyExample[]) => void = () => undefined;
    examples.mockReturnValue(new Promise((resolve) => (serve = resolve)));
    renderLanding({ choosing: true });
    expect(heading()).toHaveFocus();
    expect(heading()).toHaveAttribute("tabindex", "-1");
    await userEvent.tab();
    const first = screen.getByRole("button", { name: "Open a saved strategy" });
    expect(first).toHaveFocus();
    serve(served());
    await card("spy-buy-and-hold");
    expect(first).toHaveFocus();
  });

  it("a slow examples answer doesn't bring focus back once the person has left the heading", async () => {
    let serve: (answer: StrategyExample[]) => void = () => undefined;
    examples.mockReturnValue(new Promise((resolve) => (serve = resolve)));
    renderLanding({ choosing: true });
    await userEvent.click(document.body);
    expect(document.body).toHaveFocus();
    serve(served());
    await card("spy-buy-and-hold");
    expect(document.body).toHaveFocus();
  });
});

describe("Read it (#671)", () => {
  const readButton = (name: string) => screen.getByRole("button", { name: `Read it: ${name}` });

  it("back on the page, the example's own Read it has focus; without its card, the page's heading (#1402)", async () => {
    const view = renderLanding({ readingId: "trend-template-breakout" });
    await screen.findByTestId("example-read");
    await userEvent.click(screen.getByRole("button", { name: "Back to all the ways to begin" }));
    view.again({ readingId: null });
    expect(readButton(BREAKOUT)).toHaveFocus();
    view.again({ readingId: "liquid-rs-leaders" });
    await userEvent.click(screen.getByRole("button", { name: "Back to all the ways to begin" }));
    view.again({ readingId: null });
    expect(readButton(LEADERS)).toHaveFocus();
    await userEvent.click(document.body);
    // An example no longer served: its card is gone.
    view.again({ readingId: "retired-example" });
    view.again({ readingId: null });
    expect(screen.getByRole("heading", { name: "How do you want to begin?" })).toHaveFocus();
    expect(screen.getByRole("heading", { name: "How do you want to begin?" })).toHaveAttribute("tabindex", "-1");
  });

  it("Read it moves focus to the example's name, once; Tab goes on to Copy and edit (#1412)", async () => {
    let described: (answer: unknown) => void = () => undefined;
    (validateV3Document as jest.Mock).mockReturnValue(new Promise((resolve) => (described = resolve)));
    const view = renderLanding({ choosing: true });
    await press("Read it", await card("trend-template-breakout"));
    view.again({ choosing: true, readingId: "trend-template-breakout" });
    const name = screen.getByRole("heading", { level: 1, name: BREAKOUT });
    expect(name).toHaveFocus();
    expect(name).toHaveAttribute("tabindex", "-1");
    await userEvent.tab();
    const next = screen.getByRole("button", { name: /^Copy and edit/ });
    expect(next).toHaveFocus();
    // The rules' sentences arriving later doesn't take focus back.
    described({ valid: true, diagnostics: [], rules: RULES["trend-template-breakout"], expressions: EXPRESSIONS["trend-template-breakout"] });
    await screen.findByTestId("example-slot-universe");
    expect(next).toHaveFocus();
    // Back: that example's Read it, not the page's heading.
    view.again({ choosing: true, readingId: null });
    expect(readButton(BREAKOUT)).toHaveFocus();
  });

  it("asks for the example by address", async () => {
    const { onRead } = renderLanding();
    await press("Read it", await card("trend-template-breakout"));
    expect(onRead).toHaveBeenCalledWith("trend-template-breakout");
  });

  it("shows the five slots in order with every rule as its sentence, and nothing to edit", async () => {
    const { onRead } = renderLanding({ readingId: "trend-template-breakout" });
    const page = await screen.findByTestId("example-read");
    expect(within(page).getByRole("heading", { level: 1 }).textContent).toBe(BREAKOUT);
    await within(page).findByTestId("example-slot-universe");
    expect(within(page).getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Universe",
      "Alpha",
      "Portfolio",
      "Risk",
      "Execution",
    ]);
    const sentences = (slot: string) =>
      within(within(page).getByTestId(`example-slot-${slot}`))
        .queryAllByTestId("example-rule")
        .map((p) => p.textContent);
    expect(within(page).getByTestId("example-query").textContent).toBe(
      "where Trend Template, all 8 conditions met (yes/no) and Relative strength rating (percentile 0-100) is at least 80 and Close within 25% of the 52-week high (yes/no) and Close, unadjusted as traded (price) is at least 10 and Average daily dollar volume, 20 sessions (USD) is at least 10,000,000; order by Relative strength rating (percentile 0-100) desc, Ticker (text) asc; limit 50",
    );
    expect(sentences("universe")).toEqual(["when true: include the symbol"]);
    expect(sentences("alpha")).toEqual([
      "when Session high at a new 90-day high (yes/no): emit an up insight for 5 sessions with confidence Relative strength rating (percentile 0-100) / 100",
    ]);
    expect(sentences("risk")).toEqual([
      "when Current stop is known and Last close is below Current stop: sell all of the position; start a cooldown of 10 sessions",
      "when not (Current stop is known): set the stop at Average entry price - definition stop_distance",
      "when Gain in R is at least 2: set the stop at Average entry price",
      "when Gain in R is at least 3: sell 33% of the position",
      "when not (Close above the 50-day moving average (yes/no)): sell all of the position; start a cooldown of 10 sessions",
    ]);
    expect(sentences("execution")).toEqual(["when true: place a market order at the open, good for the day"]);
    for (const role of ["textbox", "combobox", "spinbutton", "checkbox", "tab"]) expect(within(page).queryByRole(role)).toBeNull();
    expect(within(page).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Back to all the ways to begin",
      "Copy and edit",
      "definition stop_distance",
    ]);
    await press("Back to all the ways to begin", page);
    expect(onRead).toHaveBeenCalledWith(null);
  });

  it("labels a definition in a sentence, and its formula can be read there", async () => {
    renderLanding({ readingId: "trend-template-breakout" });
    const risk = await screen.findByTestId("example-slot-risk");
    await press("definition stop_distance", risk);
    expect(within(risk).getAllByTestId("example-rule")[1]!.textContent).toBe(
      "when not (Current stop is known): set the stop at Average entry price - definition stop_distance (Average entry price × ((Average true range, 14 days, as a percent of close (percent) × parameter stop_atr (2)) / 100))",
    );
  });

  it("says a slot has no rules instead of leaving it out", async () => {
    renderLanding({ readingId: "liquid-rs-leaders" });
    expect((await screen.findByTestId("example-slot-risk")).textContent).toBe("RiskThis example has no Risk rules.");
  });

  it("says so in a rule's place when its sentence isn't served, and keeps the sentences that are", async () => {
    (validateV3Document as jest.Mock).mockImplementation(async () => {
      const rules = { ...RULES["trend-template-breakout"] };
      delete rules["risk.rule.r1"];
      delete rules["execution.rule.e1"];
      return { valid: true, diagnostics: [], rules, expressions: EXPRESSIONS["trend-template-breakout"] };
    });
    renderLanding({ readingId: "trend-template-breakout" });
    const lines = (slot: HTMLElement) => Array.from(slot.querySelectorAll("p")).map((p) => p.textContent);
    expect(lines(await screen.findByTestId("example-slot-risk"))).toEqual([
      "when Current stop is known and Last close is below Current stop: sell all of the position; start a cooldown of 10 sessions",
      "This rule's sentence couldn't be loaded.",
      "when Gain in R is at least 2: set the stop at Average entry price",
      "when Gain in R is at least 3: sell 33% of the position",
      "when not (Close above the 50-day moving average (yes/no)): sell all of the position; start a cooldown of 10 sessions",
    ]);
    // A slot whose every rule lacks a sentence doesn't look empty, and isn't said to have no rules.
    expect(screen.getByTestId("example-slot-execution").textContent).toBe("ExecutionThis rule's sentence couldn't be loaded.");
  });

  it.each(["universe.query.where", "universe.query.order_by[1].expr", "universe.query.limit"])(
    "says so in the query's place when %s isn't served, never a made-up word for it",
    async (missing) => {
      (validateV3Document as jest.Mock).mockImplementation(async () => {
        const expressions = { ...EXPRESSIONS["trend-template-breakout"] };
        delete expressions[missing];
        return { valid: true, diagnostics: [], rules: RULES["trend-template-breakout"], expressions };
      });
      renderLanding({ readingId: "trend-template-breakout" });
      const universe = await screen.findByTestId("example-slot-universe");
      expect(within(universe).getByTestId("example-query-unserved").textContent).toBe("The Universe query's sentence couldn't be loaded.");
      expect(within(universe).queryByTestId("example-query")).toBeNull();
      expect(universe.textContent).not.toMatch(/a filter|…/);
    },
  );

  it("goes back to the page, with the example's card there again", async () => {
    const view = renderLanding({ readingId: "trend-template-breakout" });
    await screen.findByTestId("example-read");
    view.again({ readingId: null });
    await card("trend-template-breakout");
    expect(screen.queryByTestId("example-read")).toBeNull();
  });
});

describe("Copy and edit (#671)", () => {
  it.each([
    ["its card", null],
    ["the page that reads it", "trend-template-breakout"],
  ])("from %s asks for a name, then opens a copy with the same rules and settings", async (_place, readingId) => {
    const original = read("examples/v3/trend-template-breakout.json");
    const { onOpenCopy, beforeReplacingDraft } = renderLanding({ readingId });
    await press("Copy and edit", readingId ? await screen.findByTestId("example-read") : await card("trend-template-breakout"));
    expect(beforeReplacingDraft).toHaveBeenCalledWith("copy", expect.any(Function));
    const dialog = await screen.findByRole("dialog", { name: "Name your copy" });
    expect(within(dialog).getByRole("textbox", { name: "Strategy name" })).toHaveValue(`Copy of ${BREAKOUT}`);
    expect(onOpenCopy).not.toHaveBeenCalled();
    await press("Create copy", dialog);
    // The example's document with the new name, and nothing else: no rule or setting added or dropped.
    expect(onOpenCopy).toHaveBeenCalledTimes(1);
    expect(onOpenCopy.mock.calls[0][0]).toEqual({ ...original, name: `Copy of ${BREAKOUT}` });
    // The example is unchanged: a second copy starts from the same document.
    const again = (await examples.mock.results[0]!.value).find((e: StrategyExample) => e.id === "trend-template-breakout");
    expect(again.document).toEqual(original);
  });

  it("Cancel leaves the page as it was, with nothing opened", async () => {
    const { onOpenCopy } = renderLanding();
    await press("Copy and edit", await card("spy-buy-and-hold"));
    await press("Cancel", await screen.findByRole("dialog", { name: "Name your copy" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onOpenCopy).not.toHaveBeenCalled();
  });

  it("asks nothing about a name while a waiting draft is still to be answered for", async () => {
    const { onOpenCopy } = renderLanding({ beforeReplacingDraft: jest.fn() });
    await press("Copy and edit", await card("spy-buy-and-hold"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onOpenCopy).not.toHaveBeenCalled();
  });
});

describe("Choose a screen (#431)", () => {
  const mine = (id: number, name: string, extra: object = {}) => ({ id, name, spec: SCREEN_QUERY, is_system: false, ...extra });

  it("lists the person's saved screens, and the chosen one starts the draft", async () => {
    screens.mockResolvedValue({
      screens: [mine(1, "Leaders above 80"), mine(2, "A shared template", { is_system: true }), mine(3, "Cheap and liquid")],
      unlisted: [],
      shared_catalog_available: true,
    });
    const { onUseScreen } = renderLanding();
    expect(screens).not.toHaveBeenCalled();
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    await waitFor(() =>
      expect(within(dialog).getAllByRole("radio").map((r) => r.closest("label")!.textContent)).toEqual(["Leaders above 80", "Cheap and liquid"]),
    );
    expect(within(dialog).getByRole("button", { name: "Use this screen" })).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("radio", { name: "Cheap and liquid" }));
    await press("Use this screen", dialog);
    expect(onUseScreen).toHaveBeenCalledTimes(1);
    expect(onUseScreen).toHaveBeenCalledWith(SCREEN_QUERY, "Cheap and liquid");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("with no saved screens says so and opens the Screener", async () => {
    const { onOpenScreener, onUseScreen } = renderLanding();
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    expect(await within(dialog).findByText("You have no saved screens yet. Save one in the Screener, then start from it here.")).toBeInTheDocument();
    await press("Open the Screener", dialog);
    expect(onOpenScreener).toHaveBeenCalledTimes(1);
    expect(onUseScreen).not.toHaveBeenCalled();
  });

  it("says the screens couldn't be loaded, and Try again loads them", async () => {
    screens.mockRejectedValueOnce(new Error("boom"));
    screens.mockResolvedValue({ screens: [mine(1, "Leaders above 80")], unlisted: [], shared_catalog_available: true });
    renderLanding();
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    expect((await within(dialog).findByRole("alert")).textContent).toBe("Your screens couldn't be loaded.");
    await press("Try again", dialog);
    expect(await within(dialog).findByRole("radio", { name: "Leaders above 80" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });
});

describe("with Learn on, each way to begin explains itself and does nothing else (#1405)", () => {
  const draft = { doc: documentForSave(blankV3Document("Breakout 50")), savedAt: new Date(2026, 11, 7, 9, 5).toISOString() };
  const explained = async (title: string) =>
    expect(await screen.findByRole("heading", { level: 2, name: title })).toBeInTheDocument();
  const nothingDone = (view: ReturnType<typeof renderLanding>) => {
    for (const handler of [view.onOpen, view.onRead, view.onContinue, view.beforeReplacingDraft, view.onOpenCopy, view.onStartBlank]) {
      expect(handler).not.toHaveBeenCalled();
    }
    expect(screen.queryByRole("dialog")).toBeNull();
  };

  it.each([
    ["Continue", "begin-draft", "Unsaved draft"],
    ["Read it", "example-spy-buy-and-hold", "Reading a strategy"],
    ["Copy and edit", "example-spy-buy-and-hold", "Working example"],
    ["Choose a screen", "begin-screen", "Beginning from a screen"],
    ["Start blank", "begin-blank", "Ways to begin"],
  ])("%s", async (button, place, title) => {
    const view = renderLanding({ draft }, learning);
    await card("spy-buy-and-hold");
    await press(button, screen.getByTestId(place));
    await explained(title);
    nothingDone(view);
  });

  it("Copy and edit, on the page that reads an example", async () => {
    const view = renderLanding({ readingId: "spy-buy-and-hold" }, learning);
    await press("Copy and edit", await screen.findByTestId("example-read"));
    await explained("Working example");
    nothingDone(view);
  });

  it.each(["Universe", "Alpha", "Portfolio", "Risk", "Execution"])("the example's %s card, by mouse and by keyboard", async (title) => {
    const view = renderLanding({ readingId: "spy-buy-and-hold" }, learning);
    const slot = await screen.findByTestId(`example-slot-${title.toLowerCase()}`);
    await userEvent.click(within(slot).getByRole("heading", { name: title }));
    expect(await screen.findByText(`What ${title} decides`)).toBeInTheDocument();
    nothingDone(view);
    await press("Copy and edit", screen.getByTestId("example-read"));
    expect(screen.queryByText(`What ${title} decides`)).toBeNull();
    const target = slot.closest<HTMLElement>("[data-learn]")!;
    target.focus();
    expect(target).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText(`What ${title} decides`)).toBeInTheDocument();
  });

  it("the button back to all the ways to begin explains nothing", async () => {
    renderLanding({ readingId: "spy-buy-and-hold" }, learning);
    await screen.findByTestId("example-slot-universe");
    expect(screen.getByRole("button", { name: "Back to all the ways to begin" }).closest("[data-learn]")).toBeNull();
  });
});
