import { setActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { fetchGroupsOn, fetchIndexDays, fetchLeaderDays, fetchLeaderStocks, fetchRotation } from "./marketData";

jest.mock("./authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

beforeEach(() => setActiveTenantId("tenant-1"));
afterEach(() => setActiveTenantId(null));

const replies = (data: unknown, more: object = {}) => jest.mocked(authenticatedFetch).mockResolvedValue(new Response(JSON.stringify({ data, ...more })));
const rows = (list: object[]) => replies({ sigmarailCoreQuery: { rows: list } });
const sent = () => JSON.parse(String(jest.mocked(authenticatedFetch).mock.lastCall![1]?.body)).variables;
const field = (table: string, name: string) => `sigmarail.field.${table}.${name}.${name}`;

test("the groups on a few sessions are asked for by level and date, and a missing figure stays null", async () => {
  rows([{ level: "sector", group_name: "Energy", date: "2026-12-30", member_count: 40, pct_above_ema21d: 0, pct_above_sma50d: null }]);
  expect(await fetchGroupsOn(["2026-12-23", "2026-12-30"])).toEqual([
    { level: "sector", name: "Energy", date: "2026-12-30", members: 40, above: { ema21d: 0, sma50d: null, sma200d: null }, newHighs: null, newLows: null },
  ]);
  const { query, tenantId } = sent();
  expect(tenantId).toBe("tenant-1");
  expect(query.dataset_id).toBe("sigmarail.core.market_group_daily");
  const is = (name: string, value: string) => ({ op: "eq", field_id: field("market_group_daily", name), value });
  expect(query.where).toEqual({
    op: "all",
    items: [
      { op: "any", items: [is("level", "sector"), is("level", "size")] },
      { op: "any", items: [is("date", "2026-12-23"), is("date", "2026-12-30")] },
    ],
  });
});

test("the share of earlier leaders still holding is worked out from the two stored counts, and unknown without earlier leaders", async () => {
  const counts = { leaders: 4, below_sma50d: 1, near_ema21d: 1, trending: 1, extended: 1 };
  rows([
    { date: "2026-12-30", ...counts, leaders_20d_ago: 8, held_sma50d: 5 },
    { date: "2026-12-29", ...counts, leaders_20d_ago: 0, held_sma50d: 0 },
    { date: "2026-12-28", ...counts, leaders_20d_ago: null, held_sma50d: null },
  ]);
  expect((await fetchLeaderDays("2026-12-01", "2026-12-30")).map((d) => [d.date, d.held, d.leadersBefore])).toEqual([["2026-12-28", null, null], ["2026-12-29", null, 0], ["2026-12-30", 0.625, 8]]);
});

test("a stock whose place against its averages is unknown isn't among the leaders", async () => {
  rows([
    { ticker: "AAAA", above_sma50d: true, ext21d_atr: 2 },
    { ticker: "BBBB", above_sma50d: false, ext21d_atr: null },
    { ticker: "CCCC", above_sma50d: null, ext21d_atr: 2 },
    { ticker: "DDDD", above_sma50d: 1, ext21d_atr: null },
  ]);
  expect(await fetchLeaderStocks("2026-12-22")).toEqual(["AAAA", "BBBB"]);
  // The permanent number only joins tables; the service refuses a query that returns it.
  expect(sent().query.select.map((item: { alias: string }) => item.alias)).toEqual(["ticker", "above_sma50d", "ext21d_atr"]);
  expect(sent().query.order_by).toEqual([{ field_id: field("market_stock_daily", "ticker"), direction: "asc" }]);
  expect(sent().query.where.items.slice(1)).toEqual([
    { op: "gte", field_id: field("market_stock_daily", "rs_rating"), value: 90 },
    { op: "gte", field_id: field("market_stock_daily", "adv20_dollar"), value: 100_000_000 },
  ]);
});

test("the five index funds are read in one query", async () => {
  rows([]);
  expect(await fetchIndexDays("2026-06-23", "2026-12-30")).toEqual([]);
  expect(sent().query.where.items[0].items.map((item: { value: string }) => item.value)).toEqual(["SPY", "RSP", "QQQ", "QQQE", "IWM"]);
});

describe("rotation", () => {
  const stock = { id: 7, ticker: "ABCD", name: "Abcd Inc", sector: "Energy", industry: "Drilling", member_count: null, strength: [null, 1.5], change: [0, -2], rs_rating: 95, adv20_dollar: 2e8, ext21d_atr: 1.2, above_sma50d: true, total_return: 0.02, leader_state: "trending" };

  it("keeps missing weeks null, names a stock by its ticker and keys it by its id", async () => {
    replies({ sigmarailMarketRotation: { as_of: "2026-12-30", level: "stock", sessions: ["2026-12-22", "2026-12-30"], rows: [stock, { ...stock, id: 8, strength: [1], leader_state: "something else" }] } });
    const answer = await fetchRotation("2026-12-30", "stock");
    expect(answer.sessions).toEqual(["2026-12-22", "2026-12-30"]);
    expect(answer.rows[0]).toEqual({
      key: "7", label: "ABCD", ticker: "ABCD", name: "Abcd Inc", sector: "Energy", industry: "Drilling", strength: [null, 1.5], change: [0, -2], members: null,
      stock: { rating: 95, rangesFromEma21d: 1.2, dayReturn: 0.02, leaderState: "trending" },
    });
    expect([answer.rows[1].strength, answer.rows[1].stock?.leaderState]).toEqual([[1, null], null]);
    expect(sent()).toEqual({ asOfDate: "2026-12-30", level: "stock", weeks: 27, tenantId: "tenant-1" });
  });

  it("fails with the server's reason, or says the answer couldn't be read, and never reads as no groups", async () => {
    replies({ sigmarailMarketRotation: null }, { errors: [{ message: "level must be sector, industry or stock." }] });
    await expect(fetchRotation("2026-12-30", "sector")).rejects.toThrow("level must be sector, industry or stock.");
    replies({ sigmarailMarketRotation: null });
    await expect(fetchRotation("2026-12-30", "sector")).rejects.toThrow("The server sent an answer Studio couldn't read.");
  });
});
