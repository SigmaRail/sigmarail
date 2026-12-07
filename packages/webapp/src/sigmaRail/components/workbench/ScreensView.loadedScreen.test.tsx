import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { astToWhere } from "../../lib/screenAst";
import type { SavedScreen, UniverseQueryV1 } from "../../types";
import { ScreensView } from "./ScreensView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
const mockTemplateSpec = {
  version: 1,
  from: "daily_screener",
  where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "close" }, right: { type: "lit", value: 1 } }] }),
};
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn().mockResolvedValue({ rows: [{ ticker: "NTSK", close: 10 }], count: 1 }),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07", "2026-12-04"]),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchTemplates: jest.fn().mockResolvedValue([{ id: "minervini_trend_template", label: "Minervini Trend Template" }]),
  fetchTemplate: jest.fn(async () => ({ id: "minervini_trend_template", spec: mockTemplateSpec })),
  fetchFields: jest.fn().mockResolvedValue([]),
  fetchSavedScreens: jest.fn().mockResolvedValue({ screens: [] }),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("./ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

const LIQUIDITY: SavedScreen = {
  id: "a24b4986",
  name: "Liquidity",
  spec: {
    version: 1,
    from: "daily_screener",
    where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "dollar_volume" }, right: { type: "lit", value: 1e7 } }] }),
  } as unknown as UniverseQueryV1,
} as unknown as SavedScreen;

function renderScreens(loadedScreen: SavedScreen | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScreensView initialAsOfDate="2026-12-07" onNavigateToChart={jest.fn()} loadedScreen={loadedScreen} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("a saved screen loaded from the address or kept across a tab switch (#514)", () => {
  it("is what the screener shows, and its ticker links name it", async () => {
    renderScreens(LIQUIDITY);
    const link = await screen.findByRole("link", { name: "NTSK" });
    // The template's spec arrives later; it must not replace the loaded screen.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(new URL(link.getAttribute("href") ?? "", "http://x").searchParams.get("from")).toBe("screen:a24b4986");
    expect(screen.getAllByText(/dollar_volume|Dollar volume/i).length).toBeGreaterThan(0);
  });

  it("without a loaded screen the template is shown and links name no origin", async () => {
    renderScreens(null);
    const link = await screen.findByRole("link", { name: "NTSK" });
    expect(new URL(link.getAttribute("href") ?? "", "http://x").searchParams.get("from")).toBeNull();
  });
});
