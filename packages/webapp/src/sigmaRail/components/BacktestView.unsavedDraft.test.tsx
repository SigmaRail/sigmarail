/**
 * #1359: Strategies never replaces a never-saved draft without asking. The real landing and strategy
 * page behind the real addresses; only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";

import {
  fetchBacktestReport,
  fetchBacktestRuns,
  fetchBacktestSpecDetail,
  fetchBacktestSpecHead,
  saveBacktestSpec,
} from "../api/backtests";
import { fetchV3Authoring, validateV3Document } from "../api/strategyV3";
import { strategyIrIdFromPath } from "../routes";
import { BacktestView } from "./BacktestView";
import { draftKey, readDraft, writeDraft } from "./strategyV3/v3Draft";
import { blankV3Document, documentForSave } from "./strategyV3/v3Document";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("../api/backtests");
jest.mock("../api/live");
jest.mock("../api/evidence");
jest.mock("../api/strategyV3", () => ({ fetchV3Authoring: jest.fn(), validateV3Document: jest.fn() }));
jest.mock("../lib/tenantRequest", () => ({ getActiveTenantId: () => "tenant-1" }));
jest.mock("./strategyV3/V3UniverseResults", () => ({ V3UniverseResults: () => null }));
jest.mock("./workbench/SpecLibraryModal", () => ({ SpecLibraryModal: () => null }));

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const AUTHORING = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8"));
const EXAMPLE = JSON.parse(readFileSync(join(SPEC, "examples/v3/trend-template-breakout.json"), "utf-8"));

const LANDING = "/en/strategies";
const BLANK = "/en/strategies?new=blank";
const FROM_EXAMPLE = "/en/strategies?new=example";
const SAVED = "/en/strategies/strat-1";
const TITLE = "You have an unsaved draft";

const detail = fetchBacktestSpecDetail as jest.Mock;

function Page() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <BacktestView
        activeTab={location.pathname.startsWith("/en/backtests") ? "runs" : "compose"}
        onTabChange={jest.fn()}
        savedScreenId={null}
        liveSpec={null}
        routeStrategyIrId={strategyIrIdFromPath(location.pathname)}
      />
      <div data-testid="address">{location.pathname + location.search}</div>
      <button type="button" onClick={() => navigate(-1)}>
        Browser back
      </button>
    </>
  );
}

function open(...entries: string[]) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={entries}>
        <Page />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** A never-saved draft already in the browser, written by another tab unless said otherwise. */
function store(name: string) {
  writeDraft(null, { doc: documentForSave(blankV3Document(name)), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
  const raw = JSON.parse(window.localStorage.getItem(draftKey(null))!);
  window.localStorage.setItem(draftKey(null), JSON.stringify({ ...raw, tab: "another-tab" }));
}

const stored = () => window.localStorage.getItem(draftKey(null));
const address = () => screen.getByTestId("address").textContent;
const question = () => screen.findByRole("alertdialog", { name: TITLE });
const noQuestion = () => expect(screen.queryByRole("alertdialog")).toBeNull();
const nameField = () => screen.findByRole("textbox", { name: "Name of this strategy" }) as Promise<HTMLInputElement>;
const goBack = () => fireEvent.click(screen.getByRole("button", { name: "Browser back", hidden: true }));
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

const EXAMPLE_BUTTON = "Start from the worked example";
const BLANK_BUTTON = "New blank strategy";
const KEEP = "Keep my draft";
const OPEN_EXAMPLE = "Discard it and open the example";
const START_BLANK = "Discard it and start blank";

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  (fetchV3Authoring as jest.Mock).mockResolvedValue(AUTHORING);
  (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [] });
  (fetchBacktestSpecHead as jest.Mock).mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1" });
  detail.mockImplementation(async (id: string) => ({
    ir_id: id,
    title: EXAMPLE.name,
    schema_status: "v3",
    spec: id === "strat-1" ? { ...EXAMPLE, name: "Saved one" } : EXAMPLE,
    ir_content_hash: "h1",
  }));
});

describe.each([
  ["the landing", LANDING],
  ["a blank strategy with the draft on offer", BLANK],
  ["a saved strategy", SAVED],
])("asked from %s (#1359)", (_place, from) => {
  const ready = () => (from === SAVED ? nameField() : screen.findByRole("button", { name: EXAMPLE_BUTTON }));

  it.each([
    [EXAMPLE_BUTTON, "Opening the worked example discards it"],
    [BLANK_BUTTON, "Starting a blank strategy discards it"],
  ])("%s names the stored draft, and nothing moves until the answer", async (button, consequence) => {
    store("Other tab's idea");
    const before = stored();
    open(from);
    await ready();
    const calls = detail.mock.calls.length;
    await press(button);
    expect((await question()).textContent).toContain(`"Other tab's idea" isn't saved. ${consequence}`);
    expect(address()).toBe(from);
    expect(stored()).toBe(before);
    expect(detail).toHaveBeenCalledTimes(calls);
  });

  it.each([
    ["Escape", EXAMPLE_BUTTON],
    ["Escape", BLANK_BUTTON],
    [KEEP, EXAMPLE_BUTTON],
    [KEEP, BLANK_BUTTON],
  ])("%s after %s opens the draft in the editor, with nothing left to restore", async (answer, button) => {
    store("Other tab's idea");
    const kept = readDraft(null)!.doc;
    open(from);
    await ready();
    await press(button);
    await question();
    if (answer === "Escape") await userEvent.keyboard("{Escape}");
    else await press(KEEP);
    await waitFor(() => expect(address()).toBe(BLANK));
    await waitFor(async () => expect((await nameField()).value).toBe("Other tab's idea"));
    noQuestion();
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    expect(readDraft(null)?.doc).toEqual(kept);
    // Back to the button that asked; the landing's is gone, so to the draft's name.
    const focused = from === LANDING ? await nameField() : screen.getByRole("button", { name: button });
    await waitFor(() => expect(focused).toHaveFocus());
  });

  it("Discard starts blank with the draft gone", async () => {
    store("Other tab's idea");
    open(from);
    await ready();
    await press(BLANK_BUTTON);
    await question();
    await press(START_BLANK);
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await nameField()).value).toBe("Untitled strategy");
    expect(screen.queryByTestId("draft-offer")).toBeNull();
    expect(stored()).toBeNull();
  });

  it("Discard keeps the draft until the example arrives, and asks once", async () => {
    store("Other tab's idea");
    const before = stored();
    open(from);
    await ready();
    let arrive = (_: unknown) => {};
    detail.mockImplementation(() => new Promise((resolve) => (arrive = resolve)));
    await press(EXAMPLE_BUTTON);
    await question();
    await press(OPEN_EXAMPLE);
    await waitFor(() => expect(address()).toBe(FROM_EXAMPLE));
    await waitFor(() => expect(detail).toHaveBeenLastCalledWith("trend-template-breakout"));
    noQuestion();
    expect(stored()).toBe(before);
    arrive({ ir_id: "trend-template-breakout", schema_status: "v3", spec: EXAMPLE });
    expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`);
    noQuestion();
    expect(stored()).toBeNull();
  });

  it("an example that fails to load leaves the draft, and Retry goes on with the answer given", async () => {
    store("Other tab's idea");
    const before = stored();
    open(from);
    await ready();
    detail.mockRejectedValueOnce(new Error("boom"));
    await press(EXAMPLE_BUTTON);
    await question();
    await press(OPEN_EXAMPLE);
    const failed = await screen.findByTestId("strategy-load-error");
    expect(stored()).toBe(before);
    fireEvent.click(within(failed).getByRole("button", { name: "Retry" }));
    expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`);
    noQuestion();
    expect(stored()).toBeNull();
  });
});

it.each([EXAMPLE_BUTTON, BLANK_BUTTON])("Keep after %s leaves a saved strategy with its own unsaved edits kept (#1359)", async (button) => {
  store("Other tab's idea");
  open(SAVED);
  fireEvent.change(await nameField(), { target: { value: "Edited just now" } });
  fireEvent.click(screen.getByRole("button", { name: button }));
  await question();
  await press(KEEP);
  await waitFor(async () => expect((await nameField()).value).toBe("Other tab's idea"));
  expect(readDraft("strat-1")?.doc.name).toBe("Edited just now");
});

it("edits held back from another tab's are written when Keep leaves the strategy, not when it is asked (#476, #1359)", async () => {
  store("Other tab's idea");
  open(SAVED);
  fireEvent.change(await nameField(), { target: { value: "Mine" } });
  const key = draftKey("strat-1");
  const theirs = JSON.stringify({ doc: { ...EXAMPLE, name: "Theirs" }, base: EXAMPLE, baseHash: "h1", savedAt: "2026-12-07T11:00:00Z", tab: "another-tab" });
  window.localStorage.setItem(key, theirs);
  act(() => void window.dispatchEvent(new StorageEvent("storage", { key, newValue: theirs })));
  await screen.findByTestId("other-tab");
  await press(BLANK_BUTTON);
  await question();
  expect(readDraft("strat-1")?.doc.name).toBe("Theirs");
  await press(KEEP);
  await waitFor(async () => expect((await nameField()).value).toBe("Other tab's idea"));
  expect(readDraft("strat-1")?.doc.name).toBe("Mine");
});

it("typing while a new strategy is being saved leaves no never-saved draft behind (#1359)", async () => {
  let saved!: () => void;
  (saveBacktestSpec as jest.Mock).mockImplementationOnce(
    ({ ir_id }) => new Promise((resolve) => (saved = () => resolve({ ir_id, ir_content_hash: "h2", schema_status: "v3" }))),
  );
  open(BLANK);
  fireEvent.change(await nameField(), { target: { value: "Being saved" } });
  await press("Save");
  await waitFor(() => expect(saveBacktestSpec).toHaveBeenCalledTimes(1));
  fireEvent.change(await nameField(), { target: { value: "Typed meanwhile" } });
  await act(async () => saved());
  await waitFor(() => expect(address()).not.toBe(BLANK));
  expect(stored()).toBeNull();
});

describe("Discard answers one question, about the draft it named (#1359)", () => {
  /** On a blank page, "Discard it and open the example" is chosen and the example is still loading. */
  async function discardedAndLoading() {
    store("Left behind");
    open(BLANK);
    await screen.findByTestId("draft-offer");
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
    await press(EXAMPLE_BUTTON);
    await question();
    await press(OPEN_EXAMPLE);
    await waitFor(() => expect(detail).toHaveBeenCalledTimes(1));
    return settle;
  }
  const draftOpen = async () => {
    await waitFor(async () => expect((await nameField()).value).toBe("Left behind"));
    expect(address()).toBe(BLANK);
    expect(readDraft(null)?.doc.name).toBe("Left behind");
  };

  it("the example failed, was asked for again, and the draft was kept", async () => {
    (await discardedAndLoading()).fail();
    await screen.findByTestId("strategy-load-error");
    await press(EXAMPLE_BUTTON);
    await question();
    await press(KEEP);
    await draftOpen();
    expect(screen.queryByTestId("strategy-load-error")).toBeNull();
  });

  it("the example arrives behind the blank strategy's question, and the draft is kept", async () => {
    const settle = await discardedAndLoading();
    await press(BLANK_BUTTON);
    await question();
    settle.arrive();
    await waitFor(() => expect(document.querySelector('[data-testid="strategy-name"]')).toHaveValue(`Copy of ${EXAMPLE.name}`));
    expect(readDraft(null)?.doc.name).toBe("Left behind");
    await press(KEEP);
    await draftOpen();
  });

  it("the draft is kept from the blank strategy's question while the example still loads", async () => {
    await discardedAndLoading();
    await press(BLANK_BUTTON);
    await question();
    await press(KEEP);
    await draftOpen();
  });

  it("the example failed and the draft was edited since: Retry asks again", async () => {
    (await discardedAndLoading()).fail();
    const failed = await screen.findByTestId("strategy-load-error");
    store("Edited since");
    fireEvent.click(within(failed).getByRole("button", { name: "Retry" }));
    expect((await question()).textContent).toContain('"Edited since" isn\'t saved.');
    expect(detail).toHaveBeenCalledTimes(1);
    expect(readDraft(null)?.doc.name).toBe("Edited since");
  });

  it("the draft was edited while the example loaded: it asks again instead of deleting the edits", async () => {
    const settle = await discardedAndLoading();
    store("Edited since");
    settle.arrive();
    expect((await question()).textContent).toContain('"Edited since" isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Edited since");
  });
});

describe("the draft open on the page (#1359)", () => {
  async function typed(name: string, from = BLANK) {
    const view = open(from);
    const field = await nameField();
    fireEvent.change(field, { target: { value: name } });
    return view;
  }

  it.each([EXAMPLE_BUTTON, BLANK_BUTTON])("%s right after typing: Keep has every letter, here and after a reload", async (button) => {
    const { unmount } = await typed("Typed just now");
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect((await question()).textContent).toContain('"Typed just now" isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
    await press(KEEP);
    await waitFor(noQuestion);
    expect((await nameField()).value).toBe("Typed just now");
    unmount();
    open(BLANK);
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameField()).value).toBe("Typed just now");
  });

  it("a click outside the question changes nothing", async () => {
    await typed("Mine");
    await press(EXAMPLE_BUTTON);
    const dialog = await question();
    fireEvent.pointerDown(document.querySelector('[data-state="open"][aria-hidden="true"]') ?? document.body);
    fireEvent.click(document.body);
    expect(dialog).toBeInTheDocument();
    expect(address()).toBe(BLANK);
    expect(readDraft(null)?.doc.name).toBe("Mine");
  });

  it("an edited copy of the example is a draft too: starting again asks, then opens a fresh copy", async () => {
    await typed("My version", FROM_EXAMPLE);
    await press(EXAMPLE_BUTTON);
    expect((await question()).textContent).toContain('"My version" isn\'t saved.');
    await press(OPEN_EXAMPLE);
    await waitFor(async () => expect((await nameField()).value).toBe(`Copy of ${EXAMPLE.name}`));
    expect(stored()).toBeNull();
  });

  it("asks even when the browser couldn't store the draft", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      await typed("Not stored");
      await press(BLANK_BUTTON);
      expect((await question()).textContent).toContain('"Not stored" isn\'t saved.');
      await press(KEEP);
      expect((await nameField()).value).toBe("Not stored");
    } finally {
      full.mockRestore();
    }
  });

  it("Back to the example with a draft the browser couldn't store: Keep still has it", async () => {
    const full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      open(FROM_EXAMPLE, BLANK);
      fireEvent.change(await nameField(), { target: { value: "Not stored" } });
      goBack();
      expect((await question()).textContent).toContain('"Not stored" isn\'t saved.');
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

  it("is a draft: starting again asks, and Keep has the rule, the field and its Undo", async () => {
    await pickField();
    await press(BLANK_BUTTON);
    expect((await question()).textContent).toContain(`"Copy of ${EXAMPLE.name}" isn't saved.`);
    const kept = readDraft(null)!.doc;
    expect(kept.universe.query!.fields.sma50d).toEqual({ type: "ref", ns: "row", field: "sma50d" });
    expect(kept.alpha.rules![0]!.then[0]!.confidence).toMatchObject({ left: { type: "ref", ns: "row", field: "sma50d" } });
    await press(KEEP);
    await waitFor(noQuestion);
    await press(UNDO);
    // Back to the example as it opened, so there is nothing left to keep.
    await waitFor(() => expect(readDraft(null)).toBeNull());
    expect(screen.queryByRole("button", { name: UNDO })).toBeNull();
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
  // A reload is the same: a fresh page at this address.
  it("a direct link asks before loading, and Keep opens the draft", async () => {
    store("Left behind");
    open(FROM_EXAMPLE);
    expect((await question()).textContent).toContain('"Left behind" isn\'t saved. Opening the worked example');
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
    open(FROM_EXAMPLE);
    await nameField();
    await press(BLANK_BUTTON);
    await waitFor(async () => expect((await nameField()).value).toBe("Untitled strategy"));
    fireEvent.change(await nameField(), { target: { value: "Typed just now" } });
    goBack();
    expect((await question()).textContent).toContain('"Typed just now" isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
  });

  it("an answer is used once: after a failed load, coming Back to the example asks again", async () => {
    store("Left behind");
    detail.mockRejectedValue(new Error("boom"));
    open(BLANK);
    await screen.findByTestId("draft-offer");
    await press(EXAMPLE_BUTTON);
    await question();
    await press(OPEN_EXAMPLE);
    await screen.findByTestId("strategy-load-error");
    goBack();
    await waitFor(() => expect(address()).toBe(BLANK));
    await press(EXAMPLE_BUTTON);
    await question();
    expect(readDraft(null)?.doc.name).toBe("Left behind");
  });
});

describe("nothing to lose (#1359)", () => {
  it.each([EXAMPLE_BUTTON, BLANK_BUTTON])("%s from a saved strategy with unsaved edits doesn't ask, and keeps them", async (button) => {
    open(SAVED);
    fireEvent.change(await nameField(), { target: { value: "Edited just now" } });
    fireEvent.click(screen.getByRole("button", { name: button }));
    await waitFor(() => expect(address()).toBe(button === BLANK_BUTTON ? BLANK : FROM_EXAMPLE));
    await waitFor(async () =>
      expect((await nameField()).value).toBe(button === BLANK_BUTTON ? "Untitled strategy" : `Copy of ${EXAMPLE.name}`),
    );
    noQuestion();
    expect(readDraft("strat-1")?.doc.name).toBe("Edited just now");
  });

  it("an untouched copy of the example is replaced without asking", async () => {
    open(FROM_EXAMPLE);
    await nameField();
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
  it.each([
    [BLANK_BUTTON, START_BLANK, BLANK, "Untitled strategy"],
    [EXAMPLE_BUTTON, OPEN_EXAMPLE, FROM_EXAMPLE, `Copy of ${EXAMPLE.name}`],
  ])("%s replaces the run's strategy", async (button, discard, to, name) => {
    window.matchMedia = jest.fn().mockReturnValue({ matches: true, addEventListener: jest.fn(), removeEventListener: jest.fn() });
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-1", ir_id: "strat-1", spec_title: "Saved one", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue({ run_id: "run-1", ir_id: "strat-1" });
    store("Left behind");
    open("/en/backtests/run-1/overview");
    await userEvent.click(await screen.findByRole("button", { name: "Open in the editor" }));
    await waitFor(async () => expect((await nameField()).value).toBe("Saved one"));
    await press(button);
    await question();
    await press(discard);
    await waitFor(() => expect(address()).toBe(to));
    await waitFor(async () => expect((await nameField()).value).toBe(name));
    expect(stored()).toBeNull();
    // Still so once the page has settled.
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect((await nameField()).value).toBe(name);
  });
});
