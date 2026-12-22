# Technical facts: catalogue, storage and transforms

- **Status:** Accepted (with ADR 0059 and 0060, #294); partly deferred by [ADR 0064](../adr/0064-defer-unneeded-scope.md): the `tech_*` tables, `monthly_metrics`, the exchange universes and the per-fact issues built from them wait until #33 M3 or a named owner need
- **Revision:** `main` at db40cf9
- **Records:** [0059](../adr/0059-technical-fact-tables.md) (recipe or table, refresh classes), [0060](../adr/0060-folds-and-confirmed-facts.md) (folds, seeded averages, confirmation dates). Plan issue #285.

This is the list of chart-derived technical facts SigmaRail adopts, written from first principles. For each one it says whether the fact is a recipe or a stored column; for stored facts, the table, refresh class and transform; and the issue that builds it. A new fact is added here before it is built.

Notation: `O H L C V` are a ticker's split-adjusted open, high, low, close and volume in `daily_metrics`; `X₁` is X one session earlier; `n`-session windows end at the data date. "Recipe" means 0039 history nodes over stored columns (0059 rule 1).

## 1. Tables and transforms

| Order | Table | Class | Grain | Sources | Chunk |
|---|---|---|---|---|---|
| 1 | `daily_metrics` (existing) | gains the seeded averages of section 2 through the 0057 transform | ticker | as today | as today |
| 6 | `monthly_metrics` (new) | window over the month's sessions | ticker | `sep`, `sfp`, `daily_price_sequence` (as `weekly_metrics`) | 12m |
| 140 | `tech_window_daily` | window | ticker | `daily_metrics`, `weekly_metrics` | 1m |
| 141 | `tech_relative_daily` | benchmark (`"benchmarks":["SPY"]`) | ticker | `daily_metrics`, `weekly_metrics` | 1m |
| 142 | `tech_trend_state_daily` | fold | ticker | `daily_metrics`, `weekly_metrics` | ticker batch (new mode, 0060 rule 4) |
| 143 | `tech_levels_daily` | fold | ticker | `daily_metrics`, `monthly_metrics` | ticker batch (new mode, 0060 rule 4) |
| 144 | `tech_pivots_daily` | fold | ticker | `daily_metrics`, `tech_trend_state_daily` (`stage8_code`) | ticker batch (new mode, 0060 rule 4) |
| 145 | `tech_gaps_daily` | fold | ticker | `daily_metrics` | ticker batch (new mode, 0060 rule 4) |
| 146 | `tech_bases_daily` | fold | ticker | `daily_metrics`, `weekly_metrics` | ticker batch (new mode, 0060 rule 4) |
| (existing) | `broad_market_breadth` | cross-section by `universe` (0023; the key isn't built yet, #77) | date | as 0023, plus `stage_analysis.stage_code` (0138, proposed) and `ticker_classification_daily.exchange` | as today |

All tables are `ReplacingMergeTree(lastupdated)`, `ORDER BY (ticker, date)`, `PARTITION BY toYYYYMM(date)`; `broad_market_breadth` keeps 0023's key. Fold tables also store their state columns, tagged `internal` (0060 rule 2).

`monthly_metrics` mirrors `weekly_metrics`: one row per ticker and month labelled `toStartOfMonth(date)`, with the month's first open, max high, min low, last close and summed volume on the `split_adjusted` basis, and the partial current month. Readers use months completed through D−1; a fact confirmed by a month's end appears from the first session after it.

`ema21d` and `ema50d` are stored in `ema_daily`, and the weekly EMAs in `ema_weekly` ([ADR 0126](../adr/0126-emas-leave-daily-and-weekly-metrics.md)); `daily_metrics` and `weekly_metrics` no longer carry them. Facts that read `ema21d` join `ema_daily` or read it from `screener_price_tech_daily`.

## 2. Seeded averages (0060 rule 3)

| Column | Definition | Warm-up |
|---|---|---|
| `ema3d`, `ema5d`, `ema8d`, `ema13d`, `ema20d`, `ema34d`, `ema55d`, `ema65d`, `ema89d`, `ema144d`, `ema233d` | EMA of `C`, α = 2/(n+1), seeded with the n-session SMA on the n-th session (0057) | n |
| `ema4d_high` | the same over `H`, n = 4 | 4 |
| `atr3_wilder` … `atr144_wilder` (3, 5, 8, 14, 20, 50, 55, 89, 144) | Wilder RMA of true range, computed by the transform itself: TR = max(H − L, abs(H − C₁), abs(L − C₁)), the first session's TR = H − L; seed = mean of the first n TRs | n |

## 3. Stored facts

| Fact | Columns | Table | Definition |
|---|---|---|---|
| Three-week closes | `weekly_close_change_max_3w` | window | max of abs(Cw/Cw₁ − 1) over the last three completed weeks (four weekly closes) |
| Highest volume in 756 sessions | `volume_max_756`, `volume_max_756_sessions` | window | max of `V` over the last 756 sessions, or over all sessions when fewer; the second column is the number of sessions used, so authors can require a full window |
| RS ratio | `rs_ratio`, `rs_ratio_spy_date` | benchmark | `C / C_SPY`. If SPY has no row that date, SPY's latest earlier close is carried forward with no limit; `rs_ratio_spy_date` is the date of the SPY close used, so authors can reject stale ones |
| Mansfield relative strength | `mansfield_rs_52w`, `mansfield_sma_52w_slope` | benchmark | weekly ratio r = Cw / Cw_SPY over completed weeks; `(r / sma(r,52) − 1)·100`; slope = sma(r,52) − its value a week earlier. NULL before 52 completed weeks (53 for the slope) |
| Power trend | `power_trend_on`, `power_trend_start_date` | trend state | each session: if off, it turns on when the last 10+ consecutive sessions had L > `ema21d`, the last 5+ consecutive sessions had `ema21d` > `sma50d`, `sma50d` > `sma50d₁`, and C > C₁; if on (including a session it turned on), it turns off when `ema21d` < `sma50d`, or when C < 0.9·max(H,10) and C < `sma50d`. `power_trend_start_date` is the latest start while on and NULL while off; each restart sets a new date |
| Stage machine | `stage8_code`, `stage8_count`, `stage8_entered_date` | trend state | the eight-state machine in section 5b, on `sma50d`, `sma150d`, `sma200d`, with the weekly close read from the last completed week |
| Darvas box | `darvas8_state`, `darvas8_top`, `darvas8_bottom`, `darvas8_confirmed_date`, `darvas8_breakout_date` | trend state | a candidate starts when H = max(H,52) > the previous session's max(H,52), with no active box or candidate: top = H, bottom = L. A higher high restarts it; otherwise a count rises and bottom = min(bottom, L). At count 3 the box is confirmed. A close above the top is a breakout (the top ends; the bottom stays). A close below the bottom ends the box. States: none, candidate, confirmed, broken out |
| All-time high | `ath_high`, `ath_date` | levels | max of `H` from the ticker's first row in `daily_metrics` to date, and its latest date. "Listing" below means that first row; a ticker's history follows its permaticker, so reused symbols don't merge |
| Highest-volume events | `hv_event_kind`, `hv_event_date`, `hv_event_close`, `hv_event_sessions`, `hv_event_round_support`; the same five with suffix `_strong` | levels | session t (the first row is 1) gets the first kind that holds: 1 V ≥ max V over the previous 755 sessions (or all earlier sessions); 2 5 < t ≤ 2,520, V ≥ max V of sessions 2…t−1 and V < V of session 1; 3 5 < t ≤ 2,520, V ≥ max V of sessions 6…t−1; 4 V ≥ max V over the previous 251 sessions. Kind 5, V ≥ max V since the latest earnings release before t, waits for a release-date source: the stored actuals' `available_at` trails the release by up to a week (data-sources.md), so it would mark the wrong sessions (#321). Columns hold the latest session with any kind: its kind, date, close and age in sessions (a level is current for 20 sessions). Round support = floor(O/2.5)·2.5 when O > C₁ and that level is ≥ 5 and ≥ C₁, else NULL. The `_strong` set counts only sessions with C > C₁ and (C − L)/(H − L) ≥ 0.4. The highest-volume 15-minute bar's range needs intraday bars and is not stored |
| Monthly ATH lines | `ath_month_line`, `ath_month_line_date`, `ath_month_line_confirmed_date`, `ath_month_high_since`; lists `ath_month_lines_price`, `_month`, `_confirmed`, `_broken` | levels | a completed month whose high exceeds every earlier monthly high, followed by three completed months with no higher high, stored from the first session after the third month ends. A line is broken in the first later completed month whose high > price × 1.02. The list keeps the last 50 lines after merging: sorted by price, a line within 3% of the previous one joins its group, and each group keeps its longest-lived line. The scalars describe the newest line |
| Base pivots | `pivot15_price`, `pivot15_date`, `pivot15_high_since`, `pivot15_nearest_above`; lists `pivots15_price`, `_start`, `_end`, `_depth_pct` | pivots | h16 = max(H over the last 16 sessions, today included); a counter counts consecutive sessions with h16 unchanged and resets when it changes. When it reaches 15, h16 is a pivot starting 15 sessions back, unless that price is already a pivot or the start session's `stage8_code` is not a stage 1 or 2 state (then that h16 is skipped until it changes). A pivot stays active until a later H > price × 1.02; depth = (price − lowest L while active)/price. The list keeps the last 30, merged for display as pivots within 3% whose lifetimes overlap, keeping the longer-lived. `pivot15_nearest_above` = the lowest active pivot price above C |
| Confirmed swings | `swing9_high`, `swing9_high_date`, `swing9_low`, `swing9_low_date` | pivots | a swing high at t: H[t] ≥ each of H[t−9]…H[t−1] and > each of H[t+1]…H[t+9]; stored from session t + 9; swing low mirrored with L (≤ before, < after) |
| Volatility pivots | `rmv_pivot_price`, `rmv_pivot_date`, `rmv_pivot_nearest_above`; lists `rmv_pivots_price`, `_start`, `_end` | pivots | with `rmv_15` and its previous value: a pivot forms on session i > 15 when `rmv_15` < 12, H/H₂ < 1.10, and (previous `rmv_15` > 10 or `rmv_15` < 5). Its price is the lower of H and H₁ (and that session) when they differ by more than 1.5%, else the higher. An equal price is skipped. It ends at the first later H > price × 1.02. The list keeps the last 30, grouped within 3% for display, keeping the longest-lived |
| High tight flag | `htf_pole_start_date`, `htf_pole_top_date`, `htf_pole_pct`, `htf_flag_end_date`, `htf_flag_high`, `htf_flag_low`, `htf_forming` | pivots | pole top p: H[p] is the highest H within 3 sessions on each side (known at p + 3). Pole start: the session in p−40…p−20 whose L gives the largest (H[p] − L)/L, which must be ≥ 90%. Flag: from p + 1, it fails if any L < 0.75·H[p]; if a high > H[p] comes 15 or more sessions in, the flag ends there; with no such high, it ends at p + 25. The flag is stored from its end session. `htf_forming` = 1 on sessions 15–25 after a qualifying pole with no failure yet. The scan resumes after the flag end |
| Open gap zones | `gap_up_zone_top`, `gap_up_zone_bottom`, `gap_up_zone_date`, `gap_down_zone_top`, `gap_down_zone_bottom`, `gap_down_zone_date`, `gap_up_open_252`, `gap_down_open_252`; lists `gap_zones_kind`, `_top`, `_bottom`, `_original_top`, `_date`, `_tagged` | gaps | a gap up opens when L > C₁: zone [bottom C₁, top L]. On each later session, in this order: if C ≤ bottom the zone is filled and removed; else if C < top, top = C. The zone is tagged (has become support) the first session L ≤ its original top. Gap downs mirror (zone [H, C₁]; C ≥ top fills, C > bottom raises the bottom to C; tagged when H ≥ the original bottom). Zones expire after 252 sessions; at most 50 stay open (oldest dropped). The list holds every open zone; the scalars hold the gap-up zone with the highest top, the gap-down zone with the lowest bottom, and the open counts |
| Base count | `in_base`, `base_start_date`, `base_left_high`, `base_low`, `base_depth_pct`, `base_weeks`, `base_buy_point`, `base_number`, `base_on_base`, `base_breakout_date`; the same with prefix `wbase_` | bases | the base machine in section 5, on daily sessions; the `wbase_` set runs the same machine on completed weekly bars from `weekly_metrics` |
| Breadth above 5-day | `pct_above_sma5d` | cross-section | share of the universe with C > mean(C,5), per 0023, for every universe including the exchange universes (0059 rule 4) |
| Stage distribution | `stage_count_<k>`, `stage_pct_<k>` | cross-section | counts and shares of the universe by `stage_analysis.stage_code` (0138, proposed) |
| Breadth by exchange | 0023's components (`new_highs_52w`, `new_lows_52w`, `advancers`, `decliners`, …) and `pct_above_sma5d` | cross-section | the same columns for universes `nyse`, `nasdaq`, `nysemkt`, `us_listed`; net new highs is a recipe |

## 4. Recipes (method catalog, #274)

| Family | Facts and recipe |
|---|---|
| Volatility | **range blend** b = (3·two + three)/4, with two = (rH₂ + 1.5·rC₂ + rL₂)/3 and three = (rH₃ + 1.5·rC₃)/2; rX_k = (max(X,k) − min(X,k)) ÷ min(C,k) × 100, except rL₂ divides by min(L,2); **`rmv_n`** = (b − min(b,n))/(max(b,n) − min(b,n))·100 for n = 5, 15; **ADR over 100 sessions** = mean((H − L)/L, 100)·100; **extension in ADR units** = (C > `sma50d` ? H : L)/`sma50d` − 1 divided by ADR100; **compression ratio** = (slow − fast)/max(slow, fast), fast = mean of `atr3/5/8_wilder`, slow = mean of `atr55/89/144_wilder`; **squeeze momentum** = the 20-session least-squares line of x = C − ((max(H,20) + min(L,20))/2 + mean(C,20))/2, evaluated at the data date, written as a weighted sum of 20 lags; **squeeze level** = the smallest k in {1, 1.5, 2} with the 20-session ±2σ band inside `ema20d` ± k·`atr20_wilder`; **band width and %B** over 20 sessions |
| Bars | inside session (L > L₁, H < H₁); outside up (O < L₁, C > H₁) and down; upside reversal (L < L₁, C > (H + L)/2); undercut reclaim (O < L₁, C > L₁); all three MAs straddled (O < min(`sma10d`, mean(C,21), `sma50d`), C > their max); MAs converged (C > `sma50d`; spread of {C, mean(C,21), `sma50d`, `ema65d`}); close crosses `ema4d_high` after three sessions below; steady advance (up closes in 15, volume vs the prior 15, 15-session change) |
| Volume | relative volume `V / avg_vol_20d`; up/down volume ratio over 50 sessions, plain and with close location above or below the middle; 4% sessions (C/C₁ − 1, V > V₁); highest volume in 252 sessions |
| Trend and RS | MA ratio mean(C,7) / mean(C,65); trend template score with a direct 22-session slope of `sma200d`; EMA alignment score = pairs (short, long) of the ten Fibonacci-length EMAs (3, 5, 8, 13, 21, 34, 55, 89, 144, 233) with short > long, 0–45; cycle count = sessions since C last crossed `ema21d` (signed), stress day at counts 6, 11, 16, 21 with C < C₁ and not an inside session; trend quadrant from C vs `sma20d` and `sma20d` vs its previous value; the checklist's 20 crosses, counts and distribution sessions; RS new high (`rs_ratio` ≥ max over 252) and RS new high before price (over 60 sessions, with C below its 60-session max); pullback depth to `ema21d`; two-MA trend shading |
| Candles | 35 single-, two- and three-session candle shapes from body, range and wick ratios, with an optional 5-session prior-trend test |

The candle shapes, the EMA alignment score and squeeze momentum are long expressions. Each is checked against the SQL-lowering size limit first, and promoted to a stored column if it fails (0059 rule 2).

## 5. Base machine (`tech_bases_daily`)

Fixed parameters (part of the definition, listed in the column comments): depth 5–50%, duration 5–65 weeks, prior advance 30%, buy-point clearance 0.1%, stage advance 20%, undercut resets the count.

Terms: the *running high* is max(H) since seeking began, with its date; the *pre-base low* `u` is min(L) since seeking began; the *buy point* of a base is its left high × 1.001; a base is *undercut* when a later session's L is below its base low; weeks are calendar days between the left high's date and the session, ÷ 7.

1. **Seeking.** A new high moves the running high. When a session's L ≤ 0.95 × running high, a base starts: left high = the running high (and its date), base low = L.
2. **In a base.** A lower low lowers the base low. When the depth (left high − base low)/left high passes 50%, or the weeks pass 65, the base is dropped and seeking restarts from this session with the running high = H and `u` = the base low.
3. **Breakout.** When H > the buy point, the base is valid if its weeks are 5–65, its depth is at most 50%, and either the prior advance (left high − `u`)/`u` is 30% or more, or the previous valid base wasn't undercut and the left high is above its buy point. Either way, seeking restarts from this session with `u` = the base low.
4. **Number.** A valid base gets 1 if there is no earlier valid base or that base was undercut. Otherwise the previous number + 1 when (left high − previous buy point)/previous buy point is 20% or more; else the same number with `base_on_base` = 1.
5. **Each session** stores the open base (`in_base` = 1, with its would-be buy point and number) or else the last valid base, and the date of the latest valid breakout.

## 5b. Stage machine (`stage8_code`)

States: 1A, 1B, 2A, 2B, 3A, 3B, 4A, 4B (codes 1–8), and none before the first match. Each state has a counter that resets when another state is entered; `s4low` (internal) is the lowest L while in 4A, reset when 2A is entered. c = C, w = the last completed weekly close, m1/m2/m3 = `sma50d`/`sma150d`/`sma200d`. The rules run in this order every session; a later rule overrides an earlier one, and with no match the state is kept:

1. to 1A from none, 1A, 4A, 4B: c > m1, c > m2, c < m3 (1A counter + 1);
2. to 1B from none, 1A, 1B: the 1A counter ≥ 10 (1B counter + 1);
3. to 2A from none, 1A, 1B, 2A, 3A, 3B, 4A, 4B (not 2B): c above all three (2A counter + 1; `s4low` reset);
4. to 2B from none, 2A, 2B: the 2A counter ≥ 10 (2B counter + 1);
5. to 3A from none, 2A, 2B, 3A: w < m1, w > m2, w > m3 (3A counter + 1);
6. to 3B from none, 3A, 3B: c < m1, c < m2, c > m3 (3B counter + 1);
7. to 4A from any state: c below all three and c ≤ `s4low` (4A counter + 1; `s4low` = min(`s4low`, L));
8. while in 4A: `s4low` = min(`s4low`, L);
9. to 4B from 4A only: c > m1, c < m2, c < m3 (4B counter + 1).

Point-in-time change: rule 5 reads the last completed week's close, not the developing week.

## 6. Existing fields to audit, not rebuild

- The existing Darvas fields and `daily_metrics_derived.stage_code` keep their meaning (0021). [0138](../adr/0138-weekly-market-stage.md) (proposed) redefines the weekly and served `stage_code`. `stage8_*` and `darvas8_*` are the exact machines beside them; compare the distributions and decide later whether the old ones retire.
- `high_52w`: 252 sessions, not 364 calendar days.
- ADR, extension in ATR and breadth components are already decided in 0022 and 0023 (#77, #250).
- `daily_metrics.true_range` on a ticker's first row (lag without a default).

## 7. Not adopted now

- Needs a feed: sentiment surveys, futures positioning, intraday levels, consensus estimates.
- The formula isn't public: third-party ratings, projected volume, group rank scores.
- Display only: stop lines, MA ribbons and clouds, rating-scaled RS lines.
- Later, each with its own issue when a strategy needs it: RS quick-break facts, RS phase divergence, anchored VWAP.
- Third-party RS, AS and group ratings: computed on the vendor's server, so the formula isn't public. Matching them would mean fitting a formula to their published values (#322); until then, SigmaRail's own `rs_rating*` stay.

## 8. Issues

| Area | Issues |
|---|---|
| Base tables | #295 `monthly_metrics`; #296 seeded averages |
| `tech_window_daily` | #297 three-week closes (creates the table); #298 `volume_max_756` |
| `tech_relative_daily` | #299 `rs_ratio` (creates the table); #300 Mansfield |
| Folds | #301 power trend; #311 stage machine; #312 Darvas box; #302 all-time high; #303 highest-volume events (#321 adds the earnings kind); #304 monthly ATH lines; #305 base pivots; #306 swings; #319 volatility pivots; #320 high tight flag; #307 gap zones; #308 base count, daily and weekly |
| Cross-section | #309 exchange universes and `pct_above_sma5d`; #310 stage distribution |
| Recipes | #313 volatility; #314 bars; #315 volume; #316 trend and RS; #317 candles |
| Research | #322 third-party RS ratings |
