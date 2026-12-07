-- This table stores daily price data and calculated technical indicators for each stock.
-- Daily Technical Metrics Table
-- This table stores a wide range of daily technical indicators calculated primarily from price and volume data.
-- It includes various moving averages (SMA, EMA), 52-week high/low, average volumes, performance over different periods,
-- and Volatility Contraction Pattern (VCP) metrics. Data is sourced and calculated by the transform defined below.
CREATE TABLE IF NOT EXISTS daily_metrics
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'Trading date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record',
    `open` Nullable(Float64) COMMENT 'Open Price - Split Adjusted (from sep.open and sfp.open)',
    `high` Nullable(Float64) COMMENT 'High Price - Split Adjusted (from sep.high and sfp.high)',
    `low` Nullable(Float64) COMMENT 'Low Price - Split Adjusted (from sep.low and sfp.low)',
    `close` Nullable(Float64) COMMENT 'Close Price - Split Adjusted (from sep.close and sfp.close)',
    `volume` Nullable(Float64) COMMENT 'Volume - Split Adjusted (from sep.volume and sfp.volume)',
    `openadj` Nullable(Float64) COMMENT 'Open Price - Fully Adjusted (derived using closeadj/close ratio)',
    `highadj` Nullable(Float64) COMMENT 'High Price - Fully Adjusted (derived using closeadj/close ratio)',
    `lowadj` Nullable(Float64) COMMENT 'Low Price - Fully Adjusted (derived using closeadj/close ratio)',
    `closeadj` Nullable(Float64) COMMENT 'Close Price - Fully Adjusted (from sep.closeadj)',
    `sma10d` Nullable(Float64) COMMENT '10-day Simple Moving Average of split-adjusted close',
    `sma20d` Nullable(Float64) COMMENT '20-day Simple Moving Average of split-adjusted close',
    `sma50d` Nullable(Float64) COMMENT '50-day Simple Moving Average of split-adjusted close',
    `sma150d` Nullable(Float64) COMMENT '150-day Simple Moving Average of split-adjusted close',
    `sma200d` Nullable(Float64) COMMENT '200-day Simple Moving Average of split-adjusted close',
    `ema21d` Nullable(Float64) COMMENT '21-session EMA of split-adjusted close (ADR 0022): alpha 2/22, seeded with the 21-session SMA of close on the ticker''s 21st price row; NULL before it',
    `ema50d` Nullable(Float64) COMMENT '50-session EMA of split-adjusted close (ADR 0057): alpha 2/51, seeded with the 50-session SMA of close on the ticker''s 50th price row; NULL before it',
    `ema30d` Nullable(Float64) COMMENT '30-day Exponential Moving Average of split-adjusted close',
    `ema130d` Nullable(Float64) COMMENT '130-day Exponential Moving Average of split-adjusted close',
    `high_5d` Nullable(Float64) COMMENT 'Highest split-adjusted high (SEP/SFP high, not dividend-adjusted) over the last 5 price rows of the ticker',
    `high_30d` Nullable(Float64) COMMENT 'Highest split-adjusted high (SEP/SFP high, not dividend-adjusted) over the last 30 price rows of the ticker',
    `high_90d` Nullable(Float64) COMMENT 'Highest split-adjusted high (SEP/SFP high, not dividend-adjusted) over the last 90 price rows of the ticker',
    `high_52w` Nullable(Float64) COMMENT 'Highest split-adjusted high (SEP/SFP high, not dividend-adjusted) over the last 252 price rows of the ticker',
    `low_5d` Nullable(Float64) COMMENT 'Lowest split-adjusted low (SEP/SFP low, not dividend-adjusted) over the last 5 price rows of the ticker',
    `low_30d` Nullable(Float64) COMMENT 'Lowest split-adjusted low (SEP/SFP low, not dividend-adjusted) over the last 30 price rows of the ticker',
    `low_90d` Nullable(Float64) COMMENT 'Lowest split-adjusted low (SEP/SFP low, not dividend-adjusted) over the last 90 price rows of the ticker',
    `low_52w` Nullable(Float64) COMMENT 'Lowest split-adjusted low (SEP/SFP low, not dividend-adjusted) over the last 252 price rows of the ticker',
    `avg_vol_5d` Nullable(Float64) COMMENT '5-day average volume',
    `avg_vol_20d` Nullable(Float64) COMMENT '20-day average volume',
    `avg_vol_30d` Nullable(Float64) COMMENT '30-day average volume',
    `avg_vol_50d` Nullable(Float64) COMMENT '50-day average volume',
    `avg_vol_60d` Nullable(Float64) COMMENT '60-day average volume',
    `avg_vol_90d` Nullable(Float64) COMMENT '90-day average volume',
    `true_range` Nullable(Float64) COMMENT 'True Range: max(high-low, |high-prev_close|, |low-prev_close|)',
    `atr_5` Nullable(Float64) COMMENT '5-day Average True Range: simple moving average of True Range for short-term volatility',
    `atr_14` Nullable(Float64) COMMENT '14-day Average True Range: simple moving average of True Range (not Wilder RMA)',
    `atr_21` Nullable(Float64) COMMENT '21-day Average True Range: simple moving average of True Range for monthly behavior',
    `atr_14_pct` Nullable(Float64) COMMENT 'ATR_14 as percentage of closing price (normalized volatility), based on SMA(TR)',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: daily_metrics
-- Daily Technical Metrics Transform
-- This transform populates the daily_metrics table with daily technical indicators.
-- It calculates a variety of daily technical indicators and price/volume metrics
-- for each ticker, sourcing data from sigmarail.sep (equity prices) and sigmarail.sfp (fund prices).
-- It leverages window functions for moving averages, performance calculations, and VCP (Volatility Contraction Pattern) analysis.
--
-- NORMALIZATION POLICY (Option A):
--   - Store split-adjusted OHLCV in (open, high, low, close, volume).
--   - Compute technical indicators (SMAs, highs/lows, True Range, ATR) using split-adjusted prices.
--   - Retain fully-adjusted fields (closeadj and derived openadj/highadj/lowadj) for analytics/total-return views.
--
-- RATIONALE:
--   - Avoid dividend/spinoff adjustments distorting chart-based signals (breakouts/MAs/ATR) and keep
--     indicator semantics consistent with the stored OHLCV series used for backtesting and execution.
-- Expects ClickHouse parameters: chunk_start_date, chunk_end_date
--
-- ENHANCED: Only processes tickers where source data is newer than target data
-- This prevents unnecessary recalculation of daily metrics for tickers that haven't changed
--
DROP VIEW IF EXISTS xform_daily_metrics;

CREATE VIEW IF NOT EXISTS xform_daily_metrics (
    ticker,
    date,
    lastupdated,
    open,
    high,
    low,
    close,
    volume,
    openadj,
    highadj,
    lowadj,
    closeadj,
    sma10d,
    sma20d,
    sma50d,
    sma150d,
    sma200d,
    ema21d,
    ema50d,
    ema30d,
    ema130d,
    high_5d,
    high_30d,
    high_90d,
    high_52w,
    low_5d,
    low_30d,
    low_90d,
    low_52w,
    avg_vol_5d,
    avg_vol_20d,
    avg_vol_30d,
    avg_vol_50d,
    avg_vol_60d,
    avg_vol_90d,
    true_range,
    atr_5,
    atr_14,
    atr_21,
    atr_14_pct
)
COMMENT '{"order":1,"target":"daily_metrics","sources":["sep","tickers","sfp","daily_price_sequence"],"chunk_size":"1w","grain":"ticker","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"sep":["open","high","low","close","volume","closeadj","closeunadj","lastupdated"],"tickers":["ticker"],"sfp":["open","high","low","close","volume","closeadj","closeunadj","lastupdated"],"daily_price_sequence":["trade_day_num"],"daily_metrics":["lastupdated","close","ema21d","ema50d"]}}'
AS
-- This CTE is the core of the new, scalable lookback logic.
-- It uses the global daily_price_sequence to determine the exact start date
-- for a 350-trading-day lookback window.
WITH
-- Check freshness per ticker - only process tickers where source data is newer
ticker_freshness_check AS (
    SELECT
        dm.ticker,
        count() as target_row_count,
        max(dm.lastupdated) as target_last_updated
    FROM daily_metrics dm FINAL
    WHERE dm.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
      AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, dm.ticker))
    GROUP BY dm.ticker
),
-- Get source freshness per ticker using Sharadar's TICKERS labels. Accept both
-- legacy dataset codes and API request labels returned by current TICKERS data.
source_freshness_check AS (
    SELECT
        ticker,
        count() as source_row_count,
        max(lastupdated) as source_last_updated
    FROM (
        SELECT p.ticker, p.lastupdated
        FROM sep AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE p.date BETWEEN {chunk_start_date:String} AND toDate({chunk_end_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
        UNION ALL
        SELECT p.ticker, p.lastupdated
        FROM sfp AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE p.date BETWEEN {chunk_start_date:String} AND toDate({chunk_end_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
    ) s
    GROUP BY ticker
),
-- Determine which tickers need updating
-- {force_refresh:UInt8}=1 bypasses per-ticker freshness (needed after split rewrites:
-- max(lastupdated) over a chunk can hide stale dates for the same ticker).
tickers_needing_update AS (
    SELECT
        COALESCE(s.ticker, t.ticker) as ticker,
        CASE
            WHEN {force_refresh:UInt8} = 1 THEN 1
            WHEN t.target_last_updated IS NULL THEN 1  -- New ticker
            WHEN s.source_row_count > t.target_row_count THEN 1  -- Missing rows in target for this chunk
            WHEN s.source_last_updated > t.target_last_updated THEN 1  -- Source is newer
            ELSE 0  -- Target is up-to-date
        END as needs_update
    FROM source_freshness_check s
    FULL OUTER JOIN ticker_freshness_check t ON s.ticker = t.ticker
),
lookback_window AS (
    SELECT
        -- Get the trade day number for the start of the current processing chunk.
        -- Clamp to >= 1: Sharadar EOD starts 1997-12-31 (trade_day_num=1); a raw
        -- (start - 350) before that returns no lookback row and early chunks insert 0.
        greatest(
            toInt64(1),
            (
                SELECT trade_day_num
                FROM daily_price_sequence FINAL
                WHERE date >= toDate({chunk_start_date:String})
                ORDER BY date ASC
                LIMIT 1
            ) - 350
        ) AS start_trade_day_num
),
-- Use the calculated start trade day number to find the actual calendar start date.
lookback_start_date AS (
    SELECT
        date AS start_date
    FROM daily_price_sequence FINAL
    WHERE trade_day_num = (SELECT start_trade_day_num FROM lookback_window)
    LIMIT 1
),
price_data_with_adjustments AS (
    SELECT
        p.ticker,
        p.date,
        s.trade_day_num,
        p.open,
        p.high,
        p.low,
        p.close,
        p.volume,
        p.closeadj,
        p.closeunadj,
        CASE
            WHEN p.close IS NOT NULL AND p.close != 0
            THEN p.closeadj / p.close
            ELSE 1.0
        END AS adj_factor
    FROM (
        -- Route prices by Sharadar's returned tickers.table identity.
        -- Do not argMax across
        -- sep∪sfp on ticker string — recycled symbols (e.g. BNY bank vs CEF) are
        -- different issuers; fund history lives under successor keys (BNY1).
        SELECT
            p.ticker,
            p.date,
            p.open,
            p.high,
            p.low,
            p.close,
            p.volume,
            p.closeadj,
            p.closeunadj
        FROM sep AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE p.date BETWEEN (SELECT start_date FROM lookback_start_date) AND toDate({chunk_end_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
        UNION ALL
        SELECT
            p.ticker,
            p.date,
            p.open,
            p.high,
            p.low,
            p.close,
            p.volume,
            p.closeadj,
            p.closeunadj
        FROM sfp AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE p.date BETWEEN (SELECT start_date FROM lookback_start_date) AND toDate({chunk_end_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, p.ticker))
    ) p
    -- Join with the global trade day sequence to get a stable timeunit for the EMA.
    JOIN daily_price_sequence s FINAL ON p.date = s.date
    -- NEW: Only process tickers that need updating
    WHERE p.ticker IN (
        SELECT ticker FROM tickers_needing_update WHERE needs_update = 1
    )
),
price_data_with_true_range AS (
    SELECT
        *,
        `open` * adj_factor AS openadj,
        high * adj_factor AS highadj,
        low * adj_factor AS lowadj,
        greatest(
            high - low,
            abs(high - lagInFrame(`close`, 1) OVER (PARTITION BY ticker ORDER BY date)),
            abs(low - lagInFrame(`close`, 1) OVER (PARTITION BY ticker ORDER BY date))
        ) AS true_range
    FROM price_data_with_adjustments
),
-- The stored EMAs (ADR 0057 rule 2: one transform serves every stored EMA):
--   ema21d (ADR 0022): 21-session EMA of split-adjusted close, alpha = 2/22, seeded with the
--     SMA of the ticker's first 21 price rows on its 21st row;
--   ema50d (ADR 0057): 50-session EMA of split-adjusted close, alpha = 2/51, seeded with the
--     SMA of the ticker's first 50 price rows on its 50th row.
-- Each is NULL before its seed row (0003). Each is a recursive fold over the ticker's whole
-- series (0022 forbids a fixed-window approximation), computed without iteration:
--   E(m) = beta^(m-c) * (A * beta^c + alpha * sum over 0 < j <= m of x(j) * beta^(c-j)),
-- beta = 1 - alpha, where m counts price rows after an anchor of value A and c is half the
-- ticker's row count in this pass. c only rescales the sum (the newest term stays the largest,
-- so the running sum keeps full precision); centring it keeps every power finite while
-- |c - m| stays under about 7,300 rows for alpha = 2/22, i.e. for histories up to about
-- 14,500 rows (35,000 for 2/51). SEP/SFP begin 1997-12-31.
--
-- Each ticker in this chunk takes one of two anchors (0057 rule 3):
--   * Seeded: the ticker's stored EMAs on its last price row before the chunk, valid only
--     when that row's stored close equals today's source close (no split restated it since)
--     and both are not NULL. Only the chunk's rows fold.
--   * Whole series: otherwise (a new or young ticker, a restated split, a missing or
--     never-populated seed). The ticker's full history up to the chunk end is read and each
--     EMA's anchor is the SMA on its seed row.
-- Chunks run oldest first (populate.py), so each chunk seeds from the one before.
-- A non-forced run can leave later stored rows on an old seed after a split;
-- planned refreshes force them (ADR 0031), as for every other column here.
ema_prev_row AS (
    SELECT ticker, max(date) AS prev_date, argMax(`close`, date) AS prev_close
    FROM price_data_with_adjustments
    WHERE date < toDate({chunk_start_date:String}) AND `close` IS NOT NULL
    GROUP BY ticker
),
ema_seed AS (
    SELECT p.ticker AS ticker, assumeNotNull(dm.ema21d) AS seed21, assumeNotNull(dm.ema50d) AS seed50
    FROM ema_prev_row AS p
    INNER JOIN (
        SELECT ticker, date, `close`, ema21d, ema50d
        FROM daily_metrics FINAL
        WHERE date >= (SELECT start_date FROM lookback_start_date)
          AND date < toDate({chunk_start_date:String})
          AND ({scope_all:UInt8} = 1 OR has({scope_tickers:Array(String)}, ticker))
    ) AS dm ON dm.ticker = p.ticker AND dm.date = p.prev_date
    WHERE dm.ema21d IS NOT NULL AND dm.ema50d IS NOT NULL AND dm.`close` = p.prev_close
),
ema_whole_series_tickers AS (
    SELECT DISTINCT p.ticker AS ticker
    -- An anti join, not NOT IN (SELECT ...): the nested IN chain made the INSERT through the
    -- parameterized view exceed the production server's 512 KiB thread stack (#363).
    FROM price_data_with_adjustments AS p
    LEFT ANTI JOIN ema_seed AS s ON s.ticker = p.ticker
    WHERE p.date >= toDate({chunk_start_date:String})
),
ema_whole_series AS (
    SELECT ticker, date, toFloat64(assumeNotNull(`close`)) AS x,
           row_number() OVER (PARTITION BY ticker ORDER BY date) AS k
    FROM (
        SELECT p.ticker, p.date, p.`close`
        FROM sep AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE p.date <= toDate({chunk_end_date:String}) AND p.`close` IS NOT NULL
          AND p.ticker IN (SELECT ticker FROM ema_whole_series_tickers)
        UNION ALL
        SELECT p.ticker, p.date, p.`close`
        FROM sfp AS p FINAL
        INNER JOIN tickers AS t FINAL ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE p.date <= toDate({chunk_end_date:String}) AND p.`close` IS NOT NULL
          AND p.ticker IN (SELECT ticker FROM ema_whole_series_tickers)
    ) AS h
    -- The same price rows daily_metrics keeps (sessions of the global sequence).
    WHERE h.date IN (SELECT date FROM daily_price_sequence FINAL)
),
ema_folded AS (
    -- k counts the ticker's rows in this pass; m21/m50 count rows after each EMA's anchor
    -- (from 1 when seeded; the seed row is m = 0 for a whole series).
    SELECT ticker, date, x, a21, a50,
           toInt64(k) - if(seeded = 1, 0, 21) AS m21,
           toInt64(k) - if(seeded = 1, 0, 50) AS m50,
           intDiv(toInt64(max(k) OVER (PARTITION BY ticker)), 2) AS c
    FROM (
        SELECT p.ticker AS ticker, p.date AS date, toFloat64(assumeNotNull(p.`close`)) AS x,
               row_number() OVER (PARTITION BY p.ticker ORDER BY p.date) AS k,
               toUInt8(1) AS seeded, s.seed21 AS a21, s.seed50 AS a50
        FROM price_data_with_adjustments AS p
        INNER JOIN ema_seed AS s ON s.ticker = p.ticker
        WHERE p.date >= toDate({chunk_start_date:String}) AND p.`close` IS NOT NULL
        UNION ALL
        SELECT ticker, date, x, k, toUInt8(0) AS seeded,
               maxIf(sma21, k = 21) OVER (PARTITION BY ticker) AS a21,
               maxIf(sma50, k = 50) OVER (PARTITION BY ticker) AS a50
        FROM (
            SELECT ticker, date, x, k,
                   avg(x) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) AS sma21,
                   avg(x) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50
            FROM ema_whole_series
        )
    )
),
ema_by_row AS (
    SELECT ticker, date,
           if(m21 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 22, m21 - c) * (a21 * pow(1 - 2 / 22, c)
                   + 2 / 22 * sum(if(m21 > 0, x * pow(1 - 2 / 22, c - m21), 0)) OVER ema_rows)
                   AS Nullable(Float64))) AS ema21d,
           if(m50 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 51, m50 - c) * (a50 * pow(1 - 2 / 51, c)
                   + 2 / 51 * sum(if(m50 > 0, x * pow(1 - 2 / 51, c - m50), 0)) OVER ema_rows)
                   AS Nullable(Float64))) AS ema50d
    FROM ema_folded
    WINDOW ema_rows AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
),
price_data_with_ema AS (
    SELECT p.*, e.ema21d AS ema21d, e.ema50d AS ema50d
    FROM price_data_with_true_range AS p
    LEFT JOIN (
        SELECT ticker, date, ema21d, ema50d FROM ema_by_row
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
    ) AS e ON e.ticker = p.ticker AND e.date = p.date
),
-- IMPORTANT: This CTE calculates metrics over the entire lookback window.
-- ClickHouse applies the 'WHERE' clause *before* calculating window functions.
-- Therefore, to get an accurate rolling calculation, we must compute it over
-- the full range of data first, before filtering down to the specific date chunk.
metrics_calculated_for_all_dates AS (
    SELECT
        -- Core Identifiers & Data
        ticker,
        date,
        now() AS lastupdated,

        -- Split-Adjusted Prices
        `open`,
        high,
        low,
        `close`,
        volume,

        -- Fully Adjusted Prices
        openadj,
        highadj,
        lowadj,
        closeadj,

        -- Daily Moving Averages
        avg(`close`) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS sma10d,
        avg(`close`) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS sma20d,
        avg(`close`) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50d,
        avg(`close`) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 149 PRECEDING AND CURRENT ROW) AS sma150d,
        avg(`close`) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma200d,

        -- Exponential Moving Averages: ema21d and ema50d are the seeded folds above;
        -- ema30d and ema130d are not built (ADR 0057 consequences).
        ema21d,
        ema50d,
        CAST(NULL AS Nullable(Float64)) AS ema30d,
        CAST(NULL AS Nullable(Float64)) AS ema130d,

        -- Trend and Price Range Indicators
        max(high) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS high_5d,
        max(high) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) AS high_30d,
        max(high) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 89 PRECEDING AND CURRENT ROW) AS high_90d,
        max(high) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) AS high_52w,

        min(low) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS low_5d,
        min(low) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) AS low_30d,
        min(low) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 89 PRECEDING AND CURRENT ROW) AS low_90d,
        min(low) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) AS low_52w,

        -- Average Volume Indicators
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS avg_vol_5d,
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_vol_20d,
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) AS avg_vol_30d,
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS avg_vol_50d,
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS avg_vol_60d,
        avg(volume) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 89 PRECEDING AND CURRENT ROW) AS avg_vol_90d,

        -- True Range and ATR Calculations
        true_range,
        avg(true_range) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS atr_5,
        avg(true_range) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS atr_14,
        avg(true_range) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) AS atr_21,
        (avg(true_range) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW)) / nullIf(`close`, 0) * 100 AS atr_14_pct
    FROM price_data_with_ema
)
SELECT
    *
FROM metrics_calculated_for_all_dates
WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String};
