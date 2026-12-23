/**
 * #1142 e2e at 2f474a6a: Screens → Use in strategy, in the whole app, after a strategy with an
 * unsaved edit was open. The screen goes into a new draft; the last strategy is never reopened over
 * it (#998 item 1), and its edit stays kept. Only the network is mocked.
 */
import { readFileSync } from "fs";
import { join } from "path";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

import { fetchSavedScreens, fetchTemplate } from "../api/screens";
import { fetchV3Authoring, validateV3Document } from "../api/strategyV3";
import SigmaRailApplication from "../App";
import { writeLastStrategy } from "../lib/lastStrategy";
import { fetchBacktestSpecDetail } from "../api/backtests";
import { startingSellRule } from "../components/strategyV3/startingRule";
import { readDraft, writeDraft } from "../components/strategyV3/v3Draft";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path.replace(/^\/+/, "")}` }));
jest.mock("@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.hook", () => ({
  useCurrentTenant: () => ({ data: { id: "tenant-1" } }),
}));
jest.mock("../lib/webmcpProvider", () => ({ initWebMCP: jest.fn() }));
jest.mock("../api/screens", () => ({
  previewIr: jest.fn(),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchTemplates: jest.fn().mockResolvedValue([{ id: "high_rs", label: "High Relative Strength" }]),
  fetchTemplate: jest.fn(),
  fetchPresets: jest.fn().mockResolvedValue([]),
  fetchFields: jest.fn().mockResolvedValue([]),
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [] }),
  fetchTurnover: jest.fn(),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
  deleteSavedScreen: jest.fn(),
}));
jest.mock("../api/strategyV3", () => ({
  ...jest.requireActual("../api/strategyV3"),
  fetchV3Authoring: jest.fn(),
  validateV3Document: jest.fn(),
  fetchV3UniverseMembers: jest.fn(() => new Promise(() => {})),
  fetchV3UniverseHistory: jest.fn(() => new Promise(() => {})),
}));
jest.mock("../api/universeFunnel", () => ({ fetchUniverseFunnel: jest.fn(() => new Promise(() => {})), UniverseFunnelError: class extends Error {} }));
jest.mock("../components/workbench/MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("../components/workbench/ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));
jest.mock("../api/backtests");
jest.mock("../api/live");
jest.mock("../api/evidence");
jest.mock("../lib/tenantRequest", () => ({ ...jest.requireActual("../lib/tenantRequest"), getActiveTenantId: () => "tenant-1" }));

const HIGH_RS = {
  type: "query",
  version: 3,
  from: "screener",
  fields: { ticker: { type: "ref", ns: "row", field: "ticker" } },
  where: { type: "all", items: [{ type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 90 } }] },
  order_by: [{ expr: { type: "ref", ns: "row", field: "ticker" }, direction: "asc" }],
  limit: { type: "lit", value: 50 },
};
const EXAMPLE = JSON.parse(
  readFileSync(join(__dirname, "../../../../sigmarail-spec/examples/v3/trend-template-breakout.json"), "utf-8"),
);
const AUTHORING = JSON.parse(
  readFileSync(join(__dirname, "../../../../sigmarail-spec/tests/fixtures/editing/authoring.json"), "utf-8"),
);

beforeEach(() => {
  window.localStorage.clear();
  (fetchV3Authoring as jest.Mock).mockResolvedValue(AUTHORING);
  (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [], expressions: {} });
  (fetchBacktestSpecDetail as jest.Mock).mockImplementation(async (id: string) => ({
    ir_id: id, schema_status: "v3", spec: EXAMPLE, ir_content_hash: "h1", title: EXAMPLE.name,
  }));
  (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => ({ id, label: "High Relative Strength", spec: HIGH_RS }));
});

const goTo = (path: string) =>
  act(async () => {
    window.history.pushState(null, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });

// First in the file: the application keeps the titles once it has read them, and this one needs them not to load.
// It keeps the saved screens too, so the list here has the screen the tests below choose.
describe("Back while a screen's new draft waits for the served titles (#431)", () => {
  const address = () => `${window.location.pathname}${window.location.search}`;
  const CHOOSE = "/en/strategies?new=choose";

  it("returns to How do you want to begin? and stays there; the screen is dropped", async () => {
    const ref = (field: string) => ({ type: "ref", ns: "row", field });
    (fetchV3Authoring as jest.Mock).mockRejectedValue(new Error("The titles are not loading"));
    (fetchSavedScreens as jest.Mock).mockResolvedValue({
      screens: [
        { id: 7, name: "Leaders above 90", spec: HIGH_RS, is_system: false },
        { id: 8, name: "Liquid leaders", spec: { ...HIGH_RS, fields: { ticker: ref("ticker"), adv20_dollar: ref("adv20_dollar") } }, is_system: false },
      ],
      unlisted: [],
      shared_catalog_available: true,
    });
    window.history.replaceState(null, "", CHOOSE);
    render(
      <BrowserRouter>
        <SigmaRailApplication />
      </BrowserRouter>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Choose a screen" }, { timeout: 5_000 }));
    fireEvent.click(await screen.findByRole("radio", { name: "Liquid leaders" }));
    fireEvent.click(screen.getByRole("button", { name: "Use this screen" }));
    await screen.findByTestId(/^authoring-(pending|error)$/, {}, { timeout: 5_000 });
    expect(address()).toBe("/en/strategies?new=blank");
    await act(async () => {
      window.history.back();
      await new Promise((resolve) => setTimeout(resolve, 300));
    });
    expect(address()).toBe(CHOOSE);
    expect(await screen.findByRole("heading", { name: "How do you want to begin?" })).toBeInTheDocument();
    // Forward again opens a blank draft: the screen went with the Back.
    await act(async () => {
      window.history.forward();
      await new Promise((resolve) => setTimeout(resolve, 300));
    });
    expect(address()).toBe("/en/strategies?new=blank");
    expect(screen.queryByText(/New draft from the screen/)).toBeNull();
  }, 20_000);
});

describe("Use in strategy with a never-saved draft stored (#1359)", () => {
  const SCREENS = "/en/screens?template=high_rs&view=list";
  const address = () => `${window.location.pathname}${window.location.search}`;
  const nameField = async () =>
    (await screen.findByRole("textbox", { name: "Name of this strategy" }, { timeout: 5_000 })) as HTMLInputElement;

  /** Screens, with the button pressed and the question open; the address and the draft as they were. */
  async function asked(screens = SCREENS) {
    writeLastStrategy("last-strategy");
    writeDraft(null, { doc: { ...EXAMPLE, name: "My idea" }, base: null, baseHash: null, savedAt: "2026-12-13T18:46:21Z" } as never);
    window.history.replaceState(null, "", screens);
    render(
      <BrowserRouter>
        <SigmaRailApplication />
      </BrowserRouter>,
    );
    await screen.findByTestId("screen-query", {}, { timeout: 5_000 });
    const before = { address: address(), draft: window.localStorage.getItem("sigmarail.strategy-draft.v1:new") };
    const button = screen.getByRole("button", { name: "Use in strategy" });
    button.focus();
    fireEvent.click(button);
    const dialog = await screen.findByRole("alertdialog", { name: "You have an unsaved draft" });
    expect(dialog.textContent).toContain(
      '"My idea" isn\'t saved. You can put the screen "High Relative Strength" in its Universe, or discard the draft and start a new one.',
    );
    expect(address()).toBe(before.address);
    return { before, button, dialog };
  }

  it.each(["Escape", "Keep my draft"])("%s stays on the screen with the draft as it was", async (answer) => {
    const { before, button, dialog } = await asked();
    if (answer === "Escape") fireEvent.keyDown(dialog, { key: "Escape" });
    else fireEvent.click(screen.getByRole("button", { name: answer }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(address()).toBe(before.address);
    expect(window.localStorage.getItem("sigmarail.strategy-draft.v1:new")).toBe(before.draft);
    expect(button).toHaveFocus();
  }, 20_000);

  it("Use the screen in this draft changes only its Universe query", async () => {
    await asked();
    fireEvent.click(screen.getByRole("button", { name: "Use the screen in this draft" }));
    expect((await nameField()).value).toBe("My idea");
    await waitFor(() => expect(readDraft(null)?.doc.universe.query).toMatchObject({ limit: { type: "lit", value: 50 } }));
    expect(readDraft(null)?.doc.alpha).toEqual(EXAMPLE.alpha);
    // #431: a screen put into a draft that exists adds no rule and changes no buying order.
    expect(readDraft(null)?.doc.portfolio).toEqual(EXAMPLE.portfolio);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  }, 20_000);

  it("Discard starts a new draft named after the screen", async () => {
    await asked();
    fireEvent.click(screen.getByRole("button", { name: "Discard it and start a new one" }));
    expect((await nameField()).value).toBe("High Relative Strength");
    await waitFor(() => expect(readDraft(null)?.doc.name).toBe("High Relative Strength"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    // #431: the screen is the Universe with RS rating added to its columns and nothing else changed,
    // and the one Portfolio rule is the starting sell rule.
    const doc = readDraft(null)!.doc;
    expect(doc.universe.query).toEqual({ ...HIGH_RS, fields: { ...HIGH_RS.fields, rs_rating: { type: "ref", ns: "row", field: "rs_rating" } } });
    expect(doc.portfolio.rules).toEqual([startingSellRule("p1")]);
    expect([doc.universe.rules ?? [], doc.alpha.rules ?? [], doc.execution.rules ?? []]).toEqual([[], [], []]);
    expect(doc.portfolio.allocation.order_by).toEqual([{ expr: { type: "ref", ns: "row", field: "rs_rating" }, direction: "desc" }]);
    expect(screen.getByText(/New draft from the screen/).textContent).toBe(
      "New draft from the screen “High Relative Strength”: its filters, sort and limit are the Universe query. RS rating was added to the Universe's columns because the sell rule reads it. New stocks are bought in order of RS rating, highest first. You can change this under Candidate order in Portfolio. Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    );
  }, 20_000);

  it("Discard names dollar volume by its served title when the screen's order to buy in has it", async () => {
    const ref = (field: string) => ({ type: "ref", ns: "row", field });
    const query = { ...HIGH_RS, fields: { ticker: ref("ticker"), adv20_dollar: ref("adv20_dollar") } };
    (fetchTemplate as jest.Mock).mockImplementation(async (id: string) => ({ id, label: "High Relative Strength", spec: query }));
    // Its own template: the application keeps a template it has read, and the tests above read high_rs.
    await asked("/en/screens?template=high_rs_liquid&view=list");
    fireEvent.click(screen.getByRole("button", { name: "Discard it and start a new one" }));
    await nameField();
    await waitFor(() =>
      expect(readDraft(null)?.doc.portfolio.allocation.order_by).toEqual([
        { expr: ref("rs_rating"), direction: "desc" },
        { expr: ref("adv20_dollar"), direction: "desc" },
      ]),
    );
    expect(screen.getByText(/New draft from the screen/).textContent).toBe(
      "New draft from the screen “High Relative Strength”: its filters, sort and limit are the Universe query. RS rating was added to the Universe's columns because the sell rule reads it. New stocks are bought in order of RS rating, then \"Average daily dollar volume, 20 sessions (USD)\", highest first. You can change this under Candidate order in Portfolio. Still to write before it can run: which of the screen's stocks to keep (Universe), when to buy (Alpha), how much to buy and the limits, such as how many stocks to hold (Portfolio), and how to place the orders (Execution).",
    );
  }, 20_000);

  it("a letter typed just before leaving for Screens is in the draft the question keeps", async () => {
    window.history.replaceState(null, "", "/en/strategies?new=blank");
    render(
      <BrowserRouter>
        <SigmaRailApplication />
      </BrowserRouter>,
    );
    fireEvent.change(await nameField(), { target: { value: "Typed just now" } });
    await goTo(SCREENS);
    await screen.findByTestId("screen-query", {}, { timeout: 5_000 });
    fireEvent.click(screen.getByRole("button", { name: "Use in strategy" }));
    expect((await screen.findByRole("alertdialog")).textContent).toContain('"Typed just now" isn\'t saved.');
    expect(readDraft(null)?.doc.name).toBe("Typed just now");
  }, 20_000);
});

describe("a screen chosen on How do you want to begin? over a draft the browser couldn't store (#431)", () => {
  const nameField = async () =>
    (await screen.findByRole("textbox", { name: "Name of this strategy" }, { timeout: 5_000 })) as HTMLInputElement;
  const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

  /** A new strategy typed with storage failing, then New strategy, Choose a screen, Use this screen: the question, asked once. */
  async function asked() {
    (fetchSavedScreens as jest.Mock).mockResolvedValue({
      screens: [{ id: 7, name: "Leaders above 90", spec: HIGH_RS, is_system: false }],
      unlisted: [],
      shared_catalog_available: true,
    });
    window.history.replaceState(null, "", "/en/strategies?new=blank");
    render(
      <BrowserRouter>
        <SigmaRailApplication />
      </BrowserRouter>,
    );
    fireEvent.change(await nameField(), { target: { value: "Not stored" } });
    await act(async () => new Promise((resolve) => setTimeout(resolve, 600)));
    expect(readDraft(null)).toBeNull();
    press("New strategy");
    fireEvent.click(await screen.findByRole("button", { name: "Choose a screen" }, { timeout: 5_000 }));
    fireEvent.click(await screen.findByRole("radio", { name: "Leaders above 90" }));
    press("Use this screen");
    const dialog = await screen.findByRole("alertdialog", { name: "You have an unsaved draft" });
    expect(dialog.textContent).toContain(
      '"Not stored" isn\'t saved. You can put the screen "Leaders above 90" in its Universe, or discard the draft and start a new one.',
    );
  }
  let full: jest.SpyInstance;
  beforeEach(() => {
    full = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
  });
  afterEach(() => full.mockRestore());

  it("Use the screen in this draft opens that draft with the screen as its Universe", async () => {
    await asked();
    press("Use the screen in this draft");
    expect((await nameField()).value).toBe("Not stored");
    expect(
      (await screen.findByText(/The Universe query now comes from the screen/, {}, { timeout: 5_000 })).textContent,
    ).toContain("The Universe query now comes from the screen “Leaders above 90”. Nothing else in the draft changed.");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  }, 20_000);

  it("Discard starts a new draft named after the screen", async () => {
    await asked();
    press("Discard it and start a new one");
    await waitFor(async () => expect((await nameField()).value).toBe("Leaders above 90"), { timeout: 5_000 });
    expect(screen.getByText(/New draft from the screen “Leaders above 90”/)).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  }, 20_000);

  it("Keep my draft leaves it waiting on the page", async () => {
    await asked();
    press("Keep my draft");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(`${window.location.pathname}${window.location.search}`).toBe("/en/strategies?new=choose");
    expect(screen.getByTestId("begin-draft").textContent).toContain('"Not stored" was last changed at');
  }, 20_000);
});

it("Use in strategy opens a new draft from the screen and keeps it, not the strategy last open", async () => {
  // A strategy was open before Screens (the e2e's "E2E screen to strategy").
  writeLastStrategy("last-strategy");
  // Its unsaved edit, kept in this browser when the person left it.
  writeDraft("last-strategy", { doc: { ...EXAMPLE, name: "Edited" }, base: EXAMPLE, baseHash: "h1", savedAt: "2026-12-13T18:46:21Z" } as never);
  window.history.replaceState(null, "", "/en/strategies/last-strategy?slot=settings");
  render(
    <BrowserRouter>
      <SigmaRailApplication />
    </BrowserRouter>,
  );
  expect(await screen.findByTestId("strategy-status", {}, { timeout: 5_000 })).toBeInTheDocument();
  // The side rail's Screener link, in the same page.
  await act(async () => {
    window.history.pushState(null, "", "/en/screens");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await waitFor(() => expect(screen.queryByTestId("strategy-status")).toBeNull());
  await act(async () => {
    window.history.replaceState(null, "", "/en/screens?template=high_rs&view=list");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await screen.findByTestId("screen-query", {}, { timeout: 5_000 });
  fireEvent.click(screen.getByRole("button", { name: "Use in strategy" }));
  // The screen became a new draft, and stays: the strategy last open isn't reopened over it.
  expect(await screen.findByText(/New draft from the screen “High Relative Strength”/, {}, { timeout: 5_000 })).toBeInTheDocument();
  await act(async () => new Promise((resolve) => setTimeout(resolve, 500)));
  expect(`${window.location.pathname}${window.location.search}`).toBe("/en/strategies?new=blank&slot=universe");
  expect(screen.queryByText(/New draft from the screen/)).toBeInTheDocument();
  expect(fetchBacktestSpecDetail).toHaveBeenCalledTimes(1);
  // The strategy left behind keeps its unsaved edit in this browser.
  expect(readDraft("last-strategy")?.doc.name).toBe("Edited");
}, 20_000);
