import { accountFigures, accountMatches, brokersOf, deploymentsIn, holdingFacts, realAccounts, sortAccounts, totalOf, type Account } from "./accountBook";
import { ALPHA, BETA, DELTA, GAMMA } from "./accounts.fixture";
import { EXAMPLE_ACCOUNTS, EXAMPLE_PAPER } from "./exampleDeployment";
import { performanceOf } from "./performance";

const account = (account_id: string, sessions: Array<[string, number, number]>): Account => ({
  account_id,
  name: account_id,
  broker: null,
  paper: false,
  sessions: sessions.map(([date, value, net_deposits]) => ({ date, value, net_deposits, spy_close: 50 })),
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
      { date: "2026-12-01", value: 300, net_deposits: 0, spy_close: 50 },
      { date: "2026-12-02", value: 320, net_deposits: 10, spy_close: 50 },
    ]);
    // 320 with 10 deposited is 310 against 300.
    expect(performanceOf(total).today).toBeCloseTo(310 / 300 - 1, 10);
  });
  it("leaves out a session an account has no value for, so a missing value is never read as 0", () => {
    const total = totalOf([account("a", [["2026-12-01", 100, 0], ["2026-12-02", 110, 0]]), account("b", [["2026-12-02", 200, 0]])]);
    expect(total.map((p) => p.date)).toEqual(["2026-12-02"]);
  });
  it("counts a deposit on a session left out at the next session kept, so it is not read as a gain", () => {
    const total = totalOf([
      account("a", [["2026-12-01", 100, 0], ["2026-12-02", 150, 40], ["2026-12-03", 160, 0]]),
      account("b", [["2026-12-01", 200, 0], ["2026-12-03", 210, 0]]),
    ]);
    expect(total).toEqual([
      { date: "2026-12-01", value: 300, net_deposits: 0, spy_close: 50 },
      { date: "2026-12-03", value: 370, net_deposits: 40, spy_close: 50 },
    ]);
    // 370 with 40 deposited is 330 against 300: 10%, not the 23.3% the deposit would add.
    expect(performanceOf(total).since_start).toBeCloseTo(0.1, 10);
  });
});

describe("the example accounts", () => {
  it("each account's parts add up to its value: a deployment is a part of its account, never added to it", () => {
    for (const example of EXAMPLE_ACCOUNTS) {
      expect(example.parts.filter((part) => part.kind === "by_hand")).toHaveLength(1);
      example.sessions.forEach((session, index) => {
        const parts = example.parts.reduce((sum, part) => sum + part.sessions[index].value, 0);
        expect(parts).toBeCloseTo(session.value, 6);
      });
    }
  });
  it("has three accounts with round starting figures and three paper deployments, one stopped", () => {
    expect(EXAMPLE_ACCOUNTS.map((a) => a.sessions[0].value)).toEqual([250000, 150000, 40000]);
    expect(EXAMPLE_PAPER.map((d) => d.running)).toEqual([true, true, false]);
  });
});

describe("an account's holdings", () => {
  const SESSIONS = [
    { date: "2026-12-01", value: 900, net_deposits: 0, spy_close: 100 },
    { date: "2026-12-02", value: 1000, net_deposits: 0, spy_close: 110 },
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
  it("the example's holdings and cash add up to each account's value, with one holding of unknown cost and one symbol held both ways", () => {
    for (const example of EXAMPLE_ACCOUNTS) {
      const value = example.sessions[example.sessions.length - 1].value;
      expect(example.holdings.reduce((sum, holding) => sum + holding.value, 0) + (example.cash ?? 0)).toBeCloseTo(value, 6);
    }
    const all = EXAMPLE_ACCOUNTS.flatMap((example) => holdingFacts(example));
    expect(all.filter((row) => row.gain === null && row.spy === null)).toHaveLength(1);
    const first = holdingFacts(EXAMPLE_ACCOUNTS[0]).filter((row) => row.symbol === "AAPL");
    expect(first.map((row) => row.held_by)).toEqual(["Example momentum strategy", null]);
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
    expect(accountFigures(DELTA)).toEqual({ total: null, holdings: 0, invested: null, today: null, yield: null, since_start: null, spy: null });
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
