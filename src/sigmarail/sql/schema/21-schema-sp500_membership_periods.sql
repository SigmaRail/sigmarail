CREATE TABLE IF NOT EXISTS sp500_membership_periods
(
    `permaticker` String COMMENT 'The company: tickers.permaticker, the vendor''s identifier for an issuer, which stays the same when its ticker changes.',
    `ticker` LowCardinality(String) COMMENT 'The ticker the company''s prices carry: its stocks row in tickers.',
    `member_start_date` Date COMMENT 'The first day of the membership period: the day the company was added, or, where no add is recorded, the date of the membership list that first names it.',
    `member_end_date` Nullable(Date) COMMENT 'The last day the company was an S&P 500 member. Unknown while it is still a member.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
ORDER BY (permaticker, member_start_date)
SETTINGS index_granularity = 8192
COMMENT 'Stores resolved S&P 500 membership periods (start and end dates) for each company.';

-- Managed transform view for target: sp500_membership_periods
-- Resolves S&P 500 membership periods per company from the sp500 source (ADR 0023 rule 1,
-- ADR 0130 rule 3).
--
-- Company. The lists and events name a ticker string, and one company can appear under
-- several over time (ANSS then ANSS1, PSKY then SKYD) while a string can later belong to
-- another company (SATS). Each list or event ticker on its date D maps to one stocks row of
-- tickers, by the first rule that gives exactly one:
--   1. the stocks row with that ticker, priced on D (firstpricedate <= D <= lastpricedate);
--   2. the stocks rows whose relatedtickers hold the ticker, priced on D: the only one; else
--      the only one whose name equals the sp500 row's name; else, among those with that name
--      (or all of them when none has it), the only one whose own ticker appears in sp500;
--   3. the stocks row with that ticker whose prices begin after D (a listing before the
--      first price, such as a spin-off);
--   4. otherwise the ticker is unknown on D and opens no period.
-- The row gives the company (permaticker) and the ticker its prices carry.
--
-- Membership. A company is a member on D when any of its tickers is: the latest membership
-- list on or before D, with the 'added' and 'removed' events dated after that list up to and
-- including D applied to it. The lists are the quarter-end 'historical' rows, then the daily
-- 'current' rows from the first 'current' date (where both exist the daily list is used). An
-- event on a list's date is already in that list. A ticker with an add and a removal on one
-- date is removed; across a company's tickers on one date, any add keeps it a member (a
-- relabel recorded as the old ticker removed and the new one added).
--
-- Periods. Membership is evaluated at every list date and every event date (the only dates
-- it can change), and each run of member dates becomes one period. A period ends the day
-- before the first date the company is out. A company still a member on the latest date has
-- an unknown end (NULL), never a far-future date. Before the first list membership is
-- unknown, so no period starts earlier.
--
-- Every join here is either an inner join or reads a constant 1 from the joined side
-- wrapped in ifNull(..., 0), so the result is the same whether the server returns NULL or
-- a default for an unmatched row (it returns a default: join_use_nulls = 0). The period
-- ends come from a window over the runs, not from a join.
--
-- A reader joins prices on `ticker` and tests
-- `member_start_date <= d AND (member_end_date IS NULL OR d <= member_end_date)`.
--
DROP VIEW IF EXISTS xform_sp500_membership_periods;

CREATE VIEW IF NOT EXISTS xform_sp500_membership_periods (
    permaticker,
    ticker,
    member_start_date,
    member_end_date
)
COMMENT '{"order":0,"target":"sp500_membership_periods","sources":["sp500","tickers"],"source_timestamp_column":"lastupdated","target_timestamp_column":"none","grain":"date","lookback":"all","lookahead_sessions":"all","benchmarks":[],"reads":{"sp500":[],"tickers":[]}}'
AS
WITH
    first_daily_list AS (
        SELECT min(date) AS first_date FROM sp500 FINAL WHERE action = 'current'
    ),
    list_rows AS (
        SELECT ticker, date AS list_date, any(name) AS name
        FROM sp500 FINAL
        WHERE action = 'current'
           OR (action = 'historical'
               AND (date < (SELECT first_date FROM first_daily_list)
                    OR (SELECT count() FROM sp500 FINAL WHERE action = 'current') = 0))
        GROUP BY ticker, date
    ),
    list_dates AS (
        SELECT DISTINCT list_date FROM list_rows
    ),
    -- One flag per ticker and date; an add and a removal on one date read as a removal.
    event_rows AS (
        SELECT ticker, date AS event_date, any(name) AS name,
               toUInt8(countIf(action = 'removed') = 0) AS is_member
        FROM sp500 FINAL
        WHERE action IN ('added', 'removed')
          AND date >= (SELECT min(list_date) FROM list_dates)
        GROUP BY ticker, date
    ),
    -- Every ticker and date to map, with the name the sp500 row gives it.
    named AS (
        SELECT ticker, on_date, any(name) AS name
        FROM (SELECT ticker, list_date AS on_date, name FROM list_rows
              UNION ALL
              SELECT ticker, event_date AS on_date, name FROM event_rows)
        GROUP BY ticker, on_date
    ),
    stock_rows AS (
        SELECT ticker AS stock_ticker, permaticker, name AS stock_name, relatedtickers,
               toDateOrNull(firstpricedate) AS first_price, toDateOrNull(lastpricedate) AS last_price
        FROM tickers FINAL
        WHERE `table` = 'stocks'
    ),
    sp500_tickers AS (
        SELECT DISTINCT ticker AS stock_ticker, toUInt8(1) AS in_sp500 FROM sp500 FINAL
    ),
    -- Rule 1: its own stocks row, priced on the date.
    own_priced AS (
        SELECT n.ticker AS ticker, n.on_date AS on_date, s.permaticker AS permaticker, toUInt8(1) AS rule
        FROM named AS n
        INNER JOIN stock_rows AS s ON s.stock_ticker = n.ticker
        WHERE s.first_price <= n.on_date AND n.on_date <= s.last_price
    ),
    -- Rule 2: the stocks rows that name it among their related tickers, priced on the date.
    related_candidates AS (
        SELECT n.ticker AS ticker, n.on_date AS on_date, r.permaticker AS permaticker,
               toUInt8(r.stock_name = n.name) AS same_name,
               ifNull(sp.in_sp500, 0) AS in_sp500
        FROM named AS n
        INNER JOIN (SELECT stock_ticker, permaticker, stock_name, first_price, last_price, related
                    FROM stock_rows ARRAY JOIN splitByChar(' ', relatedtickers) AS related
                    WHERE related != '') AS r ON r.related = n.ticker
        LEFT JOIN sp500_tickers AS sp ON sp.stock_ticker = r.stock_ticker
        WHERE r.first_price <= n.on_date AND n.on_date <= r.last_price
    ),
    related_chosen AS (
        SELECT ticker, on_date,
               multiIf(length(all_rows) = 1, all_rows,
                       length(by_name) = 1, by_name,
                       arrayFilter(x -> x.2 = 1, if(length(by_name) > 1, by_name, all_rows))) AS chosen
        FROM (
            SELECT ticker, on_date,
                   groupArray((permaticker, in_sp500, same_name)) AS all_rows,
                   arrayFilter(x -> x.3 = 1, all_rows) AS by_name
            FROM related_candidates
            GROUP BY ticker, on_date
        )
    ),
    related_one AS (
        SELECT ticker, on_date, chosen[1].1 AS permaticker, toUInt8(2) AS rule
        FROM related_chosen
        WHERE length(chosen) = 1
    ),
    -- Rule 3: its own stocks row, whose prices begin after the date.
    own_before_prices AS (
        SELECT n.ticker AS ticker, n.on_date AS on_date, s.permaticker AS permaticker, toUInt8(3) AS rule
        FROM named AS n
        INNER JOIN stock_rows AS s ON s.stock_ticker = n.ticker
        WHERE n.on_date < s.first_price
    ),
    -- The company of each ticker on each date, by the first rule that gives one.
    company AS (
        SELECT ticker, on_date, argMin(permaticker, rule) AS permaticker
        FROM (SELECT * FROM own_priced
              UNION ALL SELECT * FROM related_one
              UNION ALL SELECT * FROM own_before_prices)
        GROUP BY ticker, on_date
    ),
    list_members AS (
        SELECT DISTINCT c.permaticker AS permaticker, l.list_date AS list_date
        FROM list_rows AS l
        INNER JOIN company AS c ON c.ticker = l.ticker AND c.on_date = l.list_date
    ),
    membership_events AS (
        SELECT c.permaticker AS permaticker, e.event_date AS event_date, max(e.is_member) AS is_member
        FROM event_rows AS e
        INNER JOIN company AS c ON c.ticker = e.ticker AND c.on_date = e.event_date
        GROUP BY c.permaticker, e.event_date
    ),
    check_dates AS (
        SELECT list_date AS check_date FROM list_dates
        UNION DISTINCT
        SELECT event_date FROM membership_events
    ),
    -- Each check date with the latest list on or before it.
    dated AS (
        SELECT cd.check_date AS check_date, ld.list_date AS list_date
        FROM (SELECT check_date, toUInt8(1) AS k FROM check_dates) AS cd
        ASOF INNER JOIN (SELECT list_date, toUInt8(1) AS k FROM list_dates) AS ld
            ON cd.k = ld.k AND cd.check_date >= ld.list_date
    ),
    grid AS (
        SELECT t.permaticker AS permaticker, d.check_date AS check_date, d.list_date AS list_date
        FROM (SELECT DISTINCT permaticker FROM list_members
              UNION DISTINCT SELECT DISTINCT permaticker FROM membership_events) AS t
        CROSS JOIN dated AS d
    ),
    with_list AS (
        SELECT g.permaticker AS permaticker, g.check_date AS check_date, g.list_date AS list_date,
               ifNull(lm.listed, 0) AS listed
        FROM grid AS g
        LEFT JOIN (SELECT permaticker, list_date, toUInt8(1) AS listed FROM list_members) AS lm
            ON g.permaticker = lm.permaticker AND g.list_date = lm.list_date
    ),
    -- The latest event on or before each check date; it counts only if after the list.
    with_event AS (
        SELECT w.permaticker AS permaticker, w.check_date AS check_date,
               if(ifNull(e.has_event, 0) = 1 AND e.event_date > w.list_date, e.is_member, w.listed) AS is_member
        FROM with_list AS w
        ASOF LEFT JOIN (SELECT permaticker, event_date, is_member, toUInt8(1) AS has_event
                        FROM membership_events) AS e
            ON w.permaticker = e.permaticker AND w.check_date >= e.event_date
    ),
    changes AS (
        SELECT permaticker, check_date, is_member
        FROM (
            SELECT permaticker, check_date, is_member,
                   lagInFrame(is_member, 1, toUInt8(0)) OVER (PARTITION BY permaticker ORDER BY check_date
                       ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS was_member
            FROM with_event
        )
        WHERE is_member != was_member
    ),
    periods AS (
        SELECT permaticker, check_date, is_member,
               leadInFrame(toNullable(check_date)) OVER (PARTITION BY permaticker ORDER BY check_date
                   ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) AS next_change
        FROM changes
    )
SELECT
    p.permaticker AS permaticker,
    s.stock_ticker AS ticker,
    p.check_date AS member_start_date,
    if(p.next_change IS NULL, CAST(NULL, 'Nullable(Date)'),
       toNullable(p.next_change - INTERVAL 1 DAY)) AS member_end_date
FROM periods AS p
INNER JOIN stock_rows AS s ON s.permaticker = p.permaticker
WHERE p.is_member = 1
ORDER BY permaticker, member_start_date;
