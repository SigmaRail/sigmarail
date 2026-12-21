-- kind=sigmarail_derived layer=L2
-- What was known of a ticker's ARY filings once a filing date's filings were in (ADR 0105 rule 3):
-- the filing in use, how many filings of its period were known, and the growth fields. The
-- industry and sector ranks are in ary_derived_restated (ADR 0105 rule 5).
CREATE TABLE IF NOT EXISTS ary_derived
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'A filing date of the ticker. The row is the state once the filings of that date are known; a session reads the latest row dated before it (ADR 0105 rules 2 and 3).',
    `datekey` Date COMMENT 'Filing date of the values in use: the latest known filing of the current period.',
    `reportperiod` Date COMMENT 'The current period: the latest report period among the known filings.',
    `calendardate` Date COMMENT 'Calendar year of the current period. Periods are compared by it.',
    `filings` UInt32 COMMENT 'How many filings of the current period were known.',
    `revenue_yoy_growth` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY Revenue growth (ARY), against the calendar year before; unknown when that year has no known filing.',
    `eps_growth_yoy` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY EPS growth (ARY), against the calendar year before; unknown when that year has no known filing.',
    `eps_growth_3y_cagr` Nullable(Float64) COMMENT 'kind=sigmarail_derived. 3-Year EPS CAGR (ARY), against the calendar year three years before.',
    `eps_acceleration_fy` Nullable(Int8) COMMENT 'kind=sigmarail_derived. 1 if current ARY YoY EPS growth > the year before''s, 0 if not; unknown when either is.',
    `revenue_growth_3y_cagr` Nullable(Float64) COMMENT 'kind=sigmarail_derived. 3-Year Revenue CAGR (ARY), against the calendar year three years before.',
    `revenue_acceleration_fy` Nullable(Int8) COMMENT 'kind=sigmarail_derived. 1 if current ARY YoY Revenue growth > the year before''s, 0 if not; unknown when either is.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'kind=sigmarail_derived layer=L2 target=ary_derived';

-- Managed transform view for target: ary_derived
-- kind=sigmarail_derived layer=L2
-- One row per ticker and filing date in the chunk: the state ADR 0105 rule 2 gives once that
-- date's filings are known. Every earlier filing of the ticker is read, because a period keeps
-- the values of its own latest known filing however long ago that was.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_ary_derived;

CREATE VIEW IF NOT EXISTS xform_ary_derived (
    ticker,
    date,
    datekey,
    reportperiod,
    calendardate,
    filings,
    revenue_yoy_growth,
    eps_growth_yoy,
    eps_growth_3y_cagr,
    eps_acceleration_fy,
    revenue_growth_3y_cagr,
    revenue_acceleration_fy,
    lastupdated
)
COMMENT '{"order":17,"target":"ary_derived","sources":["ary","tickers","security_type_map","actions"],"chunk_size":"6m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"ary":["date","reportperiod","calendardate","revenue","epsdil"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
-- Every filing, up to the chunk's end, of the tickers that filed in the chunk.
filings AS (
    SELECT
        ary.ticker AS ticker, ary.date AS filed, reportperiod, calendardate,
        toYear(calendardate) AS year,
        tuple(revenue, epsdil) AS reported
    FROM ary FINAL
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = ary.ticker
    WHERE ary.date <= toDate({chunk_end_date:String})
      AND (g.gate_from IS NULL OR ary.date < g.gate_from OR ary.date >= g.gate_to)
      AND ticker IN (
          SELECT ticker FROM ary FINAL
          WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      )
),
-- For each filing date in the chunk, the filings known once it is in.
known AS (
    SELECT e.ticker AS ticker, e.as_of AS as_of, f.filed AS filed, f.reportperiod AS reportperiod,
           f.calendardate AS calendardate, f.year AS year, f.reported AS reported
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
        argMax(year, filed) AS year,
        argMax(reported, filed) AS reported
    FROM known
    GROUP BY ticker, as_of, reportperiod
),
-- One value per calendar year: when two report periods share one, the later period.
years AS (
    SELECT
        ticker, as_of, year,
        max(reportperiod) AS period_end,
        argMax(datekey, reportperiod) AS datekey,
        argMax(filings, reportperiod) AS filings,
        argMax(calendardate, reportperiod) AS calendardate,
        argMax(reported, reportperiod).1 AS revenue,
        argMax(reported, reportperiod).2 AS epsdil
    FROM report_periods
    GROUP BY ticker, as_of, year
),
-- Growth against the year exactly one (three) years earlier; unknown when it has no known filing.
growth AS (
    SELECT
        y.*,
        max(y.revenue) OVER back_1 AS revenue_1,
        max(y.epsdil) OVER back_1 AS epsdil_1,
        max(y.revenue) OVER back_3 AS revenue_3,
        max(y.epsdil) OVER back_3 AS epsdil_3,
        if(revenue_1 > 0, (y.revenue - revenue_1) / revenue_1, NULL) AS revenue_yoy_growth_calc,
        if(epsdil_1 > 0, (y.epsdil - epsdil_1) / epsdil_1, NULL) AS eps_growth_yoy_calc,
        if(epsdil_3 > 0, pow(y.epsdil / epsdil_3, 1 / 3.0) - 1, NULL) AS eps_growth_3y_cagr_calc,
        if(revenue_3 > 0, pow(y.revenue / revenue_3, 1 / 3.0) - 1, NULL) AS revenue_growth_3y_cagr_calc
    FROM years y
    WINDOW
        back_1 AS (PARTITION BY y.ticker, y.as_of ORDER BY y.year RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING),
        back_3 AS (PARTITION BY y.ticker, y.as_of ORDER BY y.year RANGE BETWEEN 3 PRECEDING AND 3 PRECEDING)
),
-- Each step back is the year before, never another filing of the same year.
steps AS (
    SELECT
        g.*,
        max(g.eps_growth_yoy_calc) OVER back_1 AS eps_yoy_1,
        max(g.revenue_yoy_growth_calc) OVER back_1 AS revenue_yoy_1,
        max(g.period_end) OVER (PARTITION BY g.ticker, g.as_of) AS current_period_end
    FROM growth g
    WINDOW back_1 AS (PARTITION BY g.ticker, g.as_of ORDER BY g.year RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING)
)
SELECT
    ticker,
    as_of AS date,
    datekey,
    period_end AS reportperiod,
    calendardate,
    toUInt32(filings) AS filings,
    revenue_yoy_growth_calc AS revenue_yoy_growth,
    eps_growth_yoy_calc AS eps_growth_yoy,
    eps_growth_3y_cagr_calc AS eps_growth_3y_cagr,
    CASE WHEN eps_growth_yoy_calc IS NULL OR eps_yoy_1 IS NULL
         THEN NULL
         WHEN eps_growth_yoy_calc > eps_yoy_1 THEN 1 ELSE 0 END AS eps_acceleration_fy,
    revenue_growth_3y_cagr_calc AS revenue_growth_3y_cagr,
    CASE WHEN revenue_yoy_growth_calc IS NULL OR revenue_yoy_1 IS NULL
         THEN NULL
         WHEN revenue_yoy_growth_calc > revenue_yoy_1 THEN 1 ELSE 0 END AS revenue_acceleration_fy,
    now() AS lastupdated
FROM steps
WHERE period_end = current_period_end;
