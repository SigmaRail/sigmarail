import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { useEffect, useState, type ReactNode } from "react";
import { MemoryRouter, Route, Router, Routes, useLocation, useNavigate, type Navigator } from "react-router-dom";
import { TickerLink } from "../components/TickerLink";
import { StudioTabsHost } from "./StudioTabs";
import { STORAGE_KEY } from "./tabModel";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../api/backtests", () => ({
  fetchBacktestSpecDetail: jest.fn().mockResolvedValue({ title: "RS leaders", last_saved: null }),
}));
jest.mock("../api/screens", () => ({
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [{ id: 12, name: "Breakouts" }] }),
}));

const NVDA = "/en/stock/NVDA/chart?from=strategy%3Ars-leaders%403f2a91c0b7aa";

function mockDisplay({ standalone, narrow = false }: { standalone: boolean; narrow?: boolean }) {
  window.matchMedia = ((query: string) => ({
    matches: (query.includes("standalone") && standalone) || (query.includes("max-width") && narrow),
    media: query,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    addListener: jest.fn(),
    removeListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
}

/** Stands in for the Studio app: shows its address and a counter that must survive hiding. */
function FakeStudio() {
  const location = useLocation();
  const navigate = useNavigate();
  const [count, setCount] = useState(0);
  return (
    <div data-testid="fake-studio">
      <span data-testid="where">{`${location.pathname}${location.search}`}</span>
      <button type="button" onClick={() => setCount((c) => c + 1)}>
        count {count}
      </button>
      <button type="button" onClick={() => navigate("/en/stock/AMD/chart")}>
        go AMD
      </button>
      <TickerLink ticker="NVDA" from={{ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" }} onOpen={jest.fn()} />
    </div>
  );
}

function renderStudio(path = "/en/screens") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="*" element={<StudioTabsHost render={() => <FakeStudio />} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/**
 * A router that applies navigation later, as BrowserRouter does inside a transition, so a tab
 * switch's own state update commits before the new address. `rewrite` stands in for an app that
 * changes the address it was sent to.
 */
function LaggingRouter({ initial, rewrite = (p) => p, children }: { initial: string; rewrite?: (path: string) => string; children: ReactNode }) {
  const [location, setLocation] = useState(() => toLocation(initial, "init"));
  const [navigator] = useState<Navigator>(() => {
    let n = 0;
    const later = (to: unknown) => {
      const path = rewrite(typeof to === "string" ? to : `${(to as { pathname?: string }).pathname ?? ""}${(to as { search?: string }).search ?? ""}`);
      setTimeout(() => setLocation(toLocation(path, `k${++n}`)), 10);
    };
    return { createHref: (to) => (typeof to === "string" ? to : to.pathname ?? ""), push: later, replace: later, go: () => {} };
  });
  return (
    <Router location={location} navigator={navigator}>
      {children}
    </Router>
  );
}
function toLocation(path: string, key: string) {
  const q = path.indexOf("?");
  return { pathname: q >= 0 ? path.slice(0, q) : path, search: q >= 0 ? path.slice(q) : "", hash: "", state: null, key };
}

/** Records, per app instance, every address its effects ran against. */
const seenBy = new Map<string, string[]>();
function RecordingStudio() {
  const location = useLocation();
  const where = `${location.pathname}${location.search}`;
  const [born] = useState(where);
  useEffect(() => {
    seenBy.set(born, [...(seenBy.get(born) ?? []), where]);
  }, [born, where]);
  return <FakeStudio />;
}

function renderLagging(initial: string, rewrite?: (path: string) => string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LaggingRouter initial={initial} rewrite={rewrite}>
        <Routes>
          <Route path="*" element={<div data-workbench-scroll-root=""><StudioTabsHost render={() => <RecordingStudio />} /></div>} />
        </Routes>
      </LaggingRouter>
    </QueryClientProvider>,
  );
}
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
}

/** The shown tab's app: <Activity mode="hidden"> hides the others with display: none. */
const visibleStudio = () => {
  const shown = screen.getAllByTestId("fake-studio").filter((el) => !isHidden(el));
  expect(shown).toHaveLength(1);
  return shown[0];
};
function isHidden(el: HTMLElement): boolean {
  for (let node: HTMLElement | null = el; node; node = node.parentElement) {
    if (node.style?.display === "none") return true;
  }
  return false;
}

const tabs = () => within(screen.getByRole("tablist", { name: "Open tabs" })).getAllByRole("tab");

/** Command-clicks the shown NVDA link; reports whether Studio took the click from the browser. */
function commandClickNvda(shiftKey = false): { takenByStudio: boolean } {
  const link = within(visibleStudio()).getByRole("link", { name: "NVDA" });
  const click = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, metaKey: true, shiftKey });
  let takenByStudio = false;
  // React handles clicks on its root container, and TickerLink stops them there. A listener
  // added to the same container after React's reads the outcome, then stops jsdom from
  // following the link.
  const root = link.closest("body > div") as HTMLElement;
  const after = (event: Event) => {
    takenByStudio = event.defaultPrevented;
    event.preventDefault();
  };
  root.addEventListener("click", after);
  act(() => {
    fireEvent(link, click);
  });
  root.removeEventListener("click", after);
  return { takenByStudio };
}

describe("Studio tabs in the installed app (#475)", () => {
  beforeEach(() => window.localStorage.clear());

  it("shows no strip in a regular browser, and leaves command-click to the browser", () => {
    mockDisplay({ standalone: false });
    renderStudio();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.getAllByTestId("fake-studio")).toHaveLength(1);
    expect(commandClickNvda().takenByStudio).toBe(false);
  });

  it("opens a command-clicked ticker in a new tab behind the current one, titled with its origin", async () => {
    mockDisplay({ standalone: true });
    renderStudio();
    expect(tabs()).toHaveLength(1);
    expect(commandClickNvda().takenByStudio).toBe(true);
    expect(tabs()).toHaveLength(2);
    expect(tabs()[0]).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("tab", { name: /NVDA · from RS leaders/ })).toBeInTheDocument();
  });

  it("brings a shift-command-clicked ticker to the front", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    commandClickNvda(true);
    expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
    expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent(NVDA);
  });

  it("opens a shift-clicked ticker in a tab in front, not a new app window", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    const link = within(visibleStudio()).getByRole("link", { name: "NVDA" });
    const click = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, shiftKey: true });
    act(() => {
      fireEvent(link, click);
    });
    expect(click.defaultPrevented).toBe(true);
    expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
  });

  it("stops the middle button's autoscroll on a ticker", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    const down = new MouseEvent("mousedown", { bubbles: true, cancelable: true, button: 1 });
    act(() => {
      fireEvent(within(visibleStudio()).getByRole("link", { name: "NVDA" }), down);
    });
    expect(down.defaultPrevented).toBe(true);
  });

  it("opens a middle-clicked ticker in a new tab", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    const link = within(visibleStudio()).getByRole("link", { name: "NVDA" });
    const aux = new MouseEvent("auxclick", { bubbles: true, cancelable: true, button: 1 });
    act(() => {
      fireEvent(link, aux);
    });
    expect(aux.defaultPrevented).toBe(true);
    expect(tabs()).toHaveLength(2);
  });

  it("keeps a tab's page and state while another tab is shown", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    fireEvent.click(within(visibleStudio()).getByRole("button", { name: "count 0" }));
    commandClickNvda(true);
    expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent(NVDA);
    fireEvent.click(tabs()[0]);
    expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent("/en/screens");
    expect(within(visibleStudio()).getByRole("button", { name: "count 1" })).toBeInTheDocument();
  });

  it("the active tab follows navigation inside it", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    fireEvent.click(within(visibleStudio()).getByRole("button", { name: "go AMD" }));
    expect(tabs()).toHaveLength(1);
    expect(tabs()[0]).toHaveTextContent("AMD");
  });

  it("Option-2 selects the second tab and Option-W closes the active one; Command-W is left alone", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    commandClickNvda();
    fireEvent.keyDown(window, { code: "Digit2", altKey: true });
    expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
    const commandW = new KeyboardEvent("keydown", { code: "KeyW", metaKey: true, bubbles: true, cancelable: true });
    act(() => {
      window.dispatchEvent(commandW);
    });
    expect(commandW.defaultPrevented).toBe(false);
    expect(tabs()).toHaveLength(2);
    fireEvent.keyDown(window, { code: "KeyW", altKey: true });
    expect(tabs()).toHaveLength(1);
  });

  it("closes a tab with its close button", () => {
    mockDisplay({ standalone: true });
    renderStudio();
    commandClickNvda();
    fireEvent.click(screen.getAllByRole("button", { name: /^Close / })[1]);
    expect(tabs()).toHaveLength(1);
  });

  it("reopens the same tabs on the same addresses after a relaunch", () => {
    mockDisplay({ standalone: true });
    const first = renderStudio();
    commandClickNvda(true);
    first.unmount();
    expect(JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "{}").tabs).toHaveLength(2);

    // A relaunch opens the landing page; the tab that was active comes back.
    renderStudio("/en/screens");
    expect(tabs()).toHaveLength(2);
    expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
    expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent(NVDA);
  });

  it("lists open tabs in a Recent sheet on a narrow screen", () => {
    mockDisplay({ standalone: true, narrow: true });
    renderStudio();
    commandClickNvda();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Recent (2)" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/NVDA · from/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByText(/NVDA · from/));
    expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent(NVDA);
  });

  describe("while the router applies a switch later", () => {
    beforeEach(() => seenBy.clear());

    it("never runs a tab's app against another tab's address", async () => {
      mockDisplay({ standalone: true });
      renderLagging("/en/screens");
      commandClickNvda(true);
      await settle();
      fireEvent.click(tabs()[0]);
      await settle();
      fireEvent.click(tabs()[1]);
      await settle();
      expect(within(visibleStudio()).getByTestId("where")).toHaveTextContent(NVDA);
      expect(seenBy.get("/en/screens")).not.toContain(NVDA);
      expect(seenBy.get(NVDA)).not.toContain("/en/screens");
    });

    it("keeps following the address when the app lands somewhere other than the tab's address", async () => {
      mockDisplay({ standalone: true });
      renderLagging("/en/screens", (path) => (path.includes("/stock/") ? `${path}&view=chart` : path));
      commandClickNvda(true);
      await settle();
      expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
      fireEvent.click(within(visibleStudio()).getByRole("button", { name: "go AMD" }));
      await settle();
      expect(tabs()[1]).toHaveTextContent("AMD");
    });

    it("gives each tab back its own scroll position", async () => {
      mockDisplay({ standalone: true });
      renderLagging("/en/screens");
      const root = document.querySelector("[data-workbench-scroll-root]") as HTMLElement;
      let top = 0;
      Object.defineProperty(root, "scrollTop", { get: () => top, set: (v: number) => (top = v), configurable: true });
      top = 640;
      commandClickNvda(true);
      expect(top).toBe(0);
      await settle();
      top = 120;
      fireEvent.click(tabs()[0]);
      await settle();
      expect(top).toBe(640);
      fireEvent.click(tabs()[1]);
      await settle();
      expect(top).toBe(120);
    });
  });
});
