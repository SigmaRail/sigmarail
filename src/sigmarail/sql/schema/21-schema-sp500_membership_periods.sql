CREATE TABLE IF NOT EXISTS sp500_membership_periods
(
    `permaticker` String COMMENT 'The vendor''s identifier for the company. It stays the same when the company''s ticker changes.',
    `ticker` LowCardinality(String) COMMENT 'The ticker the company''s price history is filed under: its current or last ticker, which may differ from the one the S&P 500 list used on that date.',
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
-- tickers, by the first step that gives exactly one:
--   1. the stocks row with that ticker, priced on D (firstpricedate <= D <= lastpricedate);
--   2. a stocks row whose relatedtickers hold the ticker, priced on D;
--   3. the stocks row with that ticker whose last price is before D (an event or list dated
--      after the last trading day);
--   4. a related row whose last price is before D;
--   5. the row with that ticker, or a related row, whose prices begin after D (a listing
--      before the first price, such as a spin-off).
-- Several candidates in one step narrow to the one whose name equals the sp500 row's name,
-- then, among those (or all, when none has it), to the one whose own ticker appears in sp500.
-- If that leaves other than exactly one, the step finds none and the next step runs. A
-- ticker no step maps is unknown on D and opens no period. The row gives the company
-- (permaticker) and the ticker its prices carry.
--
-- Membership. A company is a member on D when any of its tickers is: the latest membership
-- list on or before D, with the 'added' and 'removed' events dated after that list up to and
-- including D applied to it. The lists are the quarter-end 'historical' rows, then the daily
-- 'current' rows from the first 'current' date (where both exist the daily list is used). A
-- list naming fewer than half as many tickers as the last list kept before it is truncated
-- and skipped, so membership on its date is the list before it plus the events. An event on
-- a list's date is already in that list. A ticker with an add and a removal on one date is
-- removed; across a company's tickers on one date, any add keeps it a member (a relabel
-- recorded as the old ticker removed and the new one added).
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
COMMENT '{"order":0,"target":"sp500_membership_periods","sources":["sp500","tickers","security_type_map","actions"],"source_timestamp_column":"lastupdated","target_timestamp_column":"none","grain":"date","lookback":"all","lookahead_sessions":"all","benchmarks":[],"reads":{"sp500":["name"],"tickers":["ticker","name","relatedtickers","firstpricedate","lastpricedate","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
    first_daily_list AS (
        SELECT min(date) AS first_date FROM sp500 FINAL WHERE action = 'current'
    ),
    all_list_rows AS (
        SELECT ticker, date AS list_date, any(name) AS name
        FROM sp500 FINAL
        WHERE action = 'current'
           OR (action = 'historical'
               AND (date < (SELECT first_date FROM first_daily_list)
                    OR (SELECT count() FROM sp500 FINAL WHERE action = 'current') = 0))
        GROUP BY ticker, date
    ),
    -- The lists kept, in date order: a list naming fewer than half as many tickers as the
    -- last list kept before it is truncated and skipped.
    list_dates AS (
        SELECT arrayJoin(arrayFold(
                   (acc, x) -> if(x.2 * 2 >= acc.1, (x.2, arrayPushBack(acc.2, x.1)), acc),
                   arraySort(groupArray((list_date, n))),
                   (toUInt64(0), CAST([], 'Array(Date)'))).2) AS list_date
        FROM (SELECT list_date, count() AS n FROM all_list_rows GROUP BY list_date)
    ),
    list_rows AS (
        SELECT ticker, list_date, name FROM all_list_rows
        WHERE list_date IN (SELECT list_date FROM list_dates)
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
        FROM admitted_tickers
        WHERE `table` IN ('SEP', 'stocks')
    ),
    sp500_tickers AS (
        SELECT DISTINCT ticker AS stock_ticker, toUInt8(1) AS in_sp500 FROM sp500 FINAL
    ),
    -- Every stocks row each ticker could name on each date, with its step.
    candidates AS (
        SELECT n.ticker AS ticker, n.on_date AS on_date, s.permaticker AS permaticker,
               s.stock_ticker AS stock_ticker, toUInt8(s.stock_name = n.name) AS same_name,
               multiIf(n.on_date < s.first_price, 5,
                       n.on_date <= s.last_price, if(s.own = 1, 1, 2),
                       if(s.own = 1, 3, 4)) AS step
        FROM named AS n
        INNER JOIN (SELECT stock_ticker AS link, stock_ticker, permaticker, stock_name,
                           first_price, last_price, toUInt8(1) AS own
                    FROM stock_rows
                    UNION ALL
                    SELECT related AS link, stock_ticker, permaticker, stock_name,
                           first_price, last_price, toUInt8(0) AS own
                    FROM stock_rows ARRAY JOIN splitByChar(' ', relatedtickers) AS related
                    WHERE related != '' AND related != stock_ticker) AS s ON s.link = n.ticker
    ),
    -- Within a step: the only candidate; else the only one with the sp500 name; else, among
    -- those with it (or all, when none has it), the only one whose own ticker is in sp500.
    step_chosen AS (
        SELECT ticker, on_date, step,
               multiIf(length(all_rows) = 1, all_rows,
                       length(by_name) = 1, by_name,
                       arrayFilter(x -> x.2 = 1, if(length(by_name) > 1, by_name, all_rows))) AS chosen
        FROM (
            SELECT c.ticker AS ticker, c.on_date AS on_date, c.step AS step,
                   groupUniqArray((c.permaticker, ifNull(sp.in_sp500, 0), c.same_name)) AS all_rows,
                   arrayFilter(x -> x.3 = 1, all_rows) AS by_name
            FROM candidates AS c
            LEFT JOIN sp500_tickers AS sp ON sp.stock_ticker = c.stock_ticker
            GROUP BY c.ticker, c.on_date, c.step
        )
    ),
    -- The company of each ticker on each date: the first step that gives exactly one.
    company AS (
        SELECT ticker, on_date, argMin(chosen[1].1, step) AS permaticker
        FROM step_chosen
        WHERE length(chosen) = 1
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
