-- kind=vendor_copy layer=L1
-- Schema for mrq table (Most Recent Quarter metrics)
-- L1 writes vendor SF1 MRQ fields only; margin ranks live in L2 `mrq_derived`.
-- Source dimension is MRQ (not ARQ). MRQ may be sparser than ARQ in SF1; still use MRQ per Episode A0.
-- Calc columns below remain for additive rollback; do not DROP yet.
CREATE TABLE IF NOT EXISTS mrq
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Calendar Date (end of quarter) for which MRQ data is reported.',
    `revenue` Nullable(Float64) COMMENT 'Revenues (MRQ). Amount of Revenue recognised for the quarter.',
    `gp` Nullable(Float64) COMMENT 'Gross Profit (MRQ): Revenue - CostOfRevenue for the quarter.',
    `ebit` Nullable(Float64) COMMENT 'Earnings Before Interest & Taxes (EBIT) (MRQ) for the quarter.',
    `ebitda` Nullable(Float64) COMMENT 'Earnings Before Interest, Taxes, Depreciation & Amortization (EBITDA) (MRQ) for the quarter.',
    `netinccmn` Nullable(Float64) COMMENT 'Net Income Common Stock (MRQ) for the quarter.',
    `epsdil` Nullable(Float64) COMMENT 'Earnings per Diluted Share (MRQ) for the quarter.',
    `grossmargin` Nullable(Float64) COMMENT 'Gross Margin (MRQ): GrossProfit / Revenue for the quarter.',
    `netmargin` Nullable(Float64) COMMENT 'Net Profit Margin (MRQ): NetIncomeCommon / Revenue for the quarter.',
    `ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (MRQ): EBITDA / Revenue for the quarter.',
    `currentratio` Nullable(Float64) COMMENT 'Current Ratio (MRQ): CurrentAssets / CurrentLiabilities at quarter end.',
    `de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (MRQ): TotalLiabilities / ShareholdersEquity at quarter end.',
    `fcf` Nullable(Float64) COMMENT 'Free Cash Flow (MRQ): NetCashFlowFromOperations - CapitalExpenditures for the quarter.',
    `grossmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ Gross Margin (0-100).',
    `grossmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ Gross Margin (0-100).',
    `netmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ Net Margin (0-100).',
    `netmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ Net Margin (0-100).',
    `ebitdamargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ EBITDA Margin (0-100).',
    `ebitdamargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ EBITDA Margin (0-100).',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: mrq
-- kind=vendor_copy layer=L1
-- Populates mrq from SF1 dimension = 'MRQ' (vendor fields only).
-- Margin industry/sector ranks → mrq_derived (L2).
--
-- NOTE (Episode A0): Previously this transform incorrectly filtered dimension = 'ARQ'.
-- Prefer MRQ even when SF1 MRQ coverage is sparser than ARQ — do not fall back to ARQ.
--
-- Expects SQL variables: history_start_date, chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_mrq;

CREATE VIEW IF NOT EXISTS xform_mrq (
    ticker,
    date,
    revenue,
    gp,
    ebit,
    ebitda,
    netinccmn,
    epsdil,
    grossmargin,
    netmargin,
    ebitdamargin,
    currentratio,
    de,
    fcf,
    lastupdated
)
COMMENT '{"order":12,"target":"mrq","sources":["sf1","tickers","security_type_map","actions"],"chunk_size":"6m","sf1_dimension":"MRQ","grain":"date","lookback":"400d","lookahead_sessions":"all","benchmarks":[],"reads":{"sf1":["calendardate","currentratio","de","ebit","ebitda","ebitdamargin","epsdil","fcf","gp","grossmargin","netinccmn","netmargin","revenue"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
SELECT
    s1.ticker,
    s1.calendardate AS date,
    s1.revenue,
    s1.gp,
    s1.ebit,
    s1.ebitda,
    s1.netinccmn,
    s1.epsdil,
    s1.grossmargin,
    s1.netmargin,
    s1.ebitdamargin,
    s1.currentratio,
    s1.de,
    s1.fcf,
    now() AS lastupdated
FROM sf1 s1 FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = s1.ticker
WHERE s1.dimension = 'MRQ'
  AND (g.gate_from IS NULL OR s1.calendardate < g.gate_from OR s1.calendardate >= g.gate_to)
  AND s1.calendardate BETWEEN {chunk_start_date:String} AND {chunk_end_date:String};
