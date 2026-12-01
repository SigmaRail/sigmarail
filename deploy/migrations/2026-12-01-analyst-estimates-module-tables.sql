-- Copy the legacy analyst estimate tables into the analyst_estimates module tables.
--
-- Since 2026-11-24 Studio reads ext_analyst_estimates_analyst_consensus_asof and
-- ext_analyst_estimates_analyst_actuals, which carry available_at. Production still held only the
-- Vera-era tables analyst_consensus_asof and analyst_actuals, which have no release time, so the
-- estimate charts came back empty. This copies every legacy row and derives available_at with the
-- rules in docs/architecture/data-sources.md ("Analyst estimates"):
--
--   consensus  the end of asof_date (23:59:59.999 New York), so a snapshot first counts at the
--              next session's close.
--   actuals    the end of the earlier of
--                - the ticker's first consensus snapshot after the last one in which that quarter
--                  was still the current EPS quarter (or that snapshot + 7 days when none follows),
--                - the Sharadar SEC filing date of that quarter (sf1.date, dimension ARQ).
--              Rows with neither keep the zero default, which the projection treats as unavailable.
--
-- Run order (data-updater container, database sigmarail):
--
--   sigmarail-schema --module analyst_estimates --apply
--   (this file)
--   sigmarail-populate --module analyst_estimates \
--     --metrics ext_analyst_estimates_screener_estimates_daily --start-date 2017-10-26
--
-- The legacy tables are read, never changed. Running this again inserts rows with the same sort
-- keys and versions, which ReplacingMergeTree collapses.

INSERT INTO ext_analyst_estimates_analyst_consensus_asof
(
    ticker, asof_date, available_at, vendor, metric, periodicity, relative_period, period_end_date,
    mean, median, high, low, stdev, n_estimates, recent, eps_basis, currency, n_up, n_down,
    rev_window_days, lastupdated
)
SELECT
    ticker,
    asof_date,
    toDateTime64(concat(toString(asof_date), ' 23:59:59.999'), 3, 'America/New_York') AS available_at,
    vendor, metric, periodicity, relative_period, period_end_date,
    mean, median, high, low, stdev, n_estimates, recent, eps_basis, currency, n_up, n_down,
    rev_window_days, lastupdated
FROM analyst_consensus_asof FINAL
SETTINGS max_partitions_per_insert_block = 1000;

INSERT INTO ext_analyst_estimates_analyst_actuals
(
    ticker, period_end_date, available_at, metric, vendor, reported, estimate_at_print,
    surprise_pct, eps_basis, lastupdated
)
WITH
snapshot_dates AS (
    SELECT ticker, asof_date
    FROM analyst_consensus_asof FINAL
    GROUP BY ticker, asof_date
),
last_current AS (
    SELECT ticker, period_end_date, max(asof_date) AS last_current_date
    FROM analyst_consensus_asof FINAL
    WHERE metric = 'eps' AND periodicity = 'Q' AND relative_period = 0
    GROUP BY ticker, period_end_date
),
rolled AS (
    SELECT
        lc.ticker AS ticker,
        lc.period_end_date AS period_end_date,
        if(s.asof_date > lc.last_current_date, s.asof_date, lc.last_current_date + 7) AS rolled_date
    FROM last_current AS lc
    ASOF LEFT JOIN snapshot_dates AS s
        ON lc.ticker = s.ticker AND lc.last_current_date < s.asof_date
),
filed AS (
    SELECT ticker, reportperiod AS period_end_date, min(date) AS filed_date
    FROM sf1 FINAL
    WHERE dimension = 'ARQ'
    GROUP BY ticker, reportperiod
),
dated AS (
    SELECT
        a.ticker AS ticker,
        a.period_end_date AS period_end_date,
        a.metric AS metric,
        a.vendor AS vendor,
        a.reported AS reported,
        a.estimate_at_print AS estimate_at_print,
        a.surprise_pct AS surprise_pct,
        a.eps_basis AS eps_basis,
        a.lastupdated AS lastupdated,
        multiIf(
            r.rolled_date > toDate(0) AND f.filed_date > toDate(0), least(r.rolled_date, f.filed_date),
            r.rolled_date > toDate(0), r.rolled_date,
            f.filed_date > toDate(0), f.filed_date,
            toDate(0)
        ) AS available_date
    FROM analyst_actuals AS a FINAL
    LEFT JOIN rolled AS r ON a.ticker = r.ticker AND a.period_end_date = r.period_end_date
    LEFT JOIN filed AS f ON a.ticker = f.ticker AND a.period_end_date = f.period_end_date
)
SELECT
    ticker,
    period_end_date,
    if(
        available_date = toDate(0),
        toDateTime64(0, 3, 'America/New_York'),
        toDateTime64(concat(toString(available_date), ' 23:59:59.999'), 3, 'America/New_York')
    ) AS available_at,
    metric, vendor, reported, estimate_at_print, surprise_pct, eps_basis, lastupdated
FROM dated
-- One insert spans every monthly partition since 2016 (about 125).
SETTINGS max_partitions_per_insert_block = 1000;
