CREATE TABLE IF NOT EXISTS sp500_membership_periods
(
    `ticker` LowCardinality(String) COMMENT 'Ticker Symbol, matching sp500 table.',
    `member_start_date` Date COMMENT 'The date the ticker was added to the S&P 500.',
    `member_end_date` Nullable(Date) COMMENT 'The last day the ticker was an S&P 500 member. Unknown while it is still a member.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
ORDER BY (ticker, member_start_date)
SETTINGS index_granularity = 8192
COMMENT 'Stores resolved S&P 500 membership periods (start and end dates) for each ticker.';

-- Managed transform view for target: sp500_membership_periods
-- Resolves one membership period per add event of the event-based sp500 table.
--
-- A period ends on the day before the ticker's next event after the add: a removal (the
-- removal date is the first day out) or a re-add with no removal between. With no later
-- event the ticker is still a member and the end is unknown (NULL, ADR 0130), never a
-- far-future date. A reader tests `member_start_date <= d AND (member_end_date IS NULL OR
-- d <= member_end_date)`.
--
-- The next event comes from a window over each ticker's events, not from a join, so the
-- server's join_use_nulls = 0 (an unmatched join reads 1970-01-01) cannot end a period.
-- A removal with no earlier add opens no period.
--
-- It is recommended to TRUNCATE TABLE sp500_membership_periods before running this script
-- if it's intended to be a full refresh.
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
    sp500_events AS (
        SELECT DISTINCT ticker, date AS event_date, action
        FROM sp500 FINAL
        WHERE action IN ('added', 'removed')
    ),
    ordered AS (
        SELECT
            ticker,
            event_date,
            action,
            leadInFrame(toNullable(event_date)) OVER w AS next_event_date
        FROM sp500_events
        WINDOW w AS (PARTITION BY ticker ORDER BY event_date, action
                     ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING)
    )
SELECT
    ticker,
    event_date AS member_start_date,
    if(next_event_date IS NULL, CAST(NULL, 'Nullable(Date)'),
       toNullable(next_event_date - INTERVAL 1 DAY)) AS member_end_date
FROM ordered
WHERE action = 'added'
ORDER BY ticker, member_start_date;
