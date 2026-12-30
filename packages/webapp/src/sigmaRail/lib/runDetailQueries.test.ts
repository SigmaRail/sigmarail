import { QueryClient } from "@tanstack/react-query";
import * as backtests from "../api/backtests";
import { prefetchRunDetails, runOrdersQuery, runTickerOrdersQuery } from "./runDetailQueries";

jest.mock("../api/backtests", () => {
  const answer = () => jest.fn().mockResolvedValue({});
  return {
    fetchRunArtifacts: answer(),
    fetchRunAssetAllocation: answer(),
    fetchRunBenchmarkComparison: answer(),
    fetchRunClosedTrades: answer(),
    fetchRunDaySnapshots: answer(),
    fetchRunDrawdowns: answer(),
    fetchRunEquityCurve: answer(),
    fetchRunMonthlyReturns: answer(),
    fetchRunOrders: answer(),
    fetchRunPortfolioExposure: answer(),
    fetchRunRollingStats: answer(),
    fetchRunTradeAnalytics: answer(),
  };
});

const mocked = backtests as jest.Mocked<typeof backtests>;

describe("run detail queries (#604)", () => {
  beforeEach(() => jest.clearAllMocks());

  it("starts every overview request at once from the run id, without the report", async () => {
    const client = new QueryClient();
    prefetchRunDetails(client, "run-1", true);
    await client.getQueryCache().getAll()[0]?.promise;

    for (const fetcher of [
      mocked.fetchRunMonthlyReturns,
      mocked.fetchRunTradeAnalytics,
      mocked.fetchRunArtifacts,
      mocked.fetchRunOrders,
      mocked.fetchRunClosedTrades,
      mocked.fetchRunDaySnapshots,
      mocked.fetchRunBenchmarkComparison,
      mocked.fetchRunDrawdowns,
      mocked.fetchRunEquityCurve,
      mocked.fetchRunAssetAllocation,
      mocked.fetchRunPortfolioExposure,
      mocked.fetchRunRollingStats,
    ]) {
      expect(fetcher).toHaveBeenCalledTimes(1);
      expect(fetcher.mock.calls[0]?.[0]).toBe("run-1");
    }
    expect(mocked.fetchRunBenchmarkComparison).toHaveBeenCalledWith("run-1", "SPY");
  });

  it("leaves the overview panels' requests for other sections", () => {
    const client = new QueryClient();
    prefetchRunDetails(client, "run-1", false);
    expect(mocked.fetchRunOrders).toHaveBeenCalledTimes(1);
    expect(mocked.fetchRunRollingStats).not.toHaveBeenCalled();
    expect(mocked.fetchRunBenchmarkComparison).not.toHaveBeenCalled();
  });

  it("reads no day snapshots for a version 3 run, whose decisions come from its record (#1212)", async () => {
    const client = new QueryClient();
    prefetchRunDetails(client, "run-1", true, true);
    await client.getQueryCache().getAll()[0]?.promise;
    expect(mocked.fetchRunDaySnapshots).not.toHaveBeenCalled();
    expect(mocked.fetchRunOrders).toHaveBeenCalledTimes(1);
    expect(mocked.fetchRunClosedTrades).toHaveBeenCalledTimes(1);
  });

  it("asks for a run's orders once, however many panels want them", async () => {
    const client = new QueryClient();
    await Promise.all([
      client.fetchQuery(runOrdersQuery("run-1")),
      client.fetchQuery(runOrdersQuery("run-1")),
    ]);
    await client.fetchQuery(runOrdersQuery("run-1"));
    expect(mocked.fetchRunOrders).toHaveBeenCalledTimes(1);
  });

  it("keeps each ticker's orders apart from another's and from the whole run's (#1569)", async () => {
    const client = new QueryClient();
    mocked.fetchRunOrders.mockImplementation(async (_run, _limit, options) => ({ orders: [options?.symbol ?? "every ticker"], count: 1 }) as never);

    expect(await client.fetchQuery(runOrdersQuery("run-1"))).toEqual({ orders: ["every ticker"], count: 1 });
    expect(await client.fetchQuery(runTickerOrdersQuery("run-1", "TRGP"))).toEqual({ orders: ["TRGP"], count: 1 });
    expect(await client.fetchQuery(runTickerOrdersQuery("run-1", "TBBB"))).toEqual({ orders: ["TBBB"], count: 1 });
    expect(mocked.fetchRunOrders.mock.calls).toEqual([
      ["run-1", 2000],
      ["run-1", 2000, { symbol: "TRGP" }],
      ["run-1", 2000, { symbol: "TBBB" }],
    ]);
  });
});
