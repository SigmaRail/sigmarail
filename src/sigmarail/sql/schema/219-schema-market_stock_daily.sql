-- Rotation and leadership figures of each broad-market stock (ADR 0164).
--
-- One row per stock of the broad market (broad_market_constituents) on the session. The market's own return
-- is worked out as market_group_daily does it, from the same rows, so a fill needs no row of that table.
CREATE TABLE IF NOT EXISTS market_stock_daily
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `date` Date COMMENT 'Trading date on which the stock is in the broad market',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `sector` Nullable(String) COMMENT 'The stock''s sector as classified on that date. On past dates this is mostly the label given later.',
    `industry` Nullable(String) COMMENT 'The stock''s industry as classified on that date. On past dates this is mostly the label given later.',
    `rotation_strength` Nullable(Float64) COMMENT 'The 5-session average of a running line of daily returns against the market, as a percentage above or below the line''s own 50-session average. Above zero, the stock has lately done better against the market than over the last 50 sessions. Unknown when a return in those 50 sessions is unknown.',
    `rotation_change` Nullable(Float64) COMMENT 'The rotation strength less the rotation strength 10 sessions earlier, in percentage points. Unknown when either is unknown.',
    `rs_rating` Nullable(Float64) COMMENT 'Relative strength rating, 0 to 100: the stock''s rank by price performance among all stocks and funds',
    `adv20_dollar` Nullable(Float64) COMMENT 'Average daily dollar volume over the last 20 sessions, in dollars',
    `ext21d_atr` Nullable(Float64) COMMENT 'How far the close is above its 21-day exponential average, in 14-day average true ranges. Negative when the close is below the average.',
    `above_sma50d` Nullable(Bool) COMMENT 'Whether the stock closed above its 50-day average',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the key no longer has a row. A read with FINAL leaves markers out'
)
-- A range of dates is replaced by inserts only: its new rows, then a marker for each key it no longer has.
-- Read it with FINAL: without it, replaced rows and markers show.
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
PARTITION BY toYear(date)
ORDER BY (permaticker, date);

-- "on_hold": the populate leaves this table out while the tables it reads are on hold (#1682).
-- python -m sigmarail.market_figures fills a range of dates by hand.
DROP VIEW IF EXISTS xform_market_stock_daily;

CREATE VIEW IF NOT EXISTS xform_market_stock_daily (
    permaticker,
    date,
    ticker,
    sector,
    industry,
    rotation_strength,
    rotation_change,
    rs_rating,
    adv20_dollar,
    ext21d_atr,
    above_sma50d,
    lastupdated
)
COMMENT '{"order":137,"target":"market_stock_daily","on_hold":true,"sources":["broad_market_constituents","tickers","security_type_map","actions","screener_core_daily","screener_split_prices_daily","daily_total_return"],"chunk_size":"1m","grain":"date","lookback":59,"lookahead_sessions":0,"benchmarks":[],"reads":{"broad_market_constituents":[],"tickers":["permaticker","ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[],"screener_core_daily":["ticker","sector","industry","rs_rating"],"screener_split_prices_daily":["close","sma50d","ema21d","atr_14","adv20_dollar"],"daily_total_return":["total_return"]}}'
AS
WITH
-- The chunk's sessions and the 59 before it: 49 daily moves make the 50 points of the line, the change looks
-- 10 sessions further back, and the market's first return takes its members from the session before it.
-- n numbers the sessions, so a window counts sessions, not rows.
sessions AS (
    SELECT date, toInt32(row_number() OVER (ORDER BY date)) AS n
    FROM (SELECT DISTINCT date FROM broad_market_constituents WHERE date <= toDate({chunk_end_date:String}))
    WHERE date >= (
        SELECT least(min(date), toDate({chunk_start_date:String}))
        FROM (
            SELECT DISTINCT date FROM broad_market_constituents
            WHERE date < toDate({chunk_start_date:String})
            ORDER BY date DESC
            LIMIT 59
        )
    )
),
members AS (
    SELECT DISTINCT s.n AS n, m.date AS date, a.permaticker AS permaticker
    FROM broad_market_constituents AS m
    INNER JOIN sessions AS s ON s.date = m.date
    INNER JOIN admitted_tickers AS a ON a.ticker = m.ticker
    WHERE m.date >= (SELECT min(date) FROM sessions) AND m.date <= toDate({chunk_end_date:String})
),
returns AS (
    SELECT d.permaticker AS permaticker, s.n AS n, d.date AS date, assumeNotNull(d.total_return) AS total_return
    FROM daily_total_return AS d FINAL
    INNER JOIN sessions AS s ON s.date = d.date
    WHERE d.date >= (SELECT min(date) FROM sessions) AND d.date <= toDate({chunk_end_date:String})
      AND d.total_return IS NOT NULL
),
-- The market's return on a session uses the members of the session before. One
-- stock's move counts as at most 30% up or down. The values are sorted before they are averaged, so the
-- same rows always give the same last digit.
market AS (
    SELECT r.n AS n, arrayAvg(arraySort(groupArray(greatest(-0.3, least(0.3, r.total_return))))) AS average_return
    FROM returns AS r
    INNER JOIN members AS m ON m.permaticker = r.permaticker AND m.n = r.n - 1
    GROUP BY n
),
-- The stock's own return is not limited to 30%. A stock that lost everything has no logarithm.
moves AS (
    SELECT r.permaticker AS permaticker, r.n AS n, r.date AS date,
           log1p(r.total_return) - log1p(k.average_return) AS move
    FROM returns AS r
    INNER JOIN market AS k ON k.n = r.n
    WHERE r.total_return > -1
      AND r.permaticker IN (SELECT permaticker FROM members WHERE date >= toDate({chunk_start_date:String}))
),
-- A session without a known move leaves fewer than 49, so the strength is unknown, never read across the gap.
strengths AS (
    SELECT permaticker, n, date,
           if(length(line) = 50, (exp(arrayAvg(arraySlice(line, -5)) - arrayAvg(line)) - 1) * 100, NULL) AS strength
    FROM (
        SELECT permaticker, n, date,
               arrayPushFront(arrayCumSum(groupArray(move) OVER (
                   PARTITION BY permaticker ORDER BY n RANGE BETWEEN 48 PRECEDING AND CURRENT ROW)), 0.) AS line
        FROM moves
    )
),
rotation AS (
    SELECT permaticker, date, strength,
           strength - any(strength) OVER (
               PARTITION BY permaticker ORDER BY n RANGE BETWEEN 10 PRECEDING AND 10 PRECEDING) AS change
    FROM strengths
)
SELECT
    m.permaticker AS permaticker,
    m.date AS date,
    c.ticker AS ticker,
    nullIf(c.sector, '') AS sector,
    nullIf(c.industry, '') AS industry,
    r.strength AS rotation_strength,
    r.change AS rotation_change,
    c.rs_rating AS rs_rating,
    s.adv20_dollar AS adv20_dollar,
    (s.close - s.ema21d) / nullIf(s.atr_14, 0) AS ext21d_atr,
    CAST(s.close > s.sma50d, 'Nullable(Bool)') AS above_sma50d,
    now() AS lastupdated
FROM members AS m
INNER JOIN (
    SELECT permaticker, date, ticker, sector, industry, rs_rating
    FROM screener_core_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
) AS c ON c.permaticker = m.permaticker AND c.date = m.date
LEFT JOIN (
    SELECT permaticker, date, close, sma50d, ema21d, atr_14, adv20_dollar
    FROM screener_split_prices_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
) AS s ON s.permaticker = m.permaticker AND s.date = m.date
LEFT JOIN rotation AS r ON r.permaticker = m.permaticker AND r.date = m.date
WHERE m.date >= toDate({chunk_start_date:String});
