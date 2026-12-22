# 0138. The market stage is Weinstein's stage: weekly, from the 30-week average and its slope

- **Status:** Proposed. Rules 4 to 6 wait for the owner's yes (see "For the owner")
- **Date:** 2026-12-22
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) (stage rows and section 6). Uses [0003](0003-three-valued-logic.md), [0060](0060-folds-and-confirmed-facts.md) and [0096](0096-decide-and-trade-at-the-close.md) rule 3 unchanged; amends [0059](0059-technical-fact-tables.md) rule 4's source for stage counts, and the `stage_code` line of technical-facts section 6
- **Need:** owner request, 2026-12-22, [#1382](https://github.com/SigmaRail/sigmarail/issues/1382): "the market stage a rule reads should be Weinstein's stage: weekly, from the 30-week average and its slope"
- **Cost:** no new table. One full rebuild of the seven tables in rule 7 (about 43 GiB stored, 27 of it `screener_price_tech_daily`); one more join in that table's transform. Populate time isn't measured. Column changes: `stage_quality` becomes nullable in `stage_analysis` and `screener_stage_weekly_daily`, and the fold's state column is reshaped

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

   So a flat average is Stage 3 after an advance and Stage 1 after a decline, and Stage 4 always starts with a falling average. A dip below a rising average stays Stage 2. The average is unknown under 30 stored weeks and the slope under 38. The transform must count the weeks itself, because the stored `sma30w` averages whatever weeks exist. The stage is unknown while either is unknown, and until the first Stage 2 or 4. The 30-week average, its direction, the price's side of it and the four-stage cycle are Weinstein's. The 8 weeks, the 1%, the simple average and leaving out his volume and breakout tests are our choices; the served text says so.
3. **As of the data date.** A data date reads the latest week whose Friday is on or before it, as `stage_analysis` joins today. A week still trading is never read. When Friday is a holiday, the week is first read on the next session: late, never early.
4. **`stage_code` is redefined in place** in `weekly_metrics_derived`, `stage_analysis` and `screener_price_tech_daily`, and keeps its values 1A to 4B. The digit is the stage. The letter is only its age, for all four stages: A for its first 10 completed weeks, B after. `stage_primary` and `is_stage_2_advancing` follow the digit. `daily_metrics_derived.stage_code` keeps the daily reading and its name; its text says it is a daily position code, and no other table reads it.
5. **`stage_duration` counts completed weeks in the stage**, across the letter. The deprecated `days_in_stage` and `days_in_substage` still copy it, and their text says weeks in the stage. `stage_transition` keeps its test, so NEW means the first completed week of a stage and a change of letter is CONTINUING.
6. **Scores.** `stage_quality` is unknown when the stage is, not 50, so `weinstein_score` is too. 3B scores as 3A (40) and 4B as 4A (20), not 50. The other scores stand.
7. **One computation, one as-of rule.** `weekly_metrics_derived` computes the stage, replacing its fold. Its state holds the stage number and the week count; a ticker with no stored state is folded from its first week, and a test proves seeded equals full (0060 rule 1). `stage_analysis` applies rule 3 and takes every stage value from it. `screener_price_tech_daily` reads `stage_analysis` on (ticker, date). Rebuild in this order: `weekly_metrics_derived` from the full-history start (its stored fold state is incompatible), `stage_analysis`, `screener_ratings`, `regime_signals_canonical`, `screener_price_tech_daily`, `screener_ratings_daily`, `screener_stage_weekly_daily`.

## For the owner

The request covers the stage itself (rules 1 to 3, the digit in rule 4). The staging rebuild is [approved](https://github.com/SigmaRail/sigmarail/issues/1382#issuecomment-7966302823). The request doesn't clearly cover three redefinitions (0066):
- **The letter** (rule 4). If no: codes become 1 to 4, and documents that test "2A or 2B" must be edited.
- **`stage_duration` in weeks**, with its copies and `stage_transition` (rule 5). If no: it counts daily sessions in the stage, from the day the stage was first readable.
- **Scores** (rule 6). If no: a Stage 4 older than 10 weeks scores 50, above a new one at 20.

## Why

- **Measured** on all tickers, weeks from 2022 (read-only, staging, 2026-12-22): this rule changes stage 2.6 times per ticker-year, against 7.0 for today's weekly fold. A 1-week slope with no band gives 4.5, and 4 weeks with 0.5% gives 3.6. One new stage in five still lasts two weeks or less.
- **8 weeks and 1%** is about 6.5% a year, below an ordinary index advance, so a steady advance reads rising. A 2% band is steadier (one in eight short) but calls a 12% a year advance flat. SPY and SPYM read Stage 3 on 2026-12-18 at every 8-week band tried from 1% to 3%; with a narrower band, or 10 weeks and 1%, they read 2. SPY read 3 from 2022-02-21, 4 from 2022-05-16, 1 from 2023-01-09 and 2 from 2023-05-01 (weeks by their Monday).
- **Ending Stage 2 on any close below the average** was rejected: 5.2 changes a year, and it isn't a flattening average. The cost is that 42% of Stage 2 tickers in the latest week closed below their average; a rule that wants both adds its own price condition.
- **A new field beside the daily `stage_code`** was rejected: rules would keep reading a stage that isn't Weinstein's, which is what the owner asked to fix. A band scaled by ATR suits volatile stocks better but is harder to read; it is the main alternative if 1% proves too tight for them.

## Consequences

- Saved documents and their hashes don't change; their results do. Stored screen results and captures made before the rebuild keep the old values, so runs on either side aren't comparable. One saved strategy revision tests `stage_code` (2A, 2B, 3A). Built-in screens that test "2A or 2B" or `is_stage_2_advancing` still mean Stage 2; no built-in or saved document filters on `stage_duration`.
- Shares of all tickers in Stages 1/2/3/4 go from 2/16/4/78% to about 5/20/17/44%, with 14% unknown.
- `weinstein_score`, the scores built on it, `allocation_fraction` and `s_stage_self` change value with the stage. The allocation numbers written in `stage_analysis` stay as they are, including 0 for an unknown stage; the zeros in `days_in_*` for an unknown stage are [#1050](https://github.com/SigmaRail/sigmarail/issues/1050)'s.
- Stage counts (0059 rule 4), when built, read `stage_analysis.stage_code`.
- The rebuild needs [#1313](https://github.com/SigmaRail/sigmarail/issues/1313)'s ticker scope, which is in the code ([#1314](https://github.com/SigmaRail/sigmarail/pull/1314)).
