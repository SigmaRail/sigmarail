# 0052. Each stored screen has a daily rollup of components, and the screen is an equal-weight index

- **Status:** Proposed
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.3 Metrics and §4.8 Recipes](../architecture/strategy-expression-architecture.md#43-metrics). Builds on 0002, 0003, 0016, 0023, 0042, 0047 and 0051. Issue #257.

## Decision

1. **Components per screen and session.** `screen_metrics_daily (screen_hash, date, …)` is computed in one scan of `screen_membership` (0051) joined to the screener row of the same date.

   | Component | Definition |
   |---|---|
   | `members`, `entries`, `exits` | members on D; members on D that were not members on the prior session; members on the prior session that are not members on D |
   | `ew_return` | mean total return (`closeadj` ratio), from the prior session to D, over the prior session's members that have a bar on D |
   | `ew_unpriced` | prior-session members with no bar on D, which `ew_return` leaves out |
   | `rs_rating_p10` … `_p90`, `rs_rating_known` | quantiles 0.1, 0.25, 0.5, 0.75 and 0.9 of members' `rs_rating`, and how many members have a known value |
   | `fwd_ret_5d_mean`, `fwd_ret_21d_mean` | mean of members' `screener_forward_returns_daily` values on D |
   | `classification_pit_members` | members whose row has `classification_pit` true (0047) |

2. **By sector.** `screen_metrics_sector_daily (screen_hash, date, sector, members, entries, exits)`. `sector` is the row's point-in-time value (0047). Blank sectors are grouped by `security_type`, as 0016 rule 5 describes.
3. **Recipes, not components:** the index level is the running product of `1 + ew_return`. Retention is `members − entries`. A screen compared with SPY, with another screen or with `regime_signals_canonical` (#254) is a join on `date`. These are views or Studio calculations, as 0023 rule 3 treats breadth states.
4. **Any other aggregate** is a query over `screen_membership` joined to the screener and grouped by date or by bucket (0053). It is computed on demand, not stored.
5. **Not readable by rules.** These tables are not in the query catalog. `fwd_ret_*` look ahead and are for evaluation only. Letting a strategy read a screen's metrics would need its own record.
6. **Refresh.** These are date-scoped (0032). They are rebuilt for every date where the screen's membership or its members' rows change, and appended nightly after membership.

## Why

The owner wants metrics over the sets of stocks that screens define, correct at every session. Studio's charts, screen-versus-screen comparisons and research all need the same few counts, distributions and returns. Storing them once per screen makes a 29-year chart a range read instead of 7,300 query runs. Keeping the stored set small, and computing the rest on demand from membership, follows 0002 without guessing which aggregates authors will want. The equal-weight return uses the prior session's members, so it never holds a stock before the screen selected it. Members that lose their bar are counted, not silently dropped (0042).

## Consequences

- The warehouse gains two tables and a transform after the membership step. The backend's Universe history endpoints read them.
- Sector shares before 0047's deployment use rows with `classification_pit` false. Charts can show `classification_pit_members ÷ members`.
- Further stored components need a new record, as in 0023.
