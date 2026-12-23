import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";

import { fetchTickerCandles } from "../../api/backtests";
import { ApiError } from "../../api/httpErrors";
import { fetchUniverseSectorRangeSummary } from "../../api/screens";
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
    expect(screen.getByTestId("membership-loading")).toHaveTextContent(/^Loading the membership history…$/);
  });

  it("reserves the price chart's saved height with a ticker picked", () => {
    window.localStorage.setItem(PRICE_CHART_HEIGHT_KEY, "600");
    renderIt("AAA");
    expect(screen.getByTestId("membership-chart-reserve")).toHaveStyle({ height: "640px" });
    expect(fetchTickerCandles).not.toHaveBeenCalled();
  });
});

describe("Membership history's states in the shared form (#1000)", () => {
  it("names a failed history, with Try again that asks again", async () => {
    (fetchUniverseSectorRangeSummary as jest.Mock).mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null));
    renderIt(null);
    const failed = await screen.findByTestId("membership-error");
    expect(failed).toHaveTextContent(/^Couldn't load the membership history\. The server took too long to answer\.Try again$/);
    const asked = (fetchUniverseSectorRangeSummary as jest.Mock).mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(fetchUniverseSectorRangeSummary).toHaveBeenCalledTimes(asked + 1);
  });
});
