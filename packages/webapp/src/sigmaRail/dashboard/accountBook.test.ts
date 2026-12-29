import { holdingFacts, totalOf, type Account } from "./accountBook";
import { EXAMPLE_ACCOUNTS, EXAMPLE_PAPER } from "./exampleDeployment";
import { performanceOf } from "./performance";

const account = (account_id: string, sessions: Array<[string, number, number]>): Account => ({
  account_id,
  name: account_id,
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
  it("has two accounts with round starting figures and three paper deployments, one stopped", () => {
    expect(EXAMPLE_ACCOUNTS.map((a) => a.sessions[0].value)).toEqual([250000, 150000]);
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
    cash: 500,
    sessions: SESSIONS,
    parts: [
      { kind: "deployment", deployment_id: "d1", strategy: "S", state: "Running", alerts_needing_person: 0, sessions: SESSIONS },
      { kind: "by_hand", deployment_id: null, strategy: null, state: null, alerts_needing_person: null, sessions: SESSIONS },
    ],
    holdings: [
      { symbol: "AAA", value: 300, today: 0.01, bought_on: "2026-12-01", cost: 250, spy_close_at_buy: 100, deployment_id: "d1" },
      { symbol: "AAA", value: 200, today: 0.01, bought_on: null, cost: null, spy_close_at_buy: null, deployment_id: null },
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
