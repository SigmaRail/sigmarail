/**
 * #1359: Strategies never replaces a never-saved draft without asking. The real landing and strategy
 * page behind the real addresses; only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";

import { fetchBacktestSpecDetail, fetchBacktestSpecHead } from "../api/backtests";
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
        activeTab="compose"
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
  ])("%s after %s leaves the draft and the page, and gives focus back", async (answer, button) => {
    store("Other tab's idea");
    const before = stored();
    open(from);
    await ready();
    await press(button);
    await question();
    if (answer === "Escape") await userEvent.keyboard("{Escape}");
    else await press(KEEP);
    await waitFor(noQuestion);
    expect(stored()).toBe(before);
    expect(address()).toBe(from);
    expect(screen.getByRole("button", { name: button })).toHaveFocus();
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
});

describe("the example by address (#1359)", () => {
  it.each(["a direct link", "a reload"])("%s asks before loading, and Keep offers the draft back", async () => {
    store("Left behind");
    const before = stored();
    open(FROM_EXAMPLE);
    expect((await question()).textContent).toContain('"Left behind" isn\'t saved. Opening the worked example');
    expect(detail).not.toHaveBeenCalled();
    await press(KEEP);
    await waitFor(() => expect(address()).toBe(BLANK));
    expect((await screen.findByTestId("draft-offer")).textContent).toContain("Left behind");
    expect(stored()).toBe(before);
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
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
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
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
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
