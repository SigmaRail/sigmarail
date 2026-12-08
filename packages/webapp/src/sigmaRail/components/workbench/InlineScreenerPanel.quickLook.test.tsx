import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { previewIr } from "../../api/screens";
import type { UniverseQueryV1 } from "../../types";
import { InlineScreenerPanel } from "./InlineScreenerPanel";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn().mockResolvedValue({
    rows: [
      { ticker: "AAA", close: 10, rs_rating: 91 },
      { ticker: "BBB", close: 20, rs_rating: 85 },
    ],
    count: 2,
  }),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchStockIntrospection: jest.fn().mockReturnValue(new Promise(() => undefined)),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./MembershipOverTime", () => ({
  // Shows which ticker the membership chart draws.
  MembershipOverTime: ({ priceTicker }: { priceTicker?: string | null }) => (
    <div data-testid="membership-ticker">{priceTicker ?? ""}</div>
  ),
}));
jest.mock("./ScreenerMembershipHistory", () => ({
  ScreenerMembershipHistory: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
}));

// A screen with a filter: an empty, unloaded screen waits for one and runs nothing (#554).
const SPEC = {
  version: 1,
  from: "daily_screener",
  where: { type: "all", items: [{ type: "gte", left: { type: "col", name: "rs_rating" }, right: { type: "lit", value: 80 } }] },
} as unknown as UniverseQueryV1;

function renderPanel(
  onOpenTicker = jest.fn(),
  { viewMode = "list" as "list" | "grid" }: { viewMode?: "list" | "grid" } = {},
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (asOf: string, spec: UniverseQueryV1) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InlineScreenerPanel
          spec={spec}
          activePresetId={null}
          asOf={asOf}
          presets={[]}
          savedScreens={[]}
          fields={[]}
          onSpecChange={jest.fn()}
          onSelectPreset={jest.fn()}
          onSelectSaved={jest.fn()}
          onOpenTicker={onOpenTicker}
          initialViewMode={viewMode}
        />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const { rerender } = render(tree("2026-12-07", SPEC));
  return { onOpenTicker, rerender: (asOf: string, spec: UniverseQueryV1 = SPEC) => rerender(tree(asOf, spec)) };
}

describe("Screens ticker click (issue #516)", () => {
  it("opens the ticker's summary slide-out, with the full chart a link away", async () => {
    const { onOpenTicker } = renderPanel();
    fireEvent.click(await screen.findByRole("link", { name: "AAA" }));
    const panel = await screen.findByTestId("v3-quick-look");
    expect(onOpenTicker).not.toHaveBeenCalled();
    expect(panel).toHaveTextContent("Row 1 of 2");
    // The shown columns' values, by their labels.
    expect(within(panel).getByTestId("v3-quick-look-why")).toHaveTextContent("91");
    const advanced = within(panel).getByRole("link", { name: "Open advanced chart" });
    expect(advanced.getAttribute("href")).toContain("/en/stock/AAA/chart");

    fireEvent.click(within(panel).getByRole("button", { name: "Next ticker" }));
    expect(screen.getByTestId("v3-quick-look")).toHaveTextContent("Row 2 of 2");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();
  });

  it("leaves a new-tab click to the browser, which follows the chart address", async () => {
    renderPanel();
    const link = await screen.findByRole("link", { name: "AAA" });
    expect(link.getAttribute("href")).toContain("/en/stock/AAA/chart");
    // Not prevented: the browser opens the address in a new tab.
    expect(fireEvent.click(link, { metaKey: true })).toBe(true);
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();
  });

  it("closes the summary when the date or the screen changes, as it describes the old results (#528)", async () => {
    const { rerender } = renderPanel();
    fireEvent.click(await screen.findByRole("link", { name: "AAA" }));
    expect(await screen.findByTestId("v3-quick-look")).toBeInTheDocument();
    rerender("2026-12-04");
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();

    fireEvent.click(await screen.findByRole("link", { name: "AAA" }));
    expect(await screen.findByTestId("v3-quick-look")).toBeInTheDocument();
    rerender("2026-12-04", { ...SPEC, limit_per_day: 40 } as UniverseQueryV1);
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();
  });

  it("in the grid, a ticker click opens the summary and selects the card for the membership chart (#528)", async () => {
    renderPanel(jest.fn(), { viewMode: "grid" });
    const link = await screen.findByRole("link", { name: "BBB" });
    expect(link).toHaveAttribute("title", "BBB summary for 2026-12-07; open in a new tab for the full chart");
    expect(screen.getByTestId("membership-ticker")).toHaveTextContent("AAA");
    fireEvent.click(link);
    expect(await screen.findByTestId("v3-quick-look")).toHaveTextContent("Row 2 of 2");
    expect(screen.getByTestId("membership-ticker")).toHaveTextContent("BBB");
  });

  it("closes with Close and gives focus back to the card it was opened from (#586)", async () => {
    renderPanel(jest.fn(), { viewMode: "grid" });
    const link = await screen.findByRole("link", { name: "BBB" });
    fireEvent.click(link);
    const panel = await screen.findByTestId("v3-quick-look");
    expect(panel).toHaveTextContent("Row 2 of 2");
    fireEvent.click(within(panel).getByRole("button", { name: "Close quick look" }));
    expect(screen.queryByTestId("v3-quick-look")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "BBB" }));
  });

  it("steps through a repeated ticker once, with the values of its first row (#586)", async () => {
    (previewIr as jest.Mock).mockResolvedValueOnce({
      rows: [
        { ticker: "AAA", close: 10, rs_rating: 91 },
        { ticker: "AAA", close: 11, rs_rating: 77 },
        { ticker: "BBB", close: 20, rs_rating: 85 },
      ],
      count: 3,
    });
    renderPanel();
    fireEvent.click((await screen.findAllByRole("link", { name: "AAA" }))[0]!);
    const panel = await screen.findByTestId("v3-quick-look");
    expect(panel).toHaveTextContent("Row 1 of 2");
    expect(within(panel).getByTestId("v3-quick-look-why")).toHaveTextContent("91");
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(screen.getByTestId("v3-quick-look")).toHaveTextContent("Row 2 of 2");
    expect(screen.getByRole("dialog", { name: "BBB quick look" })).toBeInTheDocument();
  });
});
