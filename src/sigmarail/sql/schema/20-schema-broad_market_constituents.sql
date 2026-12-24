-- Defines the schema for the broad_market_constituents table.
-- This table stores a daily record for each ticker that meets the broad market criteria on that specific day.
CREATE TABLE IF NOT EXISTS broad_market_constituents
(
    `date` Date COMMENT 'The specific date the ticker met the criteria.',
    `ticker` LowCardinality(String) COMMENT 'Ticker Symbol.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (date, ticker)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: broad_market_constituents
-- Populates sigmarail.broad_market_constituents with daily records of tickers meeting broad market criteria.
-- This transform runs once for the entire dataset (no chunking).
--
-- NORMALIZATION POLICY (ADR 0020, ADR 0032):
--   - The $10 price floor compares closeunadj, the close as traded.
--   - The share-volume floor compares shares as traded: split-adjusted volume
--     times close / closeunadj undoes the split adjustment.
--   - The dollar-volume floor uses close × volume, which splits do not change.
--   Membership on a past date therefore does not change when Sharadar restates
--   a ticker's history after a split or dividend.
--
DROP VIEW IF EXISTS xform_broad_market_constituents;

CREATE VIEW IF NOT EXISTS xform_broad_market_constituents (
    date,
    ticker
)
COMMENT '{"order":0,"target":"broad_market_constituents","sources":["sep","tickers","security_type_map","actions"],"source_timestamp_column":"lastupdated","target_timestamp_column":"none","max_partitions_per_insert_block":400,"grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"sep":["close","volume","closeunadj"],"tickers":["ticker","exchange","category","relatedtickers","currency","firstpricedate","lastpricedate","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH volume_20d AS (
    SELECT
        ticker,
        date,
        closeunadj,
        volume,
        avg(if(closeunadj > 0, volume * `close` / closeunadj, volume)) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_vol_20d,
        avg(`close` * volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS adv20_dollar
    FROM sep FINAL
)
SELECT
    v.date,
    v.ticker
FROM volume_20d AS v
INNER JOIN admitted_tickers AS t ON v.ticker = t.ticker
WHERE
    v.closeunadj >= 10.0
    AND v.avg_vol_20d >= 400000
    AND v.adv20_dollar >= 20000000
    AND t.exchange IN ('NASDAQ', 'NYSE', 'NYSE ARCA', 'NYSE MKT', 'BATS')
    AND t.currency = 'USD'
    AND NOT startsWith(v.ticker, '^')
    AND (t.shell_from IS NULL OR v.date < t.shell_from OR v.date >= t.admitted_from)
    AND lowerUTF8(t.category) LIKE '%domestic%'  -- IBD: Exclude Canadian stocks, focus on US market
    AND lowerUTF8(t.relatedtickers) NOT LIKE '%etf%'
    AND toDateOrNull(t.firstpricedate) > CAST('1000-01-01' AS Date) AND v.date >= toDateOrNull(t.firstpricedate)
    AND toDateOrNull(t.lastpricedate) > CAST('1000-01-01' AS Date) AND v.date <= toDateOrNull(t.lastpricedate)
GROUP BY v.date, v.ticker
ORDER BY v.date, v.ticker;
