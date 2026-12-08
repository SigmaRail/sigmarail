import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";

import { fetchTickerCandles } from "../../api/backtests";
import type { UniverseQueryV1 } from "../../types";
import { MembershipOverTime } from "./MembershipOverTime";
import { PRICE_CHART_HEIGHT_KEY } from "./MembershipPriceChart";

jest.mock("../../api/screens", () => ({
  fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-07"]),
  // The history never arrives: the panel is still loading.
  fetchUniverseRangeSummary: jest.fn(() => new Promise(() => undefined)),
  fetchUniverseSectorRangeSummary: jest.fn(() => new Promise(() => undefined)),
}));
jest.mock("../../api/backtests", () => ({ fetchTickerCandles: jest.fn(() => new Promise(() => undefined)) }));
jest.mock("./StockChartEngine", () => ({ StockChartEngine: () => <div data-testid="engine" /> }));

const SPEC = { version: 1, from: "daily_screener", where: null } as unknown as UniverseQueryV1;

function renderIt(priceTicker: string | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MembershipOverTime spec={SPEC} asOf="2026-12-07" height={120} showSectorComposition priceTicker={priceTicker} />
    </QueryClientProvider>,
  );
}

afterEach(() => window.localStorage.clear());

describe("Membership history holds its space while it loads (#548)", () => {
  it("reserves the sector chart's height with no ticker picked", () => {
    renderIt(null);
    expect(screen.getByTestId("membership-chart-reserve")).toHaveStyle({ height: "160px" });
    expect(screen.getByText("Loading membership history…")).toBeInTheDocument();
  });

  it("reserves the price chart's saved height with a ticker picked", () => {
    window.localStorage.setItem(PRICE_CHART_HEIGHT_KEY, "600");
    renderIt("AAA");
    expect(screen.getByTestId("membership-chart-reserve")).toHaveStyle({ height: "640px" });
    expect(fetchTickerCandles).not.toHaveBeenCalled();
  });
});
