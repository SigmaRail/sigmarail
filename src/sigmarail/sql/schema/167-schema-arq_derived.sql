-- kind=sigmarail_derived layer=L2
-- What was known of a ticker's ARQ filings once a filing date's filings were in (ADR 0105 rule 3):
-- the filing in use, how many filings of its period were known, and the growth fields.
CREATE TABLE IF NOT EXISTS arq_derived
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'A filing date of the ticker. The row is the state once the filings of that date are known; a session reads the latest row dated before it (ADR 0105 rules 2 and 3).',
    `datekey` Date COMMENT 'Filing date of the values in use: the latest known filing of the current period.',
    `reportperiod` Date COMMENT 'The current period: the latest report period among the known filings.',
    `calendardate` Date COMMENT 'Calendar quarter of the current period. Periods are compared by it.',
    `filings` UInt32 COMMENT 'How many filings of the current period were known.',
    `revenue_growth_yoy` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY Revenue growth (ARQ vs 4Q ago).',
    `eps_growth_yoy` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY EPS growth (ARQ vs 4Q ago).',
    `fcf_growth_yoy` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY FCF growth (ARQ vs 4Q ago).',
    `netincome_growth_yoy` Nullable(Float64) COMMENT 'kind=sigmarail_derived. YoY Net Income growth (ARQ vs 4Q ago).',
    `eps_growth_qoq` Nullable(Float64) COMMENT 'kind=sigmarail_derived. QoQ EPS growth.',
    `eps_acceleration_qoq` Nullable(Int8) COMMENT 'kind=sigmarail_derived. 1 if current QoQ EPS growth > prior QoQ EPS growth.',
    `revenue_growth_qoq` Nullable(Float64) COMMENT 'kind=sigmarail_derived. QoQ Revenue growth.',
    `revenue_acceleration_qoq` Nullable(Int8) COMMENT 'kind=sigmarail_derived. 1 if current QoQ Revenue growth > prior QoQ Revenue growth.',
    `eps_acceleration_q2` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_epsaQ2: 1 iff YoY EPS growth increased for 2 consecutive quarters; NULL if fewer than 3 YoY values.',
    `eps_acceleration_q3` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_epsaQ3: 1 iff YoY EPS growth increased for 3 consecutive quarters; NULL if fewer than 4 YoY values.',
    `revenue_acceleration_q2` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_revaQ2: 1 iff YoY revenue growth increased for 2 consecutive quarters; NULL if fewer than 3 YoY values.',
    `revenue_acceleration_q3` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_revaQ3: 1 iff YoY revenue growth increased for 3 consecutive quarters; NULL if fewer than 4 YoY values.',
    `pmi_up_q2` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_pmiQ2: 1 iff ARQ net margin increased for 2 consecutive quarters; NULL if incomplete window.',
    `pmi_up_q3` Nullable(Int8) COMMENT 'kind=sigmarail_derived. ChartMill s_pmiQ3: 1 iff ARQ net margin increased for 3 consecutive quarters; NULL if incomplete window.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'kind=sigmarail_derived layer=L2 target=arq_derived';

-- Managed transform view for target: arq_derived
-- kind=sigmarail_derived layer=L2
-- One row per ticker and filing date in the chunk: the state ADR 0105 rule 2 gives once that
-- date's filings are known. Every earlier filing of the ticker is read, because a period keeps
-- the values of its own latest known filing however long ago that was.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_arq_derived;

CREATE VIEW IF NOT EXISTS xform_arq_derived (
    ticker,
    date,
    datekey,
    reportperiod,
    calendardate,
    filings,
    revenue_growth_yoy,
    eps_growth_yoy,
    fcf_growth_yoy,
    netincome_growth_yoy,
    eps_growth_qoq,
    eps_acceleration_qoq,
    revenue_growth_qoq,
    revenue_acceleration_qoq,
    eps_acceleration_q2,
    eps_acceleration_q3,
    revenue_acceleration_q2,
    revenue_acceleration_q3,
    pmi_up_q2,
    pmi_up_q3,
    lastupdated
)
COMMENT '{"order":16,"target":"arq_derived","sources":["arq","tickers","security_type_map","actions"],"chunk_size":"6m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"arq":["date","reportperiod","calendardate","revenue","netinccmn","epsdil","fcf"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
-- Every filing, up to the chunk's end, of the tickers that filed in the chunk.
filings AS (
    SELECT
        arq.ticker AS ticker, arq.date AS filed, reportperiod, calendardate,
        toYear(calendardate) * 4 + toQuarter(calendardate) AS quarter,
        tuple(revenue, epsdil, fcf, netinccmn) AS reported
    FROM arq FINAL
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = arq.ticker
    WHERE arq.date <= toDate({chunk_end_date:String})
      AND (g.gate_from IS NULL OR arq.date < g.gate_from OR arq.date >= g.gate_to)
      AND ticker IN (
          SELECT ticker FROM arq FINAL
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
        argMax(reported, reportperiod).2 AS epsdil,
        argMax(reported, reportperiod).3 AS fcf,
        argMax(reported, reportperiod).4 AS netinccmn
    FROM report_periods
    GROUP BY ticker, as_of, quarter
),
-- Growth against the quarter exactly four (one) quarters earlier; unknown when it has no known filing.
growth AS (
    SELECT
        q.*,
        (q.revenue - max(q.revenue) OVER back_4) / nullIf(abs(max(q.revenue) OVER back_4), 0) AS revenue_growth_yoy_calc,
        (q.epsdil - max(q.epsdil) OVER back_4) / nullIf(abs(max(q.epsdil) OVER back_4), 0) AS eps_growth_yoy_calc,
        (q.fcf - max(q.fcf) OVER back_4) / nullIf(abs(max(q.fcf) OVER back_4), 0) AS fcf_growth_yoy_calc,
        (q.netinccmn - max(q.netinccmn) OVER back_4) / nullIf(abs(max(q.netinccmn) OVER back_4), 0) AS netincome_growth_yoy_calc,
        (q.epsdil - max(q.epsdil) OVER back_1) / nullIf(abs(max(q.epsdil) OVER back_1), 0) AS eps_growth_qoq_calc,
        (q.revenue - max(q.revenue) OVER back_1) / nullIf(abs(max(q.revenue) OVER back_1), 0) AS revenue_growth_qoq_calc,
        q.netinccmn / nullIf(abs(q.revenue), 0) AS netmargin_calc
    FROM quarters q
    WINDOW
        back_1 AS (PARTITION BY q.ticker, q.as_of ORDER BY q.quarter RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING),
        back_4 AS (PARTITION BY q.ticker, q.as_of ORDER BY q.quarter RANGE BETWEEN 4 PRECEDING AND 4 PRECEDING)
),
-- Each step back is the quarter before, never another filing of the same quarter.
steps AS (
    SELECT
        g.*,
        max(g.eps_growth_qoq_calc) OVER back_1 AS eps_qoq_1,
        max(g.revenue_growth_qoq_calc) OVER back_1 AS revenue_qoq_1,
        max(g.eps_growth_yoy_calc) OVER back_1 AS eps_yoy_1,
        max(g.eps_growth_yoy_calc) OVER back_2 AS eps_yoy_2,
        max(g.eps_growth_yoy_calc) OVER back_3 AS eps_yoy_3,
        max(g.revenue_growth_yoy_calc) OVER back_1 AS revenue_yoy_1,
        max(g.revenue_growth_yoy_calc) OVER back_2 AS revenue_yoy_2,
        max(g.revenue_growth_yoy_calc) OVER back_3 AS revenue_yoy_3,
        max(g.netmargin_calc) OVER back_1 AS netmargin_1,
        max(g.netmargin_calc) OVER back_2 AS netmargin_2,
        max(g.netmargin_calc) OVER back_3 AS netmargin_3,
        max(g.period_end) OVER (PARTITION BY g.ticker, g.as_of) AS current_period_end
    FROM growth g
    WINDOW
        back_1 AS (PARTITION BY g.ticker, g.as_of ORDER BY g.quarter RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING),
        back_2 AS (PARTITION BY g.ticker, g.as_of ORDER BY g.quarter RANGE BETWEEN 2 PRECEDING AND 2 PRECEDING),
        back_3 AS (PARTITION BY g.ticker, g.as_of ORDER BY g.quarter RANGE BETWEEN 3 PRECEDING AND 3 PRECEDING)
)
SELECT
    ticker,
    as_of AS date,
    datekey,
    period_end AS reportperiod,
    calendardate,
    toUInt32(filings) AS filings,
    revenue_growth_yoy_calc AS revenue_growth_yoy,
    eps_growth_yoy_calc AS eps_growth_yoy,
    fcf_growth_yoy_calc AS fcf_growth_yoy,
    netincome_growth_yoy_calc AS netincome_growth_yoy,
    eps_growth_qoq_calc AS eps_growth_qoq,
    CASE WHEN eps_growth_qoq_calc IS NULL OR eps_qoq_1 IS NULL
         THEN NULL
         WHEN eps_growth_qoq_calc > eps_qoq_1 THEN 1 ELSE 0 END AS eps_acceleration_qoq,
    revenue_growth_qoq_calc AS revenue_growth_qoq,
    CASE WHEN revenue_growth_qoq_calc IS NULL OR revenue_qoq_1 IS NULL
         THEN NULL
         WHEN revenue_growth_qoq_calc > revenue_qoq_1 THEN 1 ELSE 0 END AS revenue_acceleration_qoq,
    CASE WHEN eps_growth_yoy_calc IS NULL OR eps_yoy_1 IS NULL OR eps_yoy_2 IS NULL
         THEN NULL
         WHEN eps_growth_yoy_calc > eps_yoy_1 AND eps_yoy_1 > eps_yoy_2 THEN 1 ELSE 0 END AS eps_acceleration_q2,
    CASE WHEN eps_growth_yoy_calc IS NULL OR eps_yoy_1 IS NULL OR eps_yoy_2 IS NULL OR eps_yoy_3 IS NULL
         THEN NULL
         WHEN eps_growth_yoy_calc > eps_yoy_1 AND eps_yoy_1 > eps_yoy_2 AND eps_yoy_2 > eps_yoy_3 THEN 1 ELSE 0 END AS eps_acceleration_q3,
    CASE WHEN revenue_growth_yoy_calc IS NULL OR revenue_yoy_1 IS NULL OR revenue_yoy_2 IS NULL
         THEN NULL
         WHEN revenue_growth_yoy_calc > revenue_yoy_1 AND revenue_yoy_1 > revenue_yoy_2 THEN 1 ELSE 0 END AS revenue_acceleration_q2,
    CASE WHEN revenue_growth_yoy_calc IS NULL OR revenue_yoy_1 IS NULL OR revenue_yoy_2 IS NULL OR revenue_yoy_3 IS NULL
         THEN NULL
         WHEN revenue_growth_yoy_calc > revenue_yoy_1 AND revenue_yoy_1 > revenue_yoy_2 AND revenue_yoy_2 > revenue_yoy_3 THEN 1 ELSE 0 END AS revenue_acceleration_q3,
    CASE WHEN netmargin_calc IS NULL OR netmargin_1 IS NULL OR netmargin_2 IS NULL
         THEN NULL
         WHEN netmargin_calc > netmargin_1 AND netmargin_1 > netmargin_2 THEN 1 ELSE 0 END AS pmi_up_q2,
    CASE WHEN netmargin_calc IS NULL OR netmargin_1 IS NULL OR netmargin_2 IS NULL OR netmargin_3 IS NULL
         THEN NULL
         WHEN netmargin_calc > netmargin_1 AND netmargin_1 > netmargin_2 AND netmargin_2 > netmargin_3 THEN 1 ELSE 0 END AS pmi_up_q3,
    now() AS lastupdated
FROM steps
WHERE period_end = current_period_end;
