-- kind=sigmarail_derived layer=L2
-- What was known of a ticker's ART filings once a filing date's filings were in (ADR 0105 rule 3):
-- the filing in use, how many filings of its period were known, and the CapEx ratios and history.
-- The industry and sector ranks and cash_posture_disagree are in art_derived_restated (ADR 0105 rule 5).
CREATE TABLE IF NOT EXISTS art_derived
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'A filing date of the ticker. The row is the state once the filings of that date are known; a session reads the latest row dated before it (ADR 0105 rules 2 and 3).',
    `datekey` Date COMMENT 'Filing date of the values in use: the latest known filing of the current period.',
    `reportperiod` Date COMMENT 'The current period: the latest report period among the known filings.',
    `calendardate` Date COMMENT 'Calendar quarter of the current period. Periods are compared by it.',
    `filings` UInt32 COMMENT 'How many filings of the current period were known.',
    `ocf_margin` Nullable(Float64) COMMENT 'kind=sigmarail_derived. ncfo / nullIf(revenue, 0).',
    `fcf_margin` Nullable(Float64) COMMENT 'kind=sigmarail_derived. fcf / nullIf(revenue, 0).',
    `capex_to_ocf` Nullable(Float64) COMMENT 'kind=sigmarail_derived. capex_abs / nullIf(ncfo, 0).',
    `fcf_to_ocf` Nullable(Float64) COMMENT 'kind=sigmarail_derived. fcf / nullIf(ncfo, 0).',
    `capex_to_da` Nullable(Float64) COMMENT 'kind=sigmarail_derived. capex_abs / nullIf(abs(depamor), 0).',
    `fcf_recon_gap` Nullable(Float64) COMMENT 'kind=sigmarail_derived. fcf - (ncfo + capex); expect ~0 when SF1 fields present.',
    `capex_yoy_growth` Nullable(Float64) COMMENT 'kind=sigmarail_derived. (capex_abs - capex_abs four calendar quarters earlier) / its absolute value; unknown when that quarter has no known filing.',
    `capex_vs_5y` Nullable(Float64) COMMENT 'kind=sigmarail_derived. capex_abs / nullIf(avg(capex_abs) over the 20 calendar quarters to this one, 0); unknown unless all 20 are known.',
    `cash_posture` Nullable(Int8) COMMENT 'kind=sigmarail_derived. 2=high_reinvestment; 1=moderate; 0=low_capex; NULL if ncfo null/<=0.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'kind=sigmarail_derived layer=L2 target=art_derived';

-- Managed transform view for target: art_derived
-- kind=sigmarail_derived layer=L2
-- One row per ticker and filing date in the chunk: the state ADR 0105 rule 2 gives once that
-- date's filings are known. Every earlier filing of the ticker is read, because a period keeps
-- the values of its own latest known filing however long ago that was.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_art_derived;

CREATE VIEW IF NOT EXISTS xform_art_derived (
    ticker,
    date,
    datekey,
    reportperiod,
    calendardate,
    filings,
    ocf_margin,
    fcf_margin,
    capex_to_ocf,
    fcf_to_ocf,
    capex_to_da,
    fcf_recon_gap,
    capex_yoy_growth,
    capex_vs_5y,
    cash_posture,
    lastupdated
)
COMMENT '{"order":22,"target":"art_derived","sources":["art","tickers","security_type_map","actions"],"chunk_size":"6m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"art":["date","reportperiod","calendardate","revenue","fcf","ncfo","capex","depamor","capex_abs"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
-- Every filing, up to the chunk's end, of the tickers that filed in the chunk.
filings AS (
    SELECT
        art.ticker AS ticker, art.date AS filed, reportperiod, calendardate,
        toYear(calendardate) * 4 + toQuarter(calendardate) AS quarter,
        tuple(revenue, fcf, ncfo, capex, depamor, capex_abs) AS reported
    FROM art FINAL
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = art.ticker
    WHERE art.date <= toDate({chunk_end_date:String})
      AND (g.gate_from IS NULL OR art.date < g.gate_from OR art.date >= g.gate_to)
      AND ticker IN (
          SELECT ticker FROM art FINAL
          WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      )
),
-- For each filing date in the chunk, the filings known once it is in.
known AS (
    SELECT e.ticker AS ticker, e.as_of AS as_of, f.filed AS filed, f.reportperiod AS reportperiod,
           f.calendardate AS calendardate, f.quarter AS quarter, f.reported AS reported
    FROM (SELECT DISTINCT ticker, filed AS as_of FROM filings WHERE filed >= toDate({chunk_start_date:String})) AS e
    INNER JOIN filings AS f ON e.ticker = f.ticker
    WHERE f.filed <= e.as_of
),
-- A report period has the values of its latest known filing.
report_periods AS (
    SELECT
        ticker, as_of, reportperiod,
        max(filed) AS datekey,
        count() AS filings,
        argMax(calendardate, filed) AS calendardate,
        argMax(quarter, filed) AS quarter,
        argMax(reported, filed) AS reported
    FROM known
    GROUP BY ticker, as_of, reportperiod
),
-- One value per calendar quarter: when two report periods share one, the later period.
quarters AS (
    SELECT
        ticker, as_of, quarter,
        max(reportperiod) AS period_end,
        argMax(datekey, reportperiod) AS datekey,
        argMax(filings, reportperiod) AS filings,
        argMax(calendardate, reportperiod) AS calendardate,
        argMax(reported, reportperiod).1 AS revenue,
        argMax(reported, reportperiod).2 AS fcf,
        argMax(reported, reportperiod).3 AS ncfo,
        argMax(reported, reportperiod).4 AS capex,
        argMax(reported, reportperiod).5 AS depamor,
        argMax(reported, reportperiod).6 AS capex_abs
    FROM report_periods
    GROUP BY ticker, as_of, quarter
),
-- The quarter exactly four earlier, and the 20 calendar quarters to this one; each counts only when known.
history AS (
    SELECT
        q.*,
        max(q.capex_abs) OVER back_4 AS capex_abs_4,
        count(q.capex_abs) OVER last_20 AS capex_quarters_20,
        avg(q.capex_abs) OVER last_20 AS capex_avg_20,
        max(q.period_end) OVER (PARTITION BY q.ticker, q.as_of) AS current_period_end
    FROM quarters q
    WINDOW
        back_4 AS (PARTITION BY q.ticker, q.as_of ORDER BY q.quarter RANGE BETWEEN 4 PRECEDING AND 4 PRECEDING),
        last_20 AS (PARTITION BY q.ticker, q.as_of ORDER BY q.quarter RANGE BETWEEN 19 PRECEDING AND CURRENT ROW)
)
SELECT
    ticker,
    as_of AS date,
    datekey,
    period_end AS reportperiod,
    calendardate,
    toUInt32(filings) AS filings,
    ncfo / nullIf(revenue, 0) AS ocf_margin,
    fcf / nullIf(revenue, 0) AS fcf_margin,
    capex_abs / nullIf(ncfo, 0) AS capex_to_ocf,
    fcf / nullIf(ncfo, 0) AS fcf_to_ocf,
    capex_abs / nullIf(abs(depamor), 0) AS capex_to_da,
    fcf - (ncfo + capex) AS fcf_recon_gap,
    (capex_abs - capex_abs_4) / nullIf(abs(capex_abs_4), 0) AS capex_yoy_growth,
    if(capex_quarters_20 = 20, capex_abs / nullIf(capex_avg_20, 0), NULL) AS capex_vs_5y,
    CASE
        WHEN ncfo IS NULL OR ncfo <= 0 OR capex_abs IS NULL THEN NULL
        WHEN (capex_abs / nullIf(ncfo, 0)) >= 0.5 THEN toInt8(2)
        WHEN (capex_abs / nullIf(ncfo, 0)) >= 0.2 THEN toInt8(1)
        ELSE toInt8(0)
    END AS cash_posture,
    now() AS lastupdated
FROM history
WHERE period_end = current_period_end;
