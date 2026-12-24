-- kind=vendor_copy layer=L1
-- Schema for art table (As-Reported Trailing / SF1 dimension ART).
-- Episode A1 CapEx path: vendor_copy only (no derived ratios or ranks).
CREATE TABLE IF NOT EXISTS art
(
    `ticker` String COMMENT 'Ticker Symbol. Unique identifier for a security.',
    `date` Date COMMENT 'Filing date: the SEC filing date of this row (SF1 date, the source datekey). The row counts from the session after it (ADR 0105).',
    `reportperiod` Date COMMENT 'Report Period: the end date of the fiscal period this filing reports.',
    `calendardate` Date COMMENT 'Calendar Date: the calendar quarter (annual: year) the report period is normalized to. Periods are compared by it.',
    `roa` Nullable(Float64) COMMENT 'kind=vendor_copy. Return on Average Assets (ART). A value of 0 reads unknown when the source has no net income figure for the trailing year, or average assets are 0.',
    `roe` Nullable(Float64) COMMENT 'kind=vendor_copy. Return on Average Equity (ART). A value of 0 reads unknown when the source has no net income figure for the trailing year, or average equity is 0.',
    `roic` Nullable(Float64) COMMENT 'kind=vendor_copy. Return on Invested Capital (ART). A value of 0 reads unknown when the source has no EBIT figure for the trailing year, or average invested capital is 0.',
    `revenue` Nullable(Float64) COMMENT 'kind=vendor_copy. Revenues (ART). A value of 0 reads unknown when the source has no revenue figure for the trailing year.',
    `gp` Nullable(Float64) COMMENT 'kind=vendor_copy. Gross Profit (ART). A value of 0 reads unknown when the source has no revenue figure for the trailing year, or revenue and cost of revenue differ.',
    `ebit` Nullable(Float64) COMMENT 'kind=vendor_copy. EBIT (ART). A value of 0 reads unknown when the source has no EBIT figure for the trailing year.',
    `ebitda` Nullable(Float64) COMMENT 'kind=vendor_copy. EBITDA (ART). A value of 0 reads unknown when the source has no EBITDA figure for the trailing year.',
    `netinccmn` Nullable(Float64) COMMENT 'kind=vendor_copy. Net Income Common Stock (ART). A value of 0 reads unknown when the source has no net income figure for the trailing year.',
    `epsdil` Nullable(Float64) COMMENT 'kind=vendor_copy. Earnings per Diluted Share (ART). A value of 0 reads unknown when the source has no net income figure for the trailing year, there is no share count, or net income divided by the share count is 0.005 or more, as a profit or a loss.',
    `fcf` Nullable(Float64) COMMENT 'kind=vendor_copy. Free Cash Flow (ART): typically NCFO + CapEx (CapEx signed negative). A value of 0 reads unknown when operating, investing and financing cash flow are all 0, or operating cash flow plus capital spending isn''t 0.',
    `assetsavg` Nullable(Float64) COMMENT 'kind=vendor_copy. Average Total Assets (ART). A value of 0 reads unknown.',
    `equityavg` Nullable(Float64) COMMENT 'kind=vendor_copy. Average Shareholders Equity (ART). A value of 0 reads unknown.',
    `invcapavg` Nullable(Float64) COMMENT 'kind=vendor_copy. Average Invested Capital (ART). A value of 0 reads unknown.',
    `currentratio` Nullable(Float64) COMMENT 'kind=vendor_copy. Current Ratio (ART).',
    `de` Nullable(Float64) COMMENT 'kind=vendor_copy. Debt to Equity Ratio (ART). A value of 0 reads unknown when the source has no equity figure, or equity is 0.',
    `grossmargin` Nullable(Float64) COMMENT 'kind=vendor_copy. Gross Margin (ART). A value of 0 reads unknown when the source has no revenue figure for the trailing year, revenue is 0, or gross profit is 0 while revenue and cost of revenue differ.',
    `netmargin` Nullable(Float64) COMMENT 'kind=vendor_copy. Net Profit Margin (ART). A value of 0 reads unknown when the source has no net income or revenue figure for the trailing year, or revenue is 0.',
    `ncfo` Nullable(Float64) COMMENT 'kind=vendor_copy. Net Cash Flow from Operations (ART) from SF1. A value of 0 reads unknown when operating, investing and financing cash flow are all 0.',
    `capex` Nullable(Float64) COMMENT 'kind=vendor_copy. Capital Expenditures (ART) from SF1. Typically negative (cash outflow). A value of 0 reads unknown when operating, investing and financing cash flow are all 0, or free cash flow differs from operating cash flow.',
    `depamor` Nullable(Float64) COMMENT 'kind=vendor_copy. Depreciation, Amortization & Accretion (ART) from SF1. A value of 0 reads unknown when the source has no EBIT or EBITDA figure for the trailing year, or EBITDA and EBIT differ by more than rounding.',
    `fxusd` Nullable(Float64) COMMENT 'kind=vendor_copy. Units of the reporting currency per US dollar (ART); 1 for a company that reports in US dollars.',
    `capex_abs` Nullable(Float64) COMMENT 'kind=vendor_copy. Absolute CapEx spend: abs(capex). It is unknown when capital spending is unknown.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date, reportperiod)
SETTINGS index_granularity = 8192
COMMENT 'kind=vendor_copy layer=L1 target=art sf1_dimension=ART';

-- Managed transform view for target: art
-- kind=vendor_copy layer=L1
-- Populates art (SF1 ART vendor fields only). CapEx ratios → art_derived (L2).
-- Expects SQL variables: history_start_date, chunk_start_date, chunk_end_date
--
DROP VIEW IF EXISTS xform_art;

CREATE VIEW IF NOT EXISTS xform_art (
    ticker,
    date,
    reportperiod,
    calendardate,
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
COMMENT '{"order":15,"target":"art","sources":["sf1","tickers","security_type_map","actions"],"chunk_size":"6m","sf1_dimension":"ART","grain":"date","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"sf1":["date","reportperiod","calendardate","assetsavg","capex","currentratio","de","depamor","ebit","ebitda","epsdil","equityavg","fcf","fxusd","gp","grossmargin","invcapavg","ncfo","netinccmn","netmargin","revenue","roa","roe","roic","revenueusd","netinccmnusd","ebitusd","ebitdausd","equityusd","equity","cor","ncfi","ncff","shareswadil","shareswa","sharefactor","assets"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
-- One row per SF1 ART row, keyed on its filing date (ADR 0105 rule 1). A later filing of the
-- same period is a second row and never overwrites the first. A row filed before its period
-- end is a source error and is not loaded; the populate log counts them. The calendardate
-- bound only prunes sf1's partitions: a period is filed on or after its end.
SELECT
    ticker,
    date,
    reportperiod,
    calendardate,
    -- A stored 0 the source left blank reads unknown (ADR 0139 rule 1); any other value is served
    -- as stored. Every test reads sf1's own column by its qualified name: a bare name that is
    -- also a SELECT alias here would read the alias, already NULL, and not the stored 0.
    if(sf1.roa = 0 AND (sf1.netinccmnusd IS NULL OR sf1.assetsavg = 0), NULL, sf1.roa) AS roa,
    if(sf1.roe = 0 AND (sf1.netinccmnusd IS NULL OR sf1.equityavg = 0), NULL, sf1.roe) AS roe,
    if(sf1.roic = 0 AND (sf1.ebitusd IS NULL OR sf1.invcapavg = 0), NULL, sf1.roic) AS roic,
    if(sf1.revenue = 0 AND sf1.revenueusd IS NULL, NULL, sf1.revenue) AS revenue,
    if(sf1.ebit = 0 AND sf1.ebitusd IS NULL, NULL, sf1.ebit) AS ebit,
    if(sf1.netinccmn = 0 AND sf1.netinccmnusd IS NULL, NULL, sf1.netinccmn) AS netinccmn,
    nullIf(sf1.assetsavg, 0) AS assetsavg,
    nullIf(sf1.equityavg, 0) AS equityavg,
    nullIf(sf1.invcapavg, 0) AS invcapavg,
    sf1.currentratio AS currentratio,
    if(sf1.de = 0 AND (sf1.equityusd IS NULL OR sf1.equity = 0), NULL, sf1.de) AS de,
    if(sf1.grossmargin = 0 AND (sf1.revenueusd IS NULL OR sf1.revenue = 0 OR (sf1.gp = 0 AND sf1.revenue != sf1.cor)), NULL, sf1.grossmargin) AS grossmargin,
    if(sf1.netmargin = 0 AND (sf1.netinccmnusd IS NULL OR sf1.revenueusd IS NULL OR sf1.revenue = 0), NULL, sf1.netmargin) AS netmargin,
    if(sf1.gp = 0 AND (sf1.revenueusd IS NULL OR sf1.revenue != sf1.cor), NULL, sf1.gp) AS gp,
    if(sf1.ebitda = 0 AND sf1.ebitdausd IS NULL, NULL, sf1.ebitda) AS ebitda,
    -- Shares are shareswadil, or shareswa when that is 0, times sharefactor. A 0 that the row's own
    -- profit and shares contradict (0.005 a share or more either way) is a blank.
    if(sf1.epsdil = 0 AND (
           sf1.netinccmnusd IS NULL
           OR if(sf1.shareswadil = 0, sf1.shareswa, sf1.shareswadil) * sf1.sharefactor = 0
           OR (sf1.netinccmn != 0
               AND abs(sf1.netinccmn / (if(sf1.shareswadil = 0, sf1.shareswa, sf1.shareswadil) * sf1.sharefactor)) >= 0.005)
       ), NULL, sf1.epsdil) AS epsdil,
    -- The cash-flow fields have no dollar column: all three totals at 0 is a blank statement.
    if(sf1.fcf = 0 AND ((sf1.ncfo = 0 AND sf1.ncfi = 0 AND sf1.ncff = 0) OR sf1.ncfo + sf1.capex != 0), NULL, sf1.fcf) AS fcf,
    if(sf1.ncfo = 0 AND sf1.ncfi = 0 AND sf1.ncff = 0, NULL, sf1.ncfo) AS ncfo,
    if(sf1.capex = 0 AND ((sf1.ncfo = 0 AND sf1.ncfi = 0 AND sf1.ncff = 0) OR sf1.fcf != sf1.ncfo), NULL, sf1.capex) AS capex,
    if(sf1.depamor = 0 AND (
           sf1.ebitdausd IS NULL OR sf1.ebitusd IS NULL
           OR abs(sf1.ebitda - sf1.ebit) > greatest(1000, 1e-6 * abs(sf1.assets), 1e-6 * abs(sf1.revenue))
       ), NULL, sf1.depamor) AS depamor,
    sf1.fxusd AS fxusd,
    -- Follows capex: this reads the alias above, so an unknown capex has no absolute value.
    abs(capex) AS capex_abs,
    now() AS lastupdated
FROM sf1 FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = sf1.ticker
WHERE dimension = 'ART'
  AND (g.gate_from IS NULL OR sf1.date < g.gate_from OR sf1.date >= g.gate_to)
  AND date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
  AND calendardate <= toDate({chunk_end_date:String}) + INTERVAL 1 YEAR
  AND date >= reportperiod;
