import { readFileSync } from "fs";
import { join } from "path";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import {
  ApiError,
  fetchBacktestJob,
  fetchBacktestRuns,
  fetchBacktestSpecDetail,
  fetchBacktestSpecHead,
  saveBacktestSpec,
  submitBacktest,
} from "../../api/backtests";
import { fetchV3Authoring, validateV3Document } from "../../api/strategyV3";
import type { ScreenHandoff } from "../../types";
import { ApiError as HttpApiError, SERVER_TIMEOUT } from "../../api/httpErrors";
import { readLastStrategy, writeLastStrategy } from "../../lib/lastStrategy";
import { DRAFT_WRITE_MS, formatTime, V3StrategyPanel } from "./V3StrategyPanel";
import { draftKey, readDraft, TAB_ID, writeDraft, type V3Draft } from "./v3Draft";
import { blankV3Document, documentForEditing, documentForSave, type V3Authoring, type V3Document } from "./v3Document";

jest.mock("../../api/backtests", () => ({
  ApiError: class ApiError extends Error {
    code?: string;
  },
  fetchBacktestSpecDetail: jest.fn(),
  fetchBacktestSpecHead: jest.fn(),
  saveBacktestSpec: jest.fn(),
  fetchBacktestRuns: jest.fn(),
  fetchBacktestJob: jest.fn(),
  submitBacktest: jest.fn(),
}));
jest.mock("../../api/strategyV3", () => ({ fetchV3Authoring: jest.fn(), validateV3Document: jest.fn() }));
jest.mock("./V3UniverseResults", () => ({ V3UniverseResults: () => <div data-testid="universe-results" /> }));
jest.mock("../workbench/SpecLibraryModal", () => ({ SpecLibraryModal: () => null }));
jest.mock("../BacktestRunSetupDialog", () => ({
  BacktestRunSetupDialog: ({ open, initialIrId, runNotes }: { open: boolean; initialIrId?: string; runNotes?: Record<string, string> }) =>
    open ? (
      <div role="dialog" aria-label="New backtest" data-notes={Object.values(runNotes ?? {}).join("|")}>{`run ${initialIrId}`}</div>
    ) : null,
}));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as V3Authoring;
const leaders = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
/** The example has no limit; the tests of another tab's edit to the query start from one of 100. */
const example = {
  ...leaders,
  universe: { ...leaders.universe, query: { ...leaders.universe.query, limit: { type: "lit", value: 100 } } },
} as V3Document;

const detail = fetchBacktestSpecDetail as jest.Mock;
const head = fetchBacktestSpecHead as jest.Mock;
const save = saveBacktestSpec as jest.Mock;
const loadAuthoring = fetchV3Authoring as jest.Mock;
const validate = validateV3Document as jest.Mock;

const SAVED = { ir_id: "strat-1", title: example.name, schema_status: "v3", spec: example, ir_content_hash: "h1" };

function renderPanel(routeStrategyIrId: string | null = null, draftFrom: string | null = null, entry = "/", host = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onNavigateStrategy = jest.fn();
  const onNewStrategy = jest.fn();
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <V3StrategyPanel routeStrategyIrId={routeStrategyIrId} draftFrom={draftFrom} onNavigateStrategy={onNavigateStrategy} onNewStrategy={host ? onNewStrategy : undefined} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onNavigateStrategy, onNewStrategy };
}

const nameInput = () => screen.findByRole("textbox", { name: "Name of this strategy" }) as Promise<HTMLInputElement>;

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  loadAuthoring.mockResolvedValue(authoring);
  validate.mockResolvedValue({ valid: true, diagnostics: [] });
  head.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h1" });
  detail.mockResolvedValue(SAVED);
  (fetchBacktestRuns as jest.Mock).mockResolvedValue([]);
});

describe("V3StrategyPanel: opening Strategies (#715 C1)", () => {
  it("remembers the strategy it opened, so Strategies reopens it", async () => {
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(readLastStrategy()).toBe("strat-1"));
  });

  it("forgets a remembered strategy that no longer opens", async () => {
    writeLastStrategy("gone");
    detail.mockRejectedValue(new Error("not found"));
    renderPanel("gone");
    await waitFor(() => expect(readLastStrategy()).toBeNull());
  });

  it("starts an unsaved draft from the worked example, leaving the example unchanged", async () => {
    renderPanel(null, "trend-template-breakout");
    expect((await nameInput()).value).toBe(`Copy of ${example.name}`);
    expect(detail).toHaveBeenCalledWith("trend-template-breakout");
    expect(screen.getByText("Draft")).toBeTruthy();
    expect(save).not.toHaveBeenCalled();
    expect(readLastStrategy()).toBeNull();
    // Untouched, it keeps no draft, so a later blank strategy offers nothing to restore.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 50));
    });
    expect(readDraft(null)).toBeNull();
  });
});

describe("V3StrategyPanel header (issue #419)", () => {
  it("names the strategy in place and saves under that name", async () => {
    save.mockImplementation(async (body: { ir_id: string; title: string }) => ({ ...body, ir_content_hash: "h2" }));
    renderPanel();
    const input = await nameInput();
    expect(input.value).toBe("Untitled strategy");
    fireEvent.change(input, { target: { value: "Breakout leaders" } });
    expect((await nameInput()).value).toBe("Breakout leaders");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0]![0]).toMatchObject({ title: "Breakout leaders", spec: { name: "Breakout leaders" } });
  });

  it("keeps every letter of a name typed quickly, in the field, the draft and the save (issue #469)", async () => {
    const typed = "Fast typed breakout leaders with tight stops 12345";
    expect(typed).toHaveLength(50);
    save.mockImplementation(async (body: { ir_id: string; title: string }) => ({ ...body, ir_content_hash: "h2" }));
    const user = userEvent.setup({ delay: null });
    renderPanel();
    const input = await nameInput();
    await user.clear(input);
    await user.type(input, typed);
    expect(input.value).toBe(typed);
    await waitFor(() => expect(readDraft(null)?.doc.name).toBe(typed), { timeout: DRAFT_WRITE_MS + 1_000 });
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0]![0]).toMatchObject({ title: typed, spec: { name: typed } });
  });

  it("shows a saved strategy's name, with its id as a copyable detail", async () => {
    renderPanel("strat-1");
    expect((await nameInput()).value).toBe(example.name);
    expect(screen.getByText("strat-1")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy strategy id" })).toBeTruthy(); // the one id badge (#1004)
  });
});

describe("V3StrategyPanel drafts (issue #419)", () => {
  it("keeps an unsaved draft in the browser", async () => {
    renderPanel();
    fireEvent.change(await nameInput(), { target: { value: "Kept locally" } });
    await waitFor(() => expect(readDraft(null)?.doc.name).toBe("Kept locally"), { timeout: DRAFT_WRITE_MS + 1_000 });
  });

  it("offers a new strategy's draft back after a reload, and restores it", async () => {
    writeDraft(null, {
      doc: documentForSave(blankV3Document("Before the reload")),
      base: null,
      baseHash: null,
      savedAt: "2026-12-07T10:00:00Z",
    });
    renderPanel();
    const offer = await screen.findByTestId("draft-offer");
    expect(offer.querySelector("span")!.textContent).toBe(
      `You have unsaved changes to “Before the reload” from ${formatTime("2026-12-07T10:00:00Z")}. Restore or discard them to go on editing.`,
    );
    // The offered draft is not overwritten while the author decides.
    expect(readDraft(null)?.doc.name).toBe("Before the reload");
    fireEvent.click(within(offer).getByRole("button", { name: "Restore" }));
    expect((await nameInput()).value).toBe("Before the reload");
    expect(screen.queryByTestId("draft-offer")).toBeNull();
  });

  it("hides the editor while a draft is on offer, so nothing is edited over it", async () => {
    writeDraft(null, { doc: documentForSave(blankV3Document("Pending")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    renderPanel();
    await screen.findByTestId("draft-offer");
    expect(screen.queryByRole("textbox", { name: "Name of this strategy" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByRole("tab", { name: /Universe/ })).toBeNull();
  });

  it("writes a pending draft at once when the page goes away", async () => {
    const { unmount } = (() => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      return render(
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <V3StrategyPanel routeStrategyIrId={null} />
          </MemoryRouter>
        </QueryClientProvider>,
      );
    })();
    fireEvent.change(await nameInput(), { target: { value: "Typed just now" } });
    unmount();
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
  });

  it("discards an offered draft", async () => {
    writeDraft(null, { doc: documentForSave(blankV3Document("Old idea")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Discard" }));
    expect(window.localStorage.getItem(draftKey(null))).toBeNull();
    expect((await nameInput()).value).toBe("Untitled strategy");
  });

  it("merges a saved strategy's draft into a newer save", async () => {
    // The draft renamed the strategy; since then someone else saved a new description.
    const theirs = { ...example, description: "Updated elsewhere" } as V3Document;
    detail.mockResolvedValue({ ...SAVED, spec: theirs, ir_content_hash: "h2" });
    head.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h2" });
    writeDraft("strat-1", {
      doc: { ...example, name: "Renamed in the draft" },
      base: example,
      baseHash: "h1",
      savedAt: "2026-12-07T10:00:00Z",
    });
    renderPanel("strat-1");
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameInput()).value).toBe("Renamed in the draft");
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/saved since/);
  });

  it("clears the draft once the strategy is saved", async () => {
    save.mockImplementation(async (body: { ir_id: string; title: string }) => ({ ...body, ir_content_hash: "h2" }));
    renderPanel();
    fireEvent.change(await nameInput(), { target: { value: "To be saved" } });
    await waitFor(() => expect(readDraft(null)).not.toBeNull(), { timeout: DRAFT_WRITE_MS + 1_000 });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    await waitFor(() => expect(readDraft(null)).toBeNull());
  });
});

describe("V3StrategyPanel: a save made elsewhere (#1511)", () => {
  it("merges it in and saves again with the param, the def and the rule named order", async () => {
    const { base, theirs } = JSON.parse(
      readFileSync(join(SPEC, "tests/fixtures/editing/merge-named-order.json"), "utf-8"),
    ) as { base: V3Document; theirs: V3Document };
    detail.mockResolvedValueOnce({ ...SAVED, spec: base });
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "Renamed here" } });

    // Someone else saved first: the server refuses this save, and Studio merges theirs in.
    detail.mockResolvedValue({ ...SAVED, spec: theirs, ir_content_hash: "h2" });
    head.mockResolvedValue({ ir_id: "strat-1", ir_content_hash: "h2" });
    save.mockRejectedValueOnce(Object.assign(new ApiError("conflict"), { code: "conflict" }));
    save.mockImplementation(async (body: { ir_id: string; title: string }) => ({ ...body, ir_content_hash: "h3" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText(/Someone else saved first/);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save.mock.calls[1]![0]).toMatchObject({ expected_hash: "h2", spec: { name: "Renamed here" } });
    const stored = save.mock.calls[1]![0].spec as V3Document;
    expect(stored.params.order).toEqual({ type: "number", value: 90, min: 50, max: 99 });
    expect(stored.defs.order).toMatchObject({ type: "gt" });
    expect(stored.alpha.rules.map((r) => r.id)).toEqual(["a1", "order"]);
  });
});

describe("V3StrategyPanel: the same strategy in two tabs (issue #476)", () => {
  const withParam = (doc: V3Document, name: string, value: number): V3Document =>
    ({ ...doc, params: { ...doc.params, [name]: { ...doc.params[name]!, value } } }) as V3Document;

  /** Another tab of the same browser writing its unsaved edits under this strategy's key. */
  function otherTabWrites(doc: V3Document | null) {
    const key = draftKey("strat-1");
    const draft: V3Draft | null = doc
      ? { doc, base: example, baseHash: "h1", savedAt: "2026-12-07T11:00:00Z", tab: "the-other-tab" }
      : null;
    const newValue = draft ? JSON.stringify(draft) : null;
    if (newValue) window.localStorage.setItem(key, newValue);
    else window.localStorage.removeItem(key);
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key, newValue }));
    });
  }

  it("says what the other tab changed and loads their edits next to mine when they touch different items", async () => {
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "Renamed here" } });
    otherTabWrites(withParam(example, "min_rs", 85));
    const banner = await screen.findByTestId("other-tab");
    expect(banner.textContent).toContain(`“Renamed here” was edited in another tab (min_rs 80 → 85)`);
    // Nothing changes here until the author chooses.
    expect((await nameInput()).value).toBe("Renamed here");
    fireEvent.click(within(banner).getByRole("button", { name: "Load their edits" }));
    expect(screen.queryByTestId("other-tab")).toBeNull();
    expect((await nameInput()).value).toBe("Renamed here");
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/Loaded the other tab's edits into yours/);
    expect(screen.queryByRole("region", { name: "Conflicts" })).toBeNull();
    // The merged edits are this tab's draft now, so the other tab hears of both changes.
    await waitFor(
      () => {
        const draft = readDraft("strat-1");
        expect(draft?.tab).toBe(TAB_ID);
        expect(draft?.doc.name).toBe("Renamed here");
        expect(draft?.doc.params.min_rs).toMatchObject({ value: 85 });
      },
      { timeout: DRAFT_WRITE_MS + 1_000 },
    );
  });

  it("turns edits to the same item into a conflict the author resolves", async () => {
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "My name" } });
    otherTabWrites({ ...example, name: "Their name" });
    const banner = await screen.findByTestId("other-tab");
    expect(banner.textContent).toContain(`name “Their name”`);
    fireEvent.click(within(banner).getByRole("button", { name: "Load their edits" }));
    const conflicts = await screen.findByRole("region", { name: "Conflicts" });
    expect(within(conflicts).getByText("Name")).toBeTruthy();
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/Resolve the conflicts/);
    fireEvent.click(within(conflicts).getByRole("button", { name: "Keep mine" }));
    expect((await nameInput()).value).toBe("My name");
  });

  it("keeps mine without loading theirs, and writes mine so the other tab is told in turn", async () => {
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "Mine stays" } });
    otherTabWrites(withParam(example, "max_names", 12));
    const banner = await screen.findByTestId("other-tab");
    // While the choice is open, this tab writes nothing over the other tab's edits.
    fireEvent.change(await nameInput(), { target: { value: "Mine stays, edited again" } });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));
    });
    expect(readDraft("strat-1")?.tab).toBe("the-other-tab");
    fireEvent.click(within(banner).getByRole("button", { name: "Keep mine" }));
    expect(screen.queryByTestId("other-tab")).toBeNull();
    const draft = readDraft("strat-1");
    expect(draft?.tab).toBe(TAB_ID);
    expect(draft?.doc.name).toBe("Mine stays, edited again");
    expect(draft?.doc.params.max_names).toMatchObject({ value: 10 });
  });

  it("still writes this tab's held edits if the page goes away before the author chooses", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <V3StrategyPanel routeStrategyIrId="strat-1" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.change(await nameInput(), { target: { value: "Typed here" } });
    otherTabWrites(withParam(example, "min_rs", 85));
    await screen.findByTestId("other-tab");
    fireEvent.change(await nameInput(), { target: { value: "Typed here, then closed" } });
    expect(readDraft("strat-1")?.tab).toBe("the-other-tab");
    unmount();
    expect(readDraft("strat-1")).toMatchObject({ tab: TAB_ID, doc: { name: "Typed here, then closed" } });
  });

  it("leaves the other tab's stored edits alone when this tab has none", async () => {
    renderPanel("strat-1");
    await nameInput();
    otherTabWrites(withParam(example, "min_rs", 85));
    const banner = await screen.findByTestId("other-tab");
    fireEvent.click(within(banner).getByRole("button", { name: "Keep mine" }));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));
    });
    expect(readDraft("strat-1")?.tab).toBe("the-other-tab");
  });

  it("drops the banner once this tab holds the other tab's edits", async () => {
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "Same name" } });
    otherTabWrites({ ...example, name: "Other name" });
    await screen.findByTestId("other-tab");
    fireEvent.change(await nameInput(), { target: { value: "Other name" } });
    await waitFor(() => expect(screen.queryByTestId("other-tab")).toBeNull());
  });

  it("offers the latest draft instead of a second choice while a kept draft is on offer", async () => {
    window.localStorage.setItem(
      draftKey("strat-1"),
      JSON.stringify({ doc: { ...example, name: "Kept earlier" }, base: example, baseHash: "h1", savedAt: "2026-12-07T09:00:00Z" }),
    );
    renderPanel("strat-1");
    expect((await screen.findByTestId("draft-offer")).textContent).toMatch(/Kept earlier/);
    otherTabWrites({ ...example, name: "Typed in the other tab" });
    await waitFor(() => expect(screen.getByTestId("draft-offer").textContent).toMatch(/Typed in the other tab/));
    expect(screen.queryByTestId("other-tab")).toBeNull();
  });

  it("ignores its own writes and drafts for other strategies", async () => {
    renderPanel("strat-1");
    await nameInput();
    const mine = JSON.stringify({ doc: withParam(example, "min_rs", 90), base: example, baseHash: "h1", savedAt: "x", tab: TAB_ID });
    const elsewhere = JSON.stringify({ doc: example, base: example, baseHash: "h1", savedAt: "x", tab: "the-other-tab" });
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: draftKey("strat-1"), newValue: mine }));
      window.dispatchEvent(new StorageEvent("storage", { key: draftKey("strat-2"), newValue: elsewhere }));
    });
    expect(screen.queryByTestId("other-tab")).toBeNull();
  });

  it("checks for a new save at once when the other tab saves and clears its draft", async () => {
    renderPanel("strat-1");
    fireEvent.change(await nameInput(), { target: { value: "Mine" } });
    otherTabWrites(withParam(example, "min_rs", 85));
    await screen.findByTestId("other-tab");
    await waitFor(() => expect(head).toHaveBeenCalled());
    const before = head.mock.calls.length;
    otherTabWrites(null);
    await waitFor(() => expect(head.mock.calls.length).toBeGreaterThan(before));
    expect(screen.queryByTestId("other-tab")).toBeNull();
  });
});

describe("V3StrategyPanel: one Run backtest button (#810)", () => {
  it("puts no Run backtest note on the slot pages; the top bar has the only button", async () => {
    const user = userEvent.setup({ delay: null });
    renderPanel("strat-1");
    await nameInput();
    for (const slot of ["Alpha", "Portfolio", "Risk", "Execution"]) {
      await user.click(await screen.findByRole("tab", { name: new RegExp(`^${slot}`) }));
      await screen.findByTestId("slot-title");
      expect(screen.getAllByRole("button", { name: "Run backtest" })).toHaveLength(1);
    }
  });
});

describe("V3StrategyPanel: run from the strategy (issue #436)", () => {
  const LAST_JOB = {
    job_id: "run-old",
    run_id: "run-old",
    start_date: "2025-01-02",
    end_date: "2025-12-31",
    cost_assumptions: { commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
    evaluation: { "initial-cash": "50000", benchmark: "SPY" },
  };
  const header = () => screen.getByTestId("strategy-header");
  /** The ⋯ menu holds only the re-run now (#867): no menu means no re-run. */
  const noRerun = () => expect(screen.queryByRole("button", { name: "More actions", hidden: true })).toBeNull();
  /** Opens the header's ⋯ menu and returns its items' names. */
  const menuItems = async () => {
    if (!screen.queryByRole("menu")) {
      // The page is aria-hidden for a moment while a closed menu animates out.
      const trigger = screen.getByRole("button", { name: "More actions", hidden: true });
      fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
      if (!screen.queryByRole("menu")) fireEvent.keyDown(trigger, { key: "Enter" });
    }
    const menu = await screen.findByRole("menu");
    return within(menu).getAllByRole("menuitem");
  };
  const closeMenu = () => fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
  const RERUN = "Re-run with last settings";

  it("keeps Run backtest and Save as buttons, and New and the library in view, not in a menu (#867)", async () => {
    renderPanel("strat-1");
    await nameInput();
    expect(within(header()).getByRole("button", { name: "Run backtest" })).toBeTruthy();
    expect(within(header()).getByRole("button", { name: "Save" })).toBeTruthy();
    const start = screen.getByTestId("strategy-start-actions");
    expect(within(start).getByRole("button", { name: "New strategy" })).toBeTruthy();
    expect(within(start).getAllByRole("button").map((button) => button.textContent)).toEqual(["New strategy", "Strategy library"]);
    expect(within(start).getByRole("button", { name: "Strategy library" })).toBeTruthy();
    noRerun();
  });

  it("New strategy hands the choice to the host, with nothing unsaved to carry from a saved strategy (#431)", async () => {
    const { onNavigateStrategy, onNewStrategy } = renderPanel("strat-1");
    await nameInput();
    fireEvent.click(within(screen.getByTestId("strategy-start-actions")).getByRole("button", { name: "New strategy" }));
    expect(onNewStrategy).toHaveBeenCalledTimes(1);
    expect(onNewStrategy).toHaveBeenCalledWith(null);
    expect(onNavigateStrategy).not.toHaveBeenCalled();
  });

  it("New strategy stores a never-saved draft's edits at once, letters just typed included (#431)", async () => {
    const { onNewStrategy } = renderPanel(null);
    fireEvent.change(await nameInput(), { target: { value: "Typed just now" } });
    fireEvent.click(within(screen.getByTestId("strategy-start-actions")).getByRole("button", { name: "New strategy" }));
    // Stored, the draft is read from the browser by the host: nothing more is handed over.
    expect(onNewStrategy).toHaveBeenCalledWith(null);
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
  });

  it("without a host to ask, New strategy starts a blank strategy", async () => {
    const { onNavigateStrategy } = renderPanel("strat-1", null, "/", false);
    await nameInput();
    fireEvent.click(within(screen.getByTestId("strategy-start-actions")).getByRole("button", { name: "New strategy" }));
    expect(onNavigateStrategy).toHaveBeenCalledWith(null);
  });

  it("shows Run backtest in the header of a saved, runnable strategy", async () => {
    const user = userEvent.setup({ delay: null });
    renderPanel("strat-1");
    await nameInput();
    const run = within(header()).getByRole("button", { name: "Run backtest" });
    await waitFor(() => expect(run).toBeEnabled());
    await user.click(run);
    expect((await screen.findByRole("dialog", { name: "New backtest" })).textContent).toBe("run strat-1");
  });

  it("opens the New backtest form from the address, so a tour step can show it, and marks Save and Run for the tour (#918)", async () => {
    renderPanel("strat-1", null, "/strategies/strat-1?slot=execution&backtest=new");
    await nameInput();
    expect((await screen.findByRole("dialog", { name: "New backtest" })).textContent).toBe("run strat-1");
    expect(header().querySelector('[data-learn-id="strategy:save"]')).toHaveTextContent(/Save/);
    expect(header().querySelector('[data-learn-id="strategy:run-backtest"]')).toHaveTextContent("Run backtest");
  });

  it("disables it with the reason and links to the problems", async () => {
    validate.mockResolvedValue({ valid: false, diagnostics: [{ path: "risk.rules[0]", code: "x", message: "Needs a stop" }] });
    const user = userEvent.setup({ delay: null });
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(within(header()).getByTestId("run-blocked-reason")).toHaveTextContent("Fix the one thing left to run it."));
    expect(within(header()).getByRole("button", { name: "Run backtest" })).toBeDisabled();
    await user.click(within(header()).getByRole("button", { name: "Show problems" }));
    expect(await screen.findByRole("tab", { name: /^Risk/, selected: true })).toBeTruthy();
  });

  it("re-runs the saved revision with the last run's settings in one step, and links to the run", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-old", status: "done" }]);
    (fetchBacktestJob as jest.Mock).mockResolvedValue(LAST_JOB);
    (submitBacktest as jest.Mock).mockResolvedValue({ job_id: "run-new", run_id: "run-new", status: "pending" });
    const user = userEvent.setup({ delay: null });
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(fetchBacktestJob).toHaveBeenCalled());
    let rerun: HTMLElement | undefined;
    await waitFor(async () => {
      rerun = (await menuItems()).find((item) => item.textContent === RERUN);
      expect(rerun).toBeTruthy();
    });
    await user.click(rerun!);
    await waitFor(() => expect(submitBacktest).toHaveBeenCalledTimes(1));
    expect((submitBacktest as jest.Mock).mock.calls[0]![0]).toEqual({
      ir_id: "strat-1",
      start_date: "2025-01-02",
      end_date: "2025-12-31",
      cost_assumptions: LAST_JOB.cost_assumptions,
      extra_env: { "initial-cash": "50000", benchmark: "SPY" },
    });
    const queued = await screen.findByTestId("run-queued");
    expect(within(queued).getByRole("link", { name: "Open the run" })).toHaveAttribute("href", "/en/backtests/run-new/overview");
  });

  it("offers no re-run when the last run stored no starting cash and benchmark", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-old", status: "done" }]);
    (fetchBacktestJob as jest.Mock).mockResolvedValue({ ...LAST_JOB, evaluation: {} });
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(within(header()).getByRole("button", { name: "Run backtest" })).toBeEnabled());
    await waitFor(() => expect(fetchBacktestJob).toHaveBeenCalled());
    noRerun();
  });

  it("falls back to the run's dates when its job record is gone, and offers no re-run", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([
      { run_id: "run-old", status: "done", period_start: "2024-01-02", period_end: "2024-06-28" },
    ]);
    (fetchBacktestJob as jest.Mock).mockRejectedValue(new Error("not found"));
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(fetchBacktestJob).toHaveBeenCalled());
    await waitFor(() => expect(within(header()).getByRole("button", { name: "Run backtest" })).toBeEnabled());
    noRerun();
  });

  it("offers no re-run while there are unsaved edits", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([{ run_id: "run-old", status: "done" }]);
    (fetchBacktestJob as jest.Mock).mockResolvedValue(LAST_JOB);
    renderPanel("strat-1");
    await nameInput();
    await waitFor(async () => expect((await menuItems()).map((item) => item.textContent)).toContain(RERUN));
    closeMenu();
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    fireEvent.change(await nameInput(), { target: { value: "Edited" } });
    await waitFor(noRerun);
    expect(within(header()).getByTestId("run-blocked-reason")).toHaveTextContent("Save your edits to run them.");
  });
});

describe("V3StrategyPanel: loading another tab's edit to the Universe query (issue #513)", () => {
  const withLimit = (doc: V3Document, value: number): V3Document =>
    ({ ...doc, universe: { ...doc.universe, query: { ...doc.universe.query, limit: { type: "lit", value } } } }) as V3Document;
  const limitOf = (doc: V3Document) => (doc.universe.query.limit as { value: number }).value;

  function otherTabWrites(doc: V3Document, savedAt = "2026-12-07T11:00:00Z") {
    const key = draftKey("strat-1");
    const newValue = JSON.stringify({ doc, base: example, baseHash: "h1", savedAt, tab: "the-other-tab" });
    window.localStorage.setItem(key, newValue);
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key, newValue }));
    });
  }

  /** The limit as the editor shows it, collapsed or open. */
  const shownLimit = () => {
    const collapsed = document.querySelector('[data-testid="query-keep-text"]');
    if (collapsed) return collapsed.textContent?.replace(/^top /, "") ?? null;
    const input = document.querySelector('[data-path="universe.query.limit"]')?.closest("span")?.querySelector("input");
    return (input as HTMLInputElement | null)?.value ?? null;
  };

  beforeEach(() => {
    // Like the server: each check describes the expressions of the document it checked.
    validate.mockImplementation(async (doc: V3Document) => ({
      valid: true,
      diagnostics: [],
      expressions: { "universe.query.limit": String(limitOf(doc)) },
    }));
  });

  it("names the change, loads it into the editor and the stored draft, and Revert goes back to the save", async () => {
    renderPanel("strat-1");
    await nameInput();
    await waitFor(() => expect(shownLimit()).toBe("100"));
    otherTabWrites(withLimit(example, 40));
    const banner = await screen.findByTestId("other-tab");
    expect(banner.textContent).toContain("limit 100 → 40");
    fireEvent.click(within(banner).getByRole("button", { name: "Load their edits" }));
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/Loaded the other tab's edits into yours/);
    await waitFor(() => expect(shownLimit()).toBe("40"));
    expect(screen.getByText("Unsaved changes")).toBeTruthy();
    // The loaded edits are stored already, as the other tab's draft: this tab need not write them again (#533).
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));
    });
    expect(limitOf(readDraft("strat-1")!.doc)).toBe(40);

    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    expect(screen.getByText("Saved")).toBeTruthy();
    // Never the merged value under a Saved badge, not even before the next check answers.
    expect(shownLimit()).toBe("100");
    await waitFor(() => expect(validate).toHaveBeenLastCalledWith(expect.objectContaining({ name: example.name })));
    expect(shownLimit()).toBe("100");
    expect(screen.queryByTestId("remote-notice")).toBeNull();
    // This tab took the other tab's stored draft as its own, so the revert clears it even if
    // that tab is gone; were it still open, it would write its edits again (issue #533).
    await waitFor(() => expect(readDraft("strat-1")).toBeNull());
  });

  it("shows the loaded value at once, before the next check answers", async () => {
    renderPanel("strat-1");
    await nameInput();
    // The first check has answered: the editor shows the server's description of the limit.
    await waitFor(() => expect(validate).toHaveBeenCalled());
    await act(async () => undefined);
    expect(shownLimit()).toBe("100");
    let answer: (value: unknown) => void = () => undefined;
    validate.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    otherTabWrites(withLimit(example, 40));
    fireEvent.click(within(await screen.findByTestId("other-tab")).getByRole("button", { name: "Load their edits" }));
    expect(shownLimit()).toBe("40");
    answer({ valid: true, diagnostics: [], expressions: { "universe.query.limit": "40" } });
  });

  it("takes the other tab's latest edit when it edits again before this tab loads", async () => {
    renderPanel("strat-1");
    await nameInput();
    otherTabWrites(withLimit(example, 4), "2026-12-07T11:00:00Z");
    await screen.findByTestId("other-tab");
    otherTabWrites(withLimit(example, 40), "2026-12-07T11:00:02Z");
    const banner = screen.getByTestId("other-tab");
    await waitFor(() => expect(banner.textContent).toContain("limit 100 → 40"));
    fireEvent.click(within(banner).getByRole("button", { name: "Load their edits" }));
    await waitFor(() => expect(shownLimit()).toBe("40"));
  });

  it("raises the banner for a newer edit after this tab has stored the loaded one (issue #533)", async () => {
    renderPanel("strat-1");
    await nameInput();
    otherTabWrites(withLimit(example, 40), "2026-12-07T11:00:00Z");
    fireEvent.click(within(await screen.findByTestId("other-tab")).getByRole("button", { name: "Load their edits" }));
    await waitFor(() => expect(shownLimit()).toBe("40"));
    // The other tab writes the same edit again (as tabs did to each other before #533's fix).
    otherTabWrites(withLimit(example, 40), "2026-12-07T11:00:05Z");
    await act(async () => undefined);
    expect(screen.queryByTestId("other-tab")).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));

    otherTabWrites(withLimit(example, 30), "2026-12-07T11:00:15Z");
    const banner = await screen.findByTestId("other-tab");
    // Against what this tab holds (the loaded 40), not the saved 100 (#548).
    expect(banner.textContent).toContain("limit 40 → 30");
    expect(shownLimit()).toBe("40");
  });

  it("clears the Loaded notice when a newer edit from the other tab arrives", async () => {
    renderPanel("strat-1");
    await nameInput();
    otherTabWrites(withLimit(example, 40));
    fireEvent.click(within(await screen.findByTestId("other-tab")).getByRole("button", { name: "Load their edits" }));
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/Loaded/);
    otherTabWrites(withLimit(example, 30), "2026-12-07T11:01:00Z");
    await screen.findByTestId("other-tab");
    expect(screen.queryByTestId("remote-notice")).toBeNull();
  });
});

describe("V3StrategyPanel: a newer edit after the other tab loaded this one (issue #533)", () => {
  it("writes this tab's newer edit even after the other tab took in its earlier one", async () => {
    // This tab is A. It edits; tab B loads that edit and stores it as its own draft;
    // A edits again. B learns of it only from A's stored draft, so A must write it.
    renderPanel("strat-1");
    const input = await nameInput();
    fireEvent.change(input, { target: { value: "Edited once" } });
    await waitFor(() => expect(readDraft("strat-1")?.doc.name).toBe("Edited once"), { timeout: DRAFT_WRITE_MS + 1_000 });
    const loadedByB = readDraft("strat-1")!;
    const key = draftKey("strat-1");
    const newValue = JSON.stringify({ ...loadedByB, savedAt: "2026-12-07T11:00:05Z", tab: "tab-b" });
    window.localStorage.setItem(key, newValue);
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key, newValue }));
    });
    // B holds nothing A lacks: no banner here, and nothing for A to write back.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));
    });
    expect(screen.queryByTestId("other-tab")).toBeNull();
    expect(readDraft("strat-1")?.tab).toBe("tab-b");

    // B reverts, clearing its draft: A's edits are stored again, as A's.
    window.localStorage.removeItem(key);
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key, newValue: null }));
    });
    await waitFor(() => expect(readDraft("strat-1")).toMatchObject({ tab: TAB_ID, doc: { name: "Edited once" } }), {
      timeout: DRAFT_WRITE_MS + 1_000,
    });

    fireEvent.change(input, { target: { value: "Edited twice" } });
    await waitFor(() => expect(readDraft("strat-1")).toMatchObject({ tab: TAB_ID, doc: { name: "Edited twice" } }), {
      timeout: DRAFT_WRITE_MS + 1_000,
    });
  });

  it("clears a restored draft left by an earlier page load on Revert", async () => {
    const saveForm = (doc: V3Document) => documentForSave(documentForEditing(doc));
    const key = draftKey("strat-1");
    window.localStorage.setItem(
      key,
      JSON.stringify({
        doc: saveForm({ ...example, name: "Kept from before" }),
        base: saveForm(example),
        baseHash: "h1",
        savedAt: "2026-12-07T10:00:00Z",
        tab: "previous-page-load",
      }),
    );
    renderPanel("strat-1");
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameInput()).value).toBe("Kept from before");
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, DRAFT_WRITE_MS + 200));
    });
    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    await waitFor(() => expect(readDraft("strat-1")).toBeNull());
  });
});

describe("V3StrategyPanel request states (issue #418)", () => {
  it("says the editor is loading while the authoring metadata is pending", async () => {
    loadAuthoring.mockReturnValue(new Promise(() => undefined));
    renderPanel();
    expect(await screen.findByTestId("authoring-pending")).toHaveTextContent(/^Loading the strategy editor…$/);
    expect(screen.getByTestId("authoring-pending")).toHaveAttribute("data-state", "loading");
  });

  it("says it is loading this strategy while the saved strategy is on its way (#1000)", async () => {
    detail.mockReturnValue(new Promise(() => undefined));
    renderPanel("strat-1");
    expect(await screen.findByTestId("strategy-opening")).toHaveTextContent(/^Loading this strategy…$/);
  });

  it("shows a failed authoring request with Try again", async () => {
    loadAuthoring.mockRejectedValueOnce(new HttpApiError(SERVER_TIMEOUT, 504, null)).mockResolvedValueOnce(authoring);
    renderPanel();
    const alert = await screen.findByTestId("authoring-error");
    expect(alert).toHaveTextContent(/^Couldn't load the strategy editor\. The server took too long to answer\.Try again$/);
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByTestId("authoring-error")).toBeNull());
    expect(screen.getByRole("tab", { name: /Universe/ })).toBeTruthy();
  });

  it("shows a failed strategy load with Try again instead of an empty page", async () => {
    detail.mockRejectedValueOnce(new HttpApiError(SERVER_TIMEOUT, 504, null)).mockResolvedValueOnce(SAVED);
    renderPanel("strat-1");
    const alert = await screen.findByTestId("strategy-load-error");
    expect(alert).toHaveTextContent(/^Couldn't load this strategy\. The server took too long to answer\.Try again$/);
    expect(screen.queryByRole("textbox", { name: "Name of this strategy" })).toBeNull();
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect((await nameInput()).value).toBe(example.name);
    expect(screen.queryByTestId("strategy-load-error")).toBeNull();
  });

  it("says beside Run backtest, and on it, why a saved strategy whose check failed can't run", async () => {
    validate.mockRejectedValue(new Error("Request failed 502: bad gateway"));
    renderPanel("strat-1");
    await screen.findByTestId("strategy-check-error");
    const reason = "The strategy couldn't be checked, so it can't run yet. Press Try again.";
    expect(screen.getByTestId("run-blocked-reason").textContent).toBe(reason);
    expect(screen.getByRole("button", { name: "Run backtest" })).toHaveAttribute("title", reason);
  });

  it("shows a failed check with Try again", async () => {
    validate.mockRejectedValueOnce(new Error("Request failed 502: bad gateway")).mockResolvedValue({ valid: true, diagnostics: [] });
    renderPanel();
    const alert = await screen.findByTestId("strategy-check-error");
    expect(alert).toHaveTextContent(/^Couldn't check the strategy\. /);
    expect(alert).toHaveAttribute("data-state", "failed");
    expect(screen.getByTestId("strategy-status").textContent).toBe("Check failed");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByTestId("strategy-status").textContent).toBe("Runnable once saved"));
    expect(screen.queryByTestId("strategy-check-error")).toBeNull();
  });
});

describe("V3StrategyPanel: Screens → Use in strategy (issue #429)", () => {
  const row = (field: string) => ({ type: "ref", ns: "row", field });
  /** The Spec's conversion of the screen, as Screens sends it (#624). */
  const HIGH_RS_QUERY = {
    type: "query",
    version: 3,
    from: "screener",
    fields: { ticker: row("ticker"), rs_rating: row("rs_rating"), close: row("close") },
    where: {
      type: "all",
      items: [
        { type: "gte", left: row("rs_rating"), right: { type: "lit", value: 90 } },
        { type: "gte", left: row("close"), right: { type: "lit", value: 5 } },
      ],
    },
    order_by: [
      { expr: row("rs_rating"), direction: "desc" },
      { expr: row("ticker"), direction: "asc" },
    ],
    limit: { type: "lit", value: 50 },
  };

  const HIGH_RS: ScreenHandoff = { id: 1, name: "High Relative Strength", query: HIGH_RS_QUERY as never };

  function renderWithScreen(handoff: ScreenHandoff) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onScreenHandoffDone = jest.fn();
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <V3StrategyPanel routeStrategyIrId={null} screenHandoff={handoff} onScreenHandoffDone={onScreenHandoffDone} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    return { onScreenHandoffDone };
  }

  async function savedQuery() {
    save.mockImplementation(async (body: { ir_id: string; title: string }) => ({ ...body, ir_content_hash: "h2" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    return save.mock.calls[0]![0] as { title: string; spec: V3Document };
  }

  it("opens a new draft named after the screen whose Universe query is the screen", async () => {
    const { onScreenHandoffDone } = renderWithScreen(HIGH_RS);
    await waitFor(async () => expect((await nameInput()).value).toBe("High Relative Strength"));
    expect(onScreenHandoffDone).toHaveBeenCalled();
    expect(screen.getByTestId("remote-notice").textContent).toMatch(/screen “High Relative Strength”/);
    const body = await savedQuery();
    expect(body.title).toBe("High Relative Strength");
    expect(body.spec.universe.query).toMatchObject({
      where: {
        type: "all",
        items: [
          { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 90 } },
          { type: "gte", left: { type: "ref", ns: "row", field: "close" }, right: { type: "lit", value: 5 } },
        ],
      },
      order_by: [
        { expr: { type: "ref", ns: "row", field: "rs_rating" }, direction: "desc" },
        { expr: { type: "ref", ns: "row", field: "ticker" }, direction: "asc" },
      ],
      limit: { type: "lit", value: 50 },
    });
  });

  const question = () => screen.findByRole("alertdialog", { name: "You have an unsaved draft" });

  it("asks before touching an unsaved draft, and can replace only its Universe query", async () => {
    writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    renderWithScreen(HIGH_RS);
    const asked = await question();
    expect(asked.textContent).toContain('“My draft” isn\'t saved. You can put the screen “High Relative Strength” in its Universe');
    expect(screen.queryByTestId("screen-handoff-choice")).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Name of this strategy" })).toBeNull();
    fireEvent.click(within(asked).getByRole("button", { name: "Use the screen in this draft" }));
    expect((await nameInput()).value).toBe("My draft");
    const body = await savedQuery();
    expect(body.spec.name).toBe("My draft");
    expect(body.spec.universe.query.limit).toEqual({ type: "lit", value: 50 });
  });

  it("cancels without touching the unsaved draft", async () => {
    writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    const { onScreenHandoffDone } = renderWithScreen(HIGH_RS);
    fireEvent.click(within(await question()).getByRole("button", { name: "Keep my draft" }));
    expect(onScreenHandoffDone).toHaveBeenCalledTimes(1);
    expect(await screen.findByTestId("draft-offer")).toBeTruthy();
    expect(readDraft(null)?.doc.name).toBe("My draft");
  });

  it("leaves an open saved strategy for a new draft, then starts it from the screen", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onScreenHandoffDone = jest.fn();
    const onNavigateStrategy = jest.fn();
    const ui = (route: string | null) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <V3StrategyPanel
            routeStrategyIrId={route}
            onNavigateStrategy={onNavigateStrategy}
            screenHandoff={HIGH_RS}
            onScreenHandoffDone={onScreenHandoffDone}
          />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const { rerender } = render(ui("strat-1"));
    await waitFor(() => expect(onNavigateStrategy).toHaveBeenCalledWith(null));
    expect(onNavigateStrategy).toHaveBeenCalledTimes(1);
    rerender(ui(null));
    await waitFor(async () => expect((await nameInput()).value).toBe("High Relative Strength"));
    expect(onScreenHandoffDone).toHaveBeenCalledTimes(1);
  });

  describe("closing the notice (#1402)", () => {
    const CLOSE = "Close this message";
    const tabTexts = () => screen.getAllByRole("tab").map((tab) => tab.textContent);

    it("hides that message only, leaves the tabs as they were, and focuses the tab on show", async () => {
      renderWithScreen(HIGH_RS);
      await screen.findByRole("tab", { name: /Alpha/ });
      expect(screen.getByTestId("remote-notice").textContent).toMatch(/^New draft from the screen “High Relative Strength”/);
      const before = tabTexts();
      await userEvent.click(screen.getByRole("tab", { name: /Alpha/ }));
      await userEvent.click(screen.getByRole("button", { name: CLOSE }));
      expect(screen.queryByTestId("remote-notice")).toBeNull();
      expect(screen.queryByRole("button", { name: CLOSE })).toBeNull();
      expect(screen.getByRole("tab", { name: /Alpha/ })).toHaveFocus();
      expect(tabTexts()).toEqual(before);
      await userEvent.click(screen.getByRole("tab", { name: /Portfolio/ }));
      expect(screen.queryByTestId("remote-notice")).toBeNull();
    });

    it("doesn't come back on a reload, and a later message shows as usual", async () => {
      renderWithScreen(HIGH_RS);
      await screen.findByRole("tab", { name: /Alpha/ });
      await userEvent.click(screen.getByRole("button", { name: CLOSE }));
      await waitFor(() => expect(readDraft(null)?.doc.name).toBe("High Relative Strength"), { timeout: DRAFT_WRITE_MS + 1_000 });
      cleanup();
      renderPanel();
      const offer = await screen.findByTestId("draft-offer");
      expect(screen.queryByTestId("remote-notice")).toBeNull();
      await userEvent.click(within(offer).getByRole("button", { name: "Restore" }));
      expect(screen.getByTestId("remote-notice").textContent).toMatch(/^Restored your unsaved changes from \d/);
      expect(screen.getByRole("button", { name: CLOSE })).toBeTruthy();
    });

    it("another draft from a screen shows its own notice", async () => {
      renderWithScreen(HIGH_RS);
      await screen.findByRole("tab", { name: /Alpha/ });
      await userEvent.click(screen.getByRole("button", { name: CLOSE }));
      cleanup();
      window.localStorage.clear();
      renderWithScreen({ ...HIGH_RS, id: 2, name: "Second screen" });
      await waitFor(() => expect(screen.getByTestId("remote-notice").textContent).toMatch(/^New draft from the screen “Second screen”/));
    });
  });

  it("can start a new draft from the screen instead", async () => {
    writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    renderWithScreen(HIGH_RS);
    fireEvent.click(within(await question()).getByRole("button", { name: "Discard it and start a new one" }));
    await waitFor(async () => expect((await nameInput()).value).toBe("High Relative Strength"));
    const body = await savedQuery();
    expect(body.spec.universe.query.limit).toEqual({ type: "lit", value: 50 });
  });

  it.each([
    ["use" as const, "My draft"],
    ["discard" as const, "High Relative Strength"],
  ])("takes the answer already given on Screens (%s) without asking again (#1359)", async (draft, name) => {
    writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    renderWithScreen({ ...HIGH_RS, draft });
    await waitFor(async () => expect((await nameInput()).value).toBe(name));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    const body = await savedQuery();
    expect(body.title).toBe(name);
    expect(body.spec.universe.query.limit).toEqual({ type: "lit", value: 50 });
  });

  describe("a new draft whose order to buy in names dollar volume waits for its served title (#431)", () => {
    const LIQUID: ScreenHandoff = {
      id: 2,
      name: "High Relative Strength",
      query: { ...HIGH_RS_QUERY, fields: { ...HIGH_RS_QUERY.fields, adv20_dollar: row("adv20_dollar") } } as never,
      draft: "discard",
    };
    const NOTICE =
      "New draft from the screen “High Relative Strength”: its filters, sort and limit are the Universe query. New stocks are bought in order of RS rating, then “Average daily dollar volume, 20 sessions (USD)”, highest first. You can change this under Candidate order in Portfolio. Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).";
    const storeMyDraft = () =>
      writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
    const settle = () => act(async () => new Promise((resolve) => setTimeout(resolve, 50)));

    it("makes nothing and discards nothing until the titles load, then says the whole order", async () => {
      let served: (value: unknown) => void = () => undefined;
      loadAuthoring.mockReturnValue(new Promise((resolve) => (served = resolve)));
      storeMyDraft();
      const { onScreenHandoffDone } = renderWithScreen(LIQUID);
      await settle();
      expect(readDraft(null)?.doc.name).toBe("My draft");
      expect(screen.queryByTestId("remote-notice")).toBeNull();
      expect(onScreenHandoffDone).not.toHaveBeenCalled();
      await act(async () => served(authoring));
      await waitFor(async () => expect((await nameInput()).value).toBe("High Relative Strength"));
      expect(screen.getByTestId("remote-notice").textContent).toBe(NOTICE);
      expect(onScreenHandoffDone).toHaveBeenCalledTimes(1);
    });

    it("a failed load shows the editor's error and makes no draft; Try again then makes it", async () => {
      loadAuthoring.mockRejectedValueOnce(new HttpApiError(SERVER_TIMEOUT, 504, null)).mockResolvedValueOnce(authoring);
      storeMyDraft();
      const { onScreenHandoffDone } = renderWithScreen(LIQUID);
      const alert = await screen.findByTestId("authoring-error");
      expect(alert).toHaveTextContent(/^Couldn't load the strategy editor\. The server took too long to answer\.Try again$/);
      await settle();
      expect(readDraft(null)?.doc.name).toBe("My draft");
      expect(screen.queryByTestId("remote-notice")).toBeNull();
      expect(onScreenHandoffDone).not.toHaveBeenCalled();
      fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
      await waitFor(async () => expect((await nameInput()).value).toBe("High Relative Strength"));
      expect(screen.getByTestId("remote-notice").textContent).toBe(NOTICE);
      expect(screen.queryByTestId("authoring-error")).toBeNull();
    });

    function Host({ onDone }: { onDone: () => void }) {
      const [route, setRoute] = useState<string | null>(null);
      const [handoff, setHandoff] = useState<ScreenHandoff | null>(LIQUID);
      return (
        <>
          <button type="button" onClick={() => setRoute("strat-1")}>
            Open a strategy
          </button>
          <V3StrategyPanel
            routeStrategyIrId={route}
            onNavigateStrategy={setRoute}
            screenHandoff={handoff}
            onScreenHandoffDone={() => {
              setHandoff(null);
              onDone();
            }}
          />
        </>
      );
    }

    it("opening a strategy during the wait drops the screen and the answer to discard", async () => {
      let served: (value: unknown) => void = () => undefined;
      loadAuthoring.mockReturnValue(new Promise((resolve) => (served = resolve)));
      storeMyDraft();
      const onDone = jest.fn();
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <MemoryRouter>
            <Host onDone={onDone} />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      await settle();
      expect(onDone).not.toHaveBeenCalled();
      fireEvent.click(screen.getByText("Open a strategy"));
      await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
      await act(async () => served(authoring));
      await waitFor(async () => expect((await nameInput()).value).toBe(example.name));
      await settle();
      expect(readDraft(null)?.doc.name).toBe("My draft");
      expect(screen.queryByTestId("remote-notice")).toBeNull();
    });

    it("leaving Strategies during the wait drops the screen, so coming back can't discard unasked", async () => {
      loadAuthoring.mockReturnValue(new Promise(() => undefined));
      storeMyDraft();
      const { onScreenHandoffDone } = renderWithScreen(LIQUID);
      await settle();
      expect(onScreenHandoffDone).not.toHaveBeenCalled();
      cleanup();
      expect(onScreenHandoffDone).toHaveBeenCalledTimes(1);
      expect(readDraft(null)?.doc.name).toBe("My draft");
    });
  });

  describe("sent while a saved strategy with unsaved edits is open (#1359)", () => {
    function PanelAtRoute({ onDone }: { onDone: () => void }) {
      const [route, setRoute] = useState<string | null>("strat-1");
      const [handoff, setHandoff] = useState<ScreenHandoff | null>(HIGH_RS);
      return (
        <>
          <button type="button" onClick={() => setRoute(null)}>
            Leave the strategy
          </button>
          <V3StrategyPanel
            routeStrategyIrId={route}
            onNavigateStrategy={setRoute}
            screenHandoff={handoff}
            onScreenHandoffDone={() => {
              setHandoff(null);
              onDone();
            }}
          />
        </>
      );
    }

    /** The saved strategy's own question first; "Start a new draft" then reaches the never-saved draft. */
    async function startNewDraft() {
      writeDraft(null, { doc: documentForSave(blankV3Document("My draft")), base: null, baseHash: null, savedAt: "2026-12-07T10:00:00Z" });
      const saved = documentForSave(documentForEditing(SAVED.spec as unknown as V3Document));
      writeDraft("strat-1", { doc: { ...saved, name: "Edited" }, base: saved, baseHash: "h1", savedAt: "2026-12-07T10:00:00Z" });
      const onDone = jest.fn();
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <MemoryRouter>
            <PanelAtRoute onDone={onDone} />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      const choice = await screen.findByTestId("screen-handoff-choice");
      expect(screen.queryByRole("alertdialog")).toBeNull();
      fireEvent.click(within(choice).getByRole("button", { name: "Start a new draft" }));
      expect((await question()).textContent).toContain('“My draft” isn\'t saved.');
      return onDone;
    }

    it.each([
      ["Use the screen in this draft", "My draft"],
      ["Discard it and start a new one", "High Relative Strength"],
    ])("%s opens %s with the screen, and the saved strategy's edits stay", async (answer, name) => {
      const onDone = await startNewDraft();
      fireEvent.click(screen.getByRole("button", { name: answer }));
      await waitFor(async () => expect((await nameInput()).value).toBe(name));
      expect(onDone).toHaveBeenCalledTimes(1);
      expect(readDraft("strat-1")?.doc.name).toBe("Edited");
      const body = await savedQuery();
      expect(body.title).toBe(name);
      expect(body.spec.universe.query.limit).toEqual({ type: "lit", value: 50 });
    });

    it("leaving the strategy with the question open drops the screen and keeps both drafts", async () => {
      const onDone = await startNewDraft();
      fireEvent.click(screen.getByText("Leave the strategy"));
      await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
      expect((await screen.findByTestId("draft-offer")).textContent).toContain("My draft");
      expect(onDone).toHaveBeenCalledTimes(1);
      expect(readDraft(null)?.doc.name).toBe("My draft");
      expect(readDraft("strat-1")?.doc.name).toBe("Edited");
    });

    it("Keep my draft leaves both drafts and the open strategy", async () => {
      const onDone = await startNewDraft();
      fireEvent.click(screen.getByRole("button", { name: "Keep my draft" }));
      expect((await screen.findByTestId("draft-offer")).textContent).toContain("Edited");
      expect(onDone).toHaveBeenCalledTimes(1);
      expect(readDraft(null)?.doc.name).toBe("My draft");
      expect(readDraft("strat-1")?.doc.name).toBe("Edited");
    });
  });
});

describe("V3StrategyPanel: Revert and the check (#852)", () => {
  it("can undo a Revert until the next edit (#871)", async () => {
    renderPanel("strat-1");
    await waitFor(() => expect(screen.getByTestId("strategy-status").textContent).toBe("Saved · runnable"));
    fireEvent.change(await nameInput(), { target: { value: "My edit" } });
    fireEvent.click(await screen.findByRole("button", { name: "Revert" }));
    expect((await nameInput()).value).not.toBe("My edit");
    fireEvent.click(screen.getByRole("button", { name: "Undo revert" }));
    expect((await nameInput()).value).toBe("My edit");
    expect(screen.queryByRole("button", { name: "Undo revert" })).toBeNull();
  });

  const PROBLEMS = [
    { path: "name", code: "x", message: "first problem" },
    { path: "name", code: "y", message: "second problem" },
  ];

  it("shows the saved document's own check at once after Revert, never the edit's problems", async () => {
    validate.mockImplementation(async (doc: V3Document) =>
      doc.name === "Broken" ? { valid: false, diagnostics: PROBLEMS } : { valid: true, diagnostics: [] },
    );
    renderPanel("strat-1");
    const status = () => screen.getByTestId("strategy-status").textContent;
    await waitFor(() => expect(status()).toBe("Saved · runnable"));
    // More edits than the remembered results hold, each checked, before the one with problems.
    for (let n = 0; n < 9; n++) {
      fireEvent.change(await nameInput(), { target: { value: `Edit ${n}` } });
      await waitFor(() => expect(validate.mock.calls.some(([d]) => (d as V3Document).name === `Edit ${n}`)).toBe(true));
      await waitFor(() => expect(status()).toBe("Runnable once saved"));
    }
    fireEvent.change(await nameInput(), { target: { value: "Broken" } });
    await waitFor(() => expect(status()).toBe("Not runnable: 2 things to do"));
    const calls = validate.mock.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    // At once, in the same render: the remembered check of the saved document, not the edit's.
    expect(status()).toBe("Saved · runnable");
    expect(screen.queryByText("first problem")).toBeNull();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 600));
    });
    expect(status()).toBe("Saved · runnable");
    expect(validate.mock.calls.length).toBe(calls);
  }, 20_000);

  it("with no check of the saved document yet, Revert says Checking…, not the edit's problems", async () => {
    // The saved document's check never answers, so nothing is remembered for it.
    validate.mockImplementation((doc: V3Document) =>
      doc.name === "Broken" ? Promise.resolve({ valid: false, diagnostics: PROBLEMS }) : new Promise(() => undefined),
    );
    renderPanel("strat-1");
    const status = () => screen.getByTestId("strategy-status").textContent;
    fireEvent.change(await nameInput(), { target: { value: "Broken" } });
    await waitFor(() => expect(status()).toBe("Not runnable: 2 things to do"));
    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    expect(status()).toMatch(/^Checking…/);
    expect(screen.getByRole("button", { name: "Run backtest" })).toBeDisabled();
  });
});

describe("V3StrategyPanel: a new strategy in each of two tabs (#1366)", () => {
  const KEY = draftKey(null);
  const NOTICE = (name: string) =>
    `This browser is already keeping another unsaved new strategy, “${name}”, and it can keep only one. ` +
    "Your edits here will be lost if you reload or close this tab. Save this strategy to keep them.";
  const named = (name: string) => ({ ...documentForSave(blankV3Document(name)) });
  const raw = () => window.localStorage.getItem(KEY);
  const settle = (ms = DRAFT_WRITE_MS + 100) => act(async () => new Promise((resolve) => setTimeout(resolve, ms)));
  const rename = async (name: string) => fireEvent.change(await nameInput(), { target: { value: name } });
  const notice = () => screen.queryByTestId("new-draft-elsewhere")?.textContent ?? null;

  /** Another tab writes (or, with null, clears) the kept draft; the browser tells this one. */
  function otherTab(name: string | null, tell = true) {
    const value =
      name === null
        ? null
        : JSON.stringify({ doc: named(name), base: null, baseHash: null, savedAt: "2026-12-07T10:05:00.000Z", tab: "tab-a" });
    if (value === null) window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, value);
    if (tell) act(() => void window.dispatchEvent(new StorageEvent("storage", { key: KEY, newValue: value })));
    return value;
  }
  /** This tab, open and blank before the other kept its strategy. */
  async function openBlankBeforeOther(name = "Tab A") {
    renderPanel();
    await nameInput();
    return otherTab(name);
  }

  it("typing here leaves the other tab's draft as it is, says so once, and a reload offers that draft back", async () => {
    const kept = await openBlankBeforeOther();
    expect(notice()).toBeNull();
    await rename("Tab B");
    await settle();
    expect(raw()).toBe(kept);
    expect(notice()).toBe(NOTICE("Tab A"));
    const shown = screen.getByTestId("new-draft-elsewhere");
    expect(shown).toHaveAttribute("role", "status");
    expect(within(shown).queryByRole("button")).toBeNull();
    await rename("Tab B, more");
    await settle();
    // The same element with the same text: a screen reader isn't told again.
    expect(screen.getByTestId("new-draft-elsewhere")).toBe(shown);
    expect(notice()).toBe(NOTICE("Tab A"));
    act(() => void window.dispatchEvent(new Event("pagehide")));
    expect(raw()).toBe(kept);

    cleanup();
    expect(raw()).toBe(kept);
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    expect((await nameInput()).value).toBe("Tab A");
  });

  it("names a kept strategy without a name Untitled strategy", async () => {
    await openBlankBeforeOther(" ");
    await rename("Tab B");
    await waitFor(() => expect(notice()).toBe(NOTICE("Untitled strategy")));
  });

  it("saving here leaves the other tab's draft kept, and the notice goes", async () => {
    save.mockImplementation(async (body: { ir_id: string }) => ({ ...body, ir_content_hash: "h2" }));
    head.mockImplementation(async (id: string) => ({ ir_id: id, ir_content_hash: "h2" }));
    const kept = await openBlankBeforeOther();
    await rename("Tab B");
    // Saved before the edit is due to be kept: the save alone must leave the other draft.
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByTestId("strategy-header")).toHaveTextContent("Saved"));
    expect(save.mock.calls[0][0].spec.name).toBe("Tab B");
    expect(raw()).toBe(kept);
    expect(notice()).toBeNull();
    await settle();
    expect(raw()).toBe(kept);
  });

  it("when the other tab saves, this tab's edits are kept at once, and a reload offers them", async () => {
    await openBlankBeforeOther();
    await rename("Tab B");
    await waitFor(() => expect(notice()).toBe(NOTICE("Tab A")));
    otherTab(null);
    expect(notice()).toBeNull();
    expect(readDraft(null)).toMatchObject({ doc: { name: "Tab B" }, base: null, baseHash: null, tab: TAB_ID });
    cleanup();
    renderPanel();
    expect(await screen.findByTestId("draft-offer")).toHaveTextContent("“Tab B”");
  });

  it("this tab's draft discarded from a third tab doesn't come back until the next edit here", async () => {
    renderPanel();
    await rename("Mine");
    await settle();
    expect(readDraft(null)?.doc.name).toBe("Mine");
    otherTab(null);
    await settle();
    expect(raw()).toBeNull();
    expect(notice()).toBeNull();
    await rename("Mine, more");
    await settle();
    expect(readDraft(null)?.doc.name).toBe("Mine, more");
  });

  it("the same draft restored in both tabs: the first to edit is kept, the other is told at its next edit", async () => {
    const both = otherTab("Shared", false);
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    await settle();
    // Restoring isn't editing: the other tab still has its own.
    expect(raw()).toBe(both);
    const edited = otherTab("Shared, edited there");
    expect(notice()).toBeNull();
    await rename("Shared, edited here");
    await waitFor(() => expect(notice()).toBe(NOTICE("Shared, edited there")));
    await settle();
    expect(raw()).toBe(edited);
  });

  it.each([
    ["told of each edit", true],
    ["told only of the last", false],
  ])("the same draft restored in both tabs: changed back in the other tab, it is still that tab's (%s)", async (_how, tell) => {
    otherTab("Shared", false);
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    await settle();
    otherTab("Shared, edited there", tell);
    await rename("Shared, edited here");
    await waitFor(() => expect(notice()).toBe(NOTICE("Shared, edited there")));
    const back = otherTab("Shared");
    await settle();
    expect(raw()).toBe(back);
    expect(notice()).toBe(NOTICE("Shared"));
    await rename("Shared, edited here again");
    await settle();
    expect(raw()).toBe(back);
  });

  it("the same draft restored in both tabs: changed and changed back there before an edit here, it is still that tab's", async () => {
    otherTab("Shared", false);
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    await settle();
    otherTab("Shared, edited there");
    const back = otherTab("Shared");
    await rename("Shared, edited here");
    await settle();
    expect(raw()).toBe(back);
    expect(notice()).toBe(NOTICE("Shared"));
  });

  it("the same draft restored in both tabs: edited here first, it is this tab's to keep", async () => {
    otherTab("Shared", false);
    renderPanel();
    fireEvent.click(within(await screen.findByTestId("draft-offer")).getByRole("button", { name: "Restore" }));
    await rename("Shared, edited here");
    await settle();
    expect(notice()).toBeNull();
    expect(readDraft(null)).toMatchObject({ doc: { name: "Shared, edited here" }, tab: TAB_ID });
  });

  it("a draft that went on in its own tab after it was offered isn't discarded unseen", async () => {
    otherTab("Offered", false);
    renderPanel();
    const offer = await screen.findByTestId("draft-offer");
    // Told of the edit, the offer is the latest.
    otherTab("Edited since");
    expect(offer).toHaveTextContent("“Edited since”");
    const unseen = otherTab("Edited again", false);
    fireEvent.click(within(offer).getByRole("button", { name: "Discard" }));
    expect(raw()).toBe(unseen);
  });

  it.each([
    ["starting a new strategy", null, "Discard it and start blank"],
    ["the worked example", "trend-template-breakout", "Discard it and open the example"],
  ])("this tab's own edits discarded by %s leave the other tab's draft kept", async (_how, from, agree) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (draftFrom: string | null) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <V3StrategyPanel routeStrategyIrId={null} draftFrom={draftFrom} />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const { rerender } = render(page(null));
    await nameInput();
    const kept = otherTab("Tab A");
    await rename("Tab B");
    if (from) rerender(page(from));
    else fireEvent.click(screen.getByRole("button", { name: "New strategy" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("“Tab B” isn't saved.");
    fireEvent.click(within(dialog).getByRole("button", { name: agree }));
    if (from) await waitFor(async () => expect((await nameInput()).value).toBe(`Copy of ${example.name}`));
    else expect(await screen.findByTestId("draft-offer")).toHaveTextContent("“Tab A”");
    await settle();
    expect(raw()).toBe(kept);
  });

  it("a save that answers after another new strategy was begun leaves that one new (#1373)", async () => {
    let answer!: () => void;
    save.mockImplementationOnce(
      (body: { ir_id: string }) => new Promise((resolve) => (answer = () => resolve({ ...body, ir_content_hash: "h2" }))),
    );
    save.mockImplementationOnce(async (body: { ir_id: string }) => ({ ...body, ir_content_hash: "h3" }));
    const { onNavigateStrategy } = renderPanel(null, null, "/", false);
    await rename("First");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "New strategy" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Discard it and start blank" }));
    await rename("Second");
    onNavigateStrategy.mockClear();
    await act(async () => answer());
    await settle();
    expect(onNavigateStrategy).not.toHaveBeenCalled();
    expect((await nameInput()).value).toBe("Second");
    expect(readDraft(null)?.doc.name).toBe("Second");
    const first = save.mock.calls[0][0] as { ir_id: string };
    expect(readDraft(first.ir_id)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    const second = save.mock.calls[1][0] as { ir_id: string; title: string; expected_hash?: string };
    expect(second.title).toBe("Second");
    expect(second.expected_hash).toBeUndefined();
    expect(second.ir_id).not.toBe(first.ir_id);
  });

  it.each([
    ["with its tab", `,"tab":"an-earlier-load"`],
    ["from before tabs were told apart", ""],
  ])("a draft stored in today's format, %s, still loads unchanged", async (_which, tab) => {
    const doc = { ...example, name: "Kept yesterday" };
    const text = `{"doc":${JSON.stringify(doc)},"base":null,"baseHash":null,"savedAt":"2026-12-23T15:30:00.000Z"${tab}}`;
    window.localStorage.setItem("sigmarail.strategy-draft.v1:new", text);
    save.mockImplementation(async (body: { ir_id: string }) => ({ ...body, ir_content_hash: "h2" }));
    renderPanel();
    const offer = await screen.findByTestId("draft-offer");
    expect(offer).toHaveTextContent("“Kept yesterday”");
    expect(raw()).toBe(text);
    fireEvent.click(within(offer).getByRole("button", { name: "Restore" }));
    expect((await nameInput()).value).toBe("Kept yesterday");
    await settle();
    expect(raw()).toBe(text);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0].spec).toEqual(doc);
    await waitFor(() => expect(raw()).toBeNull());
  });
});

describe("V3StrategyPanel: problems after a check that failed (#1401)", () => {
  const PROBLEM = { path: "alpha.rules[id=a1].when", code: "x", message: "min_rs is too high" };
  const OTHER = { path: "portfolio.rules[id=p1].when", code: "y", message: "exit_rs is too low" };
  const status = () => screen.getByTestId("strategy-status").textContent;
  const tab = (name: RegExp) => screen.getByRole("tab", { name });
  const offline = () => Promise.reject(new Error("Request failed 502: bad gateway"));

  /** Neither the words, the counts nor the ways to them are left from the check before. */
  function expectNoProblems() {
    expect(screen.queryByText(PROBLEM.message)).toBeNull();
    expect(screen.queryByLabelText(/problems?$/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Show problems" })).toBeNull();
    expect(status()).toBe("Check failed");
    expect(screen.getAllByRole("button", { name: "Try again" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Run backtest" })).toBeDisabled();
  }

  it("a problem on one item fixed by editing another is gone with its count, and Try again shows only the new check's", async () => {
    let answer: () => Promise<unknown> = async () => ({ valid: false, diagnostics: [PROBLEM] });
    validate.mockImplementation(() => answer());
    renderPanel("strat-1", null, "/?slot=alpha");
    expect(await screen.findByText(PROBLEM.message)).toBeTruthy();
    expect(within(tab(/^Alpha/)).getByLabelText("1 problem").textContent).toBe("1");

    answer = offline;
    fireEvent.change(await nameInput(), { target: { value: "Edited elsewhere" } });
    await screen.findByTestId("strategy-check-error");
    expectNoProblems();
    expect(screen.getByTestId("run-blocked-reason").textContent).toBe("Save your edits to run them.");

    // They stay hidden while Try again runs.
    let arrive!: () => void;
    answer = () => new Promise((resolve) => (arrive = () => resolve({ valid: false, diagnostics: [OTHER] })));
    const calls = validate.mock.calls.length;
    fireEvent.click(within(screen.getByTestId("strategy-check-error")).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(validate.mock.calls.length).toBe(calls + 1));
    expect(screen.queryByText(PROBLEM.message)).toBeNull();
    expect(screen.queryByLabelText(/problems?$/)).toBeNull();

    await act(async () => arrive());
    expect(status()).toBe("Not runnable: 1 thing to do");
    expect(within(tab(/^Portfolio/)).getByLabelText("1 problem").textContent).toBe("1");
    expect(screen.getAllByLabelText(/problems?$/)).toHaveLength(1);
    expect(screen.queryByText(PROBLEM.message)).toBeNull();
  }, 10_000);

  it("a rule added to an empty slot takes the no-rules problem and its count away", async () => {
    const empty = { ...example, execution: { ...example.execution, rules: [] } } as V3Document;
    detail.mockResolvedValue({ ...SAVED, spec: empty });
    validate.mockImplementation(async (doc: V3Document) => {
      if (doc.execution.rules?.length) throw new Error("Request failed 502: bad gateway");
      return { valid: false, diagnostics: [{ path: "execution.rules", code: "no_rules", message: "Execution has no rules" }] };
    });
    renderPanel("strat-1", null, "/?slot=execution");
    expect(await screen.findByText("Execution has no rules")).toBeTruthy();
    expect(within(tab(/^Execution/)).getByLabelText("1 problem").textContent).toBe("1");
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    await screen.findByTestId("strategy-check-error");
    expect(screen.queryByText("Execution has no rules")).toBeNull();
    expectNoProblems();
  });

  it("holds when nothing was edited since the last good check, in the header and the Run backtest dialog too", async () => {
    let answer: () => Promise<unknown> = async () => ({ valid: false, diagnostics: [PROBLEM] });
    validate.mockImplementation(() => answer());
    renderPanel("strat-1", null, "/?slot=alpha&backtest=new");
    const dialog = await screen.findByRole("dialog", { name: "New backtest" });
    await waitFor(() => expect(dialog.dataset.notes).toBe("not runnable: 1 thing to do"));
    expect(screen.getByRole("button", { name: "Show problems" })).toBeTruthy();
    // An edit whose check fails, taken back: the saved strategy is open again, unedited, and its own check shows.
    answer = offline;
    fireEvent.change(await nameInput(), { target: { value: "Edited" } });
    await screen.findByTestId("strategy-check-error");
    expect(dialog.dataset.notes).toBe("");
    expectNoProblems();
    fireEvent.click(screen.getByRole("button", { name: "Revert" }));
    expect(status()).toBe("Saved · not runnable: 1 thing to do");
    expect(screen.getByText(PROBLEM.message)).toBeTruthy();
    expect(dialog.dataset.notes).toBe("not runnable: 1 thing to do");
  });

  it("an edited rule's sentence reads (updating…) while the check runs, and is left out once it fails, as before", async () => {
    const path = "alpha.rule.a1";
    let fail!: () => void;
    validate
      .mockResolvedValueOnce({ valid: true, diagnostics: [], rules: { [path]: "when rated high: buy" } })
      .mockImplementation(() => new Promise((_resolve, reject) => (fail = () => reject(new Error("Request failed 502: bad gateway")))));
    renderPanel("strat-1", null, "/?slot=alpha");
    expect(await screen.findByText("when rated high: buy")).toBeTruthy();
    const calls = validate.mock.calls.length;
    fireEvent.change(screen.getAllByLabelText("Rule label")[0]!, { target: { value: "Edited" } });
    expect(await screen.findByText("when rated high: buy (updating…)")).toBeTruthy();
    await waitFor(() => expect(validate.mock.calls.length).toBe(calls + 1));
    await act(async () => fail());
    await screen.findByTestId("strategy-check-error");
    expect(screen.queryByText(/when rated high: buy/)).toBeNull();
  });
});

describe("the strategy header's save time (#1003, #1035)", () => {
  it("uses the one date form, with no seconds or 12-hour clock", () => {
    expect(formatTime(new Date(2026, 11, 10, 23, 26, 27).toISOString())).toBe("10 Dec 2026, 23:26");
    expect(formatTime(null)).toBe("");
  });
});
