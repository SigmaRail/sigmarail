import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { fetchBacktestSpecs } from "../../api/backtests";
import { fetchCatalogTemplates } from "../../api/strategy";
import type { BacktestSpecSummary } from "../../types";
import { HowToBegin } from "../strategyV3/HowToBegin";
import { V3NameInput } from "../strategyV3/V3NameInput";
import { SpecLibraryModal } from "./SpecLibraryModal";

import { ApiError, SERVER_TIMEOUT } from "../../api/httpErrors";
jest.mock("../../api/backtests", () => ({ fetchBacktestSpecs: jest.fn(), fetchBacktestSpecDetail: jest.fn(), saveBacktestSpec: jest.fn() }));
jest.mock("../../api/strategy", () => ({ fetchCatalogTemplates: jest.fn() }));
jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));

const specs = fetchBacktestSpecs as jest.MockedFunction<typeof fetchBacktestSpecs>;
const catalog = fetchCatalogTemplates as jest.MockedFunction<typeof fetchCatalogTemplates>;

const V3: BacktestSpecSummary = {
  ir_id: "strat-v3",
  title: "Breakout leaders",
  schema_status: "v3",
  is_template: false,
} as BacktestSpecSummary;
const LEGACY: BacktestSpecSummary = {
  ir_id: "old-spec",
  title: "Old screener strategy",
  schema_status: "legacy",
  is_template: false,
} as BacktestSpecSummary;

function renderLibrary() {
  const onSelectSpec = jest.fn();
  const onCopied = jest.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SpecLibraryModal isOpen onClose={() => undefined} onSelectSpec={onSelectSpec} onCopied={onCopied} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onSelectSpec, onCopied };
}

function openFilters() {
  const trigger = screen.getByRole("button", { name: /Filters/ });
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
  if (!screen.queryByRole("menu")) fireEvent.keyDown(trigger, { key: "Enter" });
  return screen.getByRole("menu");
}

describe("SpecLibraryModal (issue #419)", () => {
  beforeEach(() => {
    specs.mockReset();
    catalog.mockReset();
    catalog.mockResolvedValue([]);
  });

  it("uses plain words for the title and the search", async () => {
    specs.mockResolvedValue([V3]);
    renderLibrary();
    expect(screen.getByRole("heading", { name: /^Strategies/ })).toBeTruthy();
    expect(screen.getByPlaceholderText("Search by name or ticker")).toBeTruthy();
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
  });

  it("has one close button, the dialog's own (#1402)", async () => {
    specs.mockResolvedValue([V3]);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    const closers = screen.getAllByRole("button", { name: /close/i });
    expect(closers.map((button) => button.textContent)).toEqual(["Close"]);
  });

  it("opens on version 3 only", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    renderLibrary();
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
    expect(screen.queryByText("Old screener strategy")).toBeNull();
  });

  it("blocks opening and copying a legacy row and says why", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    const { onSelectSpec, onCopied } = renderLibrary();
    await screen.findByText("Breakout leaders");
    const menu = openFilters();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    fireEvent.keyDown(menu, { key: "Escape" });

    const row = await screen.findByRole("generic", { name: "Old screener strategy" });
    expect(within(row).getByTestId("legacy-reason").textContent).toMatch(/read-only/);
    const open = within(row).getByRole("button", { name: "Open" }) as HTMLButtonElement;
    const copy = within(row).getByRole("button", { name: "Copy" }) as HTMLButtonElement;
    expect(open.disabled).toBe(true);
    expect(copy.disabled).toBe(true);
    fireEvent.click(open);
    fireEvent.click(copy);
    expect(onSelectSpec).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: "Name your copy" })).toBeNull();
    expect(onCopied).not.toHaveBeenCalled();

    const v3Row = screen.getByRole("generic", { name: "Breakout leaders" });
    expect(within(v3Row).queryByTestId("legacy-reason")).toBeNull();
    fireEvent.click(within(v3Row).getByRole("button", { name: "Open" }));
    expect(onSelectSpec).toHaveBeenCalledWith(V3);
  });

  it("shows a failed list as an error with Try again, never as an empty library", async () => {
    specs.mockRejectedValueOnce(new ApiError(SERVER_TIMEOUT, 504, null)).mockResolvedValueOnce([V3]);
    renderLibrary();
    const alert = await screen.findByTestId("library-error");
    expect(alert).toHaveTextContent(/^Couldn't load your saved strategies\. The server took too long to answer\.Try again$/);
    expect(screen.queryByText(/No strategies/)).toBeNull();
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
    expect(screen.queryByTestId("library-error")).toBeNull();
  });

  it("says it is loading while the list is pending", async () => {
    specs.mockReturnValue(new Promise(() => undefined));
    renderLibrary();
    expect(await screen.findByTestId("library-pending")).toHaveTextContent(/^Loading your saved strategies…$/);
    // No count until the list arrives, never "0 / 0" (issue #471), and no second "loading" sign:
    // the list says it is loading (designer on ade12acd).
    expect(screen.queryByTestId("library-count")).toBeNull();
    expect(screen.getAllByText(/loading/i)).toHaveLength(1);
  });

  it("says when there are no strategies yet, once the list has loaded", async () => {
    specs.mockResolvedValue([]);
    renderLibrary();
    const empty = await screen.findByTestId("library-empty");
    expect(empty).toHaveTextContent(/^No saved strategies yet\.Close the library$/);
  });

  it("offers to reset the filters when none match (#1000)", async () => {
    specs.mockResolvedValue([V3]);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    fireEvent.change(screen.getByPlaceholderText("Search by name or ticker"), { target: { value: "no such strategy" } });
    const empty = await screen.findByTestId("library-empty");
    expect(empty).toHaveTextContent(/^No strategies match these filters\.Reset the filters$/);
    fireEvent.click(within(empty).getByRole("button", { name: "Reset the filters" }));
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
  });
});

const EXAMPLE = JSON.parse(
  readFileSync(join(__dirname, "../../../../../sigmarail-spec/examples/v3/liquid-rs-leaders.json"), "utf-8"),
) as Record<string, unknown>;

/** A card as the list returns it today: storage category, runtime class names, content hash. */
const LONG_V3: BacktestSpecSummary = {
  ir_id: "research-control-2026-12-05-v2",
  title: "Research Control — liquid relative-strength leaders with a tight stop",
  schema_status: "v3",
  is_template: false,
  category: "Custom Spec",
  ir_content_hash: "abcdef0123456789",
  updated_at: "2026-12-05T15:30:00Z",
  alpha_type: "SigmaRailScreenerAlphaModel",
  universe_type: "SigmaRailClickHouseUniverseSelection",
  risk_type: "NullRiskManagementModel",
  spec: EXAMPLE,
} as BacktestSpecSummary;
const LEGACY_LEAN: BacktestSpecSummary = {
  ...LEGACY,
  alpha_type: "SigmaRailScreenerAlphaModel",
  universe_type: "SigmaRailClickHouseUniverseSelection",
  risk_type: "NullRiskManagementModel",
  screener_summary: { has_screener: true, rules_count: 4, limit_per_day: 25 },
} as BacktestSpecSummary;

const INTERNALS = /SigmaRail\w*Model|ClickHouse|NullRisk|\bSpec\b|\bIR\b|\bAST\b|SELECT|strategy_algorithm_specs|research-control/;

describe("SpecLibraryModal cards (issue #471)", () => {
  beforeEach(() => {
    specs.mockReset();
    catalog.mockReset();
    catalog.mockResolvedValue([]);
  });

  it("shows the full name, what it trades and when it was saved, with no internals", async () => {
    specs.mockResolvedValue([LONG_V3]);
    renderLibrary();
    const row = await screen.findByTestId("library-row");
    expect(within(row).getByTestId("library-row-name").textContent).toBe(LONG_V3.title);
    expect(within(row).getByTestId("library-row-name").className).not.toMatch(/truncate/);
    expect(within(row).getByTestId("library-row-trades").textContent).toMatch(/^Stocks from the screener that pass \d+ conditions?/);
    expect(row.textContent).toMatch(/Saved \d{1,2} Dec 2026|Saved Dec \d{1,2}, 2026/);
    expect(row.textContent).not.toMatch(INTERNALS);
    for (const el of row.querySelectorAll("[title]")) expect(el.getAttribute("title")).not.toMatch(INTERNALS);
    expect(within(row).getByRole("button", { name: "Runs" }).getAttribute("title")).toBe("Show this strategy's backtest runs");
  });

  it("keeps the id behind Details", async () => {
    specs.mockResolvedValue([{ ...LONG_V3, algorithm_json: JSON.stringify(EXAMPLE) }]);
    renderLibrary();
    const row = await screen.findByTestId("library-row");
    expect(within(row).queryByText(/research-control/)).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Details" }));
    const dialog = await screen.findByRole("dialog", { name: LONG_V3.title });
    // The one id badge (#1004): the full id in its hover and on copy.
    expect(within(dialog).getByTestId("id-badge-strategy")).toHaveAttribute("title", `Strategy id: ${LONG_V3.ir_id}`);
    expect(within(dialog).queryByRole("button", { name: /SQL/ })).toBeNull();
    // The saved document beside its copy button is one cut-off line, and the badge shrinks to the
    // dialog's width instead of running past its side (#1402).
    const shown = within(dialog).getByText(JSON.stringify(EXAMPLE));
    expect(shown).toHaveClass("min-w-0", "truncate");
    expect(shown.parentElement).toHaveClass("min-w-0", "max-w-full");
    expect(within(dialog).getByRole("button", { name: "Copy ID to clipboard" })).toHaveClass("shrink-0");
    expect(within(dialog).getByRole("button", { name: "Open this strategy" })).toHaveClass("shrink-0");
  });

  it("describes a legacy card in plain words and offers no runtime-class filter", async () => {
    specs.mockResolvedValue([V3, LEGACY_LEAN]);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    const menu = openFilters();
    expect(menu.textContent).not.toMatch(INTERNALS);
    expect(within(menu).queryByText(/Alpha model/)).toBeNull();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    fireEvent.keyDown(menu, { key: "Escape" });
    const legacy = await screen.findByRole("generic", { name: LEGACY.title });
    expect(legacy.textContent).toMatch(/Stocks from a screen with 4 rules, top 25 a day\./);
    expect(legacy.textContent).not.toMatch(INTERNALS);
  });

  it("has a subtitle that matches the filters", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    expect(screen.getByText(/saved before version 3 are hidden; turn on Legacy/)).toBeTruthy();
    const menu = openFilters();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    expect(screen.queryByText(/turn on Legacy/)).toBeNull();
    expect(screen.getByText(/saved before version 3 are read-only/)).toBeTruthy();
  });

  it("shows a catalog template without its developer notes", async () => {
    specs.mockResolvedValue([V3]);
    catalog.mockResolvedValue([
      {
        id: "minervini_sepa",
        label: "Minervini SEPA",
        description: "Screen then ChartMill boolean screens, setup signal, pyramid.",
        why: "Code 33 is an Alpha gate.",
        how: "Screens 1–4 are as_gate boolean ASTs; pcm_allow_entry requires eps_beat.",
      },
    ] as never);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    const menu = openFilters();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    fireEvent.keyDown(menu, { key: "Escape" });
    const card = await screen.findByRole("generic", { name: "Minervini SEPA" });
    expect(card.textContent).not.toMatch(/AST|Alpha gate|pcm_|as_gate|ChartMill/);
    expect(card.textContent).toMatch(/Stocks from a preset screen\./);
  });

  it("says when only older strategies are shown, and when everything is hidden", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    renderLibrary();
    await screen.findByText("Breakout leaders");
    const menu = openFilters();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Version 3/ }));
    expect(screen.getByText(/Turn on Version 3 under Filters/)).toBeTruthy();
    expect(screen.queryByText(/Open a strategy to edit it/)).toBeNull();
    fireEvent.click(within(menu).getByRole("menuitemcheckbox", { name: /Legacy/ }));
    expect(screen.getByText(/Every strategy is hidden/)).toBeTruthy();
  });

  it("shows no count when the list failed", async () => {
    specs.mockRejectedValue(new Error("down"));
    renderLibrary();
    await screen.findByTestId("library-error");
    expect(screen.queryByTestId("library-count")).toBeNull();
  });
});

describe("where focus goes when the library closes (#1402)", () => {
  const nothing = () => undefined;

  function Host({ editor = false, losesOpener = false }: { editor?: boolean; losesOpener?: boolean }) {
    const [open, setOpen] = useState(false);
    const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
    const opener = (
      <button type="button" onClick={() => setOpen(true)}>
        Strategy library
      </button>
    );
    return (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          {losesOpener && open ? null : opener}
          {editor ? (
            <V3NameInput data-focus-home="page" aria-label="Name of this strategy" value="Mine" onCommit={nothing} />
          ) : (
            <HowToBegin
              examples={{ state: "ready", examples: [] }}
              draft={null}
              onContinue={nothing}
              onOpenSaved={() => setOpen(true)}
              onRead={nothing}
              onCopy={nothing}
              onChooseScreen={nothing}
              onStartBlank={nothing}
            />
          )}
          <SpecLibraryModal isOpen={open} onClose={() => setOpen(false)} onSelectSpec={nothing} />
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  beforeEach(() => {
    specs.mockReset().mockResolvedValue([V3]);
    catalog.mockReset().mockResolvedValue([]);
  });

  const close = async (how: string) => {
    if (how === "Escape") await userEvent.keyboard("{Escape}");
    else await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  };

  it.each([
    ["Escape", "Open a saved strategy", false],
    ["×", "Open a saved strategy", false],
    ["Escape", "Strategy library", true],
    ["×", "Strategy library", true],
  ])("%s returns it to %s, which opened it", async (how, name, editor) => {
    render(<Host editor={editor} />);
    const opener = screen.getByRole("button", { name });
    opener.focus();
    await userEvent.keyboard("{Enter}");
    await screen.findByText("Breakout leaders");
    await close(how);
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it.each([
    ["the page's heading", false],
    ["the strategy's name in the editor", true],
  ])("with the button that opened it gone, %s has it", async (_place, editor) => {
    // The button leaves while the library is open, and a new one takes its place when it closes.
    render(<Host editor={editor} losesOpener />);
    await userEvent.click(screen.getByRole("button", { name: "Strategy library" }));
    await screen.findByText("Breakout leaders");
    await close("Escape");
    const place = editor
      ? screen.getByRole("textbox", { name: "Name of this strategy" })
      : screen.getByRole("heading", { name: "How do you want to begin?" });
    await waitFor(() => expect(place).toHaveFocus());
  });

  it("opening it focuses the dialog itself; Tab and Shift+Tab then stay inside it (#1412)", async () => {
    render(<Host editor />);
    screen.getByRole("button", { name: "Strategy library" }).focus();
    await userEvent.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: /^Strategies/ });
    expect(dialog).toHaveFocus();
    // The rows arriving doesn't move it.
    await screen.findByText("Breakout leaders");
    expect(dialog).toHaveFocus();
    await userEvent.tab();
    const first = document.activeElement as HTMLElement;
    expect(first).toBe(dialog.querySelector("button:not([disabled]), input:not([disabled]), [href]"));
    await userEvent.tab({ shift: true });
    const last = document.activeElement as HTMLElement;
    expect(last).toBe(screen.getByRole("button", { name: "Close" }));
    await userEvent.tab();
    expect(first).toHaveFocus();
  });

  it("closing a strategy's Details returns it to that card's Details", async () => {
    specs.mockResolvedValue([{ ...V3, algorithm_json: "{}" }]);
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: "Open a saved strategy" }));
    const details = await screen.findByRole("button", { name: "Details" });
    await userEvent.click(details);
    await screen.findByRole("button", { name: "Open this strategy" });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open this strategy" })).toBeNull());
    expect(screen.getByText("Breakout leaders")).toBeVisible();
    await waitFor(() => expect(details).toHaveFocus());
  });
});
