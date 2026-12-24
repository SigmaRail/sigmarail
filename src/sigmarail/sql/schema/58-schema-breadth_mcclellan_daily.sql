-- McClellan series per universe (ADR 0130 rules 1-2), folded from broad_market_breadth's counts.
CREATE TABLE IF NOT EXISTS breadth_mcclellan_daily
(
    `universe` LowCardinality(String) COMMENT 'The group of stocks the row counts: the broad market, or the S&P 500 as its members stood on that date.',
    `date` Date COMMENT 'Trading date the series are calculated for',
    `mco` Nullable(Float64) COMMENT 'The 19-session minus the 39-session exponential average of (advancing − declining) ÷ (advancing + declining). It is a ratio, not multiplied by 1,000, so it will not match charts that use that scale. Unknown until the 39th session with an advancing or declining stock.',
    `mco_net` Nullable(Float64) COMMENT 'The 19-session minus the 39-session exponential average of advancing minus declining stocks, in stocks. Unknown until the 39th session with counts.',
    `mcsi` Nullable(Float64) COMMENT 'The running sum of the McClellan oscillator since its first value. Its level depends on the date the sum starts, so compare its direction, its 10-session average or its z-score, not its level.',
    `mcsi_sma10` Nullable(Float64) COMMENT 'The mean of the last 10 summation index values. Unknown until there are 10.',
    `mco_z` Nullable(Float64) COMMENT 'How many standard deviations the oscillator is from its mean over its last 2,520 values, this session included. Unknown until there are 504 values, or when the values do not vary.',
    `mcsi_z` Nullable(Float64) COMMENT 'How many standard deviations the summation index is from its mean over its last 2,520 values, this session included. A different start date shifts every value alike, which this score does not see. Unknown until there are 504 values, or when the values do not vary.',
    `last_populated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp when this record was calculated and inserted',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(last_populated)
PARTITION BY toYear(date)
ORDER BY (universe, date)
SETTINGS index_granularity = 8192
COMMENT 'Stores the McClellan oscillator and summation index per universe and session, folded from the breadth counts.';

-- Managed transform view for target: breadth_mcclellan_daily
-- Each piece re-folds every universe from its first stored counts row (lookback "all"), so no
-- state is carried and a chunked load equals a single load; it writes only the chunk's dates.
--
-- EMA (ADR 0126 rule 1): alpha = 2/(N+1); the first value is the mean of the first N inputs. The
-- fold keeps one value per input: the running sum of the inputs before the N-th, the EMA from it.
--   mco_net steps on every counts row (net_advances is always known there).
--   mco steps only on sessions with an advancing or declining stock; on any other session it, the
--   summation index, its average and both z-scores are unknown, and the session counts toward no
--   warm-up. A session with no counts row steps nothing.
-- mcsi_sma10 and the z-scores run over the sessions with a known mco only (2,520 rows, current
-- included, population deviation; unknown below 504 rows or when the deviation is 0).
--
DROP VIEW IF EXISTS xform_breadth_mcclellan_daily;

CREATE VIEW IF NOT EXISTS xform_breadth_mcclellan_daily (
    universe,
    date,
    mco,
    mco_net,
    mcsi,
    mcsi_sma10,
    mco_z,
    mcsi_z
)
COMMENT '{"order":58,"target":"breadth_mcclellan_daily","sources":["broad_market_breadth"],"chunk_size":"12m","target_timestamp_column":"last_populated","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"broad_market_breadth":["universe","advancers","decliners","net_advances"]}}'
AS
WITH
-- Every counts row up to the chunk's end, in date order, per universe.
counts AS (
    SELECT
        universe,
        arraySort(groupArray((
            date,
            toFloat64(net_advances),
            if(advancers + decliners > 0,
               (toFloat64(advancers) - toFloat64(decliners)) / (toFloat64(advancers) + toFloat64(decliners)),
               NULL)
        ))) AS rows_
    FROM broad_market_breadth FINAL
    WHERE date <= toDate({chunk_end_date:String})
    GROUP BY universe
),
-- mco_net on every counts row.
net AS (
    SELECT universe, d AS date, mco_net
    FROM (
        SELECT
            universe,
            arrayMap(r -> r.1, rows_) AS dates_,
            arrayMap(r -> r.2, rows_) AS xs_,
            arrayFold((acc, x) -> arrayPushBack(acc,
                if(length(acc) + 1 < 19, if(empty(acc), 0., acc[-1]) + x,
                if(length(acc) + 1 = 19, (if(empty(acc), 0., acc[-1]) + x) / 19,
                   (2. / 20) * x + (1 - 2. / 20) * acc[-1]))), xs_, emptyArrayFloat64()) AS e19_,
            arrayFold((acc, x) -> arrayPushBack(acc,
                if(length(acc) + 1 < 39, if(empty(acc), 0., acc[-1]) + x,
                if(length(acc) + 1 = 39, (if(empty(acc), 0., acc[-1]) + x) / 39,
                   (2. / 40) * x + (1 - 2. / 40) * acc[-1]))), xs_, emptyArrayFloat64()) AS e39_,
            arrayMap((a, b, i) -> if(i >= 39, a - b, NULL), e19_, e39_, arrayEnumerate(xs_)) AS net_
        FROM counts
    )
    ARRAY JOIN dates_ AS d, net_ AS mco_net
),
-- mco and mcsi on the sessions with a known ratio, from the 39th of them.
ratio AS (
    SELECT universe, d AS date, assumeNotNull(m) AS mco, assumeNotNull(s) AS mcsi
    FROM (
        SELECT
            universe,
            arrayFilter(r -> r.3 IS NOT NULL, rows_) AS known_,
            arrayMap(r -> r.1, known_) AS dates_,
            arrayMap(r -> assumeNotNull(r.3), known_) AS xs_,
            arrayFold((acc, x) -> arrayPushBack(acc,
                if(length(acc) + 1 < 19, if(empty(acc), 0., acc[-1]) + x,
                if(length(acc) + 1 = 19, (if(empty(acc), 0., acc[-1]) + x) / 19,
                   (2. / 20) * x + (1 - 2. / 20) * acc[-1]))), xs_, emptyArrayFloat64()) AS e19_,
            arrayFold((acc, x) -> arrayPushBack(acc,
                if(length(acc) + 1 < 39, if(empty(acc), 0., acc[-1]) + x,
                if(length(acc) + 1 = 39, (if(empty(acc), 0., acc[-1]) + x) / 39,
                   (2. / 40) * x + (1 - 2. / 40) * acc[-1]))), xs_, emptyArrayFloat64()) AS e39_,
            arrayMap((a, b, i) -> if(i >= 39, a - b, 0.), e19_, e39_, arrayEnumerate(xs_)) AS mco_,
            arrayCumSum(mco_) AS mcsi_,
            arrayEnumerate(xs_) AS i_
        FROM counts
    )
    ARRAY JOIN dates_ AS d, mco_ AS m, mcsi_ AS s, i_ AS i
    WHERE i >= 39
),
-- The 10-session average and the z-scores over the known values.
stats AS (
    SELECT
        universe,
        date,
        toNullable(mco) AS mco,
        toNullable(mcsi) AS mcsi,
        if(count() OVER w10 >= 10, avg(mcsi) OVER w10, NULL) AS mcsi_sma10,
        if(count() OVER wz >= 504 AND stddevPopStable(mco) OVER wz > 0,
           (mco - avg(mco) OVER wz) / stddevPopStable(mco) OVER wz, NULL) AS mco_z,
        if(count() OVER wz >= 504 AND stddevPopStable(mcsi) OVER wz > 0,
           (mcsi - avg(mcsi) OVER wz) / stddevPopStable(mcsi) OVER wz, NULL) AS mcsi_z
    FROM ratio
    WINDOW
        w10 AS (PARTITION BY universe ORDER BY date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW),
        wz AS (PARTITION BY universe ORDER BY date ROWS BETWEEN 2519 PRECEDING AND CURRENT ROW)
)
SELECT
    n.universe AS universe,
    n.date AS date,
    s.mco AS mco,
    n.mco_net AS mco_net,
    s.mcsi AS mcsi,
    s.mcsi_sma10 AS mcsi_sma10,
    s.mco_z AS mco_z,
    s.mcsi_z AS mcsi_z
FROM net AS n
LEFT JOIN stats AS s ON s.universe = n.universe AND s.date = n.date
WHERE n.date >= toDate({chunk_start_date:String})
ORDER BY universe, date;
