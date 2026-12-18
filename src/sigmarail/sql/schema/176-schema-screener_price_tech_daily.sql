-- =============================================================================
-- TABLE: screener_price_tech_daily
-- kind=delivery_projection layer=L7
-- =============================================================================
--
-- PURPOSE: Per-ticker price/tech spine for modular daily_screener (Episode A2 M2).
--          Physical ids are snake_case (no dm./dmd. lineage prefixes). Zipper 183 keeps 91 names as AS aliases.
-- ENGINE: ReplacingMergeTree(lastupdated)
-- Populated by: sql/transform/metrics/120-screener-price-tech-daily.sql
-- entities.yaml: skipped for M2 (Episode A2).
-- =============================================================================

CREATE TABLE IF NOT EXISTS screener_price_tech_daily
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'Trading date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'ReplacingMergeTree version column',
    `company_name` String COMMENT 'Company name (from tickers)',
    `sector` String COMMENT 'Sector (Sharadar tickers.sector) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `industry` String COMMENT 'Industry (Sharadar tickers.industry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `exchange` LowCardinality(String) COMMENT 'Primary exchange (Sharadar tickers.exchange) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `currency` String COMMENT 'Trading currency (from tickers)',
    `category` LowCardinality(String) COMMENT 'Security category (Sharadar tickers.category) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `open` Nullable(Float64) COMMENT 'Open - split adjusted (daily_metrics.open)',
    `high` Nullable(Float64) COMMENT 'High - split adjusted (daily_metrics.high)',
    `low` Nullable(Float64) COMMENT 'Low - split adjusted (daily_metrics.low)',
    `close` Nullable(Float64) COMMENT 'Close - split adjusted (daily_metrics.close)',
    `volume` Nullable(Float64) COMMENT 'Volume - split adjusted (daily_metrics.volume)',
    `openadj` Nullable(Float64) COMMENT 'Open - fully adjusted',
    `highadj` Nullable(Float64) COMMENT 'High - fully adjusted',
    `lowadj` Nullable(Float64) COMMENT 'Low - fully adjusted',
    `closeadj` Nullable(Float64) COMMENT 'Close - fully adjusted (daily_metrics.closeadj)',
    `sma10d` Nullable(Float64) COMMENT '10-day SMA',
    `sma20d` Nullable(Float64) COMMENT '20-day SMA',
    `sma50d` Nullable(Float64) COMMENT '50-day SMA',
    `sma150d` Nullable(Float64) COMMENT '150-day SMA',
    `sma200d` Nullable(Float64) COMMENT '200-day SMA',
    `sma200_lag_30d` Nullable(Float64) COMMENT '200-day SMA lagged 30 sessions (soft TT rising)',
    `ema21d` Nullable(Float64) COMMENT '21-session EMA of split-adjusted close (ADR 0022): alpha 2/22, seeded with the 21-session SMA of close on the ticker''s 21st price row; NULL before it (ema_daily.ema21d)',
    `ema50d` Nullable(Float64) COMMENT '50-session EMA of split-adjusted close (ADR 0057): alpha 2/51, seeded with the 50-session SMA of close on the ticker''s 50th price row; NULL before it (ema_daily.ema50d)',
    `ema30d` Nullable(Float64) COMMENT '30-day EMA. Not built: always NULL (ADR 0057, ADR 0126)',
    `ema130d` Nullable(Float64) COMMENT '130-day EMA. Not built: always NULL (ADR 0057, ADR 0126)',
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
    `sma10d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma20d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma50d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma150d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma200d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived.sma200d_trend',
    `sma50d_slope_20d` Nullable(Float64) COMMENT 'From daily_metrics_derived.sma50d_slope_20d',
    `sma200d_slope_20d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_5d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_10d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_1m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_3m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_6m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_1y` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `total_return_5d` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `total_return_10d` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `total_return_1m` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `total_return_3m` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `total_return_6m` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `total_return_1y` Nullable(Float64) COMMENT 'Dividend-adjusted total return from daily_metrics_derived',
    `price_vs_sma50` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma150` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma200` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma20` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_52w_high` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_52w_low` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma200d_rising_30d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma200d_rising_150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma20d_crossover_up` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma20d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma50d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma50d_above_sma150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma50d_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma150d_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_30pct_above_52w_low` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_70pct_above_52w_low` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_within_25pct_52w_high` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `stage_code` Nullable(String) COMMENT 'Canonical detailed daily stage token projected from daily_metrics_derived.stage_code (1A, 1B, 2A, 2B, 3A, 3B, 4A, 4B); NULL until the daily moving-average inputs are available.',
    `stage_duration` Nullable(UInt32) COMMENT 'Consecutive valid daily observations in the current detailed stage_code, projected from daily_metrics_derived.stage_duration.',
    `stage_slope30_atr` Nullable(Float64) COMMENT 'Legacy 150-day spine slope diagnostic from daily_metrics_derived.stage_slope30_atr.',
    `breakout_signal` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `vcp_consolidation_days_5pct_30d` Nullable(UInt32) COMMENT 'From daily_metrics_derived',
    `vcp_atr_compression_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_atr_compression_5d_90d',
    `vcp_volume_dryup_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_volume_dryup_5d_90d',
    `vcp_tightness_5d_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_tightness_5d_90d',
    `vcp_proximity_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_proximity_90d',
    `vcp_max_drawdown_90d` Nullable(Float64) COMMENT 'From daily_metrics_derived.vcp_max_drawdown_90d',
    `rs_rating` Nullable(Float64) COMMENT 'From relative_strength.rs_rating',
    `rs_rating_1m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_1m (1-month horizon RS rating, shared universe)',
    `rs_rating_3m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_3m (3-month horizon RS rating, shared universe)',
    `rs_rating_6m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_6m (6-month horizon RS rating, shared universe)',
    `rs_rating_12m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_12m (12-month horizon RS rating, shared universe)',
    `sma10d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma21d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma50d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma200d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `avg_rs_rating` Nullable(Float64) COMMENT 'From industry_group_strength',
    `industry_group_rank` Nullable(Float64) COMMENT 'From industry_group_strength, for the ticker\'s industry label in the latest classification snapshot on or before the session. Past sessions use, in effect, today\'s industry labels; classification_pit is the guard (ADR 0047 rule 4, 0106 rule 3)',
    `minervini_tt_score_full` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_full',
    `minervini_tt_score_light` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_light',
    `minervini_tt_score_enhanced` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_score_enhanced',
    `minervini_tt_all_conditions_full` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_full',
    `minervini_tt_all_conditions_light` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_light',
    `minervini_tt_all_conditions_enhanced` UInt8 DEFAULT 0 COMMENT 'From minervini_trend_template.tt_all_conditions_enhanced',
    `security_type` LowCardinality(String) DEFAULT 'unknown' COMMENT 'Instrument type mapped from the point-in-time category (ADR 0016 mapping v1, ADR 0047): common_stock, adr, etf, etn, cef, index, preferred, warrant, unit, other, unknown',
    `closeunadj` Nullable(Float64) COMMENT 'Close - unadjusted, as traded (Sharadar SEP/SFP closeunadj via daily_prices)',
    `marketcap` Nullable(Float64) COMMENT 'Market capitalization in USD millions (Sharadar DAILY marketcap); NULL where DAILY has no row',
    `adv20_dollar` Nullable(Float64) COMMENT 'Average daily dollar volume over the last 20 sessions: avg(daily_metrics.close * daily_metrics.volume); split-adjusted price x split-adjusted volume equals traded dollars',
    `famaindustry` String COMMENT 'Fama-French industry (Sharadar tickers.famaindustry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `sicsector` String COMMENT 'SIC sector (Sharadar tickers.sicsector) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `sicindustry` String COMMENT 'SIC industry (Sharadar tickers.sicindustry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none; the key joining industry_group_strength',
    `classification_pit` Bool DEFAULT false COMMENT 'True when the classification snapshot this row read was observed within one session of its date: observed_on on or after the snapshot date and no later than the next weekday (ADR 0047 rule 4). False for a seed, a backfill, a rewritten row or no snapshot. Never unknown.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'L7 delivery_projection: price/tech spine for daily_screener_v2 (Episode A2 M2)';

-- Managed transform view for target: screener_price_tech_daily
-- =============================================================================
-- TRANSFORM: Populate screener_price_tech_daily (L7 delivery_projection)
-- =============================================================================
--
-- =============================================================================
DROP VIEW IF EXISTS xform_screener_price_tech_daily;

CREATE VIEW IF NOT EXISTS xform_screener_price_tech_daily (
    `ticker`,
    `date`,
    `lastupdated`,
    `company_name`,
    `sector`,
    `industry`,
    `exchange`,
    `currency`,
    `category`,
    `open`,
    `high`,
    `low`,
    `close`,
    `volume`,
    `openadj`,
    `highadj`,
    `lowadj`,
    `closeadj`,
    `sma10d`,
    `sma20d`,
    `sma50d`,
    `sma150d`,
    `sma200d`,
    `sma200_lag_30d`,
    `ema21d`,
    `ema50d`,
    `ema30d`,
    `ema130d`,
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
    `sma10d_trend`,
    `sma20d_trend`,
    `sma50d_trend`,
    `sma150d_trend`,
    `sma200d_trend`,
    `sma50d_slope_20d`,
    `sma200d_slope_20d`,
    `perf_5d`,
    `perf_10d`,
    `perf_1m`,
    `perf_3m`,
    `perf_6m`,
    `perf_1y`,
    `total_return_5d`,
    `total_return_10d`,
    `total_return_1m`,
    `total_return_3m`,
    `total_return_6m`,
    `total_return_1y`,
    `price_vs_sma50`,
    `price_vs_sma150`,
    `price_vs_sma200`,
    `price_vs_sma20`,
    `price_vs_52w_high`,
    `price_vs_52w_low`,
    `sma200d_rising_30d`,
    `sma200d_rising_150d`,
    `sma20d_crossover_up`,
    `price_above_sma20d`,
    `price_above_sma50d`,
    `price_above_sma150d`,
    `price_above_sma200d`,
    `sma50d_above_sma150d`,
    `sma50d_above_sma200d`,
    `sma150d_above_sma200d`,
    `price_30pct_above_52w_low`,
    `price_70pct_above_52w_low`,
    `price_within_25pct_52w_high`,
    `stage_code`,
    `stage_duration`,
    `stage_slope30_atr`,
    `breakout_signal`,
    `vcp_consolidation_days_5pct_30d`,
    `vcp_atr_compression_5d_90d`,
    `vcp_volume_dryup_5d_90d`,
    `vcp_tightness_5d_90d`,
    `vcp_proximity_90d`,
    `vcp_max_drawdown_90d`,
    `rs_rating`,
    `rs_rating_1m`,
    `rs_rating_3m`,
    `rs_rating_6m`,
    `rs_rating_12m`,
    `sma10d_rs_rating`,
    `sma21d_rs_rating`,
    `sma50d_rs_rating`,
    `sma200d_rs_rating`,
    `avg_rs_rating`,
    `industry_group_rank`,
    `minervini_tt_score_full`,
    `minervini_tt_score_light`,
    `minervini_tt_score_enhanced`,
    `minervini_tt_all_conditions_full`,
    `minervini_tt_all_conditions_light`,
    `minervini_tt_all_conditions_enhanced`,
    `security_type`,
    `closeunadj`,
    `marketcap`,
    `adv20_dollar`,
    `famaindustry`,
    `sicsector`,
    `sicindustry`,
    `classification_pit`
)
COMMENT '{"order":120,"target":"screener_price_tech_daily","sources":["daily_metrics","ema_daily","daily_metrics_derived","daily_prices","daily","tickers","ticker_classification_daily","relative_strength","industry_group_strength","minervini_trend_template"],"chunk_size":"1w","grain":"ticker","scoped_chunk_size":"12m","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["open","high","low","close","volume","openadj","highadj","lowadj","closeadj","sma10d","sma20d","sma50d","sma150d","sma200d","high_5d","high_30d","high_90d","high_52w","low_5d","low_30d","low_90d","low_52w","avg_vol_5d","avg_vol_20d","avg_vol_30d","avg_vol_50d","avg_vol_60d","avg_vol_90d","true_range","atr_5","atr_14","atr_21","atr_14_pct"],"ema_daily":["ema21d","ema50d"],"daily_metrics_derived":["sma10d_trend","sma20d_trend","sma50d_trend","sma150d_trend","sma200d_trend","sma50d_slope_20d","sma200d_slope_20d","perf_5d","perf_10d","perf_1m","perf_3m","perf_6m","perf_1y","total_return_5d","total_return_10d","total_return_1m","total_return_3m","total_return_6m","total_return_1y","price_vs_sma50","price_vs_sma150","price_vs_sma200","price_vs_52w_high","price_vs_sma20","price_vs_52w_low","vcp_tightness_5d_90d","vcp_volume_dryup_5d_90d","vcp_proximity_90d","vcp_atr_compression_5d_90d","vcp_max_drawdown_90d","vcp_consolidation_days_5pct_30d","breakout_signal","sma200_lag_30d","sma200d_rising_30d","sma200d_rising_150d","sma20d_crossover_up","price_above_sma20d","price_above_sma50d","price_above_sma150d","price_above_sma200d","sma50d_above_sma150d","sma50d_above_sma200d","sma150d_above_sma200d","price_30pct_above_52w_low","price_70pct_above_52w_low","price_within_25pct_52w_high","stage_code","stage_duration","stage_slope30_atr"],"daily_prices":["closeunadj"],"daily":["marketcap"],"tickers":["ticker","name","currency"],"ticker_classification_daily":["sector","industry","famaindustry","sicsector","sicindustry","exchange","category","observed_on","lastupdated"],"relative_strength":["rs_rating","rs_rating_12m","rs_rating_6m","rs_rating_3m","rs_rating_1m","sma10d_rs_rating","sma21d_rs_rating","sma50d_rs_rating","sma200d_rs_rating"],"industry_group_strength":["avg_rs_rating","industry_group_rank"],"minervini_trend_template":["tt_score_full","tt_score_light","tt_score_enhanced","tt_all_conditions_full","tt_all_conditions_light","tt_all_conditions_enhanced"]}}'
AS
SELECT
    dm.ticker AS ticker,
    dm.date AS date,
    now() AS lastupdated,
    coalesce(t.name, '') AS company_name,
    c.sector AS sector,
    c.industry AS industry,
    c.exchange AS exchange,
    coalesce(t.currency, '') AS currency,
    c.category AS category,
    dm.open AS `open`,
    dm.high AS `high`,
    dm.low AS `low`,
    dm.close AS close,
    dm.volume AS volume,
    dm.openadj AS `openadj`,
    dm.highadj AS `highadj`,
    dm.lowadj AS `lowadj`,
    dm.closeadj AS `closeadj`,
    dm.sma10d,
    dm.sma20d,
    dm.sma50d,
    dm.sma150d,
    dm.sma200d,
    dmd.sma200_lag_30d AS `sma200_lag_30d`,
    ed.ema21d AS ema21d,
    ed.ema50d AS ema50d,
    CAST(NULL AS Nullable(Float64)) AS ema30d,
    CAST(NULL AS Nullable(Float64)) AS ema130d,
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
    dmd.sma10d_trend,
    dmd.sma20d_trend,
    dmd.sma50d_trend,
    dmd.sma150d_trend,
    dmd.sma200d_trend AS `sma200d_trend`,
    dmd.sma50d_slope_20d AS `sma50d_slope_20d`,
    dmd.sma200d_slope_20d,
    dmd.perf_5d,
    dmd.perf_10d,
    dmd.perf_1m,
    dmd.perf_3m,
    dmd.perf_6m,
    dmd.perf_1y,
    dmd.total_return_5d,
    dmd.total_return_10d,
    dmd.total_return_1m,
    dmd.total_return_3m,
    dmd.total_return_6m,
    dmd.total_return_1y,
    dmd.price_vs_sma50,
    dmd.price_vs_sma150,
    dmd.price_vs_sma200,
    dmd.price_vs_sma20,
    dmd.price_vs_52w_high,
    dmd.price_vs_52w_low,
    dmd.sma200d_rising_30d AS `sma200d_rising_30d`,
    dmd.sma200d_rising_150d AS `sma200d_rising_150d`,
    dmd.sma20d_crossover_up AS `sma20d_crossover_up`,
    dmd.price_above_sma20d AS `price_above_sma20d`,
    dmd.price_above_sma50d AS `price_above_sma50d`,
    dmd.price_above_sma150d AS `price_above_sma150d`,
    dmd.price_above_sma200d AS `price_above_sma200d`,
    dmd.sma50d_above_sma150d AS `sma50d_above_sma150d`,
    dmd.sma50d_above_sma200d AS `sma50d_above_sma200d`,
    dmd.sma150d_above_sma200d AS `sma150d_above_sma200d`,
    dmd.price_30pct_above_52w_low AS `price_30pct_above_52w_low`,
    dmd.price_70pct_above_52w_low AS `price_70pct_above_52w_low`,
    dmd.price_within_25pct_52w_high AS `price_within_25pct_52w_high`,
    dmd.stage_code AS `stage_code`,
    dmd.stage_duration AS `stage_duration`,
    dmd.stage_slope30_atr AS `stage_slope30_atr`,
    dmd.breakout_signal,
    dmd.vcp_consolidation_days_5pct_30d AS `vcp_consolidation_days_5pct_30d`,
    dmd.vcp_atr_compression_5d_90d AS `vcp_atr_compression_5d_90d`,
    dmd.vcp_volume_dryup_5d_90d AS `vcp_volume_dryup_5d_90d`,
    dmd.vcp_tightness_5d_90d AS `vcp_tightness_5d_90d`,
    dmd.vcp_proximity_90d AS `vcp_proximity_90d`,
    dmd.vcp_max_drawdown_90d AS `vcp_max_drawdown_90d`,
    rs.rs_rating,
    rs.rs_rating_1m,
    rs.rs_rating_3m,
    rs.rs_rating_6m,
    rs.rs_rating_12m,
    rs.sma10d_rs_rating,
    rs.sma21d_rs_rating,
    rs.sma50d_rs_rating,
    rs.sma200d_rs_rating,
    igs.avg_rs_rating,
    igs.industry_group_rank,
    coalesce(mttt.tt_score_full, 0) AS minervini_tt_score_full,
    coalesce(mttt.tt_score_light, 0) AS minervini_tt_score_light,
    coalesce(mttt.tt_score_enhanced, 0) AS minervini_tt_score_enhanced,
    coalesce(mttt.tt_all_conditions_full, 0) AS minervini_tt_all_conditions_full,
    coalesce(mttt.tt_all_conditions_light, 0) AS minervini_tt_all_conditions_light,
    coalesce(mttt.tt_all_conditions_enhanced, 0) AS minervini_tt_all_conditions_enhanced,
    multiIf(
        c.category = '', 'unknown',
        stc.security_type != '', stc.security_type,
        'other'
    ) AS security_type,
    dp.closeunadj,
    -- Unmatched LEFT JOIN rows carry the key default (''), not NULL.
    if(dly.ticker = '', NULL, dly.marketcap) AS marketcap,
    dv.adv20_dollar,
    c.famaindustry AS famaindustry,
    c.sicsector AS sicsector,
    c.sicindustry AS sicindustry,
    -- ADR 0047 rule 4. An unmatched ASOF row carries the key default (ticker '').
    c.ticker != ''
        AND c.observed_on >= c.date
        AND c.observed_on <= addDays(c.date, multiIf(toDayOfWeek(c.date) = 5, 3, toDayOfWeek(c.date) = 6, 2, 1))
        AS classification_pit
FROM daily_metrics AS dm FINAL
LEFT JOIN daily_metrics_derived AS dmd FINAL
    ON dm.ticker = dmd.ticker AND dm.date = dmd.date
   AND dmd.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dmd.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN ema_daily AS ed FINAL
    ON dm.ticker = ed.ticker AND dm.date = ed.date
   AND ed.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND ed.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN daily_prices AS dp FINAL
    ON dm.ticker = dp.ticker AND dm.date = dp.date
   AND dp.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dp.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN daily AS dly FINAL
    ON dm.ticker = dly.ticker AND dm.date = dly.date
   AND dly.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dly.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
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
LEFT JOIN (SELECT * FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds')) AS t
    ON dm.ticker = t.ticker
-- ADR 0047: classification as Sharadar listed it on the data date, the latest snapshot
-- on or before it. A ticker with none reads empty labels and classification_pit false.
-- The right side is the chunk's snapshots plus each ticker's latest one before the
-- chunk, which is all an ASOF lookup in the chunk can pick; it keeps the join small.
-- UNION ALL matches columns by position; the second part's names differ from the
-- source columns so no alias shadows a column it reads.
ASOF LEFT JOIN (
    SELECT ticker, date, sector, industry, exchange, category, famaindustry, sicsector, sicindustry, observed_on
    FROM ticker_classification_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    UNION ALL
    SELECT
        ticker,
        max(date) AS last_date,
        argMax(sector, (date, lastupdated)) AS last_sector,
        argMax(industry, (date, lastupdated)) AS last_industry,
        argMax(exchange, (date, lastupdated)) AS last_exchange,
        argMax(category, (date, lastupdated)) AS last_category,
        argMax(famaindustry, (date, lastupdated)) AS last_famaindustry,
        argMax(sicsector, (date, lastupdated)) AS last_sicsector,
        argMax(sicindustry, (date, lastupdated)) AS last_sicindustry,
        argMax(observed_on, (date, lastupdated)) AS last_observed_on
    FROM ticker_classification_daily
    WHERE date < toDate({chunk_start_date:String})
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    GROUP BY ticker
) AS c
    ON c.ticker = dm.ticker AND dm.date >= c.date
LEFT JOIN (
    -- security_type mapping v1 (ADR 0016): Sharadar TICKERS category -> security_type.
    -- Unlisted categories map to 'other'; a blank category (ticker missing from
    -- TICKERS) maps to 'unknown'. Changing it requires repopulating this table.
    SELECT category, security_type
    FROM values(
        'category String, security_type String',
        ('Domestic Common Stock', 'common_stock'),
        ('Domestic Common Stock Primary Class', 'common_stock'),
        ('Domestic Common Stock Secondary Class', 'common_stock'),
        ('Canadian Common Stock', 'common_stock'),
        ('Canadian Common Stock Primary Class', 'common_stock'),
        ('Canadian Common Stock Secondary Class', 'common_stock'),
        ('ADR Common Stock', 'adr'),
        ('ADR Common Stock Primary Class', 'adr'),
        ('ADR Common Stock Secondary Class', 'adr'),
        ('ETF', 'etf'),
        ('ETMF', 'etf'),
        ('ETN', 'etn'),
        ('CEF', 'cef'),
        ('IDX', 'index'),
        ('Domestic Preferred Stock', 'preferred'),
        ('ADR Preferred Stock', 'preferred'),
        ('Canadian Preferred Stock', 'preferred'),
        ('CEF Preferred', 'preferred'),
        ('Domestic Common Stock Warrant', 'warrant'),
        ('ADR Common Stock Warrant', 'warrant'),
        ('Canadian Common Stock Warrant', 'warrant'),
        ('CEF Warrant', 'warrant'),
        ('UNIT', 'unit'),
        ('ETD', 'other'),
        ('MF', 'other')
    )
) AS stc
    ON c.category = stc.category
LEFT JOIN relative_strength AS rs FINAL
    ON dm.ticker = rs.ticker AND dm.date = rs.date
   AND rs.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND rs.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN industry_group_strength AS igs FINAL
    ON dm.date = igs.date AND c.sicindustry = igs.industry
   AND igs.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
LEFT JOIN minervini_trend_template AS mttt FINAL
    ON dm.ticker = mttt.ticker AND dm.date = mttt.date
   AND mttt.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND mttt.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
WHERE dm.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
  AND dm.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}));
