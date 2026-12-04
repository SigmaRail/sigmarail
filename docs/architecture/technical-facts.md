# Technical facts: catalogue, storage and transforms

- **Status:** Proposed (with ADR 0059 and 0060)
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
| 142 | `tech_trend_state_daily` | fold | ticker | `daily_metrics` | ticker batch (new mode, 0060 rule 4) |
| 143 | `tech_levels_daily` | fold | ticker | `daily_metrics`, `monthly_metrics` | ticker batch (new mode, 0060 rule 4) |
| 144 | `tech_pivots_daily` | fold | ticker | `daily_metrics` | ticker batch (new mode, 0060 rule 4) |
| 145 | `tech_gaps_daily` | fold | ticker | `daily_metrics` | ticker batch (new mode, 0060 rule 4) |
| 146 | `tech_bases_daily` | fold | ticker | `daily_metrics` | ticker batch (new mode, 0060 rule 4) |
| (existing) | `broad_market_breadth` | cross-section by `universe` (0023; the key isn't built yet, #77) | date | as 0023, plus `daily_metrics_derived.stage_code` | as today |

All tables are `ReplacingMergeTree(lastupdated)`, `ORDER BY (ticker, date)`, `PARTITION BY toYYYYMM(date)`; `broad_market_breadth` keeps 0023's key. Fold tables also store their state columns, tagged `internal` (0060 rule 2).

`monthly_metrics` mirrors `weekly_metrics`: one row per ticker and month labelled `toStartOfMonth(date)`, with the month's first open, max high, min low, last close and summed volume on the `split_adjusted` basis, and the partial current month. Readers use months completed through D−1; a fact confirmed by a month's end appears from the first session after it.

Facts that read `ema21d` wait for #77, which populates it (today it is NULL).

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
| RS ratio | `rs_ratio` | benchmark | `C / C_SPY` on the same date. If SPY has no row that date, SPY's last close from up to 5 sessions earlier is used; beyond that the value is NULL |
| Mansfield relative strength | `mansfield_rs_52w`, `mansfield_sma_52w_slope` | benchmark | weekly ratio r = Cw / Cw_SPY over completed weeks; `(r / sma(r,52) − 1)·100`; slope = sma(r,52) − its value a week earlier. NULL before 52 completed weeks (53 for the slope) |
| Power trend | `power_trend_on`, `power_trend_start_date` | trend state | each session: if off, it turns on when the last 10+ consecutive sessions had L > `ema21d`, the last 5+ consecutive sessions had `ema21d` > `sma50d`, `sma50d` > `sma50d₁`, and C > C₁; if on (including a session it turned on), it turns off when `ema21d` < `sma50d`, or when C < 0.9·max(H,10) and C < `sma50d`. `power_trend_start_date` is the latest start while on and NULL while off; each restart sets a new date |
| All-time high | `ath_high`, `ath_date` | levels | max of `H` from the ticker's first row in `daily_metrics` to date, and its latest date. "Listing" below means that first row; a ticker's history follows its permaticker, so reused symbols don't merge |
| Highest-volume events | `hv_event_kind`, `hv_event_date`, `hv_event_close` | levels | a session t (counting the first row as 1) gets the first kind that holds: 1 V ≥ max V over the previous 755 sessions (or all earlier sessions); 2 5 < t ≤ 2,520, V ≥ max V of sessions 2…t−1 and V < V of session 1; 3 5 < t ≤ 2,520, V ≥ max V of sessions 6…t−1; 4 V ≥ max V over the previous 251 sessions. Columns hold the latest session with any kind, its kind and its close |
| Monthly ATH line | `ath_month_line`, `ath_month_line_date`, `ath_month_line_confirmed_date`, `ath_month_high_since` | levels | a completed month whose high exceeds every earlier monthly high, followed by three completed months with no higher high; stored from the first session after the third month ends; `ath_month_high_since` = max monthly high after it |
| Base pivot | `pivot15_price`, `pivot15_date`, `pivot15_high_since` | pivots | h16 = max(H over the last 16 sessions, today included). When h16 has had exactly the same value on each of the last 15 sessions, that value is a pivot dated at the session where that high was made; a price equal to the current pivot is not repeated. Columns keep the latest pivot and max(H) over the sessions after its date |
| Confirmed swings | `swing9_high`, `swing9_high_date`, `swing9_low`, `swing9_low_date` | pivots | a swing high at t: H[t] ≥ each of H[t−9]…H[t−1] and > each of H[t+1]…H[t+9]; stored from session t + 9; swing low mirrored with L (≤ before, < after) |
| Open gap zones | `gap_up_zone_top`, `gap_up_zone_bottom`, `gap_up_zone_date`, `gap_down_zone_top`, `gap_down_zone_bottom`, `gap_down_zone_date`, `gap_up_open_252`, `gap_down_open_252` | gaps | a gap up opens when L > C₁: zone [bottom C₁, top L]. On each later session, in this order: if C ≤ bottom the zone is filled and removed; else if C < top, top = C. Gap downs mirror (zone [H, C₁]; C ≥ top fills, C > bottom raises the bottom to C). After the update every open gap-up zone lies at or below C, and every gap-down zone at or above it. Zones expire after 252 sessions, and at most 50 per kind stay open (oldest dropped). Columns hold the open gap-up zone with the highest top, the gap-down zone with the lowest bottom, and the open counts |
| Base count | `in_base`, `base_start_date`, `base_left_high`, `base_low`, `base_depth_pct`, `base_weeks`, `base_buy_point`, `base_number`, `base_on_base`, `base_breakout_date` | bases | the base machine in section 5 |
| Breadth above 5-day | `pct_above_sma5d` | cross-section | share of the universe with C > sma(C,5), per 0023 |
| Stage distribution | `stage_count_<k>`, `stage_pct_<k>` | cross-section | counts and shares of the universe by `stage_code` |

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

## 6. Existing fields to audit, not rebuild

- `stage_code`, the stage sub-states: whether the 3A test reads the weekly close, whether 2B can return to 2A, and the running low while in 4A.
- The Darvas fields: the 52-session high trigger, 3-session confirmation, breakout on close.
- `high_52w`: 252 sessions, not 364 calendar days.
- ADR, extension in ATR and breadth components are already decided in 0022 and 0023 (#77, #250).
- The weekly EMAs in `04-schema-weekly-metrics.sql` pass 2/(n+1) to `exponentialMovingAverage`, which takes a half-life (0022 already asks for this re-check).
- `02-schema-daily_metrics.entities.yaml` calls `ema21d` an EMA of `closeadj`; 0022 and 0057 say `split_adjusted`. Reconcile when #77 builds it.
- `daily_metrics.true_range` on a ticker's first row (lag without a default).

## 7. Not adopted now

- Needs a feed: sentiment surveys, futures positioning, intraday levels, consensus estimates.
- The formula isn't public: third-party ratings, projected volume, group rank scores.
- Display only: stop lines, MA ribbons and clouds, rating-scaled RS lines.
- Later, each with its own issue when a strategy needs it: RS quick-break facts, RS phase divergence, volatility pivots, a point-in-time high tight flag, anchored VWAP.

## 8. Issues

| Area | Issues |
|---|---|
| Base tables | #295 `monthly_metrics`; #296 seeded averages |
| `tech_window_daily` | #297 three-week closes (creates the table); #298 `volume_max_756` |
| `tech_relative_daily` | #299 `rs_ratio` (creates the table); #300 Mansfield |
| Folds | #301 power trend; #302 all-time high; #303 highest-volume events; #304 monthly ATH line; #305 base pivot; #306 swings; #307 gap zones; #308 base count |
| Cross-section | #309 `pct_above_sma5d`; #310 stage distribution |
| Audits | #311 stage sub-states; #312 Darvas fields |
| Recipes | #313 volatility; #314 bars; #315 volume; #316 trend and RS; #317 candles |
