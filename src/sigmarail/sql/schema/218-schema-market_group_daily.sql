-- Breadth, return and rotation of the broad market, its sectors, industries and sizes (ADR 0164).
--
-- One row per group and session on which the group has members. The members are the broad-market
-- stocks (broad_market_constituents) of that session, with the sector, industry and market value they had then.
CREATE TABLE IF NOT EXISTS market_group_daily
(
    `level` LowCardinality(String) COMMENT 'What the group is: market (every broad-market stock), sector, industry or size',
    `group_name` String COMMENT 'The sector or industry name, the size range by market value, or Broad market for the whole market. A stock with no known market value is in no size group.',
    `date` Date COMMENT 'Trading date',
    `member_count` UInt32 COMMENT 'How many broad-market stocks are in the group on the session',
    `pct_above_ema21d` Nullable(Float64) COMMENT 'Share of the group''s stocks that closed above their 21-day exponential average, as a fraction (0.4 = 40%). A stock without the average is not counted.',
    `pct_above_sma50d` Nullable(Float64) COMMENT 'Share of the group''s stocks that closed above their 50-day average, as a fraction (0.4 = 40%). A stock without the average is not counted.',
    `pct_above_sma200d` Nullable(Float64) COMMENT 'Share of the group''s stocks that closed above their 200-day average, as a fraction (0.4 = 40%). A stock without the average is not counted.',
    `new_highs_52w` Nullable(UInt32) COMMENT 'How many of the group''s stocks traded at or above their highest high of the last 252 trading days, the session included. Unknown when it is known for none of them.',
    `new_lows_52w` Nullable(UInt32) COMMENT 'How many of the group''s stocks traded at or below their lowest low of the last 252 trading days, the session included. Unknown when it is known for none of them.',
    `average_return` Nullable(Float64) COMMENT 'The day''s plain average total return of the stocks that were in the group the session before, as a fraction. One stock''s move counts as at most 30% up or down, and a stock without a known return is not counted.',
    `rotation_strength` Nullable(Float64) COMMENT 'The 5-session average of a running line of daily returns against the market, as a percentage above or below the line''s own 50-session average. Above zero, the group has lately been beating the market. Unknown when a return in those 50 sessions is unknown.',
    `rotation_change` Nullable(Float64) COMMENT 'The rotation strength less the rotation strength 10 sessions earlier, in percentage points. Unknown when either is unknown.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the key no longer has a row. A read with FINAL leaves markers out'
)
-- A range of dates is replaced by inserts only: its new rows, then a marker for each key it no longer has.
-- Read it with FINAL: without it, replaced rows and markers show.
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
PARTITION BY toYear(date)
ORDER BY (level, group_name, date);

-- "on_hold": the populate leaves this table out while the tables it reads are on hold (#1682).
-- python -m sigmarail.market_figures fills a range of dates by hand.
DROP VIEW IF EXISTS xform_market_group_daily;

CREATE VIEW IF NOT EXISTS xform_market_group_daily (
    level,
    group_name,
    date,
    member_count,
    pct_above_ema21d,
    pct_above_sma50d,
    pct_above_sma200d,
    new_highs_52w,
    new_lows_52w,
    average_return,
    rotation_strength,
    rotation_change,
    lastupdated
)
COMMENT '{"order":136,"target":"market_group_daily","on_hold":true,"sources":["broad_market_constituents","tickers","security_type_map","actions","screener_core_daily","screener_split_prices_daily","daily_total_return"],"chunk_size":"1m","grain":"date","lookback":59,"lookahead_sessions":0,"benchmarks":[],"reads":{"broad_market_constituents":[],"tickers":["permaticker","ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[],"screener_core_daily":["sector","industry","marketcap"],"screener_split_prices_daily":["high","low","close","sma50d","sma200d","ema21d","high_52w","low_52w"],"daily_total_return":["total_return"]}}'
AS
WITH
-- The chunk's sessions and the 59 before it: 49 daily moves make the 50 points of the line, the change looks
-- 10 sessions further back, and the first move takes its members from the session before it.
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
-- Each member once for each group it is in. marketcap is in millions of dollars.
placed AS (
    SELECT m.n AS n, m.date AS date, m.permaticker AS permaticker, g.1 AS level, g.2 AS group_name
    FROM members AS m
    LEFT JOIN (
        SELECT permaticker, date, sector, industry, marketcap
        FROM screener_core_daily FINAL
        WHERE date >= (SELECT min(date) FROM sessions) AND date <= toDate({chunk_end_date:String})
    ) AS c ON c.permaticker = m.permaticker AND c.date = m.date
    ARRAY JOIN arrayFilter(x -> x.2 != '', [
        ('market', 'Broad market'),
        ('sector', ifNull(c.sector, '')),
        ('industry', ifNull(c.industry, '')),
        ('size', multiIf(
            c.marketcap IS NULL, '',
            c.marketcap > 200000, 'Over $200 billion',
            c.marketcap >= 10000, '$10 to $200 billion',
            c.marketcap >= 2000, '$2 to $10 billion',
            'Under $2 billion'))
    ]) AS g
),
breadth AS (
    SELECT
        p.level AS level,
        p.group_name AS group_name,
        p.date AS date,
        toUInt32(count()) AS member_count,
        countIf(s.close > s.ema21d) / nullIf(countIf(s.close IS NOT NULL AND s.ema21d IS NOT NULL), 0) AS pct_above_ema21d,
        countIf(s.close > s.sma50d) / nullIf(countIf(s.close IS NOT NULL AND s.sma50d IS NOT NULL), 0) AS pct_above_sma50d,
        countIf(s.close > s.sma200d) / nullIf(countIf(s.close IS NOT NULL AND s.sma200d IS NOT NULL), 0) AS pct_above_sma200d,
        if(countIf(s.high IS NOT NULL AND s.high_52w IS NOT NULL) = 0, NULL, toUInt32(countIf(s.high >= s.high_52w))) AS new_highs_52w,
        if(countIf(s.low IS NOT NULL AND s.low_52w IS NOT NULL) = 0, NULL, toUInt32(countIf(s.low <= s.low_52w))) AS new_lows_52w
    FROM placed AS p
    LEFT JOIN (
        SELECT permaticker, date, high, low, close, sma50d, sma200d, ema21d, high_52w, low_52w
        FROM screener_split_prices_daily FINAL
        WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
    ) AS s ON s.permaticker = p.permaticker AND s.date = p.date
    WHERE p.date >= toDate({chunk_start_date:String})
    GROUP BY level, group_name, date
    -- A session whose prices are not loaded has no row, rather than a row of zero highs and lows.
    HAVING max(s.date) = p.date
),
-- The groups' returns on a session use the members of the session before, as they were grouped then. One
-- stock's move counts as at most 30% up or down. The values are sorted before they are averaged, so the
-- same rows always give the same last digit.
averages AS (
    SELECT
        p.level AS level,
        p.group_name AS group_name,
        r.n AS n,
        any(r.date) AS date,
        arrayAvg(arraySort(groupArray(greatest(-0.3, least(0.3, r.total_return))))) AS average_return
    FROM placed AS p
    INNER JOIN (
        SELECT d.permaticker AS permaticker, s.n AS n, d.date AS date, assumeNotNull(d.total_return) AS total_return
        FROM daily_total_return AS d FINAL
        INNER JOIN sessions AS s ON s.date = d.date
        WHERE d.date >= (SELECT min(date) FROM sessions) AND d.date <= toDate({chunk_end_date:String})
          AND d.total_return IS NOT NULL
    ) AS r ON r.permaticker = p.permaticker AND r.n = p.n + 1
    GROUP BY level, group_name, n
),
moves AS (
    SELECT level, group_name, n, date, average_return,
           log1p(average_return) - log1p(anyIf(average_return, level = 'market') OVER (PARTITION BY n)) AS move
    FROM averages
),
-- A session without a known move leaves fewer than 49, so the strength is unknown, never read across the gap.
strengths AS (
    SELECT level, group_name, n, date, average_return,
           if(length(line) = 50, (exp(arrayAvg(arraySlice(line, -5)) - arrayAvg(line)) - 1) * 100, NULL) AS strength
    FROM (
        SELECT level, group_name, n, date, average_return,
               arrayPushFront(arrayCumSum(groupArray(move) OVER (
                   PARTITION BY level, group_name ORDER BY n RANGE BETWEEN 48 PRECEDING AND CURRENT ROW)), 0.) AS line
        FROM moves
    )
),
rotation AS (
    SELECT level, group_name, date, average_return, strength,
           strength - any(strength) OVER (
               PARTITION BY level, group_name ORDER BY n RANGE BETWEEN 10 PRECEDING AND 10 PRECEDING) AS change
    FROM strengths
)
SELECT
    b.level AS level,
    b.group_name AS group_name,
    b.date AS date,
    b.member_count AS member_count,
    b.pct_above_ema21d AS pct_above_ema21d,
    b.pct_above_sma50d AS pct_above_sma50d,
    b.pct_above_sma200d AS pct_above_sma200d,
    b.new_highs_52w AS new_highs_52w,
    b.new_lows_52w AS new_lows_52w,
    if(r.level = '', NULL, r.average_return) AS average_return,
    r.strength AS rotation_strength,
    r.change AS rotation_change,
    now() AS lastupdated
FROM breadth AS b
LEFT JOIN rotation AS r ON r.level = b.level AND r.group_name = b.group_name AND r.date = b.date;
