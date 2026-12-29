import { accountFigures, accountMatches, brokersOf, deploymentsIn, holdingFacts, notCountedIn, olderValuesIn, realAccounts, latestUnconfirmed, leavesOutValues, sortAccounts, supportedRun, totalOf, totalReturnFrom, type Account } from "./accountBook";
import { ALPHA, BETA, DELTA, GAMMA } from "./accounts.fixture";
import { performanceOf } from "./performance";

const account = (account_id: string, sessions: Array<[string, number, number | null]>): Account => ({
  account_id,
  name: account_id,
  broker: null,
  paper: false,
  sessions: sessions.map(([date, value, net_deposits]) => ({ date, value, net_deposits, spy_close: 50, supported: true })),
  parts: [],
  cash: null,
  holdings: [],
});

describe("the total of the accounts", () => {
  it("adds each account's value and deposits once per session", () => {
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, 0]]),
      account("b", [["2026-12-01", 200, 0], ["2026-12-02", 210, 10]]),
    ]);
    expect(total).toEqual([
      // The first session's 300 is the accounts joining: money coming in.
      { date: "2026-12-01", value: 300, net_deposits: 300, spy_close: 50 },
      { date: "2026-12-02", value: 320, net_deposits: 10, spy_close: 50 },
    ]);
    // 320 with 10 deposited is 310 against 300.
    expect(performanceOf(total).today).toBeCloseTo(310 / 300 - 1, 10);
  });
  it("counts an account from its first session, and its value that day as money coming in, never as a gain", () => {
    const total = totalOf([account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, 0]]), account("b", [["2026-12-02", 200, null]])]);
    expect(total.map((p) => [p.date, p.value, p.net_deposits])).toEqual([["2026-12-01", 100, 100], ["2026-12-02", 310, 200]]);
    // 310 with 200 arriving is 110 against 100: +10%, not the +210% the new account would add.
    expect(performanceOf(total).since_start).toBeCloseTo(0.1, 10);
  });
  it("counts an account at its latest stored value on a session it has no value for, with no change of its own", () => {
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 150, 40], ["2026-12-03", 160, 0]]),
      account("b", [["2026-12-01", 200, 0], ["2026-12-03", 210, 0]]),
    ]);
    expect(total.map((p) => [p.date, p.value, p.net_deposits])).toEqual([["2026-12-01", 300, 300], ["2026-12-02", 350, 40], ["2026-12-03", 370, 0]]);
    // 350 with 40 deposited is 310 against 300, then 370 against 350.
    expect(performanceOf(total).since_start).toBeCloseTo((310 / 300) * (370 / 350) - 1, 10);
    expect(performanceOf(total).today).toBeCloseTo(370 / 350 - 1, 10);
  });
  it("is never emptied by accounts with one session each, a late start or an older newest session", () => {
    const accounts = [
      // The newest session of this one is a day older than the latest.
      account("long", [["2026-12-01", 1000, 0], ["2026-12-02", 1100, 0], ["2026-12-03", 1100, 0]]),
      account("one-a", [["2026-12-02", 5, 0]]),
      account("one-b", [["2026-12-03", 7, 0]]),
      account("late", [["2026-12-03", 500, 0], ["2026-12-04", 550, 0]]),
      account("nothing", []),
    ];
    const total = totalOf(accounts);
    expect(total.map((p) => [p.date, p.value, p.net_deposits])).toEqual([
      ["2026-12-01", 1000, 1000],
      ["2026-12-02", 1105, 5],
      // 1,100 + 5 + 7 + 500, of which 507 arrived.
      ["2026-12-03", 1612, 507],
      // 1,100 + 5 + 7 at their older values, and 550.
      ["2026-12-04", 1662, 0],
    ]);
    const performance = performanceOf(total);
    // 1,000 → 1,100 without the 5, then no change without the 507, then 1,612 → 1,662.
    expect(performance.line).toHaveLength(4);
    expect(performance.since_start).toBeCloseTo(1.1 * (1662 / 1612) - 1, 10);
    expect(performance.today).toBeCloseTo(50 / 1612, 10);
    // Out of every account, the one with no session included; that one is counted as not in the total.
    expect(olderValuesIn(accounts)).toEqual({ accounts: 3, of: 5, oldest: "2026-12-02" });
    expect(notCountedIn(accounts)).toBe(1);
  });
  it("has no older value to tell of when every account's newest session is the same, and no session with no account", () => {
    expect(olderValuesIn([account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, 0]]), account("b", [["2026-12-02", 200, 0]]), account("c", [])])).toBeNull();
    expect(olderValuesIn([account("c", [])])).toBeNull();
    expect(totalOf([account("c", [])])).toEqual([]);
    expect(notCountedIn([account("c", []), account("d", [])])).toBe(2);
    expect(notCountedIn([account("a", [["2026-12-01", 100, 0]])])).toBe(0);
  });
  it("gives no return across a total of 0 or below, and still the value as stored", () => {
    // One account borrows more than the other holds: 100 − 150, then 100 − 140, then 100 + 20.
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 100, 0], ["2026-12-03", 100, 0], ["2026-12-04", 110, 0]]),
      account("b", [["2026-12-01", -150, 0], ["2026-12-02", -140, 0], ["2026-12-03", 20, 0], ["2026-12-04", 22, 0]]),
    ]);
    expect(total.map((p) => p.value)).toEqual([-50, -40, 120, 132]);
    expect(performanceOf(total)).toMatchObject({ value: 132, since_start: null, worst_drop: null, line: [] });
    // 120 → 132 starts above 0, so the latest session is known.
    expect(performanceOf(total).today).toBeCloseTo(0.1, 10);
  });
});

describe("the total when an account's deposits are not known (issue 1659)", () => {
  it("is unknown for that session, and known again on the next", () => {
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, null], ["2026-12-03", 121, 0]]),
      account("b", [["2026-12-01", 200, 0], ["2026-12-02", 220, 5], ["2026-12-03", 242, 0]]),
    ]);
    expect(total.map((p) => [p.date, p.value, p.net_deposits])).toEqual([["2026-12-01", 300, 300], ["2026-12-02", 330, null], ["2026-12-03", 363, 0]]);
    // 330 → 363 with no deposit is +10%; since the start is unknown, because 12-02 may hold a deposit.
    expect(performanceOf(total).today).toBeCloseTo(0.1, 10);
    expect(performanceOf(total).since_start).toBeNull();
  });
  it("unknown deposits make that session unknown while another account is counted at its older value", () => {
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, null], ["2026-12-03", 121, 0]]),
      account("b", [["2026-12-01", 200, 0], ["2026-12-03", 242, 0]]),
    ]);
    expect(total.map((p) => [p.date, p.value, p.net_deposits])).toEqual([["2026-12-01", 300, 300], ["2026-12-02", 310, null], ["2026-12-03", 363, 0]]);
  });
});

describe("returns keep to the sessions the account's records support", () => {
  /** Sessions on 1 Dec, 2 Dec and so on, with no deposits; SPY closes 100, 101, 102 and so on. */
  const checked = (account_id: string, sessions: Array<[number, boolean]>, firstDay = 1): Account => ({
    ...account(account_id, []),
    sessions: sessions.map(([value, supported], i) => ({ date: `2026-12-0${firstDay + i}`, value, net_deposits: 0, spy_close: 100 + firstDay - 1 + i, supported })),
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

  it("an account leaves earlier values out, has an unconfirmed latest value, or neither, never both", () => {
    const facts = (sessions: Array<[number, boolean]>) => [leavesOutValues(checked("a", sessions)), latestUnconfirmed(checked("a", sessions))];
    expect(facts([[1000, true], [1100, true]])).toEqual([false, false]);
    expect(facts([[1000, false], [1100, true]])).toEqual([true, false]);
    expect(facts([[1000, true], [1100, false]])).toEqual([false, true]);
    // Unsupported early and at the latest session: there is no return, so nothing of it was left out.
    expect(facts([[1000, false], [1050, true], [1100, false]])).toEqual([false, true]);
    expect(facts([])).toEqual([false, false]);
  });

  it("the total's return starts at the latest of the accounts' supported dates", () => {
    const whole = checked("a", [[1000, true], [1010, true], [1020, true], [1030, true]]);
    const later = checked("b", [[500, true], [900, false], [520, true], [530, true]]);
    expect(totalReturnFrom([whole, later])).toBe("2026-12-03");
    // An account that has never held anything adds nothing on any session: it does not move the date.
    const empty = checked("c", [[0, true]], 4);
    expect(totalReturnFrom([whole, later, empty])).toBe("2026-12-03");
    // An account with no session is in no total.
    expect(totalReturnFrom([whole, later, account("d", [])])).toBe("2026-12-03");
    expect(totalReturnFrom([whole])).toBe("2026-12-01");
    expect(totalReturnFrom([])).toBeNull();
  });

  it("the total has no return when an account's latest session is not supported", () => {
    const whole = checked("a", [[1000, true], [1010, true]]);
    const broken = checked("b", [[500, true], [900, false]]);
    expect(totalReturnFrom([whole, broken])).toBeNull();
  });
});

describe("an account's holdings", () => {
  const SESSIONS = [
    { date: "2026-12-01", value: 900, net_deposits: 0, spy_close: 100, supported: true },
    { date: "2026-12-02", value: 1000, net_deposits: 0, spy_close: 110, supported: true },
  ];
  const book: Account = {
    account_id: "a",
    name: "A",
    broker: null,
    paper: false,
    cash: 500,
    sessions: SESSIONS,
    parts: [
      { kind: "deployment", deployment_id: "d1", strategy: "S", state: "Running", alerts_needing_person: 0, sessions: SESSIONS },
      { kind: "by_hand", deployment_id: null, strategy: null, state: null, alerts_needing_person: null, sessions: SESSIONS },
    ],
    holdings: [
      { symbol: "AAA", value: 300, today: 0.01, bought_on: "2026-12-01", cost: 250, spy_close_at_buy: 100, deployment_id: "d1", yearly_dividends: null },
      { symbol: "AAA", value: 200, today: 0.01, bought_on: null, cost: null, spy_close_at_buy: null, deployment_id: null, yearly_dividends: null },
    ],
  };

  it("gives each holding its share of the account, its gain since bought and SPY since the same date", () => {
    const [first] = holdingFacts(book);
    expect(first.symbol).toBe("AAA");
    expect(first.share).toBeCloseTo(0.3, 10); // 300 of 1,000
    expect(first.gain).toBeCloseTo(0.2, 10); // 300 against 250 paid
    expect(first.spy).toBeCloseTo(0.1, 10); // 110 against 100
    expect(first.held_by).toBe("S");
  });
  it("a symbol held both ways is two rows, and a missing buy date or cost is unknown with its SPY comparison", () => {
    const facts = holdingFacts(book);
    expect(facts.map((row) => [row.symbol, row.held_by])).toEqual([["AAA", "S"], ["AAA", null]]);
    expect(facts[1]).toMatchObject({ gain: null, spy: null, bought_on: null });
    expect(facts[1].share).toBeCloseTo(0.2, 10);
  });
  it("held by hand alone is the holdings no deployment bought", () => {
    expect(holdingFacts(book, true).map((row) => row.held_by)).toEqual([null]);
  });
  it("a holding with no symbol, or one that can't be priced, has unknown figures and its own row (issue 1659)", () => {
    const held = { today: null, bought_on: null, spy_close_at_buy: null, deployment_id: null, yearly_dividends: null };
    const odd: Account = { ...book, parts: [], holdings: [{ ...held, symbol: null, value: 100, cost: 80 }, { ...held, symbol: null, value: null, cost: 50 }, { ...held, symbol: "OPT", value: null, cost: null }] };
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
    const held = { today: null, bought_on: null, spy_close_at_buy: null, deployment_id: null, yearly_dividends: null };
    // Sold short for 400: worth −300 now is 100 gained on 400, worth −500 is 100 lost.
    const short: Account = { ...book, parts: [], holdings: [{ ...held, symbol: "SSS", value: -300, cost: -400 }, { ...held, symbol: "TTT", value: -500, cost: -400 }] };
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
    expect(accountFigures(ALPHA).yield).toBeNull();
    // The deployment's own holding pays 6 a year on its 300.
    expect(accountFigures(ALPHA, ALPHA.parts[0]).yield).toBeCloseTo(0.02, 10);
    expect(accountFigures(ALPHA, ALPHA.parts[1])).toMatchObject({ total: 700, holdings: 2, yield: null });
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
  it("counts an account's deployments, and leaves paper accounts out of the real ones", () => {
    expect([ALPHA, BETA, GAMMA].map(deploymentsIn)).toEqual([1, 0, 0]);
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
