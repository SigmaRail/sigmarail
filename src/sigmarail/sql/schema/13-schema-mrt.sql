-- kind=vendor_copy layer=L1
-- Schema for mrt table (Most Recent Trailing metrics)
-- L1 writes vendor SF1 MRT fields only; YoY growth/ranks live in L2 `mrt_derived`.
-- Calc columns below remain for additive rollback (Episode A0); do not DROP yet.
CREATE TABLE IF NOT EXISTS mrt
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Calendar Date (e.g., end of quarter) for which TTM data is reported.',
    `roa` Nullable(Float64) COMMENT 'Return on Average Assets (TTM): NetIncomeCommon / AverageTotalAssets. A value of 0 reads unknown when the source has no net income figure for the trailing year, or average assets are 0.',
    `roe` Nullable(Float64) COMMENT 'Return on Average Equity (TTM): NetIncomeCommon / AverageShareholdersEquity. A value of 0 reads unknown when the source has no net income figure for the trailing year, or average equity is 0.',
    `roic` Nullable(Float64) COMMENT 'Return on Invested Capital (TTM): EBIT / AverageInvestedCapital. A value of 0 reads unknown when the source has no EBIT figure for the trailing year, or average invested capital is 0.',
    `revenue` Nullable(Float64) COMMENT 'Revenues (TTM). The amount of Revenue recognised from goods sold or services rendered. A value of 0 reads unknown when the source has no revenue figure for the trailing year.',
    `gp` Nullable(Float64) COMMENT 'Gross Profit (TTM): Revenue - CostOfRevenue. A value of 0 reads unknown when the source has no revenue figure for the trailing year, or revenue and cost of revenue differ.',
    `ebit` Nullable(Float64) COMMENT 'Earnings Before Interest & Taxes (EBIT) (TTM): Revenue - COGS - OperatingExpenses. A value of 0 reads unknown when the source has no EBIT figure for the trailing year.',
    `ebitda` Nullable(Float64) COMMENT 'Earnings Before Interest, Taxes, Depreciation & Amortization (EBITDA) (TTM): EBIT + DepreciationAndAmortization. A value of 0 reads unknown when the source has no EBITDA figure for the trailing year.',
    `netinccmn` Nullable(Float64) COMMENT 'Net Income Common Stock (TTM): Net income available to common shareholders. A value of 0 reads unknown when the source has no net income figure for the trailing year.',
    `epsdil` Nullable(Float64) COMMENT 'Earnings per Diluted Share (TTM): NetIncomeCommon / WeightedAverageSharesDiluted. A value of 0 reads unknown when the source has no net income figure for the trailing year, there is no share count, or net income divided by the share count is 0.005 or more, as a profit or a loss.',
    `fcf` Nullable(Float64) COMMENT 'Free Cash Flow (TTM): NetCashFlowFromOperations - CapitalExpenditures. A value of 0 reads unknown when operating, investing and financing cash flow are all 0, or operating cash flow plus capital spending isn''t 0.',
    `ncfo` Nullable(Float64) COMMENT 'kind=vendor_copy. Net Cash Flow from Operations (TTM) from SF1 MRT. A value of 0 reads unknown when operating, investing and financing cash flow are all 0.',
    `capex` Nullable(Float64) COMMENT 'kind=vendor_copy. Capital Expenditures (TTM) from SF1 MRT. Typically negative (cash outflow). A value of 0 reads unknown when operating, investing and financing cash flow are all 0, or free cash flow differs from operating cash flow.',
    `depamor` Nullable(Float64) COMMENT 'kind=vendor_copy. Depreciation, Amortization & Accretion (TTM) from SF1 MRT. A value of 0 reads unknown when the source has no EBIT or EBITDA figure for the trailing year, or EBITDA and EBIT differ by more than rounding.',
    `fxusd` Nullable(Float64) COMMENT 'kind=vendor_copy. Units of the reporting currency per US dollar (MRT); 1 for a company that reports in US dollars.',
    `capex_abs` Nullable(Float64) COMMENT 'kind=vendor_copy. Absolute CapEx spend: abs(capex). It is unknown when capital spending is unknown.',
    `assetsavg` Nullable(Float64) COMMENT 'Average Total Assets (TTM). Used in ROA calculation. A value of 0 reads unknown.',
    `equityavg` Nullable(Float64) COMMENT 'Average Shareholders Equity (TTM). Used in ROE calculation. A value of 0 reads unknown.',
    `invcapavg` Nullable(Float64) COMMENT 'Average Invested Capital (TTM). Used in ROIC calculation. A value of 0 reads unknown.',
    `currentratio` Nullable(Float64) COMMENT 'Current Ratio (TTM): CurrentAssets / CurrentLiabilities.',
    `de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (TTM): TotalLiabilities / ShareholdersEquity. A value of 0 reads unknown when the source has no equity figure, or equity is 0.',
    `grossmargin` Nullable(Float64) COMMENT 'Gross Margin (TTM): GrossProfit / Revenue. A value of 0 reads unknown when the source has no revenue figure for the trailing year, revenue is 0, or gross profit is 0 while revenue and cost of revenue differ.',
    `netmargin` Nullable(Float64) COMMENT 'Net Profit Margin (TTM): NetIncomeCommon / Revenue. A value of 0 reads unknown when the source has no net income or revenue figure for the trailing year, or revenue is 0.',
    `roa_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROA growth (Current TTM ROA vs Prior Year TTM ROA).',
    `roe_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROE growth (Current TTM ROE vs Prior Year TTM ROE).',
    `roic_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROIC growth (Current TTM ROIC vs Prior Year TTM ROIC).',
    `roa_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROA (0-100).',
    `roe_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROE (0-100).',
    `roic_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROIC (0-100).',
    `roa_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROA (0-100).',
    `roe_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROE (0-100).',
    `roic_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROIC (0-100).',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: mrt
-- kind=vendor_copy layer=L1
-- Populates mrt (SF1 MRT vendor fields only). YoY growth/ranks → mrt_derived (L2).
-- Expects SQL variables: history_start_date, chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_mrt;

CREATE VIEW IF NOT EXISTS xform_mrt (
    ticker,
    date,
    roa,
    roe,
    roic,
    revenue,
    ebit,
    netinccmn,
    assetsavg,
    equityavg,
    invcapavg,
    currentratio,
    de,
    grossmargin,
    netmargin,
    gp,
    ebitda,
    epsdil,
    fcf,
    ncfo,
    capex,
    depamor,
    fxusd,
    capex_abs,
    lastupdated
)
COMMENT '{"order":13,"target":"mrt","sources":["sf1","tickers","security_type_map","actions"],"chunk_size":"6m","sf1_dimension":"MRT","grain":"date","lookback":"400d","lookahead_sessions":"all","benchmarks":[],"reads":{"sf1":["calendardate","assetsavg","capex","currentratio","de","depamor","ebit","ebitda","epsdil","equityavg","fcf","fxusd","gp","grossmargin","invcapavg","ncfo","netinccmn","netmargin","revenue","roa","roe","roic","revenueusd","netinccmnusd","ebitusd","ebitdausd","equityusd","equity","cor","ncfi","ncff","shareswadil","shareswa","sharefactor","assets"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
SELECT
    s1.ticker,
    s1.calendardate AS date,
    -- A stored 0 the source left blank reads unknown (ADR 0139 rule 1); any other value is served
    -- as stored. Every test reads sf1's own column by its qualified name: a bare name that is
    -- also a SELECT alias here would read the alias, already NULL, and not the stored 0.
    if(s1.roa = 0 AND (s1.netinccmnusd IS NULL OR s1.assetsavg = 0), NULL, s1.roa) AS roa,
    if(s1.roe = 0 AND (s1.netinccmnusd IS NULL OR s1.equityavg = 0), NULL, s1.roe) AS roe,
    if(s1.roic = 0 AND (s1.ebitusd IS NULL OR s1.invcapavg = 0), NULL, s1.roic) AS roic,
    if(s1.revenue = 0 AND s1.revenueusd IS NULL, NULL, s1.revenue) AS revenue,
    if(s1.ebit = 0 AND s1.ebitusd IS NULL, NULL, s1.ebit) AS ebit,
    if(s1.netinccmn = 0 AND s1.netinccmnusd IS NULL, NULL, s1.netinccmn) AS netinccmn,
    nullIf(s1.assetsavg, 0) AS assetsavg,
    nullIf(s1.equityavg, 0) AS equityavg,
    nullIf(s1.invcapavg, 0) AS invcapavg,
    s1.currentratio AS currentratio,
    if(s1.de = 0 AND (s1.equityusd IS NULL OR s1.equity = 0), NULL, s1.de) AS de,
    if(s1.grossmargin = 0 AND (s1.revenueusd IS NULL OR s1.revenue = 0 OR (s1.gp = 0 AND s1.revenue != s1.cor)), NULL, s1.grossmargin) AS grossmargin,
    if(s1.netmargin = 0 AND (s1.netinccmnusd IS NULL OR s1.revenueusd IS NULL OR s1.revenue = 0), NULL, s1.netmargin) AS netmargin,
    if(s1.gp = 0 AND (s1.revenueusd IS NULL OR s1.revenue != s1.cor), NULL, s1.gp) AS gp,
    if(s1.ebitda = 0 AND s1.ebitdausd IS NULL, NULL, s1.ebitda) AS ebitda,
    -- Shares are shareswadil, or shareswa when that is 0, times sharefactor. A 0 that the row's own
    -- profit and shares contradict (0.005 a share or more either way) is a blank.
    if(s1.epsdil = 0 AND (
           s1.netinccmnusd IS NULL
           OR if(s1.shareswadil = 0, s1.shareswa, s1.shareswadil) * s1.sharefactor = 0
           OR (s1.netinccmn != 0
               AND abs(s1.netinccmn / (if(s1.shareswadil = 0, s1.shareswa, s1.shareswadil) * s1.sharefactor)) >= 0.005)
       ), NULL, s1.epsdil) AS epsdil,
    -- The cash-flow fields have no dollar column: all three totals at 0 is a blank statement.
    if(s1.fcf = 0 AND ((s1.ncfo = 0 AND s1.ncfi = 0 AND s1.ncff = 0) OR s1.ncfo + s1.capex != 0), NULL, s1.fcf) AS fcf,
    if(s1.ncfo = 0 AND s1.ncfi = 0 AND s1.ncff = 0, NULL, s1.ncfo) AS ncfo,
    if(s1.capex = 0 AND ((s1.ncfo = 0 AND s1.ncfi = 0 AND s1.ncff = 0) OR s1.fcf != s1.ncfo), NULL, s1.capex) AS capex,
    if(s1.depamor = 0 AND (
           s1.ebitdausd IS NULL OR s1.ebitusd IS NULL
           OR abs(s1.ebitda - s1.ebit) > greatest(1000, 1e-6 * abs(s1.assets), 1e-6 * abs(s1.revenue))
       ), NULL, s1.depamor) AS depamor,
    s1.fxusd AS fxusd,
    -- Follows capex: this reads the alias above, so an unknown capex has no absolute value.
    abs(capex) AS capex_abs,
    now() AS lastupdated
FROM sf1 s1 FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = s1.ticker
WHERE s1.dimension = 'MRT'
  AND (g.gate_from IS NULL OR s1.calendardate < g.gate_from OR s1.calendardate >= g.gate_to)
  AND s1.calendardate BETWEEN {chunk_start_date:String} AND {chunk_end_date:String};
