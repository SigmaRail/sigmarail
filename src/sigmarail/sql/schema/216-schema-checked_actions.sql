-- The checked event list (#1682): one row per split, dividend and spinoff of a security.
--
-- `actions` is the vendor's list, and it is restated: after a split the vendor sends every earlier
-- dividend again, divided by the split and rounded. A row here keeps the amount as paid. It is
-- recorded once and stays when the vendor sends the same event again divided or rounded; a larger
-- difference is a correction, which replaces the value and keeps the old one in previous_value.
-- An event the vendor takes back stays as a row that is not used (status withdrawn or superseded).
-- `sigmarail-exact-returns` fills it (src/sigmarail/exact_returns.py); no transform does. It holds
-- amounts the vendor no longer sends, so it cannot be rebuilt from `actions`: back it up.
--
-- The key has permaticker, so a renamed security keeps its events; the program gives them the
-- current ticker. The permaticker comes from admitted_tickers.
CREATE TABLE IF NOT EXISTS checked_actions
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `date` Date COMMENT 'Event date from actions.date: the ex-date of a dividend or spinoff, the first day at the new share count for a split. For a split found only in the prices, the first trading day after it',
    `action` LowCardinality(String) COMMENT 'split, dividend or spinoff',
    `value` Nullable(Float64) COMMENT 'As paid. split: new shares per old share. dividend, spinoff: dollars per share held on that date, after a split of the same date. A spinoff is the sum over the companies spun off. NULL when unknown',
    `status` LowCardinality(String) COMMENT 'applied: used in returns. unknown: its value is not known, or the prices can''t tell whether it happened, so returns across it are NULL and adjusted prices leave it out. not_applied: the traded prices contradict it, so it is left out. withdrawn: the vendor no longer lists it, lists it on another day, or its prices no longer show it. superseded: the same split is listed under another date. Neither of the last two is used',
    `reason` LowCardinality(String) COMMENT 'Why the row has its value and status',
    `vendor_value` Nullable(Float64) COMMENT 'The value actions held when the row was last written',
    `vendor_sent` Nullable(Date) COMMENT 'The day of actions.lastupdated for vendor_value; NULL for a split found only in the prices',
    `split_factor` Float64 COMMENT 'What vendor_value was multiplied by to get the amount as paid: the product of the splits after the event, up to vendor_sent. 1 for a split',
    `previous_value` Nullable(Float64) COMMENT 'The value before the last correction; NULL when never corrected',
    `trade_date` Date COMMENT 'The first trading day of the security on or after date: the day whose return holds the event',
    `closeunadj` Float64 COMMENT 'daily_prices.closeunadj on trade_date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written; the version of the row'
)
ENGINE = ReplacingMergeTree(lastupdated)
ORDER BY (permaticker, date, action);

-- What each trading day with events did to one share held from the day before. A view, so that
-- lineage reads it as one piece per ticker: a new or corrected event makes every piece of its
-- ticker stale, as the adjusted prices need, and a new trading day does not.
DROP VIEW IF EXISTS checked_action_steps;

CREATE VIEW IF NOT EXISTS checked_action_steps
(
    `permaticker` String,
    `ticker` String,
    `date` Date,
    `split_ratio` Float64,
    `cash` Float64,
    `is_known` UInt8,
    `price_factor` Float64
)
COMMENT 'Per security and trading day with events, from checked_actions: split_ratio, shares after per share held before; cash, dollars received per share held before; is_known, 0 when an event has no known value; price_factor, what an earlier traded price is multiplied by to be dividend- and split-adjusted across the day. split_ratio, cash and price_factor leave out an event with no known value'
AS
-- arrayProduct of an empty array is 0, so every product starts from 1.
WITH arrayFilter(e -> e.2 = 'split', events) AS splits
SELECT
    permaticker,
    ticker,
    trade_date AS date,
    arrayProduct(arrayPushFront(arrayMap(e -> e.3, splits), 1.)) AS split_ratio,
    -- An amount is per share held on its date, so it counts the shares from splits up to that date.
    arraySum(arrayMap(
        e -> e.3 * arrayProduct(arrayPushFront(arrayMap(s -> s.3, arrayFilter(s -> s.1 <= e.1, splits)), 1.)),
        arrayFilter(e -> e.2 != 'split', events))) AS cash,
    toUInt8(NOT has(statuses, 'unknown')) AS is_known,
    price / (split_ratio * price + cash) AS price_factor
FROM
(
    SELECT
        permaticker,
        any(ticker) AS ticker,
        trade_date,
        arraySort(groupArrayIf((date, toString(action), assumeNotNull(value)), isNotNull(value))) AS events,
        groupUniqArray(toString(status)) AS statuses,
        any(closeunadj) AS price
    FROM checked_actions FINAL
    WHERE status IN ('applied', 'unknown')
    GROUP BY permaticker, trade_date
);
