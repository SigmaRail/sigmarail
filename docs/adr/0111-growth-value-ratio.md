# 0111. Two fixed growth/value ETF ratios and their 10-week band are stored market facts

- **Status:** Accepted (2026-12-13, owner's yes on [#1119](https://github.com/SigmaRail/sigmarail/pull/1119); build later)
- **Date:** 2026-12-13
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields". Applies [0059](0059-technical-fact-tables.md) rules 2 and 3; uses the completed-week rule of [0022](0022-structure-bands-and-extension.md) and [0060](0060-folds-and-confirmed-facts.md) rule 5 as refined by [0096](0096-decide-and-trade-at-the-close.md) rule 3; keeps [0023](0023-breadth-by-universe.md) rule 3.
- **Need:** [#1113](https://github.com/SigmaRail/sigmarail/issues/1113): growth-versus-value leadership is read from a growth ETF over its value twin against the ratio's 10-week range, and a ticker's row can't read another ticker's close. The owner accepted it on #1119 (2026-12-13) to build later.
- **Cost:** six columns in `market_context_daily` (one row per session). Its transform declares four more benchmarks, so a restatement of any of them refreshes every date, and its `"lookback"` grows from 56 days to at least 77 so an incremental refresh sees 10 completed weeks.

## Decision

1. **Fixed pairs.** IWF ÷ IWD and VUG ÷ VTV, as named columns. A pair a strategy declares is not offered: it would need a per-strategy table or a join at run time, like 0055's deferred `screens` block.
2. **Fields,** per session D:

   | Field | Definition |
   |---|---|
   | `iwf_iwd_ratio`, `vug_vtv_ratio` | growth `closeadj` ÷ value `closeadj` on D |
   | `iwf_iwd_high_10w`, `vug_vtv_high_10w` | highest daily ratio over the sessions of the 10 most recent weeks completed through D |
   | `iwf_iwd_low_10w`, `vug_vtv_low_10w` | lowest daily ratio over the same sessions |

   Weeks are `weekly_metrics` weeks. A week counts once its last session is on or before D, so a Friday's row includes its own week (0096 rule 3), and the band changes once a week.
3. **Basis: total return** (`closeadj`). The value ETF pays more in dividends, and a price-only ratio would jump up on each ex-dividend date.
4. **Unknown.** The ratio is unknown when either ETF has no known `closeadj` on D; an earlier close is not carried forward. The band is unknown until 10 completed weeks exist, or when any ratio in them is unknown.
5. **Table: `market_context_daily`.** These are date-grain facts about two pairs, so they don't belong in the benchmark class's `tech_relative_daily` (0059 rule 3, deferred by 0064). That table is keyed by ticker and measured against SPY. The transform adds IWF, IWD, VUG and VTV to its `"benchmarks"` and reads `daily_metrics` as it does for `^VIX`.
6. **Stretch and zone are recipes** over the same row, and nothing more is stored:
   - stretch in % beyond the band: `max(0, ratio ÷ high − 1) + min(0, ratio ÷ low − 1)`;
   - stretch in band widths: `(ratio − high) ÷ (high − low)` above the band, `(ratio − low) ÷ (high − low)` below it;
   - a leadership zone or state is the author's thresholds over these (0023 rule 3). One that needs memory waits for a stateful capability.

## Why

The ratio reads another ticker's row and the band reads completed weeks, so 0059 rule 2 stores both. The stretch is plain arithmetic on the same row, so storing it would add columns 0059 rule 1 says to leave as recipes. The daily ratio's high and low over completed weeks are used because the data has no intraday ratio. A weekly bar's own high and low of each ETF would not give the high of their ratio.

## Consequences

- Universe queries read these as `market_context_daily` columns on every ticker's row. Reading them in `mkt` rules needs its own record (0033 consequence).
- Live `at_close` follows 0098: a field the 15:45 stand-in row can't compute is refused at deploy.
- A focused test checks the ratio and band on a synthetic pair: a holiday-short week, a week still in progress, a missing close and a Friday under `at_close`.
- An implementation issue for the six columns follows acceptance.
