import { ACCOUNT_SORTS, accountFigures, accountMatches, brokersOf, holdingFacts, realAccounts, sortAccounts, supportedRun, type Account } from "./accountBook";
import { ALPHA, BETA, DELTA, GAMMA } from "./accounts.fixture";

const account = (account_id: string, sessions: Array<[string, number, number | null]>): Account => ({
  account_id,
  name: account_id,
  institution_name: null,
  paper: false,
  sessions: sessions.map(([date, value, net_deposits]) => ({ date, total_equity: value, net_deposits, spy_close: 50, supported: true })),
  cash_outside_holdings: null,
  holdings: [],
});

describe("returns keep to the sessions the account's records support", () => {
  /** Sessions on 1 Dec, 2 Dec and so on, with no deposits; SPY closes 100, 101, 102 and so on. */
  const checked = (account_id: string, sessions: Array<[number, boolean]>, firstDay = 1): Account => ({
    ...account(account_id, []),
    sessions: sessions.map(([value, supported], i) => ({ date: `2026-12-0${firstDay + i}`, total_equity: value, net_deposits: 0, spy_close: 100 + firstDay - 1 + i, supported })),
  });

  it("a value that is off for a stretch and then right again starts the return after the stretch", () => {
    // 1,000, then two sessions stored 500 too high, then 1,050 and 1,155. Across them all the stored values give +15.5%.
    const offset = checked("a", [[1000, true], [1500, false], [1500, false], [1050, true], [1155, true]]);
    expect(supportedRun(offset.sessions).map((point) => point.date)).toEqual(["2026-12-04", "2026-12-05"]);
    const figures = accountFigures(offset);
    // The value is shown as it is stored; the return is 1,155 over 1,050, and SPY 104 over 103.
    expect(figures.total).toBe(1155);
    expect(figures.since_start).toBeCloseTo(0.1, 10);
    expect(figures.today).toBeCloseTo(0.1, 10);
    expect(figures.spy).toBeCloseTo(104 / 103 - 1, 10);
    expect(figures.return_from).toBe("2026-12-04");
  });

  it("an account supported on every session says no earlier value is left out", () => {
    const figures = accountFigures(checked("a", [[1000, true], [1100, true]]));
    expect(figures.since_start).toBeCloseTo(0.1, 10);
    expect(figures.return_from).toBeNull();
  });

  it("no return is known when the latest session is not supported, and the value is still shown", () => {
    const figures = accountFigures(checked("a", [[1000, true], [1100, true], [1400, false]]));
    expect(figures).toMatchObject({ total: 1400, today: null, since_start: null, spy: null, return_from: null, last_session: "2026-12-03" });
  });

  it("one supported session after an unsupported one has a start and no return yet", () => {
    const figures = accountFigures(checked("a", [[1000, false], [1100, true]]));
    expect(figures).toMatchObject({ total: 1100, today: null, since_start: null, spy: null, return_from: "2026-12-02" });
  });

});

describe("an account's holdings", () => {
  const SESSIONS = [
    { date: "2026-12-01", total_equity: 900, net_deposits: 0, spy_close: 100, supported: true },
    { date: "2026-12-02", total_equity: 1000, net_deposits: 0, spy_close: 110, supported: true },
  ];
  const book: Account = {
    account_id: "a",
    name: "A",
    institution_name: null,
    paper: false,
    cash_outside_holdings: 500,
    sessions: SESSIONS,
    holdings: [
      { symbol: "AAA", value: 300, price_source: "closeunadj", price_date: "2026-12-02", ret_1d: 0.01, bought_on: "2026-12-01", cost: 250, spy_close_at_buy: 100, yearly_dividends: null },
      { symbol: "AAA", value: 200, price_source: "closeunadj", price_date: "2026-12-02", ret_1d: 0.01, bought_on: null, cost: null, spy_close_at_buy: null, yearly_dividends: null },
    ],
  };

  it("gives each holding its share of the account, its gain since bought and SPY since the same date", () => {
    const [first] = holdingFacts(book);
    expect(first.symbol).toBe("AAA");
    expect(first.share).toBeCloseTo(0.3, 10); // 300 of 1,000
    expect(first.gain).toBeCloseTo(0.2, 10); // 300 against 250 paid
    expect(first.spy).toBeCloseTo(0.1, 10); // 110 against 100
  });
  it("a symbol held twice is two rows, and a missing buy date or cost is unknown with its SPY comparison", () => {
    const facts = holdingFacts(book);
    expect(facts.map((row) => [row.key, row.symbol])).toEqual([["0", "AAA"], ["1", "AAA"]]);
    expect(facts[1]).toMatchObject({ gain: null, spy: null, bought_on: null });
    expect(facts[1].share).toBeCloseTo(0.2, 10);
  });
  it("a holding's row says nothing of a deployment: who bought it is not an account's fact", () => {
    // 300 of 1,000, bought for 250 on a day SPY closed at 100 and since 110.
    expect(Object.keys(holdingFacts(book)[0]).sort()).toEqual(["bought_on", "gain", "key", "share", "spy", "symbol", "today", "value"]);
  });
  it("a holding with no symbol, or one that can't be priced, has unknown figures and its own row (issue 1659)", () => {
    const held = { price_source: null, price_date: null, ret_1d: null, bought_on: null, spy_close_at_buy: null, yearly_dividends: null };
    const odd: Account = { ...book, holdings: [{ ...held, symbol: null, value: 100, cost: 80 }, { ...held, symbol: null, value: null, cost: 50 }, { ...held, symbol: "OPT", value: null, cost: null }] };
    const facts = holdingFacts(odd);
    expect(facts.map((row) => [row.key, row.symbol, row.value, row.share, row.gain])).toEqual([
      ["0", null, 100, 0.1, 0.25], // 100 of 1,000; 100 against 80 paid
      ["1", null, null, null, null],
      ["2", "OPT", null, null, null],
    ]);
    // Three holdings, two of them unnamed; what is invested is not known while a value is not.
    expect(accountFigures(odd)).toMatchObject({ holdings: 3, invested: null });
    expect(accountMatches(odd, "opt", "")).toBe(true);
    expect(accountMatches(odd, "null", "")).toBe(false);
  });
  it("a short position that fell in value is a gain, and one that rose is a loss (issue 1659)", () => {
    const held = { price_source: null, price_date: null, ret_1d: null, bought_on: null, spy_close_at_buy: null, yearly_dividends: null };
    // Sold short for 400: worth −300 now is 100 gained on 400, worth −500 is 100 lost.
    const short: Account = { ...book, holdings: [{ ...held, symbol: "SSS", value: -300, cost: -400 }, { ...held, symbol: "TTT", value: -500, cost: -400 }] };
    const [fell, rose] = holdingFacts(short);
    expect(fell.gain).toBeCloseTo(0.25, 10);
    expect(rose.gain).toBeCloseTo(-0.25, 10);
    expect(fell.share).toBeCloseTo(-0.3, 10);
  });
});

describe("an account's row in the accounts table (issue 1654)", () => {
  it("counts a symbol once, and gives positions and dividends as shares of the total", () => {
    const beta = accountFigures(BETA);
    expect(beta).toMatchObject({ total: 2100, holdings: 1 });
    expect(beta.invested).toBeCloseTo(0.5, 10); // 1,050 of 2,100
    expect(beta.yield).toBeCloseTo(0.01, 10); // 21 a year on 2,100
    expect(beta.today).toBeCloseTo(0.05, 10);
    expect(beta.spy).toBeCloseTo(0.1, 10); // 110 against 100
    const alpha = accountFigures(ALPHA);
    expect(alpha.holdings).toBe(2); // AAA twice and BBB
    expect(alpha.invested).toBeCloseTo(0.6, 10); // 300 + 200 + 100 of 1,000
    expect(alpha.today).toBeCloseTo(1000 / 900 - 1, 10);
    expect(alpha.since_start).toBeCloseTo(0.25, 10); // 1,000 against 800
  });
  it("a yield with one holding's dividends unknown is unknown, never the sum of the rest", () => {
    // 6 and 4 a year are known, BBB's are not.
    expect(accountFigures(ALPHA).yield).toBeNull();
    // With BBB's known to be 0 it is 10 a year on 1,000.
    const known = { ...ALPHA, holdings: ALPHA.holdings.map((holding) => ({ ...holding, yearly_dividends: holding.yearly_dividends ?? 0 })) };
    expect(accountFigures(known).yield).toBeCloseTo(0.01, 10);
  });
  it("an account with no session has unknown figures, not zeros", () => {
    expect(accountFigures(DELTA)).toEqual({ total: null, holdings: 0, invested: null, today: null, yield: null, since_start: null, spy: null, last_session: null, return_from: null });
    // Alpha's three sessions end on 3 Dec, Beta's two on 2 Dec.
    expect([accountFigures(ALPHA).last_session, accountFigures(BETA).last_session]).toEqual(["2026-12-03", "2026-12-02"]);
  });
  it("a short position counts toward what is invested", () => {
    const short = { ...BETA, holdings: [...BETA.holdings, { ...BETA.holdings[0], symbol: "DDD", value: -1470 }] };
    expect(accountFigures(short).invested).toBeCloseTo(1.2, 10); // 1,050 + 1,470 of 2,100
  });
  it("leaves paper accounts out of the real ones", () => {
    expect(realAccounts([ALPHA, BETA, GAMMA]).map((a) => a.name)).toEqual(["Alpha", "Beta"]);
  });
});

describe("the order of the accounts", () => {
  const names = (accounts: Account[]) => accounts.map((a) => a.name);
  const all = [ALPHA, BETA, GAMMA, DELTA];
  it("sorts by a column both ways, with an unknown figure last each way", () => {
    expect(names(sortAccounts(all, { field: "total", direction: "desc" }))).toEqual(["Beta", "Alpha", "Gamma", "Delta"]);
    expect(names(sortAccounts(all, { field: "total", direction: "asc" }))).toEqual(["Gamma", "Alpha", "Beta", "Delta"]);
    // Alpha's yield is unknown too: the two unknowns keep the order they came in.
    expect(names(sortAccounts(all, { field: "yield", direction: "desc" }))).toEqual(["Beta", "Gamma", "Alpha", "Delta"]);
    expect(names(sortAccounts(all, { field: "name", direction: "desc" }))).toEqual(["Gamma", "Delta", "Beta", "Alpha"]);
  });
  it("has no sort by deployments: an account's row knows of none", () => {
    expect(ACCOUNT_SORTS).toEqual(["name", "total", "holdings", "invested", "today", "yield", "since_start", "spy"]);
  });
  it("keeps pinned accounts first under every sort", () => {
    expect(names(sortAccounts(all, { field: "total", direction: "desc" }, ["c", "d"]))).toEqual(["Gamma", "Delta", "Beta", "Alpha"]);
    expect(names(sortAccounts(all, { field: "total", direction: "asc" }, ["b"]))).toEqual(["Beta", "Gamma", "Alpha", "Delta"]);
  });
});

describe("searching and filtering the accounts", () => {
  const kept = (search: string, broker = "") => [ALPHA, BETA, GAMMA, DELTA].filter((a) => accountMatches(a, search, broker)).map((a) => a.name);
  it("matches part of a name or a whole symbol held, whatever the case", () => {
    expect(kept("ET")).toEqual(["Beta"]);
    expect(kept(" aaa ")).toEqual(["Alpha"]);
    expect(kept("aa")).toEqual([]);
    expect(kept("")).toEqual(["Alpha", "Beta", "Gamma", "Delta"]);
  });
  it("never matches an amount", () => {
    expect(kept("1000")).toEqual([]);
    expect(kept("2,100")).toEqual([]);
  });
  it("filters by broker, with paper accounts under Paper", () => {
    expect(brokersOf([ALPHA, BETA, GAMMA, DELTA])).toEqual(["North", "South", "Paper"]);
    expect(brokersOf([ALPHA, BETA])).toEqual(["North", "South"]);
    expect(kept("", "North")).toEqual(["Alpha", "Delta"]);
    expect(kept("", "Paper")).toEqual(["Gamma"]);
    expect(kept("delta", "South")).toEqual([]);
  });
});
