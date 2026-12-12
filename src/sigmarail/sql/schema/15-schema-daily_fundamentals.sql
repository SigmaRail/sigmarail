-- =============================================================================
-- L4 ASOF fund daily (kind=delivery_projection): the point-in-time fundamentals.
-- Each as-reported dimension counts from the session after its filing (ADR 0105).
-- The restated columns are in daily_fundamentals_restated.
-- =============================================================================

CREATE TABLE IF NOT EXISTS daily_fundamentals
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'Trading date for technicals / Calendar date for fundamentals',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the latest underlying data used for this record',
    `arq_datekey` Nullable(Date) COMMENT 'Filing date of the ARQ values in use on this session: the latest known filing of the current period (ADR 0105 rule 4). Unknown with no known filing.',
    `arq_filings` Nullable(UInt32) COMMENT 'How many filings of the current ARQ period were known on this session (ADR 0105 rule 4). Unknown with no known filing.',
    `arq_revenue` Nullable(Float64) COMMENT 'Revenue (As Reported Quarter)',
    `arq_gp` Nullable(Float64) COMMENT 'Gross Profit (As Reported Quarter)',
    `arq_ebit` Nullable(Float64) COMMENT 'EBIT (As Reported Quarter)',
    `arq_ebitda` Nullable(Float64) COMMENT 'EBITDA (As Reported Quarter)',
    `arq_netinccmn` Nullable(Float64) COMMENT 'Net Income Common (As Reported Quarter)',
    `arq_epsdil` Nullable(Float64) COMMENT 'Diluted EPS (As Reported Quarter)',
    `arq_fcf` Nullable(Float64) COMMENT 'Free Cash Flow (As Reported Quarter)',
    `arq_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (ARQ context)',
    `arq_netmargin` Nullable(Float64) COMMENT 'Net Margin (ARQ context)',
    `arq_ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (ARQ context)',
    `arq_currentratio` Nullable(Float64) COMMENT 'Current Ratio (ARQ context)',
    `arq_de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (ARQ context)',
    `arq_revenue_growth_yoy` Nullable(Float64) COMMENT 'Year over year Revenue growth (ARQ vs ARQ)',
    `arq_eps_growth_yoy` Nullable(Float64) COMMENT 'Year over year EPS growth (ARQ vs ARQ)',
    `arq_fcf_growth_yoy` Nullable(Float64) COMMENT 'Year over year FCF growth (ARQ vs ARQ)',
    `arq_netincome_growth_yoy` Nullable(Float64) COMMENT 'Year over year Net Income growth (ARQ vs ARQ)',
    `arq_eps_growth_qoq` Nullable(Float64) COMMENT 'Quarter-over-Quarter EPS Growth (ARQ vs Prev ARQ)',
    `arq_eps_acceleration_qoq` Nullable(Int8) COMMENT 'EPS Growth Acceleration QoQ (1 if QoQ growth > prev QoQ growth, 0 otherwise)',
    `arq_revenue_growth_qoq` Nullable(Float64) COMMENT 'Quarter-over-Quarter Revenue Growth (ARQ vs Prev ARQ)',
    `arq_revenue_acceleration_qoq` Nullable(Int8) COMMENT 'Revenue Growth Acceleration QoQ (1 if QoQ growth > prev QoQ growth, 0 otherwise)',
    `arq_eps_acceleration_q2` Nullable(Int8) COMMENT 'ChartMill s_epsaQ2: 1 iff YoY EPS growth increased for 2 consecutive quarters; NULL if incomplete window',
    `arq_eps_acceleration_q3` Nullable(Int8) COMMENT 'ChartMill s_epsaQ3: 1 iff YoY EPS growth increased for 3 consecutive quarters; NULL if incomplete window',
    `arq_revenue_acceleration_q2` Nullable(Int8) COMMENT 'ChartMill s_revaQ2: 1 iff YoY revenue growth increased for 2 consecutive quarters; NULL if incomplete window',
    `arq_revenue_acceleration_q3` Nullable(Int8) COMMENT 'ChartMill s_revaQ3: 1 iff YoY revenue growth increased for 3 consecutive quarters; NULL if incomplete window',
    `arq_pmi_up_q2` Nullable(Int8) COMMENT 'ChartMill s_pmiQ2: 1 iff ARQ net margin increased for 2 consecutive quarters; NULL if incomplete window',
    `arq_pmi_up_q3` Nullable(Int8) COMMENT 'ChartMill s_pmiQ3: 1 iff ARQ net margin increased for 3 consecutive quarters; NULL if incomplete window',
    `ary_datekey` Nullable(Date) COMMENT 'Filing date of the ARY values in use on this session: the latest known filing of the current period (ADR 0105 rule 4). Unknown with no known filing.',
    `ary_filings` Nullable(UInt32) COMMENT 'How many filings of the current ARY period were known on this session (ADR 0105 rule 4). Unknown with no known filing.',
    `ary_revenue` Nullable(Float64) COMMENT 'Revenue (ARY)',
    `ary_gp` Nullable(Float64) COMMENT 'Gross Profit (ARY)',
    `ary_ebit` Nullable(Float64) COMMENT 'EBIT (ARY)',
    `ary_ebitda` Nullable(Float64) COMMENT 'EBITDA (ARY)',
    `ary_netinccmn` Nullable(Float64) COMMENT 'Net Income Common (ARY)',
    `ary_epsdil` Nullable(Float64) COMMENT 'Diluted EPS (ARY)',
    `ary_fcf` Nullable(Float64) COMMENT 'Free Cash Flow (ARY)',
    `ary_dps` Nullable(Float64) COMMENT 'Dividends Per Share (ARY)',
    `ary_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (ARY context)',
    `ary_netmargin` Nullable(Float64) COMMENT 'Net Margin (ARY context)',
    `ary_ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (ARY context)',
    `ary_currentratio` Nullable(Float64) COMMENT 'Current Ratio (ARY context)',
    `ary_de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (ARY context)',
    `ary_revenue_yoy_growth` Nullable(Float64) COMMENT 'Year over year Revenue growth (ARY vs ARY)',
    `ary_eps_growth_yoy` Nullable(Float64) COMMENT 'Year over year EPS growth (ARY vs ARY)',
    `ary_eps_growth_3y_cagr` Nullable(Float64) COMMENT '3-Year EPS Growth CAGR (ARY)',
    `ary_eps_acceleration_fy` Nullable(Int8) COMMENT 'EPS Growth Acceleration Fiscal Year (1 if YOY growth > prev YOY growth, 0 otherwise)',
    `ary_revenue_growth_3y_cagr` Nullable(Float64) COMMENT '3-Year Revenue Growth CAGR (ARY)',
    `ary_revenue_acceleration_fy` Nullable(Int8) COMMENT 'Revenue Growth Acceleration Fiscal Year (1 if YOY growth > prev YOY growth, 0 otherwise)',
    `art_datekey` Nullable(Date) COMMENT 'Filing date of the ART values in use on this session: the latest known filing of the current period (ADR 0105 rule 4). Unknown with no known filing.',
    `art_filings` Nullable(UInt32) COMMENT 'How many filings of the current ART period were known on this session (ADR 0105 rule 4). Unknown with no known filing.',
    `art_ncfo` Nullable(Float64) COMMENT 'kind=delivery_projection. Net Cash Flow from Operations (ART) from art.',
    `art_capex` Nullable(Float64) COMMENT 'kind=delivery_projection. CapEx (ART) from art; typically negative.',
    `art_depamor` Nullable(Float64) COMMENT 'kind=delivery_projection. Depreciation/Amortization (ART) from art.',
    `art_fxusd` Nullable(Float64) COMMENT 'kind=delivery_projection. FXUSD from art.',
    `art_capex_abs` Nullable(Float64) COMMENT 'kind=delivery_projection. abs(capex) from art.',
    `art_fcf` Nullable(Float64) COMMENT 'kind=delivery_projection. Free Cash Flow (ART) from art.',
    `art_revenue` Nullable(Float64) COMMENT 'kind=delivery_projection. Revenue (ART) from art.',
    `art_roic` Nullable(Float64) COMMENT 'kind=delivery_projection. ROIC (ART) from art.',
    `art_ocf_margin` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: ncfo/revenue.',
    `art_fcf_margin` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: fcf/revenue.',
    `art_capex_to_ocf` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: capex_abs/ncfo.',
    `art_fcf_to_ocf` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: fcf/ncfo.',
    `art_capex_to_da` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: capex_abs/abs(depamor).',
    `art_fcf_recon_gap` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived: fcf-(ncfo+capex).',
    `art_capex_yoy_growth` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived CapEx YoY.',
    `art_capex_vs_5y` Nullable(Float64) COMMENT 'kind=delivery_projection. From art_derived CapEx vs 5y avg.',
    `art_cash_posture` Nullable(Int8) COMMENT 'kind=delivery_projection. From art_derived cash_posture.',
    `art_roe` Nullable(Float64) COMMENT 'Return on Average Equity (ART), from the filing in use (ADR 0106 rule 1).',
    `art_currentratio` Nullable(Float64) COMMENT 'Current Ratio (ART), from the filing in use (ADR 0106 rule 1).',
    `art_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (ART), from the filing in use (ADR 0106 rule 1).',
    `art_netmargin` Nullable(Float64) COMMENT 'Net Profit Margin (ART), from the filing in use (ADR 0106 rule 1).',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: daily_fundamentals
-- kind=delivery_projection layer=L4
-- One row per session and ticker of daily_metrics. Each as-reported dimension is read as a
-- session knows it (ADR 0105 rules 2 to 4): the latest {dim}_derived row filed before the
-- session (session date > row date), and the base values of the filing that row names. With no
-- filing before the session every field of the dimension is unknown. Reads no TICKERS label and
-- no restated (MR) value: those are in daily_fundamentals_restated (rule 5).
-- Expects ClickHouse params: chunk_start_date, chunk_end_date, force_refresh
--
DROP VIEW IF EXISTS xform_daily_fundamentals;

CREATE VIEW IF NOT EXISTS xform_daily_fundamentals (
    ticker,
    date,
    lastupdated,
    arq_datekey,
    arq_filings,
    arq_revenue,
    arq_gp,
    arq_ebit,
    arq_ebitda,
    arq_netinccmn,
    arq_epsdil,
    arq_fcf,
    arq_grossmargin,
    arq_netmargin,
    arq_ebitdamargin,
    arq_currentratio,
    arq_de,
    arq_revenue_growth_yoy,
    arq_eps_growth_yoy,
    arq_fcf_growth_yoy,
    arq_netincome_growth_yoy,
    arq_eps_growth_qoq,
    arq_eps_acceleration_qoq,
    arq_revenue_growth_qoq,
    arq_revenue_acceleration_qoq,
    arq_eps_acceleration_q2,
    arq_eps_acceleration_q3,
    arq_revenue_acceleration_q2,
    arq_revenue_acceleration_q3,
    arq_pmi_up_q2,
    arq_pmi_up_q3,
    ary_datekey,
    ary_filings,
    ary_revenue,
    ary_gp,
    ary_ebit,
    ary_ebitda,
    ary_netinccmn,
    ary_epsdil,
    ary_fcf,
    ary_dps,
    ary_grossmargin,
    ary_netmargin,
    ary_ebitdamargin,
    ary_currentratio,
    ary_de,
    ary_revenue_yoy_growth,
    ary_eps_growth_yoy,
    ary_eps_growth_3y_cagr,
    ary_eps_acceleration_fy,
    ary_revenue_growth_3y_cagr,
    ary_revenue_acceleration_fy,
    art_datekey,
    art_filings,
    art_ncfo,
    art_capex,
    art_depamor,
    art_fxusd,
    art_capex_abs,
    art_fcf,
    art_revenue,
    art_roic,
    art_ocf_margin,
    art_fcf_margin,
    art_capex_to_ocf,
    art_fcf_to_ocf,
    art_capex_to_da,
    art_fcf_recon_gap,
    art_capex_yoy_growth,
    art_capex_vs_5y,
    art_cash_posture,
    art_roe,
    art_currentratio,
    art_grossmargin,
    art_netmargin
)
COMMENT '{"order":25,"target":"daily_fundamentals","sources":["daily_metrics","arq","arq_derived","ary","ary_derived","art","art_derived"],"chunk_size":"1m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["lastupdated"],"arq":["revenue","gp","ebit","ebitda","netinccmn","epsdil","fcf","grossmargin","netmargin","ebitdamargin","currentratio","de","date","reportperiod","lastupdated"],"arq_derived":["datekey","filings","revenue_growth_yoy","eps_growth_yoy","fcf_growth_yoy","netincome_growth_yoy","eps_growth_qoq","eps_acceleration_qoq","revenue_growth_qoq","revenue_acceleration_qoq","eps_acceleration_q2","eps_acceleration_q3","revenue_acceleration_q2","revenue_acceleration_q3","pmi_up_q2","pmi_up_q3","date","reportperiod","lastupdated"],"ary":["revenue","gp","ebit","ebitda","netinccmn","epsdil","fcf","dps","grossmargin","netmargin","ebitdamargin","currentratio","de","date","reportperiod","lastupdated"],"ary_derived":["datekey","filings","revenue_yoy_growth","eps_growth_yoy","eps_growth_3y_cagr","eps_acceleration_fy","revenue_growth_3y_cagr","revenue_acceleration_fy","date","reportperiod","lastupdated"],"art":["ncfo","capex","depamor","fxusd","capex_abs","fcf","revenue","roic","roe","currentratio","grossmargin","netmargin","date","reportperiod","lastupdated"],"art_derived":["datekey","filings","ocf_margin","fcf_margin","capex_to_ocf","fcf_to_ocf","capex_to_da","fcf_recon_gap","capex_yoy_growth","capex_vs_5y","cash_posture","date","reportperiod","lastupdated"],"daily_fundamentals":["lastupdated"]}}'
AS
WITH
ticker_freshness_check AS (
    SELECT
        df.ticker,
        count() as target_row_count,
        max(df.lastupdated) as target_last_updated
    FROM daily_fundamentals df FINAL
    WHERE df.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
    GROUP BY df.ticker
),
source_freshness_check AS (
    SELECT
        ticker,
        count() as source_row_count,
        max(lastupdated) as source_last_updated
    FROM (
        SELECT ticker, lastupdated FROM daily_metrics FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM arq FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM arq_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM ary FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM ary_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM art FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM art_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
    ) s
    GROUP BY ticker
),
-- {force_refresh:UInt8}=1 rewrites the chunk even when no source row is dated in it.
tickers_needing_update AS (
    SELECT
        COALESCE(s.ticker, t.ticker) as ticker,
        CASE
            WHEN {force_refresh:UInt8} = 1 THEN 1
            WHEN t.target_last_updated IS NULL THEN 1
            WHEN s.source_row_count > t.target_row_count THEN 1
            WHEN s.source_last_updated > t.target_last_updated THEN 1
            ELSE 0
        END as needs_update
    FROM source_freshness_check s
    FULL OUTER JOIN ticker_freshness_check t ON s.ticker = t.ticker
)
SELECT
    dm.ticker AS ticker,
    dm.date AS date,
    now() AS lastupdated,
    arq_derived.datekey AS arq_datekey,
    arq_derived.filings AS arq_filings,
    arq.revenue AS arq_revenue,
    arq.gp AS arq_gp,
    arq.ebit AS arq_ebit,
    arq.ebitda AS arq_ebitda,
    arq.netinccmn AS arq_netinccmn,
    arq.epsdil AS arq_epsdil,
    arq.fcf AS arq_fcf,
    arq.grossmargin AS arq_grossmargin,
    arq.netmargin AS arq_netmargin,
    arq.ebitdamargin AS arq_ebitdamargin,
    arq.currentratio AS arq_currentratio,
    arq.de AS arq_de,
    arq_derived.revenue_growth_yoy AS arq_revenue_growth_yoy,
    arq_derived.eps_growth_yoy AS arq_eps_growth_yoy,
    arq_derived.fcf_growth_yoy AS arq_fcf_growth_yoy,
    arq_derived.netincome_growth_yoy AS arq_netincome_growth_yoy,
    arq_derived.eps_growth_qoq AS arq_eps_growth_qoq,
    arq_derived.eps_acceleration_qoq AS arq_eps_acceleration_qoq,
    arq_derived.revenue_growth_qoq AS arq_revenue_growth_qoq,
    arq_derived.revenue_acceleration_qoq AS arq_revenue_acceleration_qoq,
    arq_derived.eps_acceleration_q2 AS arq_eps_acceleration_q2,
    arq_derived.eps_acceleration_q3 AS arq_eps_acceleration_q3,
    arq_derived.revenue_acceleration_q2 AS arq_revenue_acceleration_q2,
    arq_derived.revenue_acceleration_q3 AS arq_revenue_acceleration_q3,
    arq_derived.pmi_up_q2 AS arq_pmi_up_q2,
    arq_derived.pmi_up_q3 AS arq_pmi_up_q3,
    ary_derived.datekey AS ary_datekey,
    ary_derived.filings AS ary_filings,
    ary.revenue AS ary_revenue,
    ary.gp AS ary_gp,
    ary.ebit AS ary_ebit,
    ary.ebitda AS ary_ebitda,
    ary.netinccmn AS ary_netinccmn,
    ary.epsdil AS ary_epsdil,
    ary.fcf AS ary_fcf,
    ary.dps AS ary_dps,
    ary.grossmargin AS ary_grossmargin,
    ary.netmargin AS ary_netmargin,
    ary.ebitdamargin AS ary_ebitdamargin,
    ary.currentratio AS ary_currentratio,
    ary.de AS ary_de,
    ary_derived.revenue_yoy_growth AS ary_revenue_yoy_growth,
    ary_derived.eps_growth_yoy AS ary_eps_growth_yoy,
    ary_derived.eps_growth_3y_cagr AS ary_eps_growth_3y_cagr,
    ary_derived.eps_acceleration_fy AS ary_eps_acceleration_fy,
    ary_derived.revenue_growth_3y_cagr AS ary_revenue_growth_3y_cagr,
    ary_derived.revenue_acceleration_fy AS ary_revenue_acceleration_fy,
    art_derived.datekey AS art_datekey,
    art_derived.filings AS art_filings,
    art.ncfo AS art_ncfo,
    art.capex AS art_capex,
    art.depamor AS art_depamor,
    art.fxusd AS art_fxusd,
    art.capex_abs AS art_capex_abs,
    art.fcf AS art_fcf,
    art.revenue AS art_revenue,
    art.roic AS art_roic,
    art_derived.ocf_margin AS art_ocf_margin,
    art_derived.fcf_margin AS art_fcf_margin,
    art_derived.capex_to_ocf AS art_capex_to_ocf,
    art_derived.fcf_to_ocf AS art_fcf_to_ocf,
    art_derived.capex_to_da AS art_capex_to_da,
    art_derived.fcf_recon_gap AS art_fcf_recon_gap,
    art_derived.capex_yoy_growth AS art_capex_yoy_growth,
    art_derived.capex_vs_5y AS art_capex_vs_5y,
    art_derived.cash_posture AS art_cash_posture,
    art.roe AS art_roe,
    art.currentratio AS art_currentratio,
    art.grossmargin AS art_grossmargin,
    art.netmargin AS art_netmargin
FROM daily_metrics dm FINAL
INNER JOIN tickers_needing_update tnu ON dm.ticker = tnu.ticker
ASOF LEFT JOIN arq_derived FINAL ON dm.ticker = arq_derived.ticker AND dm.date > arq_derived.date
LEFT JOIN arq FINAL ON arq.ticker = arq_derived.ticker AND arq.date = arq_derived.datekey AND arq.reportperiod = arq_derived.reportperiod
ASOF LEFT JOIN ary_derived FINAL ON dm.ticker = ary_derived.ticker AND dm.date > ary_derived.date
LEFT JOIN ary FINAL ON ary.ticker = ary_derived.ticker AND ary.date = ary_derived.datekey AND ary.reportperiod = ary_derived.reportperiod
ASOF LEFT JOIN art_derived FINAL ON dm.ticker = art_derived.ticker AND dm.date > art_derived.date
LEFT JOIN art FINAL ON art.ticker = art_derived.ticker AND art.date = art_derived.datekey AND art.reportperiod = art_derived.reportperiod
WHERE dm.date >= toDate({chunk_start_date:String}) AND dm.date <= toDate({chunk_end_date:String})
AND tnu.needs_update = 1
SETTINGS join_use_nulls = 1;
