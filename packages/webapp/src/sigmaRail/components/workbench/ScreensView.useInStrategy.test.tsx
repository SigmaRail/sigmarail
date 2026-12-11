import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { astToWhere } from "../../lib/screenAst";
import type { SavedScreen, UniverseQueryV1 } from "../../types";
import { fetchTemplate } from "../../api/screens";
import { fetchScreenToV3Query } from "../../api/screenToV3";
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
jest.mock("../../api/screenToV3", () => ({ fetchScreenToV3Query: jest.fn() }));
const QUERY = { type: "query", version: 3, from: "screener", fields: {}, where: null, order_by: [], limit: null };
beforeEach(() => {
  jest.mocked(fetchScreenToV3Query).mockReset();
  jest.mocked(fetchScreenToV3Query).mockResolvedValue({ usable: true, query: QUERY } as never);
});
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
  // Next to the screen's name, not only inside a menu (#417).
  await user.click(screen.getByRole("button", { name: "Use in strategy" }));
  // Screens asks the Spec first; the answer arrives a moment later (#624).
  await waitFor(() => expect(screen.queryByRole("button", { name: "Checking…" })).toBeNull());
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
    // So Strategies can open it as a draft: the filled-in form sorts by overall_score, which
    // version 3 does not have (the Spec's conversion cases: test_screen_to_v3.py).
  });

  it("sends a saved screen with no limit as all its matches, not the screener's 50-row page", async () => {
    // The screener shows the top 50 by its default ranking (overall_score) for display. Neither the
    // ranking nor the cap is part of the saved screen, and a cap without that ranking would be an
    // alphabetical cut-off that is neither the screen nor what the screener shows.
    const send = renderScreens(LIQUIDITY);
    await useInStrategy();
    const [spec] = send.mock.calls[0]!;
    expect((spec as UniverseQueryV1).limit_per_day).toBeUndefined();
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
    it("an edited saved screen with no sort chosen opens as a version 3 draft", async () => {
      const edited = astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "dollar_volume" }, right: { type: "lit", value: 2e7 } }] });
      const send = renderScreens(LIQUIDITY, jest.fn(), edited as never);
      await useInStrategy();
      const [spec] = send.mock.calls[0]!;
      expect((spec as UniverseQueryV1).order_by).toBeUndefined();
      expect((spec as UniverseQueryV1).limit_per_day).toBeUndefined();
    });

    it("a template with no sort chosen opens as a version 3 draft", async () => {
      const send = renderScreens(null);
      await useInStrategy();
      const [spec] = send.mock.calls[0]!;
      expect((spec as UniverseQueryV1).order_by).toBeUndefined();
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
    });
  });

  describe("Screens asks the Spec before going to Strategies (#624)", () => {
    it("sends a usable screen with its version 3 query", async () => {
      const send = renderScreens(LIQUIDITY);
      await useInStrategy();
      expect(fetchScreenToV3Query).toHaveBeenCalledWith(LIQUIDITY.spec);
      expect(send).toHaveBeenCalledWith(LIQUIDITY.spec, "Liquidity", QUERY);
      expect(screen.queryByTestId("use-in-strategy-refusal")).toBeNull();
    });

    it("refuses on Screens with the served reason, and goes nowhere", async () => {
      jest.mocked(fetchScreenToV3Query).mockResolvedValue({
        usable: false,
        code: "not_point_in_time",
        reason: "its filter “Quarterly EPS growth” uses earnings figures from before they were published (filter 1)",
        field: "screen_eps_quarterly",
        place: "filter 1",
      });
      const send = renderScreens(LIQUIDITY);
      await useInStrategy();
      expect(send).not.toHaveBeenCalled();
      expect(screen.getByTestId("use-in-strategy-refusal").textContent).toBe(
        "The screen “Liquidity” can't be used in a strategy yet. Its filter “Quarterly EPS growth” uses earnings figures from before they were published (filter 1).Dismiss",
      );
      // The screen is still in front of the person.
      expect(screen.getByRole("link", { name: "NTSK" })).toBeTruthy();
      await userEvent.setup().click(screen.getByRole("button", { name: "Dismiss" }));
      expect(screen.queryByTestId("use-in-strategy-refusal")).toBeNull();
    });

    it("shows a reason served as a full sentence as it is, with one full stop", async () => {
      // Field refusals are served as complete sentences (362b2a17); other codes are not.
      jest.mocked(fetchScreenToV3Query).mockResolvedValue({
        usable: false,
        code: "not_point_in_time",
        reason:
          "Its filter “Passes the quarterly EPS growth screen” uses company financial figures from before the day they were published, so a backtest would see the future.",
        field: "screen_eps_quarterly",
        place: "filter 1",
      });
      renderScreens(LIQUIDITY);
      await useInStrategy();
      expect(screen.getByTestId("use-in-strategy-refusal").textContent).toBe(
        "The screen “Liquidity” can't be used in a strategy yet. Its filter “Passes the quarterly EPS growth screen” uses company financial figures from before the day they were published, so a backtest would see the future.Dismiss",
      );
    });

    it("says it could not check when the request fails, and goes nowhere", async () => {
      jest.mocked(fetchScreenToV3Query).mockRejectedValue(new Error("Server error (502)"));
      const send = renderScreens(LIQUIDITY);
      await useInStrategy();
      expect(send).not.toHaveBeenCalled();
      expect(screen.getByTestId("use-in-strategy-refusal").textContent).toMatch(
        /^Could not check whether the screen “Liquidity” can be used in a strategy\. Server error \(502\)\./,
      );
    });
  });
});
