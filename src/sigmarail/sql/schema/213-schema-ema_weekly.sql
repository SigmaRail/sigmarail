-- Weekly EMA state table (#1265; ADR 0057 rule 3, ADR 0060 rules 1, 2 and 4).
--
-- The stored ema12w, ema20w and ema26w (ADR 0022, #1266), with the fold's state stored so that a
-- run extends each ticker from its stored previous week instead of re-reading the ticker's whole
-- price history. This is the only place they are computed: weekly_metrics no longer carries them,
-- and weekly_metrics_derived reads them from here (ADR 0126).

CREATE TABLE IF NOT EXISTS ema_weekly
(
    `ticker` String COMMENT 'Ticker symbol',
    `date` Date COMMENT 'Monday of the week (toMonday), as weekly_metrics labels a week. Only closed weeks are stored: the Friday of the week is on or before the last session in daily_price_sequence',
    `close` Float64 COMMENT 'Internal fold state (ADR 0060 rule 2): the week''s split-adjusted close (sep.close or sfp.close on its last session) the fold read. A run resumes from this week only while the source close for the week still equals it',
    `ema12w` Nullable(Float64) COMMENT '12-week EMA of split-adjusted weekly close: alpha 2/13, seeded with the SMA of the ticker''s first 12 weekly closes on its 12th week; NULL before it',
    `ema20w` Nullable(Float64) COMMENT '20-week EMA of split-adjusted weekly close: alpha 2/21, seeded with the SMA of the ticker''s first 20 weekly closes on its 20th week; NULL before it',
    `ema26w` Nullable(Float64) COMMENT '26-week EMA of split-adjusted weekly close: alpha 2/27, seeded with the SMA of the ticker''s first 26 weekly closes on its 26th week; NULL before it',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
-- Yearly: a restated ticker rewrites its whole history in one INSERT (see 212-schema-ema_daily.sql).
PARTITION BY toYear(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: ema_weekly
--
-- A week's close is argMax(close, date) over the week's SEP rows (tickers labelled SEP/stocks)
-- or SFP rows (SFP/funds), as weekly_metrics takes it; weeks without a close are skipped. The
-- week holding the chunk end is read to its Friday (lookahead_sessions 5), so a closed week's
-- close is always its last session's close. The closed form and the two anchors are those of
-- 212-schema-ema_daily.sql, by week:
--   * Seeded: the stored row of the ticker's last week before the chunk's first week, found
--     within the 400 days before it, valid only when its stored close equals today's source week
--     close and all three EMAs are not NULL. Only the chunk's weeks fold and are written.
--   * Whole series: otherwise. Every closed week up to the chunk end is folded and written.
-- Weeks are written only once closed: Monday + 4 days on or before the last session in
-- daily_price_sequence, as weekly_metrics does.
DROP VIEW IF EXISTS xform_ema_weekly;

CREATE VIEW IF NOT EXISTS xform_ema_weekly (
    ticker,
    date,
    close,
    ema12w,
    ema20w,
    ema26w,
    lastupdated
)
COMMENT '{"order":3,"target":"ema_weekly","sources":["sep","tickers","security_type_map","actions","sfp","daily_price_sequence"],"chunk_size":"12m","ticker_batch":2000,"max_memory_usage":3000000000,"grain":"ticker","lookback":"406d","self_reach":1,"lookahead_sessions":5,"benchmarks":[],"reads":{"sep":["close"],"tickers":["ticker","category","siccode"],"sfp":["close"],"daily_price_sequence":["date"],"ema_weekly":["close","ema12w","ema20w","ema26w"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
bounds AS (
    SELECT toMonday(toDate({chunk_start_date:String})) AS first_week,
           toMonday(toDate({chunk_end_date:String})) AS last_week,
           (SELECT max(date) FROM daily_price_sequence FINAL) AS last_session
),
-- Weekly closes from 400 days before the chunk's first week to the Friday of its last week.
recent_weeks AS (
    SELECT ticker, toMonday(date) AS week_start, argMax(`close`, date) AS week_close
    FROM (
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
        FROM sep AS p FINAL
        INNER JOIN admitted_tickers AS t ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
        WHERE (t.shell_from IS NULL OR p.date < t.shell_from OR p.date >= t.admitted_from)
          AND p.date BETWEEN (SELECT first_week FROM bounds) - INTERVAL 400 DAY
                         AND (SELECT last_week FROM bounds) + INTERVAL 6 DAY
          AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
        UNION ALL
        SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
        FROM sfp AS p FINAL
        INNER JOIN admitted_tickers AS t ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
        WHERE (t.shell_from IS NULL OR p.date < t.shell_from OR p.date >= t.admitted_from)
          AND p.date BETWEEN (SELECT first_week FROM bounds) - INTERVAL 400 DAY
                         AND (SELECT last_week FROM bounds) + INTERVAL 6 DAY
          AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    )
    GROUP BY ticker, week_start
    HAVING week_close IS NOT NULL
),
-- Tickers with closed weeks in the chunk.
chunk_tickers AS (
    SELECT ticker
    FROM recent_weeks
    WHERE week_start BETWEEN (SELECT first_week FROM bounds) AND (SELECT last_week FROM bounds)
      AND week_start + 4 <= (SELECT last_session FROM bounds)
    GROUP BY ticker
),
prev_week AS (
    SELECT ticker, max(week_start) AS prev_week, argMax(week_close, week_start) AS prev_close
    FROM recent_weeks
    WHERE week_start < (SELECT first_week FROM bounds)
      AND ticker IN (SELECT ticker FROM chunk_tickers)
    GROUP BY ticker
),
seed AS (
    SELECT p.ticker AS ticker, assumeNotNull(e.ema12w) AS a12, assumeNotNull(e.ema20w) AS a20,
           assumeNotNull(e.ema26w) AS a26
    FROM prev_week AS p
    INNER JOIN (
        SELECT ticker, date, `close`, ema12w, ema20w, ema26w
        FROM ema_weekly FINAL
        WHERE date >= (SELECT first_week FROM bounds) - INTERVAL 400 DAY
          AND date < (SELECT first_week FROM bounds)
          AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    ) AS e ON e.ticker = p.ticker AND e.date = p.prev_week
    WHERE e.ema12w IS NOT NULL AND e.ema20w IS NOT NULL AND e.ema26w IS NOT NULL
      AND e.`close` = p.prev_close
),
whole_series_tickers AS (
    -- An anti join, not NOT IN (SELECT ...): the nested IN chain made the INSERT through the parameterized view exceed the server's 512 KiB thread stack (#363).
    SELECT c.ticker AS ticker
    FROM chunk_tickers AS c
    LEFT ANTI JOIN seed AS s ON s.ticker = c.ticker
),
whole_series AS (
    SELECT ticker, week_start, toFloat64(assumeNotNull(week_close)) AS x,
           row_number() OVER (PARTITION BY ticker ORDER BY week_start) AS k
    FROM (
        SELECT ticker, toMonday(date) AS week_start, argMax(`close`, date) AS week_close
        FROM (
            SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
            FROM sep AS p FINAL
            INNER JOIN admitted_tickers AS t ON t.ticker = p.ticker AND t.`table` IN ('SEP', 'stocks')
            WHERE (t.shell_from IS NULL OR p.date < t.shell_from OR p.date >= t.admitted_from)
              AND p.date <= (SELECT last_week FROM bounds) + INTERVAL 6 DAY
              AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
              AND p.ticker IN (SELECT ticker FROM whole_series_tickers)
            UNION ALL
            SELECT p.ticker AS ticker, p.date AS date, p.`close` AS `close`
            FROM sfp AS p FINAL
            INNER JOIN admitted_tickers AS t ON t.ticker = p.ticker AND t.`table` IN ('SFP', 'funds')
            WHERE (t.shell_from IS NULL OR p.date < t.shell_from OR p.date >= t.admitted_from)
              AND p.date <= (SELECT last_week FROM bounds) + INTERVAL 6 DAY
              AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
              AND p.ticker IN (SELECT ticker FROM whole_series_tickers)
        )
        GROUP BY ticker, week_start
    )
    WHERE week_close IS NOT NULL
),
folded AS (
    -- k counts the ticker's weeks in this pass; mN counts weeks after each EMA's anchor
    -- (from 1 when seeded; the seed week is m = 0 for a whole series).
    SELECT ticker, week_start, x, a12, a20, a26,
           toInt64(k) - if(seeded = 1, 0, 12) AS m12,
           toInt64(k) - if(seeded = 1, 0, 20) AS m20,
           toInt64(k) - if(seeded = 1, 0, 26) AS m26,
           intDiv(toInt64(max(k) OVER (PARTITION BY ticker)), 2) AS c
    FROM (
        SELECT r.ticker AS ticker, r.week_start AS week_start,
               toFloat64(assumeNotNull(r.week_close)) AS x,
               row_number() OVER (PARTITION BY r.ticker ORDER BY r.week_start) AS k,
               toUInt8(1) AS seeded, s.a12 AS a12, s.a20 AS a20, s.a26 AS a26
        FROM recent_weeks AS r
        INNER JOIN seed AS s ON s.ticker = r.ticker
        WHERE r.week_start >= (SELECT first_week FROM bounds)
        UNION ALL
        SELECT ticker, week_start, x, k, toUInt8(0) AS seeded,
               maxIf(sma12, k = 12) OVER (PARTITION BY ticker) AS a12,
               maxIf(sma20, k = 20) OVER (PARTITION BY ticker) AS a20,
               maxIf(sma26, k = 26) OVER (PARTITION BY ticker) AS a26
        FROM (
            SELECT ticker, week_start, x, k,
                   avg(x) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) AS sma12,
                   avg(x) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS sma20,
                   avg(x) OVER (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN 25 PRECEDING AND CURRENT ROW) AS sma26
            FROM whole_series
        )
    )
),
emas AS (
    SELECT ticker, week_start, x,
           if(m12 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 13, m12 - c) * (a12 * pow(1 - 2 / 13, c)
                   + 2 / 13 * sum(if(m12 > 0, x * pow(1 - 2 / 13, c - m12), 0)) OVER ema_weeks)
                   AS Nullable(Float64))) AS ema12w,
           if(m20 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 21, m20 - c) * (a20 * pow(1 - 2 / 21, c)
                   + 2 / 21 * sum(if(m20 > 0, x * pow(1 - 2 / 21, c - m20), 0)) OVER ema_weeks)
                   AS Nullable(Float64))) AS ema20w,
           if(m26 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 27, m26 - c) * (a26 * pow(1 - 2 / 27, c)
                   + 2 / 27 * sum(if(m26 > 0, x * pow(1 - 2 / 27, c - m26), 0)) OVER ema_weeks)
                   AS Nullable(Float64))) AS ema26w
    FROM folded
    WINDOW ema_weeks AS (PARTITION BY ticker ORDER BY week_start ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
)
SELECT ticker, week_start AS date, x AS `close`, ema12w, ema20w, ema26w, now() AS lastupdated
FROM emas
WHERE week_start <= (SELECT last_week FROM bounds)
  AND week_start + 4 <= (SELECT last_session FROM bounds);
