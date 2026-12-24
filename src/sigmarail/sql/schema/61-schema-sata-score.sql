-- Schema for the SATA (Stage Analysis Technical Attribute) Score table
-- This table stores the daily SATA score for each ticker, which is a quantitative
-- measure of how well a stock conforms to the Stage 2 uptrend criteria.
-- The SATA score is a 0-10 scale based on the number of Stage 2 criteria met.

CREATE TABLE IF NOT EXISTS sata_score
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'The date the score was calculated for',
    `sata_score` UInt8 COMMENT 'The SATA score (0-10), representing the number of met criteria',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: sata_score
-- Populates the sata_score table with the Stage Analysis Technical Attribute score.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
-- NORMALIZATION POLICY (Option A):
--   - SATA checks are based on split-adjusted daily_metrics.close vs split-adjusted SMAs/highs/lows.
--   - Adjusted fields remain available in daily_metrics for analytics but are not used for SATA scoring.
--
DROP VIEW IF EXISTS xform_sata_score;

CREATE VIEW IF NOT EXISTS xform_sata_score (
    ticker,
    date,
    sata_score,
    lastupdated
)
COMMENT '{"order":61,"target":"sata_score","sources":["daily_metrics","relative_strength"],"chunk_size":"6m","grain":"date","lookback":"45d","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["close","sma50d","sma150d","sma200d","high_52w","low_52w"],"relative_strength":["rs_rating"]}}'
AS
WITH
-- lagInFrame windows evaluate on the post-WHERE row set, so the lag input must
-- be padded (>=21 sessions; 45d covers holiday-thinned months) and the emit
-- filter applied only after the lag is computed — otherwise the first ~20
-- emitted sessions per ticker under-count.
daily_lagged AS (
    SELECT
        d.ticker,
        d.date,
        d.`close`,
        d.sma200d,
        d.sma150d,
        d.sma50d,
        d.low_52w,
        d.high_52w,
        lagInFrame(d.sma200d, 20) OVER (PARTITION BY d.ticker ORDER BY d.date) AS sma200d_lag_20d
    FROM daily_metrics AS d FINAL
    WHERE d.date BETWEEN addDays(toDate({chunk_start_date:String}), -45) AND toDate({chunk_end_date:String})
)
SELECT
    l.ticker AS ticker,
    l.date AS date,
    (
        (l.`close` > l.sma200d) +
        (l.`close` > l.sma150d) +
        (l.sma150d > l.sma200d) +
        (l.sma200d > l.sma200d_lag_20d) +
        (l.`close` > l.sma50d) +
        (l.`close` > l.low_52w * 1.25) +
        (l.`close` > l.high_52w * 0.75) +
        (rs.rs_rating > 70)
        -- Point 9 for RS Line trend and Point 10 for Industry Rank are more complex
        -- and will be added in a future iteration. This provides an 8-point version for now.
    ) AS sata_score,
    now() as lastupdated
FROM daily_lagged l
LEFT JOIN relative_strength AS rs FINAL ON l.ticker = rs.ticker AND l.date = rs.date
WHERE l.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String};
