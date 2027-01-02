-- How many stocks lead the market, where they stand against their averages, and how earlier leaders held (ADR 0164).
--
-- A leader is a broad-market stock with a relative strength rating of 90 or more that trades at least
-- $100 million a day on average. One row per session.
CREATE TABLE IF NOT EXISTS market_leaders_daily
(
    `date` Date COMMENT 'Trading date',
    `leaders` Nullable(UInt32) COMMENT 'How many broad-market stocks lead: a relative strength rating of 90 or more and an average of at least $100 million traded a day. A stock whose place against its averages is unknown is not counted. Unknown when no stock''s rating, dollar volume or place against its averages is known.',
    `below_sma50d` Nullable(UInt32) COMMENT 'How many leaders did not close above their 50-day average',
    `near_ema21d` Nullable(UInt32) COMMENT 'How many leaders closed above their 50-day average and no more than 1 average true range above their 21-day exponential average, or under it',
    `trending` Nullable(UInt32) COMMENT 'How many leaders closed above their 50-day average and more than 1, up to 3, average true ranges above their 21-day exponential average',
    `extended` Nullable(UInt32) COMMENT 'How many leaders closed above their 50-day average and more than 3 average true ranges above their 21-day exponential average',
    `leaders_20d_ago` Nullable(UInt32) COMMENT 'How many stocks led 20 sessions earlier. A stock whose 50-day average is unknown now is not counted. Unknown when there is no session 20 earlier, or when that session''s leaders are unknown.',
    `held_sma50d` Nullable(UInt32) COMMENT 'How many of the leaders of 20 sessions earlier closed above their 50-day average on this session, whether or not they still lead',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the key no longer has a row. A read with FINAL leaves markers out'
)
-- A range of dates is replaced by inserts only: its new rows, then a marker for each key it no longer has.
-- Read it with FINAL: without it, replaced rows and markers show.
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
PARTITION BY toYear(date)
ORDER BY (date);

-- "on_hold": the populate leaves this table out while the tables it reads are on hold (#1682).
-- python -m sigmarail.market_figures fills a range of dates by hand.
DROP VIEW IF EXISTS xform_market_leaders_daily;

CREATE VIEW IF NOT EXISTS xform_market_leaders_daily (
    date,
    leaders,
    below_sma50d,
    near_ema21d,
    trending,
    extended,
    leaders_20d_ago,
    held_sma50d,
    lastupdated
)
COMMENT '{"order":138,"target":"market_leaders_daily","on_hold":true,"sources":["broad_market_constituents","tickers","security_type_map","actions","screener_core_daily","screener_split_prices_daily"],"chunk_size":"1m","grain":"date","lookback":20,"lookahead_sessions":0,"benchmarks":[],"reads":{"broad_market_constituents":[],"tickers":["permaticker","ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[],"screener_core_daily":["rs_rating"],"screener_split_prices_daily":["close","sma50d","ema21d","atr_14","adv20_dollar"]}}'
AS
WITH
-- The chunk's sessions and the 20 before it, whose leaders are followed.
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
            LIMIT 20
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
prices AS (
    SELECT permaticker, date, adv20_dollar,
           close > sma50d AS above,
           (close - ema21d) / nullIf(atr_14, 0) AS distance
    FROM screener_split_prices_daily FINAL
    WHERE date >= (SELECT min(date) FROM sessions) AND date <= toDate({chunk_end_date:String})
),
-- Each member with its rating and dollar volume, and where it stands.
placed AS (
    SELECT m.n AS n, m.date AS date, m.permaticker AS permaticker,
           c.rs_rating AS rs_rating, p.adv20_dollar AS adv20_dollar,
           multiIf(p.above IS NULL, NULL,
                   p.above = 0, 'below_sma50d',
                   p.distance IS NULL, NULL,
                   p.distance > 3, 'extended',
                   p.distance > 1, 'trending',
                   'near_ema21d') AS state,
           p.distance AS distance
    FROM members AS m
    INNER JOIN prices AS p ON p.permaticker = m.permaticker AND p.date = m.date
    INNER JOIN (
        SELECT permaticker, date, rs_rating
        FROM screener_core_daily FINAL
        WHERE date >= (SELECT min(date) FROM sessions) AND date <= toDate({chunk_end_date:String})
    ) AS c ON c.permaticker = m.permaticker AND c.date = m.date
),
-- The leaders, both those counted on a session and those followed 20 sessions later.
leading AS (
    SELECT n, permaticker, state
    FROM placed
    WHERE rs_rating >= 90 AND adv20_dollar >= 100000000 AND state IS NOT NULL
),
-- The sessions on which leaders could be told and placed: with no rating, no dollar volume, no 50-day average or
-- no distance from the 21-day average known, the counts are unknown.
rated AS (
    SELECT n
    FROM placed
    GROUP BY n
    HAVING countIf(rs_rating IS NOT NULL AND adv20_dollar IS NOT NULL AND state IS NOT NULL) > 0
       AND countIf(distance IS NOT NULL) > 0
),
counted AS (
    SELECT r.n AS n,
           toNullable(toUInt32(countIf(l.state != ''))) AS leaders,
           toNullable(toUInt32(countIf(l.state = 'below_sma50d'))) AS below_sma50d,
           toNullable(toUInt32(countIf(l.state = 'near_ema21d'))) AS near_ema21d,
           toNullable(toUInt32(countIf(l.state = 'trending'))) AS trending,
           toNullable(toUInt32(countIf(l.state = 'extended'))) AS extended
    FROM rated AS r
    LEFT JOIN leading AS l ON l.n = r.n
    GROUP BY n
),
-- The leaders of 20 sessions earlier, on this session's prices.
followed AS (
    SELECT s.n AS n,
           toNullable(toUInt32(countIf(p.above IS NOT NULL))) AS leaders_20d_ago,
           toNullable(toUInt32(countIf(p.above = 1))) AS held_sma50d
    FROM sessions AS s
    INNER JOIN rated AS r ON r.n = s.n - 20
    LEFT JOIN leading AS l ON l.n = r.n
    LEFT JOIN prices AS p ON p.permaticker = l.permaticker AND p.date = s.date
    GROUP BY n
)
SELECT
    s.date AS date,
    c.leaders AS leaders,
    c.below_sma50d AS below_sma50d,
    c.near_ema21d AS near_ema21d,
    c.trending AS trending,
    c.extended AS extended,
    f.leaders_20d_ago AS leaders_20d_ago,
    f.held_sma50d AS held_sma50d,
    now() AS lastupdated
FROM sessions AS s
LEFT JOIN counted AS c ON c.n = s.n
LEFT JOIN followed AS f ON f.n = s.n
WHERE s.date >= toDate({chunk_start_date:String})
  -- A session whose prices are not loaded has no row, rather than a row of no leaders.
  AND s.date IN (SELECT date FROM prices);
