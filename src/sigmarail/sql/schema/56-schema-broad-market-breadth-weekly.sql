-- Weekly Market Breadth Indicators
-- This table stores weekly aggregated market breadth metrics for the S&P 500.
CREATE TABLE IF NOT EXISTS broad_market_breadth_weekly
(
    `date` Date COMMENT 'The start date of the week (Monday)',
    `pct_sp500_above_sma40w` Nullable(Float64) COMMENT 'Percentage of S&P 500 stocks with price above their 40-week SMA.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: broad_market_breadth_weekly
-- Weekly Broad Market Breadth Transform
-- This transform calculates the percentage of S&P 500 stocks trading
-- above their 40-week simple moving average.
-- Expects ClickHouse parameters: chunk_start_date, chunk_end_date
--
-- CLOSED WEEKS ONLY: Same rule as weekly_metrics (Mon + 4 days <= max trading date).
--
-- MEMBERS: a ticker counts from its start date through its last member day; a current
-- member (end unknown, NULL) counts on every week from its start (ADR 0130).
--
DROP VIEW IF EXISTS xform_broad_market_breadth_weekly;

CREATE VIEW IF NOT EXISTS xform_broad_market_breadth_weekly (
    date,
    pct_sp500_above_sma40w
)
COMMENT '{"order":56,"target":"broad_market_breadth_weekly","sources":["weekly_metrics","sp500_membership_periods","daily_price_sequence"],"chunk_size":"12m","grain":"date","lookback":"all","lookahead_sessions":5,"benchmarks":[],"reads":{"weekly_metrics":["close","sma40w"],"sp500_membership_periods":["ticker","member_start_date","member_end_date"],"daily_price_sequence":[]}}'
AS
WITH
sp500_weekly_metrics AS (
    SELECT
        wm.date AS date,
        wm.close,
        wm.sma40w
    FROM weekly_metrics AS wm FINAL
    INNER JOIN sp500_membership_periods AS sp FINAL ON wm.ticker = sp.ticker
        AND wm.date >= sp.member_start_date
        AND (sp.member_end_date IS NULL OR wm.date <= sp.member_end_date)
    WHERE
        wm.date BETWEEN toMonday(toDate({chunk_start_date:String})) AND toMonday(toDate({chunk_end_date:String}))
        AND wm.sma40w IS NOT NULL
)
SELECT
    date,
    countIf(close > sma40w) / count(*) * 100 AS pct_sp500_above_sma40w
FROM sp500_weekly_metrics
GROUP BY date
HAVING date + toIntervalDay(4) <= (SELECT max(date) FROM daily_price_sequence FINAL)
ORDER BY date;
