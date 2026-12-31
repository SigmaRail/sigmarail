-- Forward returns from the exact total returns (#1682). HELD: nothing creates this view yet.
--
-- The view in 202-schema-screener_forward_returns_daily.sql reads closeadj by date, so one stock's
-- dividend makes every stock's forward returns stale on all of its dates. This one reads returns
-- that a later dividend or split doesn't change. It writes the same table and columns.
--
-- To switch on: put this view in place of the one in 202 and delete this file. That makes every
-- stored piece of the table stale, so it needs the owner's yes. daily_total_return,
-- screener_core_daily and screener_split_prices_daily must be filled and off hold first.
--
-- The two price tables join on their key, (permaticker, date). daily_total_return is keyed by
-- ticker today and joins on it; when its key becomes permaticker, join and partition by that too.
--
-- A return is NULL where daily_total_return's is: across an event with no known value, and over a
-- gap of more than 400 days. The present view has a number there. The averages leave NULL out.
CREATE VIEW IF NOT EXISTS xform_screener_forward_returns_daily (
    date,
    ticker,
    close,
    fwd_ret_5d,
    fwd_ret_21d,
    ew_universe_ret_5d,
    ew_universe_ret_21d,
    lastupdated
)
COMMENT '{"order":132,"target":"screener_forward_returns_daily","sources":["daily_total_return","screener_core_daily","screener_split_prices_daily"],"chunk_size":"3m","grain":"ticker","lookahead_sessions":21,"lookback":0,"benchmarks":[],"reads":{"daily_total_return":{"columns":["total_return_5d","total_return_1m"],"by":"date"},"screener_core_daily":{"columns":[],"by":"date"},"screener_split_prices_daily":["close"]}}'
AS
WITH
chunk_tickers AS (
    SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32})
),
chunk_stocks AS (
    SELECT DISTINCT permaticker
    FROM screener_core_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND ticker IN (SELECT ticker FROM chunk_tickers)
),
-- The return of the 5 (21) sessions that end 5 (21) rows later is the forward return of this row.
-- Past a stock's last row it is NULL. 40 calendar days hold more than 21 sessions.
ahead AS (
    SELECT
        ticker,
        date,
        leadInFrame(total_return_5d, 5) OVER by_day AS fwd_5,
        leadInFrame(total_return_1m, 21) OVER by_day AS fwd_21
    FROM daily_total_return FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND addDays(toDate({chunk_end_date:String}), 40)
    WINDOW by_day AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN CURRENT ROW AND 21 FOLLOWING)
),
-- Every stock of the screener, whichever ones the chunk writes: the averages need them all.
rets AS (
    SELECT u.permaticker AS permaticker, u.ticker AS ticker, u.date AS date, a.fwd_5 AS fwd_5, a.fwd_21 AS fwd_21
    FROM (
        SELECT permaticker, ticker, date
        FROM screener_core_daily FINAL
        WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
    ) AS u
    LEFT JOIN ahead AS a ON a.ticker = u.ticker AND a.date = u.date
),
universe AS (
    SELECT date, avg(fwd_5) AS ew_5, avg(fwd_21) AS ew_21
    FROM rets
    GROUP BY date
)
SELECT
    r.date AS date,
    r.ticker AS ticker,
    toFloat32(p.close) AS close,
    toFloat32(r.fwd_5) AS fwd_ret_5d,
    toFloat32(r.fwd_21) AS fwd_ret_21d,
    toFloat32(e.ew_5) AS ew_universe_ret_5d,
    toFloat32(e.ew_21) AS ew_universe_ret_21d,
    now() AS lastupdated
FROM (SELECT * FROM rets WHERE ticker IN (SELECT ticker FROM chunk_tickers)) AS r
INNER JOIN (
    SELECT permaticker, date, assumeNotNull(close) AS close
    FROM screener_split_prices_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND permaticker IN (SELECT permaticker FROM chunk_stocks)
      AND close IS NOT NULL
) AS p ON p.permaticker = r.permaticker AND p.date = r.date
INNER JOIN universe AS e ON e.date = r.date;
