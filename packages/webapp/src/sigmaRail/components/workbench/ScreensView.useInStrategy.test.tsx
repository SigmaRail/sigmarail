import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { astToWhere } from "../../lib/screenAst";
import type { SavedScreen, UniverseQueryV1 } from "../../types";
import { screenToV3Query } from "../../lib/screenToV3Query";
import { fetchTemplate } from "../../api/screens";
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

function renderScreens(loadedScreen: SavedScreen | null, onSendToStrategy = jest.fn(), initialWhere: never | null = null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScreensView
          initialAsOfDate="2026-12-07"
          onNavigateToChart={jest.fn()}
          onSendToStrategy={onSendToStrategy}
          loadedScreen={loadedScreen}
          initialWhere={initialWhere}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onSendToStrategy;
}

async function useInStrategy() {
  await screen.findByRole("link", { name: "NTSK" });
  // The template's spec arrives later; it must not replace the loaded screen.
  await new Promise((resolve) => setTimeout(resolve, 50));
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /Actions/ }));
  await user.click(await screen.findByRole("menuitem", { name: "Use in strategy" }));
}

describe("Use in strategy sends the loaded screen (#515)", () => {
  it("sends the saved screen Studio has loaded, as stored and under its own name", async () => {
    const send = renderScreens(LIQUIDITY);
    await useInStrategy();
    expect(send).toHaveBeenCalledTimes(1);
    const [spec, name] = send.mock.calls[0]!;
    expect(name).toBe("Liquidity");
    // As stored: not the template, and without the default sort the screener fills in.
    expect(spec).toEqual(LIQUIDITY.spec);
    // So Strategies can open it as a draft. The filled-in form sorts by overall_score, which
    // version 3 does not have: that is the refusal Strategies showed.
    const known = new Set(["ticker", "close", "dollar_volume"]);
    expect(screenToV3Query(spec, known).ok).toBe(true);
    const filledIn = { ...LIQUIDITY.spec, order_by: [{ field: "overall_score", direction: "desc" }], limit_per_day: 50 } as UniverseQueryV1;
    expect(screenToV3Query(filledIn, known)).toMatchObject({ ok: false, reason: expect.stringContaining("overall_score") });
  });

  it("sends a saved screen with no limit as all its matches, not the screener's 50-row page", async () => {
    // The screener shows the top 50 by its default ranking (overall_score) for display. Neither the
    // ranking nor the cap is part of the saved screen, and a cap without that ranking would be an
    // alphabetical cut-off that is neither the screen nor what the screener shows.
    const send = renderScreens(LIQUIDITY);
    await useInStrategy();
    const [spec] = send.mock.calls[0]!;
    expect((spec as UniverseQueryV1).limit_per_day).toBeUndefined();
    const converted = screenToV3Query(spec, new Set(["ticker", "dollar_volume"]));
    expect(converted).toMatchObject({ ok: true, query: { limit: null } });
  });

  it("names an edited saved screen as edited, and sends what the screener runs", async () => {
    // The address carries an altered tree: the screener shows the screen with that edit.
    const edited = astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "dollar_volume" }, right: { type: "lit", value: 2e7 } }] });
    const send = renderScreens(LIQUIDITY, jest.fn(), edited as never);
    await useInStrategy();
    const [spec, name] = send.mock.calls[0]!;
    expect(name).toBe("Liquidity (edited)");
    expect(JSON.stringify((spec as UniverseQueryV1).where)).toContain("20000000");
  });

  it("sends an unedited template as stored, under its own name (#534)", async () => {
    const send = renderScreens(null);
    await useInStrategy();
    const [spec, name] = send.mock.calls[0]!;
    expect(name).toBe("Minervini Trend Template");
    expect(spec).toEqual(mockTemplateSpec);
  });

  it("an unedited template ranked by rs_rating opens as a version 3 draft under its own name (#534)", async () => {
    // As the High Relative Strength template is served: rs_rating first, no overall_score tie-break.
    const highRs = {
      ...mockTemplateSpec,
      select: ["ticker", "close", "rs_rating", "overall_score"],
      order_by: [{ field: "rs_rating", direction: "desc" }],
      limit_per_day: 50,
    };
    jest.mocked(fetchTemplate).mockResolvedValueOnce({ id: "minervini_trend_template", spec: highRs } as never);
    const send = renderScreens(null);
    await useInStrategy();
    const [spec, name] = send.mock.calls[0]!;
    expect(name).toBe("Minervini Trend Template");
    expect(spec).toEqual(highRs);
    expect(screenToV3Query(spec, new Set(["ticker", "close", "rs_rating"]))).toMatchObject({ ok: true });
  });

  it("names an edited template as edited (#534)", async () => {
    const edited = astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "close" }, right: { type: "lit", value: 5 } }] });
    const send = renderScreens(null, jest.fn(), edited as never);
    await useInStrategy();
    const [spec, name] = send.mock.calls[0]!;
    expect(name).toBe("Minervini Trend Template (edited)");
    expect(JSON.stringify((spec as UniverseQueryV1).where)).toContain("5");
    expect((spec as UniverseQueryV1).order_by).toBeUndefined();
  });

  describe("the screener's default ranking and cap are not sent (#520)", () => {
    const known = new Set(["ticker", "close", "dollar_volume"]);

    it("an edited saved screen with no sort chosen opens as a version 3 draft", async () => {
      const edited = astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "dollar_volume" }, right: { type: "lit", value: 2e7 } }] });
      const send = renderScreens(LIQUIDITY, jest.fn(), edited as never);
      await useInStrategy();
      const [spec] = send.mock.calls[0]!;
      expect((spec as UniverseQueryV1).order_by).toBeUndefined();
      expect((spec as UniverseQueryV1).limit_per_day).toBeUndefined();
      expect(screenToV3Query(spec, known).ok).toBe(true);
    });

    it("a template with no sort chosen opens as a version 3 draft", async () => {
      const send = renderScreens(null);
      await useInStrategy();
      const [spec] = send.mock.calls[0]!;
      expect((spec as UniverseQueryV1).order_by).toBeUndefined();
      expect(screenToV3Query(spec, known).ok).toBe(true);
    });

    it("a template whose author chose overall_score is still refused, naming it", async () => {
      jest.mocked(fetchTemplate).mockResolvedValueOnce({
        id: "minervini_trend_template",
        spec: { ...mockTemplateSpec, order_by: [{ field: "overall_score", direction: "desc" }], limit_per_day: 25 },
      } as never);
      const send = renderScreens(null);
      await useInStrategy();
      const [spec] = send.mock.calls[0]!;
      expect((spec as UniverseQueryV1).order_by).toEqual([{ field: "overall_score", direction: "desc" }]);
      expect((spec as UniverseQueryV1).limit_per_day).toBe(25);
      expect(screenToV3Query(spec, known)).toMatchObject({ ok: false, reason: expect.stringContaining("overall_score") });
    });
  });
});
