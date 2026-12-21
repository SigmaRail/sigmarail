-- kind=sigmarail_derived layer=L2
-- ARY industry and sector ranks per calendar year (ADR 0105 rule 5). Not point in time: a year
-- is ranked across companies that filed on different days, from each one's latest filing of it,
-- by today's TICKERS labels. daily_fundamentals_restated serves them; they stay out of the catalog.
CREATE TABLE IF NOT EXISTS ary_derived_restated
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Calendar year end (sf1 calendardate) of the ranked period.',
    `revenue_yoy_growth_industry_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: industry percentile rank for ARY Revenue YoY Growth (0-100), by today''s industry labels.',
    `revenue_yoy_growth_sector_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: sector percentile rank for ARY Revenue YoY Growth (0-100), by today''s sector labels.',
    `netmargin_industry_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: industry percentile rank for ARY Net Margin (0-100), by today''s industry labels.',
    `netmargin_sector_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: sector percentile rank for ARY Net Margin (0-100), by today''s sector labels.',
    `ebitdamargin_industry_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: industry percentile rank for ARY EBITDA Margin (0-100), by today''s industry labels.',
    `ebitdamargin_sector_rank` Nullable(Float64) COMMENT 'kind=sigmarail_derived. Restated: sector percentile rank for ARY EBITDA Margin (0-100), by today''s sector labels.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'kind=sigmarail_derived layer=L2 target=ary_derived_restated';

-- Managed transform view for target: ary_derived_restated
-- kind=sigmarail_derived layer=L2
-- One row per ticker and calendar year in the chunk, from the ticker's latest filing of that
-- year. Revenue growth compares with the calendar year before (ADR 0105 rule 3): unknown when
-- that year has no filing. A later filing of a year changes its row, so lookahead is all.
-- Expects SQL variables: chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_ary_derived_restated;

CREATE VIEW IF NOT EXISTS xform_ary_derived_restated (
    ticker,
    date,
    revenue_yoy_growth_industry_rank,
    revenue_yoy_growth_sector_rank,
    netmargin_industry_rank,
    netmargin_sector_rank,
    ebitdamargin_industry_rank,
    ebitdamargin_sector_rank,
    lastupdated
)
COMMENT '{"order":23,"target":"ary_derived_restated","sources":["ary","tickers","security_type_map","actions"],"chunk_size":"6m","grain":"date","lookback":"400d","lookahead_sessions":"all","benchmarks":[],"reads":{"ary":["date","calendardate","revenue","netmargin","ebitdamargin"],"tickers":["ticker","sector","industry","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
-- Each ticker's latest filing of each calendar year, for the chunk's years and the year before.
years AS (
    SELECT
        ticker,
        calendardate AS date,
        toYear(calendardate) AS year,
        -- One tuple per filing (vals), so every value comes from the same latest filing: argMax on a Nullable
        -- column skips NULLs and would take an older filing's value (ADR 0105 rule 5).
        tupleElement(argMax(vals, (filed, reportperiod)), 1) AS revenue,
        tupleElement(argMax(vals, (filed, reportperiod)), 2) AS netmargin,
        tupleElement(argMax(vals, (filed, reportperiod)), 3) AS ebitdamargin
    FROM (SELECT *, date AS filed, tuple(revenue, netmargin, ebitdamargin) AS vals FROM ary FINAL) AS f
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = f.ticker
    -- A period dated inside the ticker's shell window is left out, whenever it was filed (ADR 0135 rule 1).
    WHERE (g.gate_from IS NULL OR f.calendardate < g.gate_from OR f.calendardate >= g.gate_to)
      AND calendardate BETWEEN toDate({chunk_start_date:String}) - INTERVAL 400 DAY AND toDate({chunk_end_date:String})
    GROUP BY ticker, calendardate
),
growth AS (
    SELECT
        y.ticker, y.date, y.netmargin, y.ebitdamargin,
        max(y.revenue) OVER back_1 AS revenue_1,
        if(revenue_1 > 0, (y.revenue - revenue_1) / revenue_1, NULL) AS revenue_yoy_growth
    FROM years y
    WINDOW back_1 AS (PARTITION BY y.ticker ORDER BY y.year RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING)
),
labelled AS (
    SELECT g.*, t.industry AS industry, t.sector AS sector
    FROM growth g
    INNER JOIN admitted_tickers AS t ON g.ticker = t.ticker
    WHERE g.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
)
SELECT
    ticker,
    date,
        if(isFinite(percent_rank() OVER (PARTITION BY date, industry ORDER BY revenue_yoy_growth ASC) * 100),
           percent_rank() OVER (PARTITION BY date, industry ORDER BY revenue_yoy_growth ASC) * 100, NULL) AS revenue_yoy_growth_industry_rank,
        if(isFinite(percent_rank() OVER (PARTITION BY date, sector ORDER BY revenue_yoy_growth ASC) * 100),
           percent_rank() OVER (PARTITION BY date, sector ORDER BY revenue_yoy_growth ASC) * 100, NULL) AS revenue_yoy_growth_sector_rank,
        if(isFinite(percent_rank() OVER (PARTITION BY date, industry ORDER BY netmargin ASC) * 100),
           percent_rank() OVER (PARTITION BY date, industry ORDER BY netmargin ASC) * 100, NULL) AS netmargin_industry_rank,
        if(isFinite(percent_rank() OVER (PARTITION BY date, sector ORDER BY netmargin ASC) * 100),
           percent_rank() OVER (PARTITION BY date, sector ORDER BY netmargin ASC) * 100, NULL) AS netmargin_sector_rank,
        if(isFinite(percent_rank() OVER (PARTITION BY date, industry ORDER BY ebitdamargin ASC) * 100),
           percent_rank() OVER (PARTITION BY date, industry ORDER BY ebitdamargin ASC) * 100, NULL) AS ebitdamargin_industry_rank,
        if(isFinite(percent_rank() OVER (PARTITION BY date, sector ORDER BY ebitdamargin ASC) * 100),
           percent_rank() OVER (PARTITION BY date, sector ORDER BY ebitdamargin ASC) * 100, NULL) AS ebitdamargin_sector_rank,
    now() AS lastupdated
FROM labelled;
