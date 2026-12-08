import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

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
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("./ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

const SPEC = { version: 1, from: "daily_screener", where: null } as unknown as UniverseQueryV1;

function renderPanel(onOpenTicker = jest.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <InlineScreenerPanel
          spec={SPEC}
          activePresetId={null}
          asOf="2026-12-07"
          presets={[]}
          savedScreens={[]}
          fields={[]}
          onSpecChange={jest.fn()}
          onSelectPreset={jest.fn()}
          onSelectSaved={jest.fn()}
          onOpenTicker={onOpenTicker}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onOpenTicker };
}

describe("Screens ticker click (issue #516)", () => {
  it("opens the ticker's summary slide-out, with the full chart a link away", async () => {
    const { onOpenTicker } = renderPanel();
    fireEvent.click(await screen.findByRole("link", { name: "AAA" }));
    const panel = await screen.findByTestId("v3-quick-look");
    expect(onOpenTicker).not.toHaveBeenCalled();
    expect(panel).toHaveTextContent("1 of 2");
    // The shown columns' values, by their labels.
    expect(within(panel).getByTestId("v3-quick-look-why")).toHaveTextContent("91");
    const advanced = within(panel).getByRole("link", { name: "Open advanced chart" });
    expect(advanced.getAttribute("href")).toContain("/en/stock/AAA/chart");

    fireEvent.click(within(panel).getByRole("button", { name: "Next ticker" }));
    expect(screen.getByTestId("v3-quick-look")).toHaveTextContent("2 of 2");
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
});
