# 0121. Measure where the regime loses return, then test leaning in and early re-entry before changing 0118

- **Status:** Proposed
- **Date:** 2026-12-15
- **Context doc:** [0118](https://github.com/SigmaRail/sigmarail/pull/1200) (draft, the regime this record would extend); [0112](0112-rally-attempt-and-follow-through.md) (stored follow-through day); [0059](0059-technical-fact-tables.md) (where any new market fact would be stored).
- **Need:** owner request, 2026-12-14: "I'm trying to understand why it is that we can't improve our performance based on the use of a regime", how traders and systems "increase growth in the times that the market's really optimal for it and then just be out of the market in the times that it's ideal to be out of", and to "re-enter the market at the bottom of a correction better ... I don't want to have to wait all the way through the return over the 200 day."
- **Cost:** none until a candidate passes. The test reads stored prices, VIX and `broad_market_breadth`, which stores `advancers`, `decliners`, `up_volume`, `down_volume`, `new_highs_52w` and `new_lows_52w`, and `net_advances` under accepted 0130. It runs after that table's rebuild (0130, 0135). A passing candidate's inputs become stored facts by their own record.

## Review, 2026-12-20

The review recommends closing this as a design record: it decides no contract. Its text stays on issue [#1241](https://github.com/SigmaRail/sigmarail/issues/1241) as the pre-registration, and the tests run after the breadth rebuild. Open owner question: close this record and keep its text on #1241 as the pre-registration?

- **The freeze is removed.** Rule 1 held 0118 until these tests ran, and 0129 waits on 0118: a chain of three. 0118 now moves on its own conditions.
- **Many trials.** Eleven early re-entry candidates, each with a grid, plus nine lean-in cells and two fixed levels, on one sample. Rule 6 says one pass alone is weak evidence; no correction for the number of trials is set. A pass is a reason for an out-of-sample test, not for a change to 0118.
- **Lean-in is research only.** No accepted record lets a strategy hold more than 100% (0011: no borrow or margin rules), so rule 3's result cannot be written in a strategy today.

## Decision

1. **This is research on existing data: no code, table or strategy changes, and no hold on 0118.** The first draft froze 0118 until these tests ran; the review of 2026-12-20 removed that. A candidate that passes amends 0118 by its own record.
2. **Measure the return gap first (descriptive).** On the 0118 rule held as SPY in/out (out when off, back in only when on and the vol block is clear), split every out-spell at SPY's lowest close inside it and report, as summed log return of SPY minus cash: exit to low (protection earned), low to re-entry (climb missed), whipsaw spells (re-entry price above exit price), costs, and cash. Also report how much of the gap to SPY comes from never holding more than 100%.
3. **Lean-in test (research only, not expressible in a strategy today).** It tests 1.25 to 2 times exposure. No accepted record lets a strategy hold more than 100%: version 1 has no borrow or margin rules (0011). A pass here is a finding, and holding more than 100% would need its own record and the owner's yes. Exposure above 100% only inside the 0118 regime, sized by volatility (Moreira and Muir 2017): exposure = 0 when 0118 is off, else min(cap, target / rv20), rv20 the annualized 20-session realized vol, resized at each Friday close. Primary target 16%, cap 1.5. The levered part pays cash + 1.0%/yr. Grid: target {12, 16, 20}% x cap {1.25, 1.5, 2.0}, plus a fixed 1.25x and 1.5x whenever 0118 is on.
4. **Early re-entry test.** Each candidate is a latch OR'd with 0118: gate = 0118 or EARLY. EARLY turns on at a signal while 0118 is off. It turns off when 0118 turns on (hand-off) or on failure, a close of the signalling index below the correction low in force at the signal (lowest close since 0118 was last on). Signals while 0118 is on are ignored. Candidates, primary rule first, grid in brackets:

| # | Candidate | Primary rule | Grid | Source |
|---|---|---|---|---|
| 1 | Follow-through day | accepted 0112's definition, unchanged: on SPY (0112 rule 1), the first session of a rally attempt, on day 4 or later, whose close is at least 1.7% above the prior close on `volume` above the prior session's (0112 rule 2). Read as `spy_follow_through_day` once #1114 builds it | none inside the pass rule: 0112 fixes the index, the day and the threshold. The first draft's ^GSPC or ^IXIC, 1.0% and 1.25% variants are exploratory only | IBD (Gessel, Nielsen); Hanna, Quantifiable Edges 2008: ~55% success since 1971 |
| 2 | Zweig breadth thrust | 10-day EMA of adv/(adv+dec) from < 0.40 to > 0.615 within 10 sessions | low {0.38, 0.40, 0.42} x high {0.60, 0.615, 0.63} | Zweig, *Winning on Wall Street* (1986) |
| 3 | Whaley thrusts | any of: 5-day adv share > 73.66%, 5-day up-volume share > 77.88%, ^GSPC 5-day gain > 10.05% | each alone; all at 0.95x and 1.05x | Whaley, 2010 Dow Award paper. **The three thresholds come from third-party code, not from the paper,** and are unchecked against it |
| 4 | Deemer breakaway momentum | 10-day sum adv / 10-day sum dec >= 1.97 | {1.75, 1.97, 2.2} | Deemer, *Deemer on Technical Analysis* (2012) |
| 5 | Desmond 90% days | a 90% up-volume day, or two consecutive 80% days | also require a 90% down day in the prior 60 sessions; 85/75% | Desmond, 2002 Dow Award paper |
| 6 | Breadth50 oversold thrust | breadth50 > 0.50 with its 20-session min < 0.20 | low {0.15, 0.20, 0.25} x high {0.40, 0.50, 0.60} | practitioner heuristics (SentimenTrader 2020) |
| 7 | VIX spike reversal | 20-session max VIX >= 30 and VIX <= 0.75 x that max | peak {25, 30, 35} x drop {20, 25, 35}% | Connors and Alvarez (2008) style; no equity re-entry test found |
| 8 | Distribution reset | own ^GSPC count (down >= 0.2% on higher volume; drops after 25 sessions or a 5% rise) falls to <= 2 | {<= 1, <= 2, <= 3} | IBD (Saito-Chung 2010) |
| 9 | Fast MA reclaim | SPY close > 50d SMA for 3 sessions | MA {21d EMA, 50d SMA} x days {1, 3, 5} | Zakamulin (2017): faster MAs trade lag for whipsaw |
| 10 | Fast momentum (rebound state) | SPY 42-session return > 0 | lookback {21, 42, 63} | Goulding, Harvey and Mazzoleni, *Breaking Bad Trends* (FAJ 2023): 2m+12m state blend Sharpe 0.80 vs 0.64 for 12m |
| 11 | New highs vs new lows | 10-session mean of 252-session new highs > that of new lows (own count; `pct_near_52w_high` is broken from 2022-06-30) | smoothing {5, 10, 20} | practitioner |

   VIX term structure (VIX/VIX3M back below 1) is not tested: VIX3M is not stored.
5. **Test method,** fixed before results (the research notes hold the same text as a pre-registration). Inputs known at close t earn close t to t+1; 10 bp per unit change; cash = BIL from 2007-05-30, 0 before. Main window 2003-01-02 to 2026-12-10; pre-sample 1999-06 to 2002-12; subperiods 2003-07, 2008-12, 2013-19, 2020-26. Each candidate runs on the swing-trader proxy used for 0118 (buy SPY at the close, exit at +8/10/15% or -7%, re-enter only while the gate allows) and on SPY in/out with exposure = gate. Reported: CAGR, max drawdown, Calmar, exposure, trades and gate switches a year, latches started and the share that failed, and for every 8% zigzag correction low where 0118 was off: sessions from the low to re-entry and SPY's gain from the low by then.
6. **Pass rules.**
   - Lean-in passes if, after costs and financing, CAGR beats SPY's, max drawdown is at most 60% of SPY's, CAGR beats SPY in 3 of 4 subperiods, and 6 of 9 grid cells pass.
   - An early re-entry candidate passes if, on the proxy at +10%: its median re-entry lag is at least 10 sessions shorter than 0118's; max drawdown is no more than 2 points worse; CAGR is at least 0118's; the 1999-2002 drawdown is no more than 3 points worse; two thirds of its grid cells keep the drawdown and CAGR conditions; and they still hold with every signal one session late.
   - Eleven candidates are tested, each with a grid, so one pass alone is weak evidence (see Review). Anything outside this list is exploratory. Candidate 1 has no grid, so the two-thirds grid condition does not apply to it.

## Why

Parts 3 to 10 of the regime review (2003-2026, after costs) found that no regime variant beat SPY's 11.0% CAGR. The 0118 rule roughly halves drawdown on the swing proxy (about -23% vs -53%) at about the same return, and it does so by staying out during declines, not by warning before them (its vol block was on before 2 of 13 8% pullbacks). Gates added on top (near 52-week highs, breakout success rate) did not help. The likely reasons, which decision 2 measures rather than assumes:

- **Late re-entry.** SPY > 200d and breadth > 50% turn on well after a low, so the first part of each climb is missed. The literature agrees: slow trend rules lag at V-shaped turns (Hurst, Ooi and Pedersen 2017; Daniel and Moskowitz 2016), and state-dependent fast/slow blends re-enter sooner with better risk-adjusted results (Goulding, Harvey and Mazzoleni 2023).
- **No lean-in.** A rule capped at 100% that sits out part of the time cannot out-earn the index unless it adds exposure when conditions are best. Volatility-managed exposure is the standard way to do that (Moreira and Muir 2017), and it sizes down in volatile rebounds, which pulls against early re-entry; testing both shows whether they conflict.
- **Whipsaw.** Every faster signal trades lag for false starts (Zakamulin 2017), so each candidate carries a failure rule and is judged on drawdown, not only on lag.

Testing a fixed, sourced list with pass rules set in advance avoids picking the best of many tries, the failure that made Part 7's walk-forward recipe look better than it is.

## Consequences

- Work is tracked in [#1241](https://github.com/SigmaRail/sigmarail/issues/1241). Results go to that issue and this PR. 0118 (#1200) is not held by this record.
- A candidate that passes gets its own record to store its inputs as facts (0059) and an amendment to 0118 for the gate. The follow-through day is decided (0112, accepted, not built: #1114). Advances and declines are stored: `broad_market_breadth` holds `advancers` and `decliners`, and accepted 0130 adds `net_advances` and the McClellan series. The first draft said they were not stored. `up_volume`, `down_volume`, `new_highs_52w` and `new_lows_52w` are columns of the same table; whether their values are right is checked on the rebuilt table before a candidate reads them, and `pct_near_52w_high`/`_low` need a fix before any rule reads them.
- If nothing passes, the owner's goal of beating SPY is met only through lean-in, or is out of reach for an SPY-level gate, and 0118 stays a drawdown control.
- Open data questions: duplicate rows in `daily_prices` (constituent counts per date read above the table's ~977 average), and survivorship of the constituent list.
