# Worked example: trend-template breakout, slot by slot

**Status:** Reference. This walks one stock through the `trend-template-breakout` example, session by session, to show what each of the five slots does and what connects them. The strategy is example 2 of [example-strategies.md](example-strategies.md). It is a working example of what a version 3 strategy can express, not a claim that it is profitable.

- **Strategy document:** [`packages/sigmarail-spec/examples/v3/trend-template-breakout.json`](../../../packages/sigmarail-spec/examples/v3/trend-template-breakout.json).
- **It validates** with zero diagnostics: `packages/sigmarail-spec/tests/test_examples_v3.py`.
- **It runs** through the five-slot runtime with the numbers below: `tests/test_v3_examples_runtime.py::test_trend_template_breakout_risk_ladder`.

The prices are synthetic test inputs, not market data.

## 1. What the strategy does

It buys strong stocks as they break out, risks 1% of the account on each trade, and manages the trade with a stop ladder:

1. Set a stop 2 ATR below the entry price.
2. Move the stop to the entry price once the gain is 2 times the initial risk (2R).
3. Sell a third at 3R.
4. Sell everything when the close falls below the stop or below the 50-day average, and stay out of the name for 10 sessions.

## 2. The five slots

Each session decides before the open, on data through the previous session's close ([ADR 0015](../../adr/0015-timing-price-basis-stops.md)). The slots run in order. Each one receives a set of symbols with values, and hands a result to the next.

| Slot | Runs for | Rules in this strategy | Hands on |
|---|---|---|---|
| **Universe** | each query row | `u1`: include every row. The query does the screening: trend template, RS rating 80 or more, within 25% of the 52-week high, price $10 or more, $10M average dollar volume. | members, with each row's fields |
| **Alpha** | each member and each holding | `a1`: when `breakout_signal` is on, an up insight for 5 days | live insights |
| **Portfolio** | each symbol with a live insight or a holding | `p1`: when not held, no order pending and not cooling down, a share count sized from account risk | a wish per symbol |
| *Allocation* | the wishes | ranks by RS rating; at most 6 names, 25% each | targets |
| **Risk** | each position open before this session | `r0` stop-out, `r1` initial stop, `r2` breakeven at 2R, `r3` sell a third at 3R, `r4` exit below the 50-day average | adjusted targets, and stored stops and cooldowns |
| **Execution** | each target that differs from holdings | `e1`: market on open | orders |

## 3. One stock, nine sessions

The account starts with $100,000. Costs are zero. The stock is AAA: RS rating 92, ATR 2.5% of the close, breakout flag on and above its 50-day average in every session. D0 is the session before the first decision.

| Session | Open | Close |
|---|---|---|
| D0 | 100 | 100 |
| D1 | 100 | 102 |
| D2 | 103 | 111 |
| D3 | 112 | 116 |
| D4 | 115 | 99 |
| D5 | 98 | 101 |
| D6 | 101 | 103 |
| D7 | 103 | 104 |
| D8 | 104 | 105 |

### D1: the entry

Decided on D0's close of $100.

| Slot | Receives | Decides | Hands on |
|---|---|---|---|
| Universe | the query's rows | `u1` includes AAA | AAA is a member |
| Alpha | members | `a1` matches: an up insight for 5 days, confidence 0.92 | a live insight on AAA |
| Portfolio | AAA, because it has a live insight | `p1` matches. Risk budget: 1% × $100,000 = $1,000. Risk per share: $100 × 2.5% × 2 = $5. Quantity: 1,000 ÷ 5 = 200. | wants 200 shares |
| Allocation | the wish | 200 × $100 = 20% of equity, under the 25% cap | target 200 shares |
| Risk | open positions | none yet | nothing |
| Execution | the AAA target | `e1` matches | buy 200 at the open; filled at $100 |

After D1: 200 shares, cash $80,000.

### D2 to D5: Risk manages the position

Alpha renews the insight every session. Portfolio rule `p1` no longer matches, because AAA is held, so Portfolio changes nothing. One Risk rule matches each session.

| Session | Decided on | Risk rule | Effect | Order and fill |
|---|---|---|---|---|
| D2 | close 102 | `r1`: no stop is set | stop stored at 95 = 100 − 5 | none |
| D3 | close 111 | `r2`: R = (111 − 100) ÷ 5 = 2.2 | stop moved to 100; once per position | none |
| D4 | close 116 | `r3`: R = 3.2 | sell floor(200 × 0.33) = 66 shares; once per position | sell 66 at the open, $115 |
| D5 | close 99 | `r0`: 99 is below the stop of 100 | sell the remaining 134; cooldown of 10 sessions stored | sell 134 at the open, $98 |

R is measured against the first stop set for the position (`pos.initial_stop`), so moving the stop to the entry price in D3 does not change it.

### D6 to D8: the cooldown

AAA's breakout flag is still on. Universe includes it, Alpha emits an insight, and Portfolio looks at AAA again. Rule `p1` does not match, because `sym.cooldown_active` is true. No order is placed.

### State after each session

| Session | Shares | Cash | Equity |
|---|---|---|---|
| D0 | 0 | $100,000 | $100,000 |
| D1 | 200 | $80,000 | $100,400 |
| D2 | 200 | $80,000 | $102,200 |
| D3 | 200 | $80,000 | $103,200 |
| D4 | 134 | $87,590 | $100,856 |
| D5 to D8 | 0 | $100,722 | $100,722 |

The trade gains $722: 66 shares sold $15 above the entry, and 134 sold $2 below it.

## 4. What connects the slots

Slots never call each other. They are connected in two ways.

**Within a session, each slot hands a result to the next:**

- **Universe to Alpha:** the member list and each row's fields. Alpha also runs for holdings, so a held name that left the Universe still gets a row, with `row.in_universe` false.
- **Alpha to Portfolio:** live insights. An insight does two things. It decides which symbols Portfolio looks at, and it fills the `cand.*` fields (`direction`, `period_days`, `confidence`, `weight`) that Portfolio rules can read.
- **Portfolio to Risk:** targets, after the allocation step has ranked and capped Portfolio's wishes. Risk can cut a target. Its exits override Portfolio.
- **Risk to Execution:** the adjusted targets. Execution runs only where a target differs from holdings and no order is pending. A target that no Execution rule matches stops the run.

**Across sessions, slots read state that earlier sessions wrote** ([ADR 0012](../../adr/0012-strategy-state.md)):

- LEAN is the authority for cash, positions and order status. They are read as `acct.*`, `pos.*` and `order.*`.
- The runtime keeps what LEAN does not: the entry price and session, the stops, which once-per-position rules have fired, and cooldowns.
- Only two actions write that state from a rule, and both are Risk actions: `set_stop` and `cooldown`.

In this example:

| Written | By | Read later by |
|---|---|---|
| the entry price, 100 | the D1 fill | `r1`, to place the stop; `r2`, to move it; `pos.r` |
| the stop, 95 then 100 | `r1` in D2, `r2` in D3 | `r0` in every later session |
| the once-per-position markers | `r2` and `r3` | the runtime, which skips those rules for the rest of the position |
| the cooldown | `r0` in D5 | `p1` from D6 on, through `sym.cooldown_active` |

## 5. What this example teaches

- **An optional field does nothing unless a later rule reads it.** `a1` gives the insight a confidence of 0.92. No Portfolio rule reads `cand.confidence`, and the allocation step can't rank by it. Here the insight only puts AAA in front of Portfolio.
- **A cooldown blocks nothing by itself.** It is a stored note. Without the `sym.cooldown_active` check in `p1`, the strategy would buy AAA back in D6.
- **The stop is not a resting order.** It is checked against the previous close and acted on at the next open. The stop was $100 and the fill was $98.
- **Risk acts a session late.** The position bought in D1 gets its stop in D2, because Risk runs only for positions that were open before the session.
- **Rule order matters in Risk.** Priorities put the stop-out (`r0`, 40) ahead of the initial stop (`r1`, 30), breakeven (`r2`, 20) and the partial exit (`r3`, 10).

## 6. Checks

The runtime test asserts, for D1 to D8:

- the D1 order is for 200 shares;
- the matched Risk rules are `r1` in D2, `r2` in D3, `r3` in D4 and `r0` in D5, and no others;
- the D4 order sells 66 shares and the D5 order sells 134;
- no order follows in D6 to D8, and no Portfolio rule matches in those sessions;
- the shares held after every session equal the table in section 3;
- with orders filled at the session's open, the account ends with $100,722 in cash and equity;
- the insight carries a confidence of 0.92.

The cash and equity of the sessions in between follow from those fills and the closes.
