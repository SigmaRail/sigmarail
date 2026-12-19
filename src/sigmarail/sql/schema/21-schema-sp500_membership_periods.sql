CREATE TABLE IF NOT EXISTS sp500_membership_periods
(
    `ticker` LowCardinality(String) COMMENT 'Ticker Symbol, matching sp500 table.',
    `member_start_date` Date COMMENT 'The first day of the membership period: the day the ticker was added, or, where no add is recorded, the date of the membership list that first names it.',
    `member_end_date` Nullable(Date) COMMENT 'The last day the ticker was an S&P 500 member. Unknown while it is still a member.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
ORDER BY (ticker, member_start_date)
SETTINGS index_granularity = 8192
COMMENT 'Stores resolved S&P 500 membership periods (start and end dates) for each ticker.';

-- Managed transform view for target: sp500_membership_periods
-- Resolves S&P 500 membership periods from the sp500 source (ADR 0023 rule 1, ADR 0130).
--
-- Membership on a date D is the latest membership list on or before D, with the 'added'
-- and 'removed' events dated after that list up to and including D applied to it. The
-- lists are the quarter-end 'historical' rows, then the daily 'current' rows from the
-- first 'current' date (where both exist the daily list is used). An event on a list's
-- date is already in that list. An 'added' event makes the ticker a member on its date; a
-- 'removed' event makes it not a member on its date, so its last member day is the day
-- before.
--
-- Membership is evaluated at every list date and every event date (the only dates it can
-- change), and each run of member dates becomes one period. A period starts on the date
-- it begins (an add, or a list that names the ticker when no event explains it) and ends
-- the day before the first date the ticker is out. A ticker still a member on the latest
-- date has an unknown end (NULL), never a far-future date. Before the first list
-- membership is unknown, so no period starts earlier.
--
-- Every join here is either an inner join or reads a constant 1 from the joined side
-- wrapped in ifNull(..., 0), so the result is the same whether the server returns NULL or
-- a default for an unmatched row (it returns a default: join_use_nulls = 0). The period
-- ends come from a window over the runs, not from a join.
--
-- A reader tests `member_start_date <= d AND (member_end_date IS NULL OR d <= member_end_date)`.
--
DROP VIEW IF EXISTS xform_sp500_membership_periods;

CREATE VIEW IF NOT EXISTS xform_sp500_membership_periods (
    ticker,
    member_start_date,
    member_end_date
)
COMMENT '{"order":0,"target":"sp500_membership_periods","sources":["sp500"],"source_timestamp_column":"lastupdated","target_timestamp_column":"none","grain":"date","lookback":"all","lookahead_sessions":"all","benchmarks":[],"reads":{"sp500":[]}}'
AS
WITH
    first_daily_list AS (
        SELECT min(date) AS first_date FROM sp500 FINAL WHERE action = 'current'
    ),
    list_members AS (
        SELECT DISTINCT ticker, date AS list_date
        FROM sp500 FINAL
        WHERE action = 'current'
           OR (action = 'historical'
               AND (date < (SELECT first_date FROM first_daily_list)
                    OR (SELECT count() FROM sp500 FINAL WHERE action = 'current') = 0))
    ),
    list_dates AS (
        SELECT DISTINCT list_date FROM list_members
    ),
    -- One flag per ticker and date; an add and a removal on one date read as a removal.
    membership_events AS (
        SELECT ticker, date AS event_date, toUInt8(argMax(action = 'added', action)) AS is_member
        FROM sp500 FINAL
        WHERE action IN ('added', 'removed')
          AND date >= (SELECT min(list_date) FROM list_dates)
        GROUP BY ticker, date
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
        SELECT t.ticker AS ticker, d.check_date AS check_date, d.list_date AS list_date
        FROM (SELECT DISTINCT ticker FROM list_members
              UNION DISTINCT SELECT DISTINCT ticker FROM membership_events) AS t
        CROSS JOIN dated AS d
    ),
    with_list AS (
        SELECT g.ticker AS ticker, g.check_date AS check_date, g.list_date AS list_date,
               ifNull(lm.listed, 0) AS listed
        FROM grid AS g
        LEFT JOIN (SELECT ticker, list_date, toUInt8(1) AS listed FROM list_members) AS lm
            ON g.ticker = lm.ticker AND g.list_date = lm.list_date
    ),
    -- The latest event on or before each check date; it counts only if after the list.
    with_event AS (
        SELECT w.ticker AS ticker, w.check_date AS check_date,
               if(ifNull(e.has_event, 0) = 1 AND e.event_date > w.list_date, e.is_member, w.listed) AS is_member
        FROM with_list AS w
        ASOF LEFT JOIN (SELECT ticker, event_date, is_member, toUInt8(1) AS has_event FROM membership_events) AS e
            ON w.ticker = e.ticker AND w.check_date >= e.event_date
    ),
    changes AS (
        SELECT ticker, check_date, is_member
        FROM (
            SELECT ticker, check_date, is_member,
                   lagInFrame(is_member, 1, toUInt8(0)) OVER (PARTITION BY ticker ORDER BY check_date
                       ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS was_member
            FROM with_event
        )
        WHERE is_member != was_member
    ),
    periods AS (
        SELECT ticker, check_date, is_member,
               leadInFrame(toNullable(check_date)) OVER (PARTITION BY ticker ORDER BY check_date
                   ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) AS next_change
        FROM changes
    )
SELECT
    ticker,
    check_date AS member_start_date,
    if(next_change IS NULL, CAST(NULL, 'Nullable(Date)'),
       toNullable(next_change - INTERVAL 1 DAY)) AS member_end_date
FROM periods
WHERE is_member = 1
ORDER BY ticker, member_start_date;
