-- Schema for broad_market_breadth table
-- Stores market breadth per universe and session (ADR 0023 rule 2, ADR 0130 rule 1): the broad
-- market (broad_market_constituents) and the S&P 500 as its members stood on the date
-- (sp500_membership_periods).

CREATE TABLE IF NOT EXISTS broad_market_breadth
(
    `universe` LowCardinality(String) COMMENT 'The group of stocks the row counts: the broad market, or the S&P 500 as its members stood on that date.',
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
    `advancers` UInt32 COMMENT 'How many stocks in the universe closed above the session before, on the close adjusted for splits and dividends. A stock without a close on both sessions is not counted.',
    `decliners` UInt32 COMMENT 'How many stocks in the universe closed below the session before, on the close adjusted for splits and dividends. A stock without a close on both sessions is not counted.',
    `unchanged` UInt32 COMMENT 'How many stocks in the universe closed level with the session before, on the close adjusted for splits and dividends. A stock without a close on both sessions is not counted.',
    `up_volume` Nullable(Float64) COMMENT 'Shares traded by the advancing stocks on the session, summed, adjusted for splits. Unknown if any of their volumes is unknown.',
    `down_volume` Nullable(Float64) COMMENT 'Shares traded by the declining stocks on the session, summed, adjusted for splits. Unknown if any of their volumes is unknown.',
    `new_highs_52w` UInt32 COMMENT 'How many stocks in the universe traded at or above their highest high, adjusted for splits, of their last 252 trading days with a price, the session included. A stock with a shorter history is compared with all of it.',
    `new_lows_52w` UInt32 COMMENT 'How many stocks in the universe traded at or below their lowest low, adjusted for splits, of their last 252 trading days with a price, the session included. A stock with a shorter history is compared with all of it.',
    `up4` UInt32 COMMENT 'How many stocks in the universe gained 4% or more on the session, dividends included.',
    `down4` UInt32 COMMENT 'How many stocks in the universe lost 4% or more on the session, dividends included.',
    `net_advances` Int32 COMMENT 'Advancing stocks minus declining stocks. The broad market holds more or fewer stocks over the years, so its count is not comparable across decades; the S&P 500 holds about 500.',
    `last_populated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp when this record was calculated and inserted',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(last_populated)
PARTITION BY toYYYYMM(date)
ORDER BY (universe, date)
SETTINGS index_granularity = 8192
COMMENT 'Stores daily market breadth per universe: the broad market and the S&P 500.';

-- Managed transform view for target: broad_market_breadth
-- Populates the daily broad_market_breadth table, one row per universe and session.
--
-- NORMALIZATION POLICY (Option A):
--   - Breadth percentages (above SMA, near 52w high/low) are computed using split-adjusted daily_metrics.close.
--   - This keeps market breadth consistent with the core technical signal series used elsewhere.
--   - The moves (advancers .. down4) compare closeadj with the ticker's closeadj on the session
--     before (daily_price_sequence), not its previous row: a ticker with a gap is not counted.
--
-- Chunk starts (#467): the view reads the 4 sessions before the chunk, so the 5-session averages
-- and the first session's moves see the same rows as a single load; it writes only the chunk's dates.
--
DROP VIEW IF EXISTS xform_broad_market_breadth;

CREATE VIEW IF NOT EXISTS xform_broad_market_breadth (
    universe,
    date,
    pct_near_52w_high,
    pct_near_52w_low,
    pct_above_sma20d,
    pct_above_sma50d,
    pct_above_sma200d,
    pct_above_sma20d_sma5,
    pct_above_sma50d_sma5,
    pct_above_sma200d_sma5,
    advancers,
    decliners,
    unchanged,
    up_volume,
    down_volume,
    new_highs_52w,
    new_lows_52w,
    up4,
    down4,
    net_advances
)
COMMENT '{"order":54,"target":"broad_market_breadth","sources":["daily_metrics","broad_market_constituents","sp500_membership_periods","daily_price_sequence"],"chunk_size":"12m","target_timestamp_column":"last_populated","grain":"date","lookback":4,"lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["close","closeadj","high","low","volume","sma20d","sma50d","sma200d","high_52w","low_52w"],"broad_market_constituents":[],"sp500_membership_periods":["ticker","member_start_date","member_end_date"],"daily_price_sequence":[]}}'
AS
WITH
-- The chunk's sessions and the 4 before it, each with the session before it.
sessions AS (
    SELECT date, prev_session
    FROM (
        SELECT date, lagInFrame(date) OVER (ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev_session,
               row_number() OVER (ORDER BY date) AS k
        FROM (SELECT DISTINCT date FROM daily_price_sequence FINAL WHERE date <= toDate({chunk_end_date:String}))
    )
    WHERE date >= (
        SELECT ifNull(min(date), toDate({chunk_start_date:String}))
        FROM (
            SELECT date FROM daily_price_sequence FINAL
            WHERE date < toDate({chunk_start_date:String})
            ORDER BY date DESC
            LIMIT 4
        )
    )
),
-- Each ticker's rows over those sessions and the one before them, with its previous row.
prices AS (
    SELECT ticker, date, `close`, closeadj, high, low, volume, sma20d, sma50d, sma200d, high_52w, low_52w,
           lagInFrame(date) OVER w AS prev_date,
           lagInFrame(closeadj) OVER w AS prev_closeadj
    FROM daily_metrics FINAL
    WHERE date >= (SELECT ifNull(min(prev_session), min(date)) FROM sessions)
      AND date <= toDate({chunk_end_date:String})
    WINDOW w AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)
),
members AS (
    SELECT 'broad_market' AS universe, ticker, date
    FROM broad_market_constituents
    WHERE date IN (SELECT date FROM sessions)
    UNION DISTINCT
    SELECT 'sp500' AS universe, p.ticker AS ticker, s.date AS date
    FROM sp500_membership_periods AS p FINAL
    CROSS JOIN sessions AS s
    WHERE p.member_start_date <= s.date AND (p.member_end_date IS NULL OR s.date <= p.member_end_date)
),
MarketBreadthDaily AS (
    SELECT
        m.universe AS universe,
        dm.date AS calc_date,
        countIf(dm.`close` > dm.high_52w * 0.9) / nullIf(countDistinct(dm.ticker), 0) AS pct_near_52w_high,
        countIf(dm.`close` < dm.low_52w * 1.1) / nullIf(countDistinct(dm.ticker), 0) AS pct_near_52w_low,
        -- Use SMA-ready denominators to avoid denominator drift
        countIf(dm.sma20d IS NOT NULL AND dm.`close` > dm.sma20d) / nullIf(countIf(dm.sma20d IS NOT NULL), 0) AS pct_above_sma20d,
        countIf(dm.sma50d IS NOT NULL AND dm.`close` > dm.sma50d) / nullIf(countIf(dm.sma50d IS NOT NULL), 0) AS pct_above_sma50d,
        countIf(dm.sma200d IS NOT NULL AND dm.`close` > dm.sma200d) / nullIf(countIf(dm.sma200d IS NOT NULL), 0) AS pct_above_sma200d,
        -- A move needs a close on the session and on the session before it.
        toUInt32(countIf(moved AND dm.closeadj > dm.prev_closeadj)) AS advancers,
        toUInt32(countIf(moved AND dm.closeadj < dm.prev_closeadj)) AS decliners,
        toUInt32(countIf(moved AND dm.closeadj = dm.prev_closeadj)) AS unchanged,
        if(countIf(moved AND dm.closeadj > dm.prev_closeadj AND dm.volume IS NULL) > 0, NULL,
           toFloat64(sumIf(assumeNotNull(dm.volume), moved AND dm.closeadj > dm.prev_closeadj))) AS up_volume,
        if(countIf(moved AND dm.closeadj < dm.prev_closeadj AND dm.volume IS NULL) > 0, NULL,
           toFloat64(sumIf(assumeNotNull(dm.volume), moved AND dm.closeadj < dm.prev_closeadj))) AS down_volume,
        toUInt32(countIf(dm.high >= dm.high_52w)) AS new_highs_52w,
        toUInt32(countIf(dm.low <= dm.low_52w)) AS new_lows_52w,
        toUInt32(countIf(moved AND dm.prev_closeadj > 0 AND dm.closeadj / dm.prev_closeadj - 1 >= 0.04)) AS up4,
        toUInt32(countIf(moved AND dm.prev_closeadj > 0 AND dm.closeadj / dm.prev_closeadj - 1 <= -0.04)) AS down4
    FROM (
        SELECT pr.*, s.prev_session,
               pr.closeadj IS NOT NULL AND pr.prev_closeadj IS NOT NULL
                   AND s.prev_session IS NOT NULL AND pr.prev_date = s.prev_session AS moved
        FROM prices AS pr
        INNER JOIN sessions AS s ON s.date = pr.date
    ) AS dm
    INNER JOIN members AS m ON m.ticker = dm.ticker AND m.date = dm.date
    GROUP BY m.universe, dm.date
),
Smoothed AS (
    SELECT
        universe,
        calc_date,
        pct_near_52w_high,
        pct_near_52w_low,
        pct_above_sma20d,
        pct_above_sma50d,
        pct_above_sma200d,
        avg(pct_above_sma20d) OVER (PARTITION BY universe ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma20d_sma5,
        avg(pct_above_sma50d) OVER (PARTITION BY universe ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma50d_sma5,
        avg(pct_above_sma200d) OVER (PARTITION BY universe ORDER BY calc_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pct_above_sma200d_sma5,
        advancers, decliners, unchanged, up_volume, down_volume, new_highs_52w, new_lows_52w, up4, down4
    FROM MarketBreadthDaily
)
SELECT
    universe,
    calc_date,
    pct_near_52w_high,
    pct_near_52w_low,
    pct_above_sma20d,
    pct_above_sma50d,
    pct_above_sma200d,
    pct_above_sma20d_sma5,
    pct_above_sma50d_sma5,
    pct_above_sma200d_sma5,
    advancers,
    decliners,
    unchanged,
    up_volume,
    down_volume,
    new_highs_52w,
    new_lows_52w,
    up4,
    down4,
    toInt32(advancers) - toInt32(decliners) AS net_advances
FROM Smoothed
WHERE calc_date >= toDate({chunk_start_date:String});
