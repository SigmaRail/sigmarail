-- Total returns and dividend-adjusted prices from traded prices and the checked event list (#1682).
--
-- A return uses closeunadj on its own days and the events between them, so a later dividend or
-- split changes no stored return. The adjusted prices do change with a later event: they are the
-- traded price times the price_factor of every later event, so they equal the traded price on the
-- security's latest day. An event with no known value makes the returns across it NULL, while the
-- adjusted prices leave it out and keep their values.
CREATE TABLE IF NOT EXISTS daily_total_return
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `date` Date COMMENT 'Trading date: a row of daily_prices',
    `total_return` Nullable(Float64) COMMENT 'Total return from the previous trading day''s close, as a fraction: (split ratio x closeunadj + cash per share) / previous closeunadj - 1. NULL on the first day, after a gap of more than 400 days, and when an event of the day has no known value',
    `openadj` Nullable(Float64) COMMENT 'Open, adjusted for splits, dividends and spinoffs: open x closeadj / close. An event with no known value is left out',
    `highadj` Nullable(Float64) COMMENT 'High, adjusted for splits, dividends and spinoffs: high x closeadj / close. An event with no known value is left out',
    `lowadj` Nullable(Float64) COMMENT 'Low, adjusted for splits, dividends and spinoffs: low x closeadj / close. An event with no known value is left out',
    `closeadj` Nullable(Float64) COMMENT 'closeunadj times the price_factor of every later event. An event with no known value is left out, so a ratio of two values across it leaves it out too',
    `total_return_5d` Nullable(Float64) COMMENT '5-session total return, as a fraction. NULL when the earlier row is missing or more than 400 days back, or an event between has no known value',
    `total_return_10d` Nullable(Float64) COMMENT '10-session total return; NULL as for total_return_5d',
    `total_return_1m` Nullable(Float64) COMMENT '21-session total return; NULL as for total_return_5d',
    `total_return_3m` Nullable(Float64) COMMENT '63-session total return; NULL as for total_return_5d',
    `total_return_6m` Nullable(Float64) COMMENT '126-session total return; NULL as for total_return_5d',
    `total_return_1y` Nullable(Float64) COMMENT '252-session total return; NULL as for total_return_5d',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the permaticker and date no longer have a row. A read with FINAL leaves markers out'
)
-- A security is replaced by inserts only: its new rows, then a marker for each key it no longer has.
-- The key has permaticker, so a renamed security's rows are replaced under the key they had. For one
-- ticker, look its permaticker up first: a condition on ticker reads every row.
-- Read it with FINAL: without it, replaced rows and markers show.
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
-- Yearly: an event rewrites the security's whole history.
PARTITION BY toYear(date)
ORDER BY (permaticker, date);

-- "on_hold": the populate leaves this table out. sigmarail-exact-returns builds it for the tickers
-- it is given, until the flag is removed (#1682).
DROP VIEW IF EXISTS xform_daily_total_return;

CREATE VIEW IF NOT EXISTS xform_daily_total_return (
    permaticker,
    ticker,
    date,
    total_return,
    openadj,
    highadj,
    lowadj,
    closeadj,
    total_return_5d,
    total_return_10d,
    total_return_1m,
    total_return_3m,
    total_return_6m,
    total_return_1y,
    lastupdated
)
COMMENT '{"order":2,"target":"daily_total_return","on_hold":true,"sources":["daily_prices","checked_action_steps","tickers","security_type_map","actions"],"chunk_size":"12m","grain":"ticker","lookback":"406d","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_prices":["open","high","low","close","closeunadj"],"checked_action_steps":["permaticker","date","split_ratio","cash","is_known","price_factor"],"tickers":["permaticker","ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
chunk_tickers AS (
    SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32})
),
stocks AS (
    SELECT permaticker, ticker FROM admitted_tickers WHERE ticker IN (SELECT ticker FROM chunk_tickers)
),
-- nan stands for "not known" inside this query: it carries through every product. The output has NULL.
steps AS (
    SELECT permaticker, date, split_ratio, cash, price_factor, is_known
    FROM checked_action_steps
    WHERE permaticker IN (SELECT permaticker FROM stocks)
),
prices AS (
    SELECT
        i.permaticker AS permaticker,
        p.ticker AS ticker,
        p.date AS date,
        p.open AS open,
        p.high AS high,
        p.low AS low,
        p.close AS close,
        if(ifNull(p.closeunadj, 0) > 0, toFloat64(assumeNotNull(p.closeunadj)), nan) AS price,
        s.permaticker != '' AS has_event,
        -- What one share held before the day is worth after it, per dollar of the day's close.
        multiIf(NOT has_event, 1., s.is_known = 0, nan, s.split_ratio + s.cash / price) AS growth,
        row_number() OVER by_day AS n,
        lagInFrame(price, 1, nan) OVER by_day AS price_1, lagInFrame(p.date, 1) OVER by_day AS date_1,
        lagInFrame(price, 5, nan) OVER by_day AS price_5, lagInFrame(p.date, 5) OVER by_day AS date_5,
        lagInFrame(price, 10, nan) OVER by_day AS price_10, lagInFrame(p.date, 10) OVER by_day AS date_10,
        lagInFrame(price, 21, nan) OVER by_day AS price_21, lagInFrame(p.date, 21) OVER by_day AS date_21,
        lagInFrame(price, 63, nan) OVER by_day AS price_63, lagInFrame(p.date, 63) OVER by_day AS date_63,
        lagInFrame(price, 126, nan) OVER by_day AS price_126, lagInFrame(p.date, 126) OVER by_day AS date_126,
        lagInFrame(price, 252, nan) OVER by_day AS price_252, lagInFrame(p.date, 252) OVER by_day AS date_252
    FROM (
        SELECT ticker, date, open, high, low, close, closeunadj
        FROM daily_prices FINAL
        WHERE date BETWEEN toDate({chunk_start_date:String}) - 400 AND toDate({chunk_end_date:String})
          AND ticker IN (SELECT ticker FROM stocks)
    ) AS p
    INNER JOIN stocks AS i ON i.ticker = p.ticker
    LEFT JOIN steps AS s ON s.permaticker = i.permaticker AND s.date = p.date
    WINDOW by_day AS (PARTITION BY i.permaticker ORDER BY p.date ROWS BETWEEN 252 PRECEDING AND CURRENT ROW)
),
-- Each security's event days in the price window, in date order, so a product is always the same.
window_events AS (
    SELECT permaticker, arraySort(groupArray((n, growth))) AS growths FROM prices WHERE has_event GROUP BY permaticker
),
all_events AS (
    SELECT permaticker, arraySort(groupArray((date, price_factor))) AS factors FROM steps GROUP BY permaticker
),
-- arrayProduct of an empty array is 0, so every product starts from 1.
-- An earlier row counts only within 400 days, so a return does not depend on where a chunk starts.
returns AS (
    SELECT
        p.permaticker AS permaticker,
        p.ticker AS ticker,
        p.date AS date,
        p.open AS open,
        p.high AS high,
        p.low AS low,
        p.close AS close,
        p.price * arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.date, a.factors)), 1.)) AS adjusted,
        p.growth * p.price / if(p.date_1 >= p.date - 400, p.price_1, nan) - 1 AS r_1,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 5 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_5 >= p.date - 400, p.price_5, nan) - 1 AS r_5,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 10 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_10 >= p.date - 400, p.price_10, nan) - 1 AS r_10,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 21 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_21 >= p.date - 400, p.price_21, nan) - 1 AS r_21,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 63 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_63 >= p.date - 400, p.price_63, nan) - 1 AS r_63,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 126 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_126 >= p.date - 400, p.price_126, nan) - 1 AS r_126,
        arrayProduct(arrayPushFront(arrayMap(e -> e.2, arrayFilter(e -> e.1 > p.n - 252 AND e.1 <= p.n, w.growths)), 1.)) * p.price / if(p.date_252 >= p.date - 400, p.price_252, nan) - 1 AS r_252
    FROM prices AS p
    LEFT JOIN window_events AS w ON w.permaticker = p.permaticker
    LEFT JOIN all_events AS a ON a.permaticker = p.permaticker
    WHERE p.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
)
SELECT
    permaticker,
    ticker,
    date,
    if(isFinite(r_1), r_1, NULL) AS total_return,
    if(isFinite(adjusted), open * adjusted / nullIf(close, 0), NULL) AS openadj,
    if(isFinite(adjusted), high * adjusted / nullIf(close, 0), NULL) AS highadj,
    if(isFinite(adjusted), low * adjusted / nullIf(close, 0), NULL) AS lowadj,
    if(isFinite(adjusted), adjusted, NULL) AS closeadj,
    if(isFinite(r_5), r_5, NULL) AS total_return_5d,
    if(isFinite(r_10), r_10, NULL) AS total_return_10d,
    if(isFinite(r_21), r_21, NULL) AS total_return_1m,
    if(isFinite(r_63), r_63, NULL) AS total_return_3m,
    if(isFinite(r_126), r_126, NULL) AS total_return_6m,
    if(isFinite(r_252), r_252, NULL) AS total_return_1y,
    now() AS lastupdated
FROM returns;
