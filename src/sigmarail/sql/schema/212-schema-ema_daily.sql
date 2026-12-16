-- Daily EMA state table (#1265; ADR 0057 rule 3, ADR 0060 rules 1, 2 and 4).
--
-- ema21d and ema50d exactly as xform_daily_metrics computes them (02-schema-daily_metrics.sql),
-- with the fold's state stored so that a run extends each ticker from its stored previous row
-- instead of re-reading the ticker's whole price history.
--
-- Not in schema-manifest.json yet: the schema loader does not apply this file and populate does
-- not run its view. daily_metrics still computes its own ema21d and ema50d; moving it onto this
-- table is the next step of #1265.

CREATE TABLE IF NOT EXISTS ema_daily
(
    `ticker` String COMMENT 'Ticker symbol',
    `date` Date COMMENT 'Trading date: a session of daily_price_sequence on which the ticker has a split-adjusted close',
    `close` Float64 COMMENT 'Internal fold state (ADR 0060 rule 2): the split-adjusted close (sep.close or sfp.close) the fold read on this row. A run resumes from this row only while the source close for the date still equals it',
    `ema21d` Nullable(Float64) COMMENT '21-session EMA of split-adjusted close (ADR 0022): alpha 2/22, seeded with the 21-session SMA of close on the ticker''s 21st price row; NULL before it',
    `ema50d` Nullable(Float64) COMMENT '50-session EMA of split-adjusted close (ADR 0057): alpha 2/51, seeded with the 50-session SMA of close on the ticker''s 50th price row; NULL before it',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
-- Yearly, not monthly: a restated ticker rewrites its whole history in one INSERT, which spans
-- about 30 years and would exceed ClickHouse's 100 partitions per INSERT block if monthly.
PARTITION BY toYear(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: ema_daily
--
-- The fold, in the closed form of 02-schema-daily_metrics.sql:
--   E(m) = beta^(m-c) * (A * beta^c + alpha * sum over 0 < j <= m of x(j) * beta^(c-j)),
-- beta = 1 - alpha, m = price rows after an anchor of value A, c = half the ticker's row count in
-- this pass. The price rows are the ones daily_metrics keeps: SEP rows of tickers labelled
-- SEP/stocks and SFP rows of tickers labelled SFP/funds, on daily_price_sequence sessions, with a
-- close.
--
-- Each ticker with price rows in the chunk takes one of two anchors:
--   * Seeded: the stored row on the ticker's last price row before the chunk, found within the
--     60 sessions before the chunk. It is valid only when its stored close equals today's source
--     close (a split restates every earlier close, so a restated ticker fails this) and both EMAs
--     are not NULL. Only the chunk's rows fold, and only they are written.
--   * Whole series: otherwise (a new or young ticker, a restated ticker, no stored row, or a gap
--     of more than 60 sessions). The ticker's whole history up to the chunk end is read, each
--     EMA is anchored on the SMA of its first N rows, and every row up to the chunk end is
--     written, so the stored history of a restated ticker is replaced in the same run.
-- Both anchors give the same values (tests/test_ema_state_table.py).
--
-- Memory: a whole-series pass holds every row of its tickers, so a full-history build runs in
-- ticker batches (ADR 0060 rule 4): "ticker_batch" in the COMMENT, under "max_memory_usage".
-- {force_refresh:UInt8} = 1 writes every ticker in the chunk even when its stored rows are as new
-- as its source rows; it does not discard the stored seed.
DROP VIEW IF EXISTS xform_ema_daily;

CREATE VIEW IF NOT EXISTS xform_ema_daily (
    ticker,
    date,
    close,
    ema21d,
    ema50d,
    lastupdated
)
COMMENT '{"order":1,"target":"ema_daily","sources":["sep","tickers","sfp","daily_price_sequence"],"chunk_size":"1w","ticker_batch":2000,"max_memory_usage":3000000000,"grain":"ticker","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"sep":["close","lastupdated"],"tickers":["ticker"],"sfp":["close","lastupdated"],"daily_price_sequence":["date"],"ema_daily":["close","ema21d","ema50d","lastupdated"]}}'
AS
WITH
-- Lower bound of the seed lookup: the 60th session before the chunk.
seed_window AS (
    SELECT min(date) AS seed_from
    FROM (
        SELECT date FROM daily_price_sequence FINAL
        WHERE date < toDate({chunk_start_date:String})
        ORDER BY date DESC
        LIMIT 60
    )
),
-- The ticker's price rows between the seed bound and the chunk end.
recent_rows AS (
    SELECT ticker, date, toFloat64(assumeNotNull(`close`)) AS x, lastupdated
    FROM (
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`, p.lastupdated AS lastupdated
        FROM sep AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE p.date BETWEEN (SELECT seed_from FROM seed_window) AND toDate({chunk_end_date:String})
          AND p.`close` IS NOT NULL
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
        UNION ALL
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`, p.lastupdated AS lastupdated
        FROM sfp AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE p.date BETWEEN (SELECT seed_from FROM seed_window) AND toDate({chunk_end_date:String})
          AND p.`close` IS NOT NULL
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
    )
    WHERE date IN (SELECT date FROM daily_price_sequence FINAL)
),
-- Tickers with price rows in the chunk whose stored rows are missing or older than the source.
chunk_tickers AS (
    SELECT s.ticker AS ticker
    FROM (
        SELECT ticker, count() AS n, max(lastupdated) AS source_updated
        FROM recent_rows
        WHERE date >= toDate({chunk_start_date:String})
        GROUP BY ticker
    ) AS s
    LEFT JOIN (
        SELECT ticker, count() AS n, max(lastupdated) AS stored_updated
        FROM ema_daily FINAL
        WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, ticker))
        GROUP BY ticker
    ) AS e ON e.ticker = s.ticker
    WHERE {force_refresh:UInt8} = 1 OR e.n = 0 OR s.n > e.n OR s.source_updated > e.stored_updated
),
prev_row AS (
    SELECT ticker, max(date) AS prev_date, argMax(x, date) AS prev_x
    FROM recent_rows
    WHERE date < toDate({chunk_start_date:String})
      AND ticker IN (SELECT ticker FROM chunk_tickers)
    GROUP BY ticker
),
seed AS (
    SELECT p.ticker AS ticker, assumeNotNull(e.ema21d) AS a21, assumeNotNull(e.ema50d) AS a50
    FROM prev_row AS p
    INNER JOIN (
        SELECT ticker, date, `close`, ema21d, ema50d
        FROM ema_daily FINAL
        WHERE date >= (SELECT seed_from FROM seed_window)
          AND date < toDate({chunk_start_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, ticker))
    ) AS e ON e.ticker = p.ticker AND e.date = p.prev_date
    WHERE e.ema21d IS NOT NULL AND e.ema50d IS NOT NULL AND e.`close` = p.prev_x
),
whole_series_tickers AS (
    -- An anti join, not NOT IN (SELECT ...): see #363 in 02-schema-daily_metrics.sql.
    SELECT c.ticker AS ticker
    FROM chunk_tickers AS c
    LEFT ANTI JOIN seed AS s ON s.ticker = c.ticker
),
whole_series AS (
    SELECT ticker, date, toFloat64(assumeNotNull(`close`)) AS x,
           row_number() OVER (PARTITION BY ticker ORDER BY date) AS k
    FROM (
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
        FROM sep AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE p.date <= toDate({chunk_end_date:String}) AND p.`close` IS NOT NULL
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
          AND p.ticker IN (SELECT ticker FROM whole_series_tickers)
        UNION ALL
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
        FROM sfp AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE p.date <= toDate({chunk_end_date:String}) AND p.`close` IS NOT NULL
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
          AND p.ticker IN (SELECT ticker FROM whole_series_tickers)
    )
    WHERE date IN (SELECT date FROM daily_price_sequence FINAL)
),
folded AS (
    -- k counts the ticker's rows in this pass; m21/m50 count rows after each EMA's anchor
    -- (from 1 when seeded; the seed row is m = 0 for a whole series).
    SELECT ticker, date, x, a21, a50,
           toInt64(k) - if(seeded = 1, 0, 21) AS m21,
           toInt64(k) - if(seeded = 1, 0, 50) AS m50,
           intDiv(toInt64(max(k) OVER (PARTITION BY ticker)), 2) AS c
    FROM (
        SELECT r.ticker AS ticker, r.date AS date, r.x AS x,
               row_number() OVER (PARTITION BY r.ticker ORDER BY r.date) AS k,
               toUInt8(1) AS seeded, s.a21 AS a21, s.a50 AS a50
        FROM recent_rows AS r
        INNER JOIN seed AS s ON s.ticker = r.ticker
        WHERE r.date >= toDate({chunk_start_date:String})
        UNION ALL
        SELECT ticker, date, x, k, toUInt8(0) AS seeded,
               maxIf(sma21, k = 21) OVER (PARTITION BY ticker) AS a21,
               maxIf(sma50, k = 50) OVER (PARTITION BY ticker) AS a50
        FROM (
            SELECT ticker, date, x, k,
                   avg(x) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) AS sma21,
                   avg(x) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50
            FROM whole_series
        )
    )
)
SELECT ticker, date, x AS `close`,
       if(m21 < 0, CAST(NULL AS Nullable(Float64)),
          CAST(pow(1 - 2 / 22, m21 - c) * (a21 * pow(1 - 2 / 22, c)
               + 2 / 22 * sum(if(m21 > 0, x * pow(1 - 2 / 22, c - m21), 0)) OVER ema_rows)
               AS Nullable(Float64))) AS ema21d,
       if(m50 < 0, CAST(NULL AS Nullable(Float64)),
          CAST(pow(1 - 2 / 51, m50 - c) * (a50 * pow(1 - 2 / 51, c)
               + 2 / 51 * sum(if(m50 > 0, x * pow(1 - 2 / 51, c - m50), 0)) OVER ema_rows)
               AS Nullable(Float64))) AS ema50d,
       now() AS lastupdated
FROM folded
WINDOW ema_rows AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW);
