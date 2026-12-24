-- Schema for industry_group_strength table
-- This table stores the calculated relative strength for each industry group.
CREATE TABLE IF NOT EXISTS industry_group_strength
(
    `date` Date COMMENT 'Date of the calculation.',
    `industry` String COMMENT 'The industry group name, derived from tickers.sicindustry.',
    `avg_rs_rating` Nullable(Float64) COMMENT 'The average rs_rating of all stocks in the industry group for that day.',
    `industry_group_rank` Nullable(Float64) COMMENT 'The percentile rank of the industry group\'s avg_rs_rating against all other groups for that day (0-100).',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (industry, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: industry_group_strength
-- =============================================================================
-- Populates industry_group_strength for a given date chunk.
-- Expects parameters: chunk_start_date, chunk_end_date
--
-- =============================================================================
--
DROP VIEW IF EXISTS xform_industry_group_strength;

CREATE VIEW IF NOT EXISTS xform_industry_group_strength (
    date,
    industry,
    avg_rs_rating,
    industry_group_rank
)
COMMENT '{"order":55,"target":"industry_group_strength","sources":["relative_strength","ticker_classification_daily"],"chunk_size":"12m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"relative_strength":["rs_rating"],"ticker_classification_daily":["sicindustry"]}}'
AS
WITH
industry_daily_rs AS (
    SELECT
        c.sicindustry AS industry,
        rs.date AS date,
        avg(rs.rs_rating) AS avg_daily_rs_rating
    FROM relative_strength AS rs FINAL
    -- PIT labels via daily classification snapshots (#164) — no lookahead
    -- from current-state tickers.
    ASOF LEFT JOIN ticker_classification_daily AS c FINAL
        ON c.ticker = rs.ticker AND rs.date >= c.date
    WHERE rs.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND c.sicindustry IS NOT NULL
      AND c.sicindustry != ''
    GROUP BY
        c.sicindustry,
        rs.date
)
SELECT
    date,
    industry,
    avg_daily_rs_rating AS avg_rs_rating,
    percent_rank() OVER (PARTITION BY date ORDER BY avg_daily_rs_rating ASC) * 100 AS industry_group_rank
FROM industry_daily_rs;
