import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { fetchBacktestSpecs } from "../../api/backtests";
import { fetchCatalogTemplates } from "../../api/strategy";
import type { BacktestSpecSummary } from "../../types";
import { SpecLibraryModal } from "./SpecLibraryModal";

import { ApiError, SERVER_TIMEOUT } from "../../api/httpErrors";
jest.mock("../../api/backtests", () => ({ fetchBacktestSpecs: jest.fn(), fetchBacktestSpecDetail: jest.fn() }));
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
  const onDuplicateSpec = jest.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SpecLibraryModal isOpen onClose={() => undefined} onSelectSpec={onSelectSpec} onDuplicateSpec={onDuplicateSpec} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onSelectSpec, onDuplicateSpec };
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
    expect(screen.getByPlaceholderText("Search by name, ticker or model")).toBeTruthy();
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
  });

  it("opens on version 3 only", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    renderLibrary();
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
    expect(screen.queryByText("Old screener strategy")).toBeNull();
  });

  it("blocks opening and copying a legacy row and says why", async () => {
    specs.mockResolvedValue([V3, LEGACY]);
    const { onSelectSpec, onDuplicateSpec } = renderLibrary();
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
    expect(onDuplicateSpec).not.toHaveBeenCalled();

    const v3Row = screen.getByRole("generic", { name: "Breakout leaders" });
    expect(within(v3Row).queryByTestId("legacy-reason")).toBeNull();
    fireEvent.click(within(v3Row).getByRole("button", { name: "Open" }));
    expect(onSelectSpec).toHaveBeenCalledWith(V3);
  });

  it("shows a failed list as an error with Retry, never as an empty library", async () => {
    specs.mockRejectedValueOnce(new ApiError(SERVER_TIMEOUT, 504, null)).mockResolvedValueOnce([V3]);
    renderLibrary();
    const alert = await screen.findByTestId("library-error");
    expect(alert.textContent).toMatch(/Could not load strategies: The server took too long to answer\./);
    expect(screen.queryByText(/No strategies/)).toBeNull();
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Breakout leaders")).toBeTruthy();
    expect(screen.queryByTestId("library-error")).toBeNull();
  });

  it("says it is loading while the list is pending", async () => {
    specs.mockReturnValue(new Promise(() => undefined));
    renderLibrary();
    expect((await screen.findByTestId("library-pending")).textContent).toMatch(/Loading strategies/);
  });

  it("says when there are no strategies yet, once the list has loaded", async () => {
    specs.mockResolvedValue([]);
    renderLibrary();
    await waitFor(() => expect(screen.getByText("No strategies yet")).toBeTruthy());
  });
});
