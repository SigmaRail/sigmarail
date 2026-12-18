-- Schema for broad_market_breadth table
-- Stores market breadth indicators for a custom defined broad market universe.

CREATE TABLE IF NOT EXISTS broad_market_breadth
(
    `date` Date COMMENT 'Trading date for which the breadth metrics are calculated',
    `pct_above_sma20d` Float64 COMMENT 'Percentage of stocks in the custom universe above their 20-day SMA',
    `pct_above_sma50d` Float64 COMMENT 'Percentage of stocks in the custom universe above their 50-day SMA',
    `pct_above_sma200d` Float64 COMMENT 'Percentage of stocks in the custom universe above their 200-day SMA',
    `pct_above_sma20d_sma5` Float64 COMMENT '5-day average of pct_above_sma20d',
    `pct_above_sma50d_sma5` Float64 COMMENT '5-day average of pct_above_sma50d',
    `pct_above_sma200d_sma5` Float64 COMMENT '5-day average of pct_above_sma200d',
    `pct_new_highs` Float64 COMMENT 'Percentage of stocks in the custom universe making new 52-week highs',
    `pct_new_lows` Float64 COMMENT 'Percentage of stocks in the custom universe making new 52-week lows',
    `pct_near_52w_low` Float64 COMMENT 'Percentage of stocks in the custom universe making new 52-week lows',
    `pct_near_52w_high` Float64 COMMENT 'Percentage of stocks in the custom universe making new 52-week highs',
    `last_populated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp when this record was calculated and inserted',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(last_populated)
PARTITION BY toYYYYMM(date)
ORDER BY (date)
SETTINGS index_granularity = 8192
COMMENT 'Stores daily market breadth indicators for a custom broad market universe (e.g., non-penny, major exchange stocks).';

-- Managed transform view for target: broad_market_breadth
-- Populates the daily broad_market_breadth table
--
-- NORMALIZATION POLICY (Option A):
--   - Breadth percentages (above SMA, near 52w high/low) are computed using split-adjusted daily_metrics.close.
--   - This keeps market breadth consistent with the core technical signal series used elsewhere.
--
DROP VIEW IF EXISTS xform_broad_market_breadth;

CREATE VIEW IF NOT EXISTS xform_broad_market_breadth (
    date,
    pct_near_52w_high,
    pct_near_52w_low,
    pct_above_sma20d,
    pct_above_sma50d,
    pct_above_sma200d,
    pct_above_sma20d_sma5,
    pct_above_sma50d_sma5,
    pct_above_sma200d_sma5
)
COMMENT '{"order":54,"target":"broad_market_breadth","sources":["daily_metrics","broad_market_constituents"],"chunk_size":"12m","target_timestamp_column":"last_populated","grain":"date","lookback":4,"lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["close","sma20d","sma50d","sma200d","high_52w","low_52w"],"broad_market_constituents":[]}}'
AS
WITH
MarketBreadthDaily AS (
    SELECT
        dm.date AS calc_date,
        countIf(dm.`close` > dm.high_52w * 0.9) / nullIf(countDistinct(dm.ticker), 0) AS pct_near_52w_high,
        countIf(dm.`close` < dm.low_52w * 1.1) / nullIf(countDistinct(dm.ticker), 0) AS pct_near_52w_low,
        -- Use SMA-ready denominators to avoid denominator drift
        countIf(dm.sma20d IS NOT NULL AND dm.`close` > dm.sma20d) / nullIf(countIf(dm.sma20d IS NOT NULL), 0) AS pct_above_sma20d,
        countIf(dm.sma50d IS NOT NULL AND dm.`close` > dm.sma50d) / nullIf(countIf(dm.sma50d IS NOT NULL), 0) AS pct_above_sma50d,
        countIf(dm.sma200d IS NOT NULL AND dm.`close` > dm.sma200d) / nullIf(countIf(dm.sma200d IS NOT NULL), 0) AS pct_above_sma200d
    FROM daily_metrics AS dm FINAL
    JOIN broad_market_constituents AS bmc ON dm.ticker = bmc.ticker AND dm.date = bmc.date
    WHERE dm.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
    GROUP BY dm.date
),
Smoothed AS (
    SELECT
        calc_date,
        pct_near_52w_high,
        pct_near_52w_low,
        pct_above_sma20d,
        pct_above_sma50d,
        pct_above_sma200d,
        avg(pct_above_sma20d) OVER (ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma20d_sma5,
        avg(pct_above_sma50d) OVER (ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma50d_sma5,
        avg(pct_above_sma200d) OVER (ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma200d_sma5
    FROM MarketBreadthDaily
)
SELECT
    calc_date,
    pct_near_52w_high,
    pct_near_52w_low,
    pct_above_sma20d,
    pct_above_sma50d,
    pct_above_sma200d,
    pct_above_sma20d_sma5,
    pct_above_sma50d_sma5,
    pct_above_sma200d_sma5
FROM Smoothed;
