# 0052. Each stored screen has a daily rollup of components, including an equal-weight return

- **Status:** Accepted (2026-12-02, #258), by the Lead (ADR 0048)
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.3 Metrics and §4.8 Recipes](../architecture/strategy-expression-architecture.md#43-metrics). Builds on 0002, 0003, 0016, 0023, 0032, 0042, 0047 and 0051. Issue #257.

## Decision

1. **Components per screen and session.** `screen_metrics_daily (screen_hash, date, …)` is computed in one scan of `screen_membership` (0051), joined to the screener row of the same date (`FINAL`).

   | Component | Definition |
   |---|---|
   | `members`, `entries`, `exits` | members on D; members on D that weren't members on the prior session; members on the prior session that aren't members on D |
   | `ew_return` | mean of `closeadj(D) ÷ closeadj(prior) − 1` over the prior session's members that have a bar with a known `closeadj` on D (0042); unknown if there are none |
   | `ew_unpriced` | the prior session's members that the mean leaves out |
   | `rs_rating_p10`, `_p25`, `_p50`, `_p75`, `_p90`; `rs_rating_known` | quantiles of members' `rs_rating`; how many members have a known value |
   | `classification_pit_members` | members whose row has `classification_pit` true (0047) |

2. **By sector.** `screen_metrics_sector_daily (screen_hash, date, sector, security_type, members, entries, exits)` stores the row's point-in-time `sector` and `security_type` as values (0047). Readers apply 0016 rule 5's labels. Today's v3 code puts every blank sector under "Unknown" (`universe_v3_results.py:25`), and that is corrected when it moves to this table.
3. **Evaluation conventions, not strategy rules.** `ew_return` describes the screen as an index: equal weight, rebalanced at each close, holding the prior session's members. It never holds a stock before the screen selects it. Wherever a value is shown, the UI labels its convention, for example "equal-weight, held from the prior session". These tables are not in the query catalog, and no rule reads them under this record.
4. **Recipes:** the index level is the running product of `1 + ew_return`. Retention is `members − entries`. A screen compared with SPY, with another screen or with `regime_signals_canonical` (#254) is a join on `date`. These are views or Studio calculations, as 0023 rule 3 treats breadth states.
5. **On-demand aggregates.** Any other aggregate is SQL over `screen_membership` joined to a warehouse table and grouped by date or bucket (0053), run by the backend. It is not stored and has no Spec grammar.
   - Members' forward returns are one of these: means of `screener_forward_returns_daily` (`FINAL`) with known counts.
   - They stay out of the stored set because forward rows are per-ticker (0032 rule 4) and change nightly for the last 21 sessions.
6. **Refresh.** The rollup is recomputed on every date where 0051 recomputes membership, and appended nightly after it.
7. **Views.** These are the owner's decision on #257 (issue comment 7365178406), and they read only these facts:
   - **Basket against SPY.**
     - The cumulative product of `1 + ew_return` against SPY's cumulative total return (its `closeadj` ratio) on the same sessions. Both are rebased to 1 at the range start, and both are compounded per bucket (0053).
     - A relative line below shows basket ÷ SPY.
     - The chart is labelled "frictionless: daily rebalance, no costs, stops or sizing".
     - A session where SPY has no bar leaves the SPY series unknown for that session. It is not filled.
   - **Member count and sector heatmap:** `members` and sector shares on the same axis, with exact shares.
   - **Ticker drill-down from the members table:**
     - The ticker's member periods are runs of consecutive sessions in `screen_membership` for that hash and ticker, read on demand.
     - An entry marker sits on a run's first session, and an exit marker on the first session after the run.
     - The price axis is clipped to the ticker's own trading dates.

## Why

The owner wants metrics over the sets of stocks that screens define, correct at every session. Studio's charts, screen comparisons and research need the same few counts, distributions and returns. Storing them once per screen turns a 29-year chart into one range read instead of 7,300 query runs. Keeping the stored set small and backward-looking keeps its refresh equal to membership's. Everything else is computed on demand (0002), without guessing which aggregates authors will want. Members that lose their price are counted, not silently dropped (0042).

## Consequences

- The warehouse gains two tables and a transform after the membership step. The backend's Universe history endpoints read them.
- Sector shares before 0047's deployment come from rows with `classification_pit` false. Charts can show `classification_pit_members ÷ members`.
- Each further stored component needs a new record, as in 0023.
- **Future work (#260):** the owner wants rules to read screen metrics. A follow-up record will define this as point-in-time reads with no look-ahead, after 0051–0053 are accepted.
