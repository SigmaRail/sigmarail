/**
 * #1359: Strategies never replaces a never-saved draft without asking. #431: "New strategy" and
 * Strategies with nothing to reopen show "How do you want to begin?", where a draft waits and the
 * question is asked. The real pages behind the real addresses; only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { useState, type ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter, MemoryRouter, useLocation, useNavigate } from "react-router-dom";

import {
  fetchBacktestReport,
  fetchBacktestRuns,
  fetchBacktestSpecDetail,
  fetchBacktestSpecHead,
  saveBacktestSpec,
} from "../api/backtests";
import { fetchSavedScreens } from "../api/screens";
import { fetchStrategyExamples } from "../api/strategyExamples";
import { fetchV3Authoring, validateV3Document } from "../api/strategyV3";
import { writeLastStrategy } from "../lib/lastStrategy";
import { strategyIrIdFromPath } from "../routes";
import type { ScreenHandoff } from "../types";
import { BacktestView } from "./BacktestView";
import { draftKey, readDraft, writeDraft } from "./strategyV3/v3Draft";
import { blankV3Document, documentForSave } from "./strategyV3/v3Document";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("../api/backtests");
jest.mock("../api/live");
jest.mock("../api/evidence");
jest.mock("../api/screens", () => ({ fetchSavedScreens: jest.fn() }));
jest.mock("../api/strategyExamples", () => ({ fetchStrategyExamples: jest.fn() }));
jest.mock("../api/strategyV3", () => ({ fetchV3Authoring: jest.fn(), validateV3Document: jest.fn() }));
jest.mock("../lib/tenantRequest", () => ({ getActiveTenantId: () => "tenant-1" }));
jest.mock("./RunFilterBar", () => ({ ...jest.requireActual("./RunFilterBar"), RunFilterBar: () => null }));
jest.mock("./strategyV3/V3UniverseResults", () => ({ V3UniverseResults: () => null }));
jest.mock("./workbench/SpecLibraryModal", () => ({ SpecLibraryModal: () => null }));

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const AUTHORING = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8"));
const EXAMPLE = JSON.parse(readFileSync(join(SPEC, "examples/v3/trend-template-breakout.json"), "utf-8"));

const LANDING = "/en/strategies";
const BLANK = "/en/strategies?new=blank";
const CHOOSE = "/en/strategies?new=choose";
const FROM_EXAMPLE = "/en/strategies?new=example";
const SAVED = "/en/strategies/strat-1";
const TITLE = "You have an unsaved draft";

const detail = fetchBacktestSpecDetail as jest.Mock;
const startFromScreen = jest.fn();
const tabChange = jest.fn();

/** Hands a screen to the page, as the app does once a screen is chosen. */
let sendScreen: (screen: ScreenHandoff | null) => void;

function Page() {
  const [screenHandoff, setScreenHandoff] = useState<ScreenHandoff | null>(null);
  sendScreen = setScreenHandoff;
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <BacktestView
        activeTab={location.pathname.startsWith("/en/backtests") ? "runs" : "compose"}
        onTabChange={tabChange}
        savedScreenId={null}
        liveSpec={null}
        routeStrategyIrId={strategyIrIdFromPath(location.pathname)}
        onStartFromScreen={startFromScreen}
        screenHandoff={screenHandoff}
        onScreenHandoffDone={() => setScreenHandoff(null)}
      />
      <div data-testid="address">{location.pathname + location.search}</div>
      <button type="button" onClick={() => navigate(-1)}>
        Browser back
      </button>
      <button type="button" onClick={() => navigate(1)}>
        Browser forward
      </button>
      <input aria-label="Go to address" onChange={(event) => navigate(event.target.value)} />
    </>
  );
}

const page = (router: ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{router}</QueryClientProvider>);

function open(...entries: string[]) {
  return page(
    <MemoryRouter initialEntries={entries}>
      <Page />
    </MemoryRouter>,
  );
}

/** At the browser's own address, which the page reads while a navigation is under way. */
function openInBrowser(entry: string) {
  window.history.replaceState(null, "", entry);
  return page(
    <BrowserRouter>
      <Page />
    </BrowserRouter>,
  );
}

/** A never-saved draft already in the browser, written by another tab unless said otherwise. */
function store(name: string) {
  writeDraft(null, { doc: documentForSave(blankV3Document(name)), base: null, baseHash: null, savedAt: new Date(2026, 11, 7, 10, 5).toISOString() });
  const raw = JSON.parse(window.localStorage.getItem(draftKey(null))!);
  window.localStorage.setItem(draftKey(null), JSON.stringify({ ...raw, tab: "another-tab" }));
}

const stored = () => window.localStorage.getItem(draftKey(null));
const address = () => screen.getByTestId("address").textContent;
const question = () => screen.findByRole("alertdialog", { name: TITLE });
const noQuestion = () => expect(screen.queryByRole("alertdialog")).toBeNull();
const nameField = () => screen.findByRole("textbox", { name: "Name of this strategy" }) as Promise<HTMLInputElement>;
const goBack = () => fireEvent.click(screen.getByRole("button", { name: "Browser back", hidden: true }));
const goForward = () => fireEvent.click(screen.getByRole("button", { name: "Browser forward", hidden: true }));
const go = (to: string) => fireEvent.change(screen.getByRole("textbox", { name: "Go to address", hidden: true }), { target: { value: to } });
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

const NEW = "New strategy";
const BLANK_BUTTON = "Start blank";
const COPY_BUTTON = `Copy and edit: ${EXAMPLE.name}`;
const KEEP = "Keep my draft";
const OPEN_EXAMPLE = "Discard it and open the example";
const COPY_EXAMPLE = "Discard it and copy the example";
const START_BLANK = "Discard it and start blank";

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  (fetchV3Authoring as jest.Mock).mockResolvedValue(AUTHORING);
  (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [] });
  (fetchBacktestSpecHead as jest.Mock).mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1" });
  (fetchStrategyExamples as jest.Mock).mockResolvedValue([
    { id: "trend-template-breakout", name: EXAMPLE.name, description: "Buys breakouts and sells down a ladder.", document: EXAMPLE },
  ]);
  (fetchSavedScreens as jest.Mock).mockResolvedValue({
    screens: [{ id: 7, name: "Leaders above 80", spec: EXAMPLE.universe.query, is_system: false }],
    unlisted: [],
    shared_catalog_available: true,
  });
  detail.mockImplementation(async (id: string) => ({
    ir_id: id,
    title: EXAMPLE.name,
    schema_status: "v3",
    spec: id === "strat-1" ? { ...EXAMPLE, name: "Saved one" } : EXAMPLE,
    ir_content_hash: "h1",
  }));
});

/** "How do you want to begin?", with the examples arrived. */
const beginPage = async () => {
  await screen.findByRole("heading", { name: "How do you want to begin?" });
  await screen.findByRole("button", { name: COPY_BUTTON });
};
const draftCard = () => screen.getByTestId("begin-draft");

describe("Strategies with nothing to reopen (#431)", () => {
  it("shows how to begin, and creates nothing until the person chooses", async () => {
    open(LANDING);
    await beginPage();
    expect(address()).toBe(LANDING);
    expect(stored()).toBeNull();
    expect(saveBacktestSpec).not.toHaveBeenCalled();
    expect(detail).not.toHaveBeenCalled();
    expect(screen.queryByRole("textbox", { name: "Name of this strategy" })).toBeNull();
  });

  it("Start blank opens a strategy with no rules in any slot", async () => {
    open(LANDING);
    await beginPage();
    await press(BLANK_BUTTON);
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await nameField()).value).toBe("Untitled strategy");
    noQuestion();
    fireEvent.change(await nameField(), { target: { value: "Mine" } });
    await waitFor(() => expect(readDraft(null)?.doc.name).toBe("Mine"));
    const doc = readDraft(null)!.doc;
    expect([doc.universe.rules, doc.alpha.rules, doc.portfolio.rules, doc.execution.rules].map((rules) => rules ?? [])).toEqual([[], [], [], []]);
    expect((doc.risk as { rules?: unknown[] }).rules ?? []).toEqual([]);
  });

  it("Copy and edit asks for a name and opens the example's document under it; saved unedited, it is the example renamed (#671)", async () => {
    (saveBacktestSpec as jest.Mock).mockImplementation(async (body) => ({ ...body, ir_content_hash: "h2", schema_status: "v3" }));
    open(LANDING);
    await beginPage();
    await press(COPY_BUTTON);
    const dialog = await screen.findByRole("dialog", { name: "Name your copy" });
    const name = within(dialog).getByRole("textbox", { name: "Strategy name" });
    expect(name).toHaveValue(`Copy of ${EXAMPLE.name}`);
    expect(address()).toBe(LANDING);
    await userEvent.clear(name);
    await userEvent.type(name, "My breakout");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await nameField()).value).toBe("My breakout");
    // The page that asked is gone: the strategy's name, this page's heading, has focus (#1402).
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Name of this strategy" })).toHaveFocus());
    // The example itself was not opened or saved over: the copy is a new strategy.
    expect(detail).not.toHaveBeenCalled();
    // The check is asked about the same document: the example under its new name.
    await waitFor(() => expect(validateV3Document).toHaveBeenCalledWith({ ...EXAMPLE, name: "My breakout" }), { timeout: 2000 });
    await press("Save");
    await waitFor(() => expect(saveBacktestSpec).toHaveBeenCalledTimes(1));
    const sent = (saveBacktestSpec as jest.Mock).mock.calls[0][0];
    expect(sent.spec).toEqual({ ...EXAMPLE, name: "My breakout" });
    expect(sent.ir_id).not.toBe("trend-template-breakout");
  });

  it("Read it opens the example by address, and Back to all the ways to begin returns", async () => {
    (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [], rules: { "execution.rule.e1": "when true: place a market order at the open, good for the day" } });
    open(LANDING);
    await beginPage();
    await press(`Read it: ${EXAMPLE.name}`);
    await waitFor(() => expect(address()).toBe(`${CHOOSE}&example=trend-template-breakout`));
    const page = await screen.findByTestId("example-read");
    expect((await within(page).findByTestId("example-slot-execution")).textContent).toBe(
      "Executionwhen true: place a market order at the open, good for the day",
    );
    await press("Back to all the ways to begin");
    await waitFor(() => expect(address()).toBe(CHOOSE));
    await beginPage();
    expect(screen.getByRole("button", { name: `Read it: ${EXAMPLE.name}` })).toHaveFocus();
    // The browser's own Back returns to the example.
    goBack();
    await screen.findByTestId("example-read");
  });

  it("a chosen screen starts a draft the way Screens does, and Open the Screener goes there", async () => {
    open(LANDING);
    await beginPage();
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Leaders above 80" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this screen" }));
    expect(startFromScreen).toHaveBeenCalledTimes(1);
    // No draft was in the way, and the page says so, so nothing asks a second time.
    expect(startFromScreen).toHaveBeenCalledWith(EXAMPLE.universe.query, "Leaders above 80", "none");

    (fetchSavedScreens as jest.Mock).mockResolvedValue({ screens: [], unlisted: [], shared_catalog_available: true });
    cleanup();
    open(LANDING);
    await beginPage();
    await press("Choose a screen");
    await userEvent.click(await screen.findByRole("button", { name: "Open the Screener" }));
    expect(tabChange).toHaveBeenCalledWith("screens");
  });
});

describe("the Strategies address with a last strategy to reopen (#1402)", () => {
  beforeEach(() => writeLastStrategy("strat-1"));

  it("with no draft, reopens it", async () => {
    open(LANDING);
    await waitFor(() => expect(address()).toBe(SAVED));
    expect((await nameField()).value).toBe("Saved one");
  });

  it("with a never-saved draft waiting, shows how to begin with the draft first and opens neither", async () => {
    store("Other tab's idea");
    const before = stored();
    open(LANDING);
    await beginPage();
    expect(address()).toBe(LANDING);
    expect(screen.getAllByRole("heading", { level: 2 })[0]!.textContent).toBe("Continue your unsaved strategy");
    expect(draftCard().textContent).toContain("Other tab's idea");
    expect(stored()).toBe(before);
    expect(detail).not.toHaveBeenCalled();
    await press("Continue");
    expect((await nameField()).value).toBe("Other tab's idea");
  });

  it.each([
    ["the browser stored", false],
    ["the browser couldn't store", true],
  ])("from the draft's own page right after typing, the draft %s waits there with every letter", async (_how, full) => {
    const blocked = full
      ? jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
          throw new Error("QuotaExceededError");
        })
      : null;
    try {
      open(BLANK);
      fireEvent.change(await nameField(), { target: { value: "Just typed" } });
      go(LANDING);
      await beginPage();
      expect(address()).toBe(LANDING);
      expect(draftCard().textContent).toContain("Just typed");
      expect(detail).not.toHaveBeenCalled();
    } finally {
      blocked?.mockRestore();
    }
  });
});

describe.each([
  ["a blank strategy with the draft on offer", BLANK],
  ["a saved strategy", SAVED],
])("New strategy from %s (#431)", (_place, from) => {
  it("opens how to begin and asks nothing: the draft waits there, unchanged", async () => {
    store("Other tab's idea");
    const before = stored();
    open(from);
    // With a draft on offer the page's own name isn't there yet; the button is.
    await userEvent.click(await screen.findByRole("button", { name: NEW }));
    await waitFor(() => expect(address()).toBe(CHOOSE));
    await beginPage();
    // The button that asked is gone: the page's heading has focus (#1412).
    expect(screen.getByRole("heading", { name: "How do you want to begin?" })).toHaveFocus();
    noQuestion();
    expect(stored()).toBe(before);
    expect(draftCard().textContent).toBe(
      `Continue your unsaved strategy“Other tab's idea” was last changed at 7 Dec 2026, 10:05 and hasn't been saved.Continue`,
    );
  });

  it("the browser's Back returns to the strategy that was open", async () => {
    open(from);
    await nameField();
    await press(NEW);
    await beginPage();
    goBack();
    await waitFor(() => expect(address()).toBe(from));
    expect((await nameField()).value).toBe(from === SAVED ? "Saved one" : "Untitled strategy");
  });
});

describe.each([
  ["Strategies with nothing to reopen", LANDING],
  ["New strategy on a blank strategy", BLANK],
  ["New strategy on a saved strategy", SAVED],
])("a draft waits on how to begin, reached by %s (#431, #1359)", (_place, from) => {
  const here = from === LANDING ? LANDING : CHOOSE;
  const begin = async () => {
    open(from);
    if (from !== LANDING) await userEvent.click(await screen.findByRole("button", { name: NEW }));
    await beginPage();
  };

  it("Continue opens it in the editor, as it was", async () => {
    store("Other tab's idea");
    const kept = readDraft(null)!.doc;
    await begin();
    await press("Continue");
    await waitFor(() => expect(address()).toBe(BLANK));
    await waitFor(async () => expect((await nameField()).value).toBe("Other tab's idea"));
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    expect(readDraft(null)?.doc).toEqual(kept);
    // The button that opened it is gone, so its name takes focus.
    await waitFor(async () => expect(await nameField()).toHaveFocus());
  });

  it.each([
    [BLANK_BUTTON, "Starting a blank strategy discards it"],
    [COPY_BUTTON, "Copying this example discards it"],
  ])("%s names the draft, and nothing moves until the answer", async (button, consequence) => {
    store("Other tab's idea");
    const before = stored();
    await begin();
    await press(button);
    expect((await question()).textContent).toContain(`“Other tab's idea” isn't saved. ${consequence}, and it can't be brought back.`);
    expect(address()).toBe(here);
    expect(stored()).toBe(before);
    expect(screen.queryByRole("dialog", { name: "Name your copy" })).toBeNull();
  });

  it.each([
    ["Escape", BLANK_BUTTON],
    ["Escape", COPY_BUTTON],
    [KEEP, BLANK_BUTTON],
    [KEEP, COPY_BUTTON],
  ])("%s after %s leaves the draft unchanged and still waiting on the page", async (answer, button) => {
    store("Other tab's idea");
    const before = stored();
    await begin();
    await press(button);
    await question();
    if (answer === "Escape") await userEvent.keyboard("{Escape}");
    else await press(KEEP);
    await waitFor(noQuestion);
    expect(address()).toBe(here);
    expect(stored()).toBe(before);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(draftCard().textContent).toContain(`“Other tab's idea” was last changed at 7 Dec 2026, 10:05`);
    await waitFor(() => expect(screen.getByRole("button", { name: button })).toHaveFocus());
  });

  it("Discard starts blank with the draft gone", async () => {
    store("Other tab's idea");
    await begin();
    await press(BLANK_BUTTON);
    await question();
    await press(START_BLANK);
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await nameField()).value).toBe("Untitled strategy");
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    expect(stored()).toBeNull();
  });

  it("Discard for a copy keeps the draft until the copy is made", async () => {
    store("Other tab's idea");
    const before = stored();
    await begin();
    await press(COPY_BUTTON);
    await question();
    await press(COPY_EXAMPLE);
    const dialog = await screen.findByRole("dialog", { name: "Name your copy" });
    expect(stored()).toBe(before);
    // Cancelling the name is not an answer to lose the draft by.
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: COPY_BUTTON })).toHaveFocus());
    expect(stored()).toBe(before);
    expect(address()).toBe(here);

    await press(COPY_BUTTON);
    await question();
    await press(COPY_EXAMPLE);
    await userEvent.click(within(await screen.findByRole("dialog", { name: "Name your copy" })).getByRole("button", { name: "Create copy" }));
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`);
    noQuestion();
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    // The copy is now the never-saved draft; the one discarded is gone.
    await waitFor(() => expect(readDraft(null)?.doc).toEqual({ ...EXAMPLE, name: `Copy of ${EXAMPLE.name}` }));
  });
});

it("New strategy leaves a saved strategy's own unsaved edits kept, and Continue opens the other draft (#1359)", async () => {
  store("Other tab's idea");
  open(SAVED);
  fireEvent.change(await nameField(), { target: { value: "Edited just now" } });
  await press(NEW);
  await beginPage();
  await press("Continue");
  await waitFor(async () => expect((await nameField()).value).toBe("Other tab's idea"));
  expect(readDraft("strat-1")?.doc.name).toBe("Edited just now");
});

it("edits held back from another tab's are written when New strategy leaves the strategy (#476, #1359)", async () => {
  open(SAVED);
  fireEvent.change(await nameField(), { target: { value: "Mine" } });
  const key = draftKey("strat-1");
  const theirs = JSON.stringify({ doc: { ...EXAMPLE, name: "Theirs" }, base: EXAMPLE, baseHash: "h1", savedAt: "2026-12-07T11:00:00Z", tab: "another-tab" });
  window.localStorage.setItem(key, theirs);
  act(() => void window.dispatchEvent(new StorageEvent("storage", { key, newValue: theirs })));
  await screen.findByTestId("other-tab");
  expect(readDraft("strat-1")?.doc.name).toBe("Theirs");
  await press(NEW);
  await beginPage();
  expect(readDraft("strat-1")?.doc.name).toBe("Mine");
});

describe("typing while a new strategy is being saved (#1373)", () => {
  const settleDraft = () => act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
  const badge = (text: string) => within(screen.getByTestId("strategy-header")).getByText(text);
  let irId = "";

  /** The server keeps what is saved, and gives it back when it is opened. */
  async function saveWhileOpen(typedDuringSave: string | null, wait = false, beforeAnswer?: () => Promise<void>, before?: () => Promise<void>, stays = false) {
    let answer!: () => void;
    let hash = 1;
    let kept: unknown = null;
    (saveBacktestSpec as jest.Mock).mockImplementation(({ ir_id, spec }) => {
      const reply = () => {
        irId = ir_id;
        kept = spec;
        hash += 1;
        return { ir_id, spec, ir_content_hash: `h${hash}`, schema_status: "v3" };
      };
      return hash === 1 ? new Promise((resolve) => (answer = () => resolve(reply()))) : Promise.resolve(reply());
    });
    detail.mockImplementation(async (id: string) => ({ ir_id: id, schema_status: "v3", spec: kept, ir_content_hash: `h${hash}` }));
    (fetchBacktestSpecHead as jest.Mock).mockImplementation(async (id: string) => ({ ir_id: id, ir_content_hash: `h${hash}` }));
    const view = open(BLANK);
    await before?.();
    fireEvent.change(await nameField(), { target: { value: "Being saved" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveBacktestSpec).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    const field = await nameField();
    field.focus();
    if (typedDuringSave) fireEvent.change(field, { target: { value: typedDuringSave } });
    if (wait) await settleDraft();
    await beforeAnswer?.();
    const at = address();
    await act(async () => answer());
    await waitFor(() => expect(address()).toBe(stays ? at : `/en/strategies/${irId}`));
    await act(async () => new Promise((resolve) => setTimeout(resolve, 50)));
    return { ...view, field };
  }

  it.each([
    ["just before the answer", false],
    ["long enough to be kept as a draft first", true],
  ])("the later edit, typed %s, stays as an unsaved change on the saved strategy", async (_when, wait) => {
    const { field, unmount } = await saveWhileOpen("Typed meanwhile", wait);
    // The same field, still in use: nothing was loaded over it.
    expect(await nameField()).toBe(field);
    expect(field).toHaveFocus();
    expect(field.value).toBe("Typed meanwhile");
    badge("Unsaved changes");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    expect(stored()).toBeNull();
    await settleDraft();
    expect(stored()).toBeNull();
    expect(readDraft(irId)).toMatchObject({ doc: { name: "Typed meanwhile" }, base: { name: "Being saved" }, baseHash: "h2" });

    // A reload before the second Save offers it back.
    unmount();
    const again = open(`/en/strategies/${irId}`);
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameField()).value).toBe("Typed meanwhile");
    await press("Save");
    await waitFor(() => expect(saveBacktestSpec).toHaveBeenCalledTimes(2));
    expect((saveBacktestSpec as jest.Mock).mock.calls[1][0]).toMatchObject({ ir_id: irId, title: "Typed meanwhile", expected_hash: "h2" });
    await waitFor(() => badge("Saved"));
    again.unmount();
    open(`/en/strategies/${irId}`);
    expect((await nameField()).value).toBe("Typed meanwhile");
    expect(screen.queryByTestId("draft-offer")).toBeNull();
  }, 15_000);

  /** Leaves the editor for Runs while the save is under way. */
  const openRuns = async () => {
    go("/en/backtests");
    await waitFor(() => expect(screen.queryByTestId("strategy-header")).toBeNull());
  };

  it("the later edit is kept under the saved strategy when the editor was left before the answer", async () => {
    await saveWhileOpen("Typed meanwhile", false, async () => {
      await openRuns();
      expect(readDraft(null)?.doc.name).toBe("Typed meanwhile");
    });
    expect(readDraft(irId)).toMatchObject({ doc: { name: "Typed meanwhile" }, base: { name: "Being saved" }, baseHash: "h2" });
    expect(stored()).toBeNull();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameField()).value).toBe("Typed meanwhile");
    badge("Unsaved changes");
  });

  it("an earlier version kept before the save isn't left behind when the editor was left before the answer", async () => {
    const earlier = async () => {
      fireEvent.change(await nameField(), { target: { value: "Earlier name" } });
      await settleDraft();
      expect(readDraft(null)?.doc.name).toBe("Earlier name");
    };
    await saveWhileOpen(null, false, openRuns, earlier);
    expect(stored()).toBeNull();
    expect(readDraft(irId)).toBeNull();
  });

  it("a second new strategy being written when the answer comes stays on the page, new and kept", async () => {
    await saveWhileOpen(null, false, async () => {
      await press(NEW);
      await beginPage();
      await press(BLANK_BUTTON);
      await question();
      await press(START_BLANK);
      fireEvent.change(await nameField(), { target: { value: "Second" } });
      await settleDraft();
    }, undefined, true);
    expect((await nameField()).value).toBe("Second");
    expect(readDraft(null)?.doc.name).toBe("Second");
    expect(readDraft(irId)).toBeNull();
    expect((saveBacktestSpec as jest.Mock).mock.calls[0][0]).toMatchObject({ ir_id: irId, title: "Being saved" });
  });

  it("the same draft continued before the answer comes becomes the saved strategy, not a second copy", async () => {
    await saveWhileOpen(null, false, async () => {
      await press(NEW);
      await beginPage();
      await press("Continue");
      expect((await nameField()).value).toBe("Being saved");
      await settleDraft();
    });
    expect((await nameField()).value).toBe("Being saved");
    badge("Saved");
    expect(stored()).toBeNull();
  });

  it("another new strategy begun after leaving stays kept as its own when the answer comes", async () => {
    let begun: string | null = null;
    await saveWhileOpen("Typed meanwhile", false, async () => {
      await openRuns();
      writeDraft(null, { doc: documentForSave(blankV3Document("Begun since")), base: null, baseHash: null, savedAt: "2026-12-07T10:05:00.000Z" });
      begun = stored();
    });
    expect(stored()).toBe(begun);
    expect(readDraft(irId)?.doc.name).toBe("Typed meanwhile");
  });

  it("with nothing typed meanwhile it reads Saved and keeps no draft", async () => {
    await saveWhileOpen(null);
    expect((await nameField()).value).toBe("Being saved");
    badge("Saved");
    await settleDraft();
    expect(stored()).toBeNull();
    expect(readDraft(irId)).toBeNull();
  });

  it("a save that fails leaves everything typed, and keeps it in the browser", async () => {
    let fail!: () => void;
    (saveBacktestSpec as jest.Mock).mockImplementationOnce(() => new Promise((_resolve, reject) => (fail = () => reject(new Error("offline")))));
    open(BLANK);
    fireEvent.change(await nameField(), { target: { value: "Being saved" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveBacktestSpec).toHaveBeenCalledTimes(1));
    await act(async () => fail());
    expect((await nameField()).value).toBe("Being saved");
    await settleDraft();
    expect(readDraft(null)?.doc.name).toBe("Being saved");
  });
});

describe("two tabs, each with a new strategy of its own (#1366)", () => {
  const settleDraft = () => act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
  const NOTICE =
    "This browser is already keeping another unsaved new strategy, “Tab A's idea”, and it can keep only one. " +
    "Your edits here will be lost if you reload or close this tab. Save this strategy to keep them.";

  /** This is tab B: open and blank before tab A kept its strategy, then edited. */
  async function typedInB(openPage: (address: string) => ReturnType<typeof open> = open) {
    const view = openPage(BLANK);
    await nameField();
    store("Tab A's idea");
    const kept = stored();
    fireEvent.change(await nameField(), { target: { value: "Tab B's idea" } });
    await settleDraft();
    return { ...view, kept };
  }

  it.each([
    ["starting blank", BLANK_BUTTON, START_BLANK],
    ["copying an example", COPY_BUTTON, COPY_EXAMPLE],
  ])("B's own edits discarded by %s: A's strategy stays kept", async (_how, button, agree) => {
    const { kept } = await typedInB();
    await press(NEW);
    await beginPage();
    expect(draftCard().textContent).toContain("“Tab B's idea”");
    await press(button);
    expect((await question()).textContent).toContain("“Tab B's idea” isn't saved.");
    await press(agree);
    if (button === COPY_BUTTON)
      await userEvent.click(within(await screen.findByRole("dialog", { name: "Name your copy" })).getByRole("button", { name: "Create copy" }));
    await waitFor(() => expect(address()).toBe(BLANK));
    await settleDraft();
    expect(stored()).toBe(kept);
  });

  it("a draft edited in its own tab after the question named it is not discarded", async () => {
    store("Tab A's idea");
    open(LANDING);
    await beginPage();
    await press(COPY_BUTTON);
    await question();
    await press(COPY_EXAMPLE);
    const dialog = await screen.findByRole("dialog", { name: "Name your copy" });
    store("Tab A went on");
    const kept = stored();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Strategy name" }), " 2");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
    await waitFor(() => expect(address()).toBe(BLANK));
    await settleDraft();
    expect(stored()).toBe(kept);
  });

  it("opening a saved strategy from B, B's edits still wait on how to begin", async () => {
    const { kept } = await typedInB();
    go(SAVED);
    await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
    expect(stored()).toBe(kept);
    await press(NEW);
    await beginPage();
    expect(draftCard().textContent).toContain("“Tab B's idea”");
    await press("Continue");
    await waitFor(async () => expect((await nameField()).value).toBe("Tab B's idea"));
    expect((await screen.findByTestId("new-draft-elsewhere")).textContent).toBe(NOTICE);
  });

  it("B's own edits discarded for a screen: A's strategy stays kept", async () => {
    const { kept } = await typedInB(openInBrowser);
    await press(NEW);
    await beginPage();
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Leaders above 80" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this screen" }));
    expect((await question()).textContent).toContain("“Tab B's idea” isn't saved.");
    startFromScreen.mockImplementation((query, name, answer) => {
      sendScreen({ id: 1, query, name, draft: answer });
      go(LANDING);
    });
    await press("Discard it and start a new one");
    await waitFor(async () => expect((await nameField()).value).toBe("Leaders above 80"));
    await settleDraft();
    expect(stored()).toBe(kept);
    startFromScreen.mockReset();
    window.history.replaceState(null, "", "/");
  });
});

describe("Discard answers one question, about the draft it named (#1359)", () => {
  /** At the example's address, "Discard it and open the example" is chosen and the example is still loading. */
  async function discardedAndLoading() {
    store("Left behind");
    let settle!: { arrive: () => void; fail: () => void };
    detail.mockImplementationOnce(
      () =>
        new Promise((resolve, reject) => {
          settle = {
            arrive: () => resolve({ ir_id: "trend-template-breakout", schema_status: "v3", spec: EXAMPLE }),
            fail: () => reject(new Error("boom")),
          };
        }),
    );
    open(FROM_EXAMPLE);
    await question();
    await press(OPEN_EXAMPLE);
    await waitFor(() => expect(detail).toHaveBeenCalledTimes(1));
    return settle;
  }

  it("the example failed and the draft was edited since: Try again asks again", async () => {
    (await discardedAndLoading()).fail();
    const failed = await screen.findByTestId("strategy-load-error");
    store("Edited since");
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect((await question()).textContent).toContain('“Edited since” isn\'t saved.');
    expect(detail).toHaveBeenCalledTimes(1);
    expect(readDraft(null)?.doc.name).toBe("Edited since");
  });

  it("the example failed and the draft is as it was: Try again goes on with the answer given", async () => {
    (await discardedAndLoading()).fail();
    const failed = await screen.findByTestId("strategy-load-error");
    expect(readDraft(null)?.doc.name).toBe("Left behind");
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`);
    noQuestion();
    expect(stored()).toBeNull();
  });

  it("the draft was edited while the example loaded: it asks again instead of deleting the edits", async () => {
    const settle = await discardedAndLoading();
    store("Edited since");
    settle.arrive();
    expect((await question()).textContent).toContain('“Edited since” isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Edited since");
  });
});

describe("the draft open on the page (#1359, #431)", () => {
  async function typed(name: string, from = BLANK) {
    const view = open(from);
    const field = await nameField();
    fireEvent.change(field, { target: { value: name } });
    return view;
  }

  it("New strategy right after typing: the draft that waits has every letter, here and after a reload", async () => {
    const { unmount } = await typed("Typed just now");
    fireEvent.click(screen.getByRole("button", { name: NEW }));
    await beginPage();
    expect(draftCard().textContent).toContain('“Typed just now” was last changed at');
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
    await press("Continue");
    expect((await nameField()).value).toBe("Typed just now");
    unmount();
    open(BLANK);
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameField()).value).toBe("Typed just now");
  });

  it("a click outside the question changes nothing", async () => {
    await typed("Mine");
    await press(NEW);
    await beginPage();
    await press(BLANK_BUTTON);
    const dialog = await question();
    fireEvent.pointerDown(document.querySelector('[data-state="open"][aria-hidden="true"]') ?? document.body);
    fireEvent.click(document.body);
    expect(dialog).toBeInTheDocument();
    expect(address()).toBe(CHOOSE);
    expect(readDraft(null)?.doc.name).toBe("Mine");
  });

  it("an edited copy of the example is a draft too: it waits, and copying again asks first", async () => {
    await typed("My version", FROM_EXAMPLE);
    await press(NEW);
    await beginPage();
    expect(draftCard().textContent).toContain('“My version” was last changed at');
    await press(COPY_BUTTON);
    expect((await question()).textContent).toContain('“My version” isn\'t saved. Copying this example discards it');
  });

  it("a draft the browser couldn't store still waits, is asked about, and Continue has it", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      expect(draftCard().textContent).toContain('“Not stored” was last changed at');
      await press(BLANK_BUTTON);
      expect((await question()).textContent).toContain('“Not stored” isn\'t saved.');
      await press(KEEP);
      await waitFor(noQuestion);
      await press("Continue");
      await waitFor(() => expect(address()).toBe(BLANK));
      expect((await nameField()).value).toBe("Not stored");
    } finally {
      full.mockRestore();
    }
  });

  const chooseScreen = async () => {
    await press("Choose a screen");
    const dialog = await screen.findByRole("dialog", { name: "Choose a screen" });
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Leaders above 80" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this screen" }));
  };
  const SCREEN_QUESTION =
    '“Not stored” isn\'t saved. You can put the screen “Leaders above 80” in its Universe, or discard the draft and start a new one.';

  it("a screen chosen over a draft the browser couldn't store asks first, and Keep leaves it waiting", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      await chooseScreen();
      expect((await question()).textContent).toContain(SCREEN_QUESTION);
      expect(startFromScreen).not.toHaveBeenCalled();
      await press(KEEP);
      await waitFor(noQuestion);
      expect(startFromScreen).not.toHaveBeenCalled();
      await waitFor(() => expect(screen.getByRole("button", { name: "Choose a screen" })).toHaveFocus());
      expect(address()).toBe(CHOOSE);
      expect(draftCard().textContent).toContain('“Not stored” was last changed at');
      // Asked again, Discard hands the screen on with the answer, so nothing asks twice.
      await chooseScreen();
      await question();
      await press("Discard it and start a new one");
      expect(startFromScreen).toHaveBeenCalledTimes(1);
      expect(startFromScreen).toHaveBeenCalledWith(EXAMPLE.universe.query, "Leaders above 80", "discard");
    } finally {
      full.mockRestore();
    }
  });

  it("a screen chosen over a stored draft asks on the page, and hands on the answer", async () => {
    store("Other tab's idea");
    const before = stored();
    open(CHOOSE);
    await beginPage();
    await chooseScreen();
    expect((await question()).textContent).toContain(
      '“Other tab\'s idea” isn\'t saved. You can put the screen “Leaders above 80” in its Universe, or discard the draft and start a new one.',
    );
    expect(startFromScreen).not.toHaveBeenCalled();
    await press("Use the screen in this draft");
    expect(startFromScreen).toHaveBeenCalledWith(EXAMPLE.universe.query, "Leaders above 80", "use");
    expect(stored()).toBe(before);
  });

  it("the browser's Back from how to begin opens a draft the browser couldn't store, as it was", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      goBack();
      await waitFor(() => expect(address()).toBe(BLANK));
      await waitFor(async () => expect((await nameField()).value).toBe("Not stored"));
      // It is still the draft in hand: New strategy shows it waiting again.
      await press(NEW);
      await beginPage();
      expect(draftCard().textContent).toContain('“Not stored” was last changed at');
    } finally {
      full.mockRestore();
    }
  });

  it("Back, then Forward: a draft the browser couldn't store still waits on how to begin", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      goBack();
      await waitFor(async () => expect((await nameField()).value).toBe("Not stored"));
      goForward();
      await beginPage();
      await waitFor(() => expect(draftCard().textContent).toContain('“Not stored” was last changed at'));
      await press("Continue");
      await waitFor(async () => expect((await nameField()).value).toBe("Not stored"));
    } finally {
      full.mockRestore();
    }
  });

  it("leaving for Runs and coming back: a draft the browser couldn't store is opened again", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      go("/en/backtests");
      await waitFor(() => expect(address()).toBe("/en/backtests"));
      goBack();
      await waitFor(() => expect(address()).toBe(BLANK));
      await waitFor(async () => expect((await nameField()).value).toBe("Not stored"));
    } finally {
      full.mockRestore();
    }
  });

  it("a saved strategy opened while a draft the browser couldn't store waits: New strategy still shows the draft", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      go(SAVED);
      await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
      await press(NEW);
      await beginPage();
      expect(draftCard().textContent).toContain('“Not stored” was last changed at');
    } finally {
      full.mockRestore();
    }
  });

  describe("an older stored draft and a newer one the browser couldn't store", () => {
    let full: jest.SpyInstance | null = null;
    const storageFails = () => {
      full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
        throw new Error("QuotaExceededError");
      });
    };
    const storageWorks = () => {
      full?.mockRestore();
      full = null;
    };
    afterEach(storageWorks);
    const rename = async (name: string) => {
      fireEvent.change(await nameField(), { target: { value: name } });
      await act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
    };

    it("the card and Continue have the newer one", async () => {
      await typed("First");
      await act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
      expect(readDraft(null)?.doc.name).toBe("First");
      storageFails();
      await rename("Second");
      expect(readDraft(null)?.doc.name).toBe("First");
      await press(NEW);
      await beginPage();
      expect(draftCard().textContent).toContain('“Second” was last changed at');
      await press("Continue");
      await waitFor(async () => expect((await nameField()).value).toBe("Second"));
    });

    it("once storing works again and a newer draft is stored, that one is offered", async () => {
      storageFails();
      await typed("Not stored");
      await press(NEW);
      await beginPage();
      go(SAVED);
      await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
      storageWorks();
      // This tab stores a newer never-saved draft while the first is still held.
      writeDraft(null, { doc: { ...EXAMPLE, name: "Stored later" }, base: null, baseHash: null, savedAt: new Date(Date.now() + 60_000).toISOString() } as never);
      await press(NEW);
      await beginPage();
      expect(draftCard().textContent).toContain('“Stored later” was last changed at');
      await press("Continue");
      await waitFor(async () => expect((await nameField()).value).toBe("Stored later"));
    });

    it("another tab stores a draft while this one's isn't stored: Runs and back opens this tab's", async () => {
      storageFails();
      await typed("Mine");
      storageWorks();
      store("Theirs");
      storageFails();
      go("/en/backtests");
      await waitFor(() => expect(address()).toBe("/en/backtests"));
      goBack();
      await waitFor(() => expect(address()).toBe(BLANK));
      await waitFor(async () => expect((await nameField()).value).toBe("Mine"));
    });
  });

  it("Back to the example with a draft the browser couldn't store: Keep still has it", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      open(FROM_EXAMPLE, BLANK);
      fireEvent.change(await nameField(), { target: { value: "Not stored" } });
      goBack();
      expect((await question()).textContent).toContain('“Not stored” isn\'t saved.');
      await press(KEEP);
      await waitFor(() => expect(address()).toBe(BLANK));
      await waitFor(async () => expect((await nameField()).value).toBe("Not stored"));
    } finally {
      full.mockRestore();
    }
  });
});

describe("a field added to Universe from a rule (#1360)", () => {
  const TITLE_50 = "50-day simple moving average (price)";
  const UNDO = `Undo adding ${TITLE_50} to Universe`;
  const place = (path: string) => [...document.querySelectorAll<HTMLElement>("[data-path]")].find((e) => e.dataset.path === path)!;
  const CONFIDENCE = "alpha.rules[id=a1].then[0].confidence";

  /** On a fresh copy of the example, the entry rule's confidence reads the 50-day average, which Universe doesn't return. */
  async function pickField(from = FROM_EXAMPLE) {
    open(from);
    await nameField();
    await userEvent.click(screen.getByRole("tab", { name: /Alpha/ }));
    await userEvent.click(place(`${CONFIDENCE}:open`));
    await userEvent.click(within(place(`${CONFIDENCE}.left:field`)).getByRole("button"));
    await userEvent.type(screen.getByRole("combobox", { name: "Find a field" }), "sma50d");
    await userEvent.click(screen.getByRole("option", { name: new RegExp(`^${TITLE_50.replace(/[()]/g, "\\$&")}`) }));
    expect(screen.getByRole("button", { name: UNDO })).toBeInTheDocument();
  }

  it("is a draft: it waits on how to begin with the rule and the field, and Continue opens it", async () => {
    await pickField();
    await press(NEW);
    await beginPage();
    expect(draftCard().textContent).toContain(`“Copy of ${EXAMPLE.name}” was last changed at`);
    const kept = readDraft(null)!.doc;
    expect(kept.universe.query!.fields.sma50d).toEqual({ type: "ref", ns: "row", field: "sma50d" });
    expect(kept.alpha.rules![0]!.then[0]!.confidence).toMatchObject({ left: { type: "ref", ns: "row", field: "sma50d" } });
    await press("Continue");
    await waitFor(async () => expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`));
    expect(readDraft(null)?.doc).toEqual(kept);
  });

  it("can't be undone from its notice after Save", async () => {
    (saveBacktestSpec as jest.Mock).mockImplementation(async (body) => {
      const saved = { ...body, ir_content_hash: "h2", schema_status: "v3" };
      (fetchBacktestSpecHead as jest.Mock).mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h2" });
      detail.mockResolvedValue(saved);
      return saved;
    });
    await pickField(SAVED);
    await press("Save");
    await waitFor(() => expect(screen.queryByRole("button", { name: UNDO })).toBeNull());
    expect(within(place(`${CONFIDENCE}.left:field`)).getByRole("button")).toHaveTextContent(TITLE_50);
    expect((saveBacktestSpec as jest.Mock).mock.calls[0][0].spec.universe.query.fields.sma50d).toEqual({ type: "ref", ns: "row", field: "sma50d" });
  });
});

describe("the example by address (#1359)", () => {
  // A reload is the same: a fresh page at this address. The Learn tour opens the example this way.
  it("a direct link asks before loading, and Keep opens the draft", async () => {
    store("Left behind");
    open(FROM_EXAMPLE);
    expect((await question()).textContent).toContain('“Left behind” isn\'t saved. Opening the worked example');
    expect(detail).not.toHaveBeenCalled();
    await press(KEEP);
    await waitFor(() => expect(address()).toBe(BLANK));
    await waitFor(async () => expect((await nameField()).value).toBe("Left behind"));
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    expect(readDraft(null)?.doc.name).toBe("Left behind");
    await waitFor(async () => expect(await nameField()).toHaveFocus());
  });

  it("Discard on a direct link opens the example", async () => {
    store("Left behind");
    open(FROM_EXAMPLE);
    await question();
    await press(OPEN_EXAMPLE);
    expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`);
    expect(address()).toBe(FROM_EXAMPLE);
    expect(stored()).toBeNull();
  });

  it("Back to the example asks, with an edit made just before", async () => {
    open(FROM_EXAMPLE, BLANK);
    fireEvent.change(await nameField(), { target: { value: "Typed just now" } });
    goBack();
    expect((await question()).textContent).toContain('“Typed just now” isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
  });
});

describe("nothing to lose (#1359)", () => {
  it("New strategy from a saved strategy with unsaved edits shows no draft waiting, and Start blank doesn't ask", async () => {
    open(SAVED);
    fireEvent.change(await nameField(), { target: { value: "Edited just now" } });
    fireEvent.click(screen.getByRole("button", { name: NEW }));
    await beginPage();
    expect(screen.queryByTestId("begin-draft")).toBeNull();
    await press(BLANK_BUTTON);
    await waitFor(() => expect(address()).toBe(BLANK));
    await waitFor(async () => expect((await nameField()).value).toBe("Untitled strategy"));
    noQuestion();
    expect(readDraft("strat-1")?.doc.name).toBe("Edited just now");
  });

  it("an untouched copy of the example is replaced without asking", async () => {
    open(FROM_EXAMPLE);
    await nameField();
    await press(NEW);
    await beginPage();
    expect(screen.queryByTestId("begin-draft")).toBeNull();
    await press(BLANK_BUTTON);
    await waitFor(async () => expect((await nameField()).value).toBe("Untitled strategy"));
    noQuestion();
  });
});

describe("Back (#1359)", () => {
  it.each([
    ["another strategy", "/en/strategies/strat-2", SAVED, "strat-1"],
    ["a blank strategy", BLANK, SAVED, "strat-1"],
    ["a saved strategy", SAVED, BLANK, null],
    ["a blank strategy", BLANK, FROM_EXAMPLE, null],
  ])("to %s (%s) from %s keeps an edit made just before", async (_place, to, from, edited) => {
    open(to, from);
    fireEvent.change(await nameField(), { target: { value: "Typed just now" } });
    goBack();
    await waitFor(() => expect(address()).toBe(to));
    expect(readDraft(edited)?.doc.name).toBe("Typed just now");
  });

  it("closes a question when only the query changes", async () => {
    store("Left behind");
    open(BLANK, LANDING);
    await userEvent.click(await screen.findByRole("button", { name: BLANK_BUTTON }));
    await question();
    goBack();
    await waitFor(() => expect(address()).toBe(BLANK));
    await screen.findByTestId("draft-offer");
    noQuestion();
  });

  it("to the example leaves only the example's own question", async () => {
    store("Left behind");
    open(FROM_EXAMPLE, LANDING);
    await userEvent.click(await screen.findByRole("button", { name: BLANK_BUTTON }));
    await question();
    goBack();
    await waitFor(() => expect(address()).toBe(FROM_EXAMPLE));
    await waitFor(() => expect(screen.getAllByRole("alertdialog")).toHaveLength(1));
    expect(screen.getByRole("alertdialog").textContent).toContain("Opening the worked example discards it");
  });
});

describe("after a run was opened in the editor (#1359)", () => {
  it("Strategies shows how to begin while a draft waits, and reopens the run's strategy when none does (#1402)", async () => {
    window.matchMedia = jest.fn().mockReturnValue({ matches: true, addEventListener: jest.fn(), removeEventListener: jest.fn() });
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-1", ir_id: "strat-1", spec_title: "Saved one", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue({ run_id: "run-1", ir_id: "strat-1" });
    store("Left behind");
    open("/en/backtests/run-1/overview");
    await userEvent.click(await screen.findByRole("button", { name: "Open in the editor" }));
    await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
    go("/en/backtests/run-1/overview");
    await screen.findByRole("button", { name: "Open in the editor" });
    go(LANDING);
    await beginPage();
    expect(draftCard().textContent).toContain("Left behind");
    go("/en/backtests/run-1/overview");
    await screen.findByRole("button", { name: "Open in the editor" });
    window.localStorage.removeItem(draftKey(null));
    go(LANDING);
    await waitFor(() => expect(address()).toBe(SAVED));
    expect((await nameField()).value).toBe("Saved one");
  });

  it("New strategy, then Start blank, replaces the run's strategy", async () => {
    window.matchMedia = jest.fn().mockReturnValue({ matches: true, addEventListener: jest.fn(), removeEventListener: jest.fn() });
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-1", ir_id: "strat-1", spec_title: "Saved one", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue({ run_id: "run-1", ir_id: "strat-1" });
    store("Left behind");
    open("/en/backtests/run-1/overview");
    await userEvent.click(await screen.findByRole("button", { name: "Open in the editor" }));
    await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
    await press(NEW);
    await beginPage();
    await press(BLANK_BUTTON);
    await question();
    await press(START_BLANK);
    await waitFor(() => expect(address()).toBe(BLANK));
    await waitFor(async () => expect((await nameField()).value).toBe("Untitled strategy"));
    expect(stored()).toBeNull();
    // Still so once the page has settled.
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect((await nameField()).value).toBe("Untitled strategy");
  });
});
