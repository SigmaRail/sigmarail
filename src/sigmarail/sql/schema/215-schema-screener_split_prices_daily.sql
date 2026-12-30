-- =============================================================================
-- TABLE: screener_split_prices_daily
-- kind=delivery_projection layer=L7
-- =============================================================================
--
-- PURPOSE: The part of the daily price screener that a split restates: split-adjusted prices,
--          averages and volumes, and the ratios that use highs, lows or volume (#1682). A split
--          or a corrected price rewrites it. A dividend doesn't. It holds the same ticker and
--          date rows as screener_core_daily.
--          Every column has the name, type and value it has in screener_price_tech_daily.
-- ENGINE: ReplacingMergeTree(lastupdated, is_deleted), one partition a year. A stock's rows are
--          replaced by inserts: the new rows, then a marker for each key that no longer exists
--          (sigmarail.replace_rows). Read it with FINAL, which leaves out the marked keys.
-- KEY: (permaticker, date), so a renamed stock's rows are replaced under the key they had. Two
--          tickers of one permaticker on one date are refused before a write (sigmarail.stock_key).
--          For one ticker, look its permaticker up first: a condition on ticker reads every row.
-- Populated by: the transform view below. It is on hold: no populate writes the table until the
--          price screener reads it. `python -m sigmarail.component_fill` fills it.
-- =============================================================================

CREATE TABLE IF NOT EXISTS screener_split_prices_daily
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `date` Date COMMENT 'Trading date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'ReplacingMergeTree version column',
    `open` Nullable(Float64) COMMENT 'Open - split adjusted (daily_metrics.open)',
    `high` Nullable(Float64) COMMENT 'High - split adjusted (daily_metrics.high)',
    `low` Nullable(Float64) COMMENT 'Low - split adjusted (daily_metrics.low)',
    `close` Nullable(Float64) COMMENT 'Close - split adjusted (daily_metrics.close)',
    `volume` Nullable(Float64) COMMENT 'Volume - split adjusted (daily_metrics.volume)',
    `sma10d` Nullable(Float64) COMMENT '10-day SMA',
    `sma20d` Nullable(Float64) COMMENT '20-day SMA',
    `sma50d` Nullable(Float64) COMMENT '50-day SMA',
    `sma150d` Nullable(Float64) COMMENT '150-day SMA',
    `sma200d` Nullable(Float64) COMMENT '200-day SMA',
    `sma200_lag_30d` Nullable(Float64) COMMENT '200-day SMA lagged 30 sessions (soft TT rising)',
    `ema21d` Nullable(Float64) COMMENT '21-session EMA of split-adjusted close (ADR 0022): alpha 2/22, seeded with the 21-session SMA of close on the ticker''s 21st price row; NULL before it (ema_daily.ema21d)',
    `ema50d` Nullable(Float64) COMMENT '50-session EMA of split-adjusted close (ADR 0057): alpha 2/51, seeded with the 50-session SMA of close on the ticker''s 50th price row; NULL before it (ema_daily.ema50d)',
    `high_5d` Nullable(Float64) COMMENT 'Highest split-adjusted high over the last 5 price rows of the ticker (daily_metrics.high_5d)',
    `high_30d` Nullable(Float64) COMMENT 'Highest split-adjusted high over the last 30 price rows of the ticker (daily_metrics.high_30d)',
    `high_90d` Nullable(Float64) COMMENT 'Highest split-adjusted high over the last 90 price rows of the ticker (daily_metrics.high_90d)',
    `high_52w` Nullable(Float64) COMMENT 'Highest split-adjusted high over the last 252 price rows of the ticker (daily_metrics.high_52w)',
    `low_5d` Nullable(Float64) COMMENT 'Lowest split-adjusted low over the last 5 price rows of the ticker (daily_metrics.low_5d)',
    `low_30d` Nullable(Float64) COMMENT 'Lowest split-adjusted low over the last 30 price rows of the ticker (daily_metrics.low_30d)',
    `low_90d` Nullable(Float64) COMMENT 'Lowest split-adjusted low over the last 90 price rows of the ticker (daily_metrics.low_90d)',
    `low_52w` Nullable(Float64) COMMENT 'Lowest split-adjusted low over the last 252 price rows of the ticker (daily_metrics.low_52w)',
    `avg_vol_5d` Nullable(Float64) COMMENT 'Average volume 5d',
    `avg_vol_20d` Nullable(Float64) COMMENT 'Average volume 20d',
    `avg_vol_30d` Nullable(Float64) COMMENT 'Average volume 30d',
    `avg_vol_50d` Nullable(Float64) COMMENT 'Average volume 50d',
    `avg_vol_60d` Nullable(Float64) COMMENT 'Average volume 60d',
    `avg_vol_90d` Nullable(Float64) COMMENT 'Average volume 90d',
    `true_range` Nullable(Float64) COMMENT 'True range',
    `atr_5` Nullable(Float64) COMMENT 'ATR 5',
    `atr_14` Nullable(Float64) COMMENT 'ATR 14',
    `atr_21` Nullable(Float64) COMMENT 'ATR 21',
    `atr_14_pct` Nullable(Float64) COMMENT 'ATR_14 as percentage of closing price (e.g. 1.54 = 1.54%)',
    `stage_slope30_atr` Nullable(Float64) COMMENT 'Legacy 150-day spine slope diagnostic from daily_metrics_derived.stage_slope30_atr.',
    `price_vs_52w_high` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_within_25pct_52w_high` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `vcp_proximity_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_proximity_90d',
    `price_vs_52w_low` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_30pct_above_52w_low` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_70pct_above_52w_low` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `breakout_signal` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `vcp_consolidation_days_5pct_30d` Nullable(UInt32) COMMENT 'From daily_metrics_derived',
    `vcp_atr_compression_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_atr_compression_5d_90d',
    `vcp_tightness_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_tightness_5d_90d',
    `vcp_max_drawdown_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_max_drawdown_90d',
    `vcp_volume_dryup_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_volume_dryup_5d_90d',
    `minervini_tt_score_full` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_full',
    `minervini_tt_score_light` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_light',
    `minervini_tt_score_enhanced` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_enhanced',
    `minervini_tt_all_conditions_full` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_full',
    `minervini_tt_all_conditions_light` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_light',
    `minervini_tt_all_conditions_enhanced` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_enhanced',
    `adv20_dollar` Nullable(Float64) COMMENT 'Average daily dollar volume over the last 20 sessions: avg(daily_metrics.close * daily_metrics.volume); split-adjusted price x split-adjusted volume equals traded dollars',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the permaticker and date no longer have a row. A read with FINAL leaves markers out'
)
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
PARTITION BY toYear(date)
ORDER BY (permaticker, date)
SETTINGS index_granularity = 8192
COMMENT 'L7 delivery_projection: split-adjusted prices, averages, volumes and pattern measures of the daily price screener, one row per permaticker and date';

-- Managed transform view for target: screener_split_prices_daily
DROP VIEW IF EXISTS xform_screener_split_prices_daily;

CREATE VIEW IF NOT EXISTS xform_screener_split_prices_daily (
    `permaticker`,
    `ticker`,
    `date`,
    `lastupdated`,
    `open`,
    `high`,
    `low`,
    `close`,
    `volume`,
    `sma10d`,
    `sma20d`,
    `sma50d`,
    `sma150d`,
    `sma200d`,
    `sma200_lag_30d`,
    `ema21d`,
    `ema50d`,
    `high_5d`,
    `high_30d`,
    `high_90d`,
    `high_52w`,
    `low_5d`,
    `low_30d`,
    `low_90d`,
    `low_52w`,
    `avg_vol_5d`,
    `avg_vol_20d`,
    `avg_vol_30d`,
    `avg_vol_50d`,
    `avg_vol_60d`,
    `avg_vol_90d`,
    `true_range`,
    `atr_5`,
    `atr_14`,
    `atr_21`,
    `atr_14_pct`,
    `stage_slope30_atr`,
    `price_vs_52w_high`,
    `price_within_25pct_52w_high`,
    `vcp_proximity_90d`,
    `price_vs_52w_low`,
    `price_30pct_above_52w_low`,
    `price_70pct_above_52w_low`,
    `breakout_signal`,
    `vcp_consolidation_days_5pct_30d`,
    `vcp_atr_compression_5d_90d`,
    `vcp_tightness_5d_90d`,
    `vcp_max_drawdown_90d`,
    `vcp_volume_dryup_5d_90d`,
    `minervini_tt_score_full`,
    `minervini_tt_score_light`,
    `minervini_tt_score_enhanced`,
    `minervini_tt_all_conditions_full`,
    `minervini_tt_all_conditions_light`,
    `minervini_tt_all_conditions_enhanced`,
    `adv20_dollar`
)
COMMENT '{"order":127,"target":"screener_split_prices_daily","sources":["daily_metrics","ema_daily","daily_metrics_derived","tickers","security_type_map","actions","minervini_trend_template"],"chunk_size":"1w","grain":"ticker","scoped_chunk_size":"12m","lookback":"40d","lookahead_sessions":0,"benchmarks":[],"on_hold":true,"reads":{"daily_metrics":["open","high","low","close","volume","sma10d","sma20d","sma50d","sma150d","sma200d","high_5d","high_30d","high_90d","high_52w","low_5d","low_30d","low_90d","low_52w","avg_vol_5d","avg_vol_20d","avg_vol_30d","avg_vol_50d","avg_vol_60d","avg_vol_90d","true_range","atr_5","atr_14","atr_21","atr_14_pct"],"ema_daily":["ema21d","ema50d"],"daily_metrics_derived":["price_vs_52w_high","price_vs_52w_low","vcp_tightness_5d_90d","vcp_volume_dryup_5d_90d","vcp_proximity_90d","vcp_atr_compression_5d_90d","vcp_max_drawdown_90d","vcp_consolidation_days_5pct_30d","breakout_signal","sma200_lag_30d","price_30pct_above_52w_low","price_70pct_above_52w_low","price_within_25pct_52w_high","stage_slope30_atr"],"tickers":["permaticker","ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[],"minervini_trend_template":["tt_score_full","tt_score_light","tt_score_enhanced","tt_all_conditions_full","tt_all_conditions_light","tt_all_conditions_enhanced"]}}'
AS
SELECT
    t.permaticker AS permaticker,
    dm.ticker AS ticker,
    dm.date AS date,
    now() AS lastupdated,
    dm.open AS `open`,
    dm.high AS `high`,
    dm.low AS `low`,
    dm.close AS close,
    dm.volume AS volume,
    dm.sma10d,
    dm.sma20d,
    dm.sma50d,
    dm.sma150d,
    dm.sma200d,
    dmd.sma200_lag_30d AS `sma200_lag_30d`,
    ed.ema21d AS ema21d,
    ed.ema50d AS ema50d,
    dm.high_5d,
    dm.high_30d,
    dm.high_90d,
    dm.high_52w AS `high_52w`,
    dm.low_5d,
    dm.low_30d,
    dm.low_90d,
    dm.low_52w AS `low_52w`,
    dm.avg_vol_5d,
    dm.avg_vol_20d,
    dm.avg_vol_30d,
    dm.avg_vol_50d,
    dm.avg_vol_60d,
    dm.avg_vol_90d,
    dm.true_range,
    dm.atr_5,
    dm.atr_14,
    dm.atr_21,
    dm.atr_14_pct,
    dmd.stage_slope30_atr AS `stage_slope30_atr`,
    dmd.price_vs_52w_high,
    dmd.price_within_25pct_52w_high AS `price_within_25pct_52w_high`,
    dmd.vcp_proximity_90d AS `vcp_proximity_90d`,
    dmd.price_vs_52w_low,
    dmd.price_30pct_above_52w_low AS `price_30pct_above_52w_low`,
    dmd.price_70pct_above_52w_low AS `price_70pct_above_52w_low`,
    dmd.breakout_signal,
    dmd.vcp_consolidation_days_5pct_30d AS `vcp_consolidation_days_5pct_30d`,
    dmd.vcp_atr_compression_5d_90d AS `vcp_atr_compression_5d_90d`,
    dmd.vcp_tightness_5d_90d AS `vcp_tightness_5d_90d`,
    dmd.vcp_max_drawdown_90d AS `vcp_max_drawdown_90d`,
    dmd.vcp_volume_dryup_5d_90d AS `vcp_volume_dryup_5d_90d`,
    coalesce(mttt.tt_score_full, 0) AS minervini_tt_score_full,
    coalesce(mttt.tt_score_light, 0) AS minervini_tt_score_light,
    coalesce(mttt.tt_score_enhanced, 0) AS minervini_tt_score_enhanced,
    coalesce(mttt.tt_all_conditions_full, 0) AS minervini_tt_all_conditions_full,
    coalesce(mttt.tt_all_conditions_light, 0) AS minervini_tt_all_conditions_light,
    coalesce(mttt.tt_all_conditions_enhanced, 0) AS minervini_tt_all_conditions_enhanced,
    dv.adv20_dollar
FROM daily_metrics AS dm FINAL
LEFT JOIN daily_metrics_derived AS dmd FINAL
    ON dm.ticker = dmd.ticker AND dm.date = dmd.date
   AND dmd.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dmd.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN ema_daily AS ed FINAL
    ON dm.ticker = ed.ticker AND dm.date = ed.date
   AND ed.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND ed.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN (
    -- 40 calendar days of preload give every row in the chunk a full 20-session window.
    SELECT
        ticker,
        date,
        avg(`close` * volume) OVER (
            PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
        ) AS adv20_dollar
    FROM daily_metrics FINAL
    WHERE date BETWEEN addDays(toDate({chunk_start_date:String}), -40) AND toDate({chunk_end_date:String})
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
) AS dv
    ON dm.ticker = dv.ticker AND dm.date = dv.date
INNER JOIN admitted_tickers AS t
    ON dm.ticker = t.ticker
LEFT JOIN minervini_trend_template AS mttt FINAL
    ON dm.ticker = mttt.ticker AND dm.date = mttt.date
   AND mttt.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND mttt.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
WHERE dm.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
  AND dm.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}));
