import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { dailyMovingAveragesQuery, dateSpans, fetchDailyMovingAverages } from "./dailyMovingAverages";

// The network.
jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  jest.mocked(authenticatedFetch).mockReset();
  setActiveTenantId("tenant-1");
});

test("a long range is cut into spans the data query returns whole, with no day missed or repeated (#1088)", () => {
  // 2020-01-01 + 1299 days (2020 is a leap year) = 2023-07-23.
  expect(dateSpans("2020-01-01", "2023-12-31")).toEqual([
    ["2020-01-01", "2023-07-23"],
    ["2023-07-24", "2023-12-31"],
  ]);
  expect(dateSpans("2025-11-02", "2026-12-09")).toEqual([["2025-11-02", "2026-12-09"]]);
  expect(dateSpans("2026-12-09", "2026-12-09")).toEqual([["2026-12-09", "2026-12-09"]]);
});

test("the averages are read through the GraphQL core query with the active tenant (#1088, ADR 0029)", async () => {
  jest.mocked(authenticatedFetch).mockResolvedValue(
    json({ data: { sigmarailCoreQuery: { rows: [{ date: "2026-12-08", sma10d: 180.8361, ema21d: null, sma50d: 175.3349, sma200d: 150.2 }] } } }),
  );

  expect(await fetchDailyMovingAverages("nvda", "2026-12-01", "2026-12-09")).toEqual([
    { date: "2026-12-08", sma10d: 180.8361, ema21d: null, sma50d: 175.3349, sma200d: 150.2 },
  ]);
  const [url, init] = jest.mocked(authenticatedFetch).mock.calls[0]!;
  expect(url).toBe("/api/graphql/");
  const body = JSON.parse(String(init!.body));
  expect(body.query).toContain("sigmarailCoreQuery(query: $query, tenantId: $tenantId)");
  expect(body.variables).toEqual({ tenantId: "tenant-1", query: dailyMovingAveragesQuery("NVDA", "2026-12-01", "2026-12-09") });
});

test("a refused or failed query throws instead of reading as no stored averages (#1088)", async () => {
  jest.mocked(authenticatedFetch).mockResolvedValue(
    json({ data: { sigmarailCoreQuery: { error: "Query failed", code: "query_failed" } } }),
  );
  await expect(fetchDailyMovingAverages("NVDA", "2026-12-01", "2026-12-09")).rejects.toThrow("Query failed");

  jest.mocked(authenticatedFetch).mockResolvedValue(json({ data: null, errors: [{ message: "Not allowed" }] }));
  await expect(fetchDailyMovingAverages("NVDA", "2026-12-01", "2026-12-09")).rejects.toThrow("Not allowed");

  jest.mocked(authenticatedFetch).mockResolvedValue(json({ data: { sigmarailCoreQuery: {} } }));
  await expect(fetchDailyMovingAverages("NVDA", "2026-12-01", "2026-12-09")).rejects.toThrow("no rows");
});
