import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { MemoryRouter } from "react-router-dom";

import * as pages from "../stories/stockSnapshotFixtures";

import { StockSnapshot } from "./StockSnapshot";

jest.mock("lightweight-charts", () => {
  const timeScale = {
    fitContent: jest.fn(),
    setVisibleRange: jest.fn(),
    setVisibleLogicalRange: jest.fn(),
    subscribeVisibleLogicalRangeChange: jest.fn(),
    subscribeVisibleTimeRangeChange: jest.fn(),
  };
  const pane = { setStretchFactor: jest.fn(), getHeight: () => 100, getStretchFactor: () => 1, getHTMLElement: () => null };
  return {
    createChart: () => ({
      addSeries: () => ({ setData: jest.fn(), createPriceLine: jest.fn() }),
      addPane: jest.fn(),
      panes: () => [pane, pane, pane, pane],
      priceScale: () => ({ applyOptions: jest.fn() }),
      timeScale: () => timeScale,
      subscribeCrosshairMove: jest.fn(),
      subscribeClick: jest.fn(),
      applyOptions: jest.fn(),
      remove: jest.fn(),
    }),
    createSeriesMarkers: jest.fn(),
    ColorType: {},
    CrosshairMode: {},
    PriceScaleMode: {},
  };
});
jest.mock("@sb/webapp-core/hooks/useTheme", () => ({ useTheme: () => ({ theme: "light" }) }));

beforeAll(() => {
  window.matchMedia = jest.fn().mockReturnValue({ matches: false, addEventListener: jest.fn(), removeEventListener: jest.fn() });
  window.ResizeObserver = class {
    observe = jest.fn();
    unobserve = jest.fn();
    disconnect = jest.fn();
  };
});
beforeEach(() => window.localStorage.clear());
afterEach(() => jest.restoreAllMocks());

type Page = Omit<ComponentProps<typeof StockSnapshot>, "onTicker" | "onDate" | "onRetry">;

function open(page: Page, width: number) {
  // jsdom has no layout, so the content area's width is given.
  jest.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ width, height: 500 } as DOMRect);
  const onRetry = jest.fn();
  const view = render(
    <MemoryRouter>
      <StockSnapshot {...page} chartAccountSettings={false} onTicker={jest.fn()} onDate={jest.fn()} onRetry={onRetry} />
    </MemoryRouter>,
  );
  return { ...view, onRetry };
}

/** Each row of a panel's table as its label and figures. */
const table = (name: string) =>
  within(screen.getByRole("table", { name }))
    .getAllByRole("rowheader")
    .map((label) => [label.textContent, ...within(label.closest("tr")!).queryAllByRole("cell").map((cell) => cell.textContent)]);

test("a loss-making company shows Loss for each ratio on negative earnings", () => {
  open(pages.lossMaking, 1120);
  expect(table("Valuation")).toEqual([
    ["P/E", "Loss", "14.2"],
    ["P/S", "2.7", "0.9"],
    ["P/B", "3.8", "1.8"],
    ["EV/EBIT", "Loss", "12.6"],
    ["EV/EBITDA", "Loss", "8.3"],
  ]);
});

test("with more cash than market value and debt, the EV ratios are dashes and P/E is still Loss", () => {
  open(pages.negativeEv, 1120);
  expect(table("Valuation").map(([label, stock]) => [label, stock])).toEqual([
    ["P/E", "Loss"],
    ["P/S", "2.7"],
    ["P/B", "3.8"],
    ["EV/EBIT", "—"],
    ["EV/EBITDA", "—"],
  ]);
});

test("the first build has one missing cell for the whole Industry column", () => {
  open(pages.firstBuildPage, 1120);
  expect(table("Profitability")).toEqual([
    ["Gross margin, 12 months", "44.9%", "Not yet available"],
    ["Net margin, 12 months", "17.6%"],
    ["Return on equity", "23.3%"],
    ["Return on invested capital", "17.8%"],
  ]);
});

test("restated figures are unknown on an earlier date and shown on the latest session", () => {
  const { unmount } = open(pages.earlierDate, 1120);
  expect(table("Profitability").map((row) => row[1])).toEqual(["—", "—", "—", "—"]);
  expect(table("Financial strength")[0]).toEqual(["Debt to equity", "—"]);
  unmount();

  open(pages.firstBuildPage, 1120);
  expect(table("Financial strength")[0]).toEqual(["Debt to equity", "1.18"]);
});

const closingPanels = () =>
  ["Financial strength", "Growth", "Ownership"].map((name) => screen.queryByRole("button", { name })?.getAttribute("aria-expanded") ?? null);

test("below 1000 px the last three panels start closed with their first figure", () => {
  open(pages.fullData, 999);
  expect(closingPanels()).toEqual(["false", "false", "false"]);
  expect(["Financial strength", "Growth", "Ownership"].map((name) => screen.queryByRole("table", { name }))).toEqual([null, null, null]);
  const header = (name: string) => screen.getByRole("region", { name }).textContent;
  expect(header("Financial strength")).toBe("Financial strengthRestatedDebt to equity1.18");
  expect(header("Growth")).toBe("GrowthSales, 1 year+14.9%");
  expect(header("Ownership")).toBe("OwnershipInstitutions2,841");
});

test("a panel left open is open on the next visit, and the others stay closed", () => {
  const { unmount } = open(pages.fullData, 660);
  fireEvent.click(screen.getByRole("button", { name: "Growth" }));
  unmount();

  open(pages.fullData, 660);
  expect(closingPanels()).toEqual(["false", "true", "false"]);
  expect(table("Growth")[0]).toEqual(["Sales", "+16.0%", "+14.9%", "+10.3%"]);
});

test("from 1000 px every panel is open and none can be closed", () => {
  open(pages.fullData, 1000);
  expect(closingPanels()).toEqual([null, null, null]);
  expect(screen.getByRole("table", { name: "Ownership" }).textContent).toBe("Institutions holding2,841Change on the quarter before+1.3%");
});

test("one failed panel says so and retries itself; the others keep their figures", () => {
  const { onRetry } = open(pages.onePanelFailed, 1120);
  const valuation = within(screen.getByRole("region", { name: "Valuation" }));
  expect(valuation.queryByRole("table")).toBeNull();
  fireEvent.click(valuation.getByRole("button", { name: /again|retry/i }));
  expect(onRetry.mock.calls).toEqual([["valuation"]]);
  expect(table("Ratings (0 to 100)")[0]).toEqual(["Relative strength", "84"]);
});

test("on a phone Expand is an icon that keeps its name", () => {
  const { unmount } = open(pages.fullData, 343);
  expect(screen.getByRole("button", { name: "Expand" }).textContent).toBe("");
  unmount();

  open(pages.fullData, 736);
  expect(screen.getByRole("button", { name: "Expand" }).textContent).toBe("Expand");
});

test("the first and latest dates take one period's width each, so they sit under their own points", () => {
  open(pages.fullData, 1120);
  const margins = within(screen.getByRole("figure", { name: "Margins (%)" }));
  // Eight quarters: 100% / 8.
  expect(margins.getAllByText(/^\w{3} '?\d{2,4}$/).map((date) => date.style.width)).toEqual(["12.5%", "12.5%"]);
});
