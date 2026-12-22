# 0138. The market stage is Weinstein's stage: weekly, from the 30-week average and its slope

- **Status:** Proposed. Rules 4 to 6 wait for the owner's yes (see "For the owner")
- **Date:** 2026-12-22
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) (stage rows and section 6). Uses [0003](0003-three-valued-logic.md), [0060](0060-folds-and-confirmed-facts.md) and [0096](0096-decide-and-trade-at-the-close.md) rule 3 unchanged; amends [0059](0059-technical-fact-tables.md) rule 4's source for stage counts, and the `stage_code` line of technical-facts section 6
- **Need:** owner request, 2026-12-22, [#1382](https://github.com/SigmaRail/sigmarail/issues/1382): "the market stage a rule reads should be Weinstein's stage: weekly, from the 30-week average and its slope"
- **Cost:** no new table. One full rebuild of the seven tables in rule 7 (about 43 GiB stored, 27 of it `screener_price_tech_daily`); one more join in that table's transform. Populate time isn't measured. Column changes: `stage_quality` and `allocation_fraction` become nullable in `stage_analysis` and `screener_stage_weekly_daily`, as do `smoothed_allocation`, `s_stage_self`, `days_in_stage` and `days_in_substage`, and the fold's state column is reshaped

## Decision

1. **Inputs, on completed weeks only.** The weekly split-adjusted close, its 30-week simple average, and the **slope**: that average divided by itself 8 weeks earlier, minus 1. Above +1% is rising, below −1% is falling, and anything between, edges included, is flat.
2. **Four stages, with memory of the last one.**

   | This week | Stage |
   |---|---|
   | Rising, close above the average | 2 |
   | Falling, close at or below the average | 4 |
   | Otherwise, last week was 2 and the average is no longer rising | 3 |
   | Otherwise, last week was 4 and the average is no longer falling | 1 |
   | Otherwise | last week's stage |

   So a flat average is Stage 3 after an advance and Stage 1 after a decline, and Stage 4 always starts with a falling average. A dip below a rising average stays Stage 2. Weeks count the ticker's stored weekly rows, as `sma30w` does, not calendar weeks: a week with no trades has no row and is not an unknown week. The average is unknown under 30 rows, or when one of the 30 has no close, and the slope unless this row and the one 8 rows earlier both have an average. The transform must count the rows itself, because the stored `sma30w` averages whatever rows exist. The stage is unknown while either is unknown. **An unknown week resets it:** the earlier stage isn't carried over, and the stage stays unknown until the next week that reads 2 or 4 by the first two rows, as for a new listing. The 30-week average, its direction, the price's side of it and the four-stage cycle are Weinstein's. The 8 weeks, the 1%, the simple average and leaving out his volume and breakout tests are our choices; the served text says so.
3. **As of the data date.** A data date reads the latest week whose Friday is on or before it, as `stage_analysis` joins today. A week still trading is never read, and has no row at all: `weekly_metrics` writes a week only once a session on or after its Friday is loaded, and `weekly_metrics_derived` reads only those rows. So there is no provisional stage, and this doesn't change. When Friday is a holiday, the week is first read on the next session: late, never early.
4. **`stage_code` is redefined in place** in `weekly_metrics_derived`, `stage_analysis` and `screener_price_tech_daily`, and keeps its eight values, 1A to 4B. The digit is the stage. The letter is how far along the stage is, read from evidence and not from age. Every stage starts at A and moves to B on the first week that shows this:

   | Code | Moves to B when | Goes back to A when |
   |---|---|---|
   | 2B | the average rises at less than half its fastest slope in this stage | the slope sets a new high for the stage |
   | 4B | the average falls at less than half its steepest slope in this stage | the slope sets a new low for the stage |
   | 1B | from the 5th week: the close is above the average and in the top third of the range of weekly closes since the stage began | never within the stage |
   | 3B | from the 5th week: the close is at or below the average and in the bottom third of that range | never within the stage |

   The range includes this week, and its third includes the edge; a range of zero stays A. Between the two tests the letter holds. `stage_primary` and `is_stage_2_advancing` follow the digit. `daily_metrics_derived.stage_code` keeps the daily reading and its name; its text says it is a daily position code, and no other table reads it.
   **Weinstein's, in words:** 1B is late in the base, 2A the early advance, 2B an advance getting old, 3B a top more and more evident, 4A the start of the decline, 4B late in it and too early to buy. This comes from his newsletter's scale as others reproduce it; his book wasn't read, and no numeric test of his was found. **Ours:** the slope tests, the half, the thirds, the 5th week and the way back to A. His scale also has a plain middle number and a 4B-, which these codes leave out. The served text says all of this.
5. **`stage_duration` counts completed weeks in the whole stage**, across the letter. It is unknown until the ticker's history shows a stage begin: when the first week with an average and a slope, or the first after a gap in them, is already 2 or 4, nobody knows how old that stage is. When other weeks with both came first, the week that turns 2 or 4 is week 1 of both the stage and the code. The letter in a stage of unknown age compares with the slopes seen so far. `days_in_stage` copies `stage_duration`. `days_in_substage` holds the weeks in the current code, from the fold's state, unknown until the stage's start or a change of letter has been seen; no new field is added for it. Both are deprecated and their text says weeks. `stage_transition` keeps its test: NEW is the first completed week of a stage, an unknown duration is always UNKNOWN, and every other week is CONTINUING, a change of letter included.
6. **Scores.** `stage_quality` is unknown when the stage is, not 50, so `weinstein_score` is too. 3B scores as 3A (40) and 4B as 4A (20), not 50: a more evident top, or a decline too early to buy, can't score above the A before it. The other scores stand with the letters' new meaning: 1A 50, 1B 70, 2A 80 (90 on high volume), 2B 60. Allocation reads the digit only, so the letters don't change it. `allocation_fraction` is unknown for an unknown stage, not 0 (0003); `smoothed_allocation` is unknown when any of its five sessions is, and `s_stage_self` follows it.
7. **One computation, one as-of rule.** `weekly_metrics_derived` computes the stage, replacing its fold. Its state holds the stage number, the letter, the weeks in the stage and in the code (0 in the state while unknown, stored as unknown in the fields), the stage's steepest slope and its highest and lowest close, and a chunk seeds from the last stored week, known or not; a ticker with no stored state is folded from its first week. Tests hold it to a plain Python reference, across a chunk boundary, a split restatement and a seeded resume (0060 rules 1 and 6). `stage_analysis` applies rule 3 and takes every stage value from it. `screener_price_tech_daily` reads `stage_analysis` on (ticker, date). Rebuild in this order: `weekly_metrics_derived` from the full-history start (its stored fold state is incompatible), `stage_analysis`, `screener_ratings`, `regime_signals_canonical`, `screener_price_tech_daily`, `screener_ratings_daily`, `screener_stage_weekly_daily`.

## For the owner

The request covers the stage itself (rules 1 to 3, the digit in rule 4). The staging rebuild is [approved](https://github.com/SigmaRail/sigmarail/issues/1382#issuecomment-7966302823). On 2026-12-22 the owner turned down a letter that only shows age: "I would prefer to retain the sub-stages in the stage letter combo, and the duration should be different" (relayed by the Lead; the link to it is still to be added). Three redefinitions still need a yes (0066):
- **The letter** (rule 4): eight codes, with B earned by evidence. If no, this record goes back for another letter rule.
  - **A contract change if chosen instead:** the plain middle numbers (1, 2, 3, 4) or 4B-. They are new values. A screen testing "2A or 2B" would miss a plain 2, and the Watchlists stage cell would show a dash. Not recommended (see Why).
- **`stage_duration` as weeks in the whole stage** (rule 5), with `days_in_substage` as weeks in the code. Today both count the detailed code, in sessions. If no: `stage_duration` counts weeks in the current code. Either way `days_in_stage` and `days_in_substage` read unknown instead of 0.
- **Scores and allocation** (rule 6). If no: 3B scores 50, above 3A at 40, 4B scores 50, above 4A at 20, and about 14% of tickers show a score of 50 and an allocation of 0 for a stage nobody knows.

## Why

- **Measured** on all tickers, weeks from 2022 (read-only, staging, 2026-12-22): this rule changes stage 2.6 times per ticker-year, against 7.0 for today's weekly fold. A 1-week slope with no band gives 4.5, and 4 weeks with 0.5% gives 3.6. One new stage in five still lasts two weeks or less.
- **The letter, measured the same way** (changes of code per ticker-year; codes lasting two weeks or less; SPY on 2026-12-18):

  | Letter rule | Changes | Short | SPY |
  |---|---|---|---|
  | Age: B after 10 weeks (turned down) | 3.8 | 16% | 3A |
  | **Rule 4** | 4.1 | 22% | 3A |
  | Rule 4, no way back to A | 3.9 | 23% | 3A |
  | Rule 4, tested afresh each week | 5.1 | 29% | 3A |
  | 1B and 3B by the price's side of the average alone | 3.7 | 25% | 3B |
  | Rule 4 plus the plain middle number, no way back | 5.3 | 24% | 3A |

  With no way back, SPY read 2B from 2023-11-06 to 2025-04-07, although its average set a new fastest slope in March 2024; rule 4 returns it to 2A there. Going back to A is rare, once in ten ticker-years. The side of the average alone leaves 1A and 3A almost empty (1% of weeks each). The middle number adds changes and splits 2A and 4A mostly by age. In a similar test, 4B- lasted a median of 2 weeks. A rule can already ask for a close above the 10-week average.
- **The duration:** the weeks in the stage and in the code differ in 33% of ticker-weeks, by a median of 26 weeks. The median reading is 17 weeks in the stage and 10 in the code. The letter now says how far along the stage is, so its whole age is the new information. Counting the whole stage is also the commoner convention; no standard of Weinstein's was found. The stage's start isn't in the history for at most 8% of ticker-weeks with a known stage.
- **8 weeks and 1%** is about 6.5% a year, below an ordinary index advance, so a steady advance reads rising. A 2% band is steadier (one in eight short) but calls a 12% a year advance flat. SPY and SPYM read Stage 3 on 2026-12-18 at every 8-week band tried from 1% to 3%; with a narrower band, or 10 weeks and 1%, they read 2. SPY read 3 from 2022-02-21, 4 from 2022-05-16, 1 from 2023-01-09 and 2 from 2023-05-01 (weeks by their Monday).
- **Ending Stage 2 on any close below the average** was rejected: 5.2 changes a year, and it isn't a flattening average. The cost is that 42% of Stage 2 tickers in the latest week closed below their average; a rule that wants both adds its own price condition.
- **A new field beside the daily `stage_code`** was rejected: rules would keep reading a stage that isn't Weinstein's, which is what the owner asked to fix. A band scaled by ATR suits volatile stocks better but is harder to read; it is the main alternative if 1% proves too tight for them.

## Consequences

- Saved documents and their hashes don't change; their results do. Stored screen results and captures made before the rebuild keep the old values, so runs on either side aren't comparable. One saved strategy revision tests `stage_code` (2A, 2B, 3A). Built-in screens that test "2A or 2B" or `is_stage_2_advancing` still mean Stage 2; no built-in or saved document filters on `stage_duration`.
- Shares of all tickers in Stages 1/2/3/4 go from 2/16/4/78% to about 5/20/17/44%, with 14% unknown. In the latest week the codes 1A to 4B hold 3.3, 1.4, 11.9, 8.2, 13.9, 2.8, 36.9 and 7.4%.
- `weinstein_score`, the scores built on it, `allocation_fraction` and `s_stage_self` change value with the stage. The allocation numbers for a known stage stay as they are; `days_in_*` read unknown instead of 0 here, which settles [#1050](https://github.com/SigmaRail/sigmarail/issues/1050) for these two fields.
- Stage counts (0059 rule 4), when built, read `stage_analysis.stage_code`. `broad_market_breadth` runs before `stage_analysis` today (54, 64), so that build must reorder them.
- The rebuild needs [#1313](https://github.com/SigmaRail/sigmarail/issues/1313)'s ticker scope, which is in the code ([#1314](https://github.com/SigmaRail/sigmarail/pull/1314)).
