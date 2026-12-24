-- kind=vendor_copy layer=L1
-- Schema for arq table (Annual Report Quarter metrics)
-- L1 writes vendor SF1 ARQ fields only; growth/acceleration live in L2 `arq_derived`.
-- Calc columns below remain for additive rollback (Episode A0); do not DROP yet.
CREATE TABLE IF NOT EXISTS arq
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Filing date: the SEC filing date of this row (SF1 date, the source datekey). The row counts from the session after it (ADR 0105).',
    `reportperiod` Date COMMENT 'Report Period: the end date of the fiscal period this filing reports.',
    `calendardate` Date COMMENT 'Calendar Date: the calendar quarter (annual: year) the report period is normalized to. Periods are compared by it.',
    `revenue` Nullable(Float64) COMMENT 'Revenues (ARQ). Amount of Revenue recognised for the quarter.',
    `gp` Nullable(Float64) COMMENT 'Gross Profit (ARQ): Revenue - CostOfRevenue for the quarter.',
    `ebit` Nullable(Float64) COMMENT 'Earnings Before Interest & Taxes (EBIT) (ARQ) for the quarter.',
    `ebitda` Nullable(Float64) COMMENT 'Earnings Before Interest, Taxes, Depreciation & Amortization (EBITDA) (ARQ) for the quarter.',
    `netinccmn` Nullable(Float64) COMMENT 'Net Income Common Stock (ARQ) for the quarter.',
    `epsdil` Nullable(Float64) COMMENT 'Earnings per Diluted Share (ARQ) for the quarter.',
    `fcf` Nullable(Float64) COMMENT 'Free Cash Flow (ARQ): NetCashFlowFromOperations - CapitalExpenditures for the quarter.',
    `grossmargin` Nullable(Float64) COMMENT 'Gross Margin (ARQ): GrossProfit / Revenue for the quarter.',
    `netmargin` Nullable(Float64) COMMENT 'Net Profit Margin (ARQ): NetIncomeCommon / Revenue for the quarter.',
    `ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (ARQ): EBITDA / Revenue for the quarter.',
    `currentratio` Nullable(Float64) COMMENT 'Current Ratio (ARQ): CurrentAssets / CurrentLiabilities at quarter end.',
    `de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (ARQ): TotalLiabilities / ShareholdersEquity at quarter end.',
    `revenue_growth_yoy` Nullable(Float64) COMMENT 'Year over year Revenue growth (Current ARQ Revenue vs ARQ Revenue from 4 quarters ago).',
    `eps_growth_yoy` Nullable(Float64) COMMENT 'Year over year EPS growth (Current ARQ EPS vs ARQ EPS from 4 quarters ago).',
    `fcf_growth_yoy` Nullable(Float64) COMMENT 'Year over year FCF growth (Current ARQ FCF vs ARQ FCF from 4 quarters ago).',
    `netincome_growth_yoy` Nullable(Float64) COMMENT 'Year over year Net Income growth (Current ARQ Net Income vs ARQ Net Income from 4 quarters ago).',
    `eps_growth_qoq` Nullable(Float64) COMMENT 'Quarter-over-Quarter EPS Growth (Current ARQ EPS vs Previous ARQ EPS).',
    `eps_acceleration_qoq` Nullable(Int8) COMMENT 'EPS Growth Acceleration QoQ: 1 if current QoQ EPS growth > previous QoQ EPS growth, 0 otherwise, NULL if not determinable.',
    `revenue_growth_qoq` Nullable(Float64) COMMENT 'Quarter-over-Quarter Revenue Growth (Current ARQ Revenue vs Previous ARQ Revenue).',
    `revenue_acceleration_qoq` Nullable(Int8) COMMENT 'Revenue Growth Acceleration QoQ: 1 if current QoQ Revenue growth > previous QoQ Revenue growth, 0 otherwise, NULL if not determinable.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date, reportperiod)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: arq
-- kind=vendor_copy layer=L1
-- Populates arq (SF1 ARQ vendor fields only). Growth/acceleration → arq_derived (L2).
-- Expects SQL variables: history_start_date, chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_arq;

CREATE VIEW IF NOT EXISTS xform_arq (
    ticker,
    date,
    reportperiod,
    calendardate,
    revenue,
    gp,
    ebit,
    ebitda,
    netinccmn,
    epsdil,
    fcf,
    grossmargin,
    netmargin,
    ebitdamargin,
    currentratio,
    de,
    lastupdated
)
COMMENT '{"order":10,"target":"arq","sources":["sf1","tickers","security_type_map","actions"],"chunk_size":"6m","sf1_dimension":"ARQ","grain":"date","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"sf1":["date","reportperiod","calendardate","currentratio","de","ebit","ebitda","ebitdamargin","epsdil","fcf","gp","grossmargin","netinccmn","netmargin","revenue"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
-- One row per SF1 ARQ row, keyed on its filing date (ADR 0105 rule 1). A later filing of the
-- same period is a second row and never overwrites the first. A row filed before its period
-- end is a source error and is not loaded; the populate log counts them. The calendardate
-- bound only prunes sf1's partitions: a period is filed on or after its end.
SELECT
    ticker,
    date,
    reportperiod,
    calendardate,
    revenue,
    gp,
    ebit,
    ebitda,
    netinccmn,
    epsdil,
    fcf,
    grossmargin,
    netmargin,
    ebitdamargin,
    currentratio,
    de,
    now() AS lastupdated
FROM sf1 FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = sf1.ticker
WHERE dimension = 'ARQ'
  AND (g.gate_from IS NULL OR sf1.date < g.gate_from OR sf1.date >= g.gate_to)
  AND date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
  AND calendardate <= toDate({chunk_end_date:String}) + INTERVAL 1 YEAR
  AND date >= reportperiod;
