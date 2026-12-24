-- kind=sigmarail_derived layer=L2
-- ART capex_to_ocf industry and sector ranks and cash_posture_disagree per calendar quarter
-- (ADR 0105 rule 5). Not point in time: a quarter is ranked across companies that filed on
-- different days, from each one's latest filing of it, by today's TICKERS labels, and the
-- disagreement reads the restated MRT cash posture. daily_fundamentals_restated serves them.
CREATE TABLE IF NOT EXISTS art_derived_restated
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Calendar quarter end (sf1 calendardate) of the ranked period.',
    `capex_to_ocf_industry_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: industry percentile rank for capex_to_ocf (0-100), by today''s industry labels. A company whose value is unknown has no rank and is not counted among its peers.',
    `capex_to_ocf_sector_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: sector percentile rank for capex_to_ocf (0-100), by today''s sector labels. A company whose value is unknown has no rank and is not counted among its peers.',
    `cash_posture_disagree` Nullable(Int8) COMMENT 'kind=sigmarail_derived. Restated: 1 when the ART cash_posture of the quarter differs from the MRT cash_posture on the same calendar date (both known); 0 when equal; NULL if either is missing.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'kind=sigmarail_derived layer=L2 target=art_derived_restated';

-- Managed transform view for target: art_derived_restated
-- kind=sigmarail_derived layer=L2
-- One row per ticker and calendar quarter in the chunk, from the ticker's latest filing of that
-- quarter. A later filing of a quarter changes its row, so lookahead is all.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_art_derived_restated;

CREATE VIEW IF NOT EXISTS xform_art_derived_restated (
    ticker,
    date,
    capex_to_ocf_industry_rank,
    capex_to_ocf_sector_rank,
    cash_posture_disagree,
    lastupdated
)
COMMENT '{"order":24,"target":"art_derived_restated","sources":["art","mrt_derived","tickers","security_type_map","actions"],"chunk_size":"6m","grain":"date","lookback":0,"lookahead_sessions":"all","benchmarks":[],"reads":{"art":["date","calendardate","ncfo","capex_abs"],"mrt_derived":["cash_posture"],"tickers":["ticker","sector","industry","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
-- Each ticker's latest filing of each calendar quarter in the chunk.
quarters AS (
    SELECT
        ticker,
        calendardate AS date,
        -- One tuple per filing (vals), so both values come from the same latest filing: argMax on a Nullable
        -- column skips NULLs and would take an older filing's value (ADR 0105 rule 5).
        tupleElement(argMax(vals, (filed, reportperiod)), 1) AS capex_abs,
        tupleElement(argMax(vals, (filed, reportperiod)), 2) AS ncfo
    FROM (SELECT *, date AS filed, tuple(capex_abs, ncfo) AS vals FROM art FINAL) AS f
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = f.ticker
    -- A period dated inside the ticker's shell window is left out, whenever it was filed (ADR 0135 rule 1).
    WHERE (g.gate_from IS NULL OR f.calendardate < g.gate_from OR f.calendardate >= g.gate_to)
      AND calendardate BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
    GROUP BY ticker, calendardate
),
labelled AS (
    SELECT
        q.ticker AS ticker,
        q.date AS date,
        q.capex_abs / nullIf(q.ncfo, 0) AS capex_to_ocf,
        CASE
            WHEN q.ncfo IS NULL OR q.ncfo <= 0 OR q.capex_abs IS NULL THEN NULL
            WHEN (q.capex_abs / nullIf(q.ncfo, 0)) >= 0.5 THEN toInt8(2)
            WHEN (q.capex_abs / nullIf(q.ncfo, 0)) >= 0.2 THEN toInt8(1)
            ELSE toInt8(0)
        END AS cash_posture,
        t.industry AS industry,
        t.sector AS sector
    FROM quarters q
    INNER JOIN admitted_tickers AS t ON q.ticker = t.ticker
)
SELECT
    l.ticker AS ticker,
    l.date AS date,
    -- A rank is among known values only (ADR 0139 rule 3): an unknown value has no rank, and its own
    -- partition keeps it out of its peers' count. ClickHouse would sort it last and so rank it highest.
        if(l.capex_to_ocf IS NOT NULL AND isFinite(percent_rank() OVER (PARTITION BY l.date, l.industry, l.capex_to_ocf IS NULL ORDER BY l.capex_to_ocf ASC) * 100),
           percent_rank() OVER (PARTITION BY l.date, l.industry, l.capex_to_ocf IS NULL ORDER BY l.capex_to_ocf ASC) * 100, NULL) AS capex_to_ocf_industry_rank,
        if(l.capex_to_ocf IS NOT NULL AND isFinite(percent_rank() OVER (PARTITION BY l.date, l.sector, l.capex_to_ocf IS NULL ORDER BY l.capex_to_ocf ASC) * 100),
           percent_rank() OVER (PARTITION BY l.date, l.sector, l.capex_to_ocf IS NULL ORDER BY l.capex_to_ocf ASC) * 100, NULL) AS capex_to_ocf_sector_rank,
    CASE
        WHEN l.cash_posture IS NULL OR md.cash_posture IS NULL THEN NULL
        WHEN l.cash_posture != md.cash_posture THEN toInt8(1)
        ELSE toInt8(0)
    END AS cash_posture_disagree,
    now() AS lastupdated
FROM labelled l
LEFT JOIN mrt_derived AS md FINAL ON l.ticker = md.ticker AND l.date = md.date;
