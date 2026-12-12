-- =============================================================================
-- L4 ASOF restated fundamentals (kind=delivery_projection), ADR 0105 rule 5.
-- The 90 columns of daily_fundamentals that are not point in time, unchanged.
-- =============================================================================

CREATE TABLE IF NOT EXISTS daily_fundamentals_restated
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'Trading date for technicals / Calendar date for fundamentals',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the latest underlying data used for this record',
    `company_name` String COMMENT 'Company name (from tickers)',
    `sector` String COMMENT 'Company sector (from tickers)',
    `industry` String COMMENT 'Company industry (from tickers)',
    `mrt_roa` Nullable(Float64) COMMENT 'Return on Assets (TTM)',
    `mrt_roe` Nullable(Float64) COMMENT 'Return on Equity (TTM)',
    `mrt_roic` Nullable(Float64) COMMENT 'Return on Invested Capital (TTM)',
    `mrt_revenue` Nullable(Float64) COMMENT 'Revenue (TTM)',
    `mrt_gp` Nullable(Float64) COMMENT 'Gross Profit (TTM)',
    `mrt_ebit` Nullable(Float64) COMMENT 'EBIT (TTM)',
    `mrt_ebitda` Nullable(Float64) COMMENT 'EBITDA (TTM)',
    `mrt_netinccmn` Nullable(Float64) COMMENT 'Net Income Common (TTM)',
    `mrt_epsdil` Nullable(Float64) COMMENT 'Diluted EPS (TTM)',
    `mrt_fcf` Nullable(Float64) COMMENT 'Free Cash Flow (TTM)',
    `mrt_assetsavg` Nullable(Float64) COMMENT 'Average Assets (TTM context)',
    `mrt_equityavg` Nullable(Float64) COMMENT 'Average Equity (TTM context)',
    `mrt_invcapavg` Nullable(Float64) COMMENT 'Average Invested Capital (TTM context)',
    `mrt_currentratio` Nullable(Float64) COMMENT 'Current Ratio (TTM)',
    `mrt_de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (TTM)',
    `mrt_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (TTM)',
    `mrt_netmargin` Nullable(Float64) COMMENT 'Net Margin (TTM)',
    `mrt_roa_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROA growth (TTM vs TTM)',
    `mrt_roe_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROE growth (TTM vs TTM)',
    `mrt_roic_yoy_growth` Nullable(Float64) COMMENT 'Year over year ROIC growth (TTM vs TTM)',
    `mrt_roa_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROA',
    `mrt_roe_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROE',
    `mrt_roic_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for TTM ROIC',
    `mrt_roa_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROA',
    `mrt_roe_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROE',
    `mrt_roic_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for TTM ROIC',
    `mrt_ncfo` Nullable(Float64) COMMENT 'kind=delivery_projection. Net Cash Flow from Operations (TTM) from mrt.',
    `mrt_capex` Nullable(Float64) COMMENT 'kind=delivery_projection. CapEx (TTM) from mrt; typically negative.',
    `mrt_depamor` Nullable(Float64) COMMENT 'kind=delivery_projection. Depreciation/Amortization (TTM) from mrt.',
    `mrt_fxusd` Nullable(Float64) COMMENT 'kind=delivery_projection. FXUSD from mrt.',
    `mrt_capex_abs` Nullable(Float64) COMMENT 'kind=delivery_projection. abs(capex) from mrt.',
    `mrt_ocf_margin` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: ncfo/revenue.',
    `mrt_fcf_margin` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: fcf/revenue.',
    `mrt_capex_to_ocf` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: capex_abs/ncfo.',
    `mrt_fcf_to_ocf` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: fcf/ncfo.',
    `mrt_capex_to_da` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: capex_abs/abs(depamor).',
    `mrt_fcf_recon_gap` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived: fcf-(ncfo+capex).',
    `mrt_capex_yoy_growth` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived CapEx YoY.',
    `mrt_capex_vs_5y` Nullable(Float64) COMMENT 'kind=delivery_projection. From mrt_derived CapEx vs 5y avg.',
    `mrt_capex_to_ocf_industry_rank` Nullable(Float64) COMMENT 'kind=delivery_projection. Industry rank of capex_to_ocf.',
    `mrt_capex_to_ocf_sector_rank` Nullable(Float64) COMMENT 'kind=delivery_projection. Sector rank of capex_to_ocf.',
    `mrt_cash_posture` Nullable(Int8) COMMENT 'kind=delivery_projection. From mrt_derived cash_posture.',
    `mrq_revenue` Nullable(Float64) COMMENT 'Revenue (Most Recent Quarter)',
    `mrq_gp` Nullable(Float64) COMMENT 'Gross Profit (Most Recent Quarter)',
    `mrq_ebit` Nullable(Float64) COMMENT 'EBIT (Most Recent Quarter)',
    `mrq_ebitda` Nullable(Float64) COMMENT 'EBITDA (Most Recent Quarter)',
    `mrq_netinccmn` Nullable(Float64) COMMENT 'Net Income Common (Most Recent Quarter)',
    `mrq_epsdil` Nullable(Float64) COMMENT 'Diluted EPS (Most Recent Quarter)',
    `mrq_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (MRQ context)',
    `mrq_netmargin` Nullable(Float64) COMMENT 'Net Margin (MRQ context)',
    `mrq_ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (MRQ context)',
    `mrq_currentratio` Nullable(Float64) COMMENT 'Current Ratio (MRQ context)',
    `mrq_de` Nullable(Float64) COMMENT 'Debt to Equity Ratio (MRQ context)',
    `mrq_fcf` Nullable(Float64) COMMENT 'Free Cash Flow (MRQ context)',
    `mrq_grossmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ Gross Margin',
    `mrq_grossmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ Gross Margin',
    `mrq_netmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ Net Margin',
    `mrq_netmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ Net Margin',
    `mrq_ebitdamargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRQ EBITDA Margin',
    `mrq_ebitdamargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRQ EBITDA Margin',
    `mry_revenue` Nullable(Float64) COMMENT 'Revenue (Most Recent Year)',
    `mry_gp` Nullable(Float64) COMMENT 'Gross Profit (Most Recent Year)',
    `mry_ebit` Nullable(Float64) COMMENT 'EBIT (Most Recent Year)',
    `mry_ebitda` Nullable(Float64) COMMENT 'EBITDA (Most Recent Year)',
    `mry_netinccmn` Nullable(Float64) COMMENT 'Net Income Common (Most Recent Year)',
    `mry_epsdil` Nullable(Float64) COMMENT 'Diluted EPS (Most Recent Year)',
    `mry_fcf` Nullable(Float64) COMMENT 'Free Cash Flow (Most Recent Year)',
    `mry_dps` Nullable(Float64) COMMENT 'Dividends Per Share (Most Recent Year)',
    `mry_grossmargin` Nullable(Float64) COMMENT 'Gross Margin (MRY context)',
    `mry_netmargin` Nullable(Float64) COMMENT 'Net Margin (MRY context)',
    `mry_ebitdamargin` Nullable(Float64) COMMENT 'EBITDA Margin (MRY context)',
    `mry_revenue_yoy_growth` Nullable(Float64) COMMENT 'Year over year Revenue growth (MRY vs MRY)',
    `mry_revenue_yoy_growth_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRY Revenue YoY Growth',
    `mry_revenue_yoy_growth_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRY Revenue YoY Growth',
    `mry_netmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRY Net Margin',
    `mry_netmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRY Net Margin',
    `mry_ebitdamargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for MRY EBITDA Margin',
    `mry_ebitdamargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for MRY EBITDA Margin',
    `ary_revenue_yoy_growth_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for ARY Revenue YoY Growth',
    `ary_revenue_yoy_growth_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for ARY Revenue YoY Growth',
    `ary_netmargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for ARY Net Margin',
    `ary_netmargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for ARY Net Margin',
    `ary_ebitdamargin_industry_rank` Nullable(Float64) COMMENT 'Industry percentile rank for ARY EBITDA Margin',
    `ary_ebitdamargin_sector_rank` Nullable(Float64) COMMENT 'Sector percentile rank for ARY EBITDA Margin',
    `art_capex_to_ocf_industry_rank` Nullable(Float64) COMMENT 'kind=delivery_projection. Industry rank of ART capex_to_ocf.',
    `art_capex_to_ocf_sector_rank` Nullable(Float64) COMMENT 'kind=delivery_projection. Sector rank of ART capex_to_ocf.',
    `art_cash_posture_disagree` Nullable(Int8) COMMENT 'kind=delivery_projection. From art_derived: ART vs MRT cash_posture disagree.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: daily_fundamentals_restated
-- kind=delivery_projection layer=L4
-- The fundamentals that can't be made point in time (ADR 0105 rule 5), with the values they
-- had in daily_fundamentals: the MR dimensions (restated by the vendor), the AR industry and
-- sector ranks and art_cash_posture_disagree (per calendar period, by today's labels), and
-- today's TICKERS name, sector and industry. Each is read from its period end, as before.
-- Not point in time: they stay out of the version 3 catalog.
-- Expects ClickHouse params: chunk_start_date, chunk_end_date, force_refresh
--
DROP VIEW IF EXISTS xform_daily_fundamentals_restated;

CREATE VIEW IF NOT EXISTS xform_daily_fundamentals_restated (
    ticker,
    date,
    lastupdated,
    company_name,
    sector,
    industry,
    mrt_roa,
    mrt_roe,
    mrt_roic,
    mrt_revenue,
    mrt_gp,
    mrt_ebit,
    mrt_ebitda,
    mrt_netinccmn,
    mrt_epsdil,
    mrt_fcf,
    mrt_assetsavg,
    mrt_equityavg,
    mrt_invcapavg,
    mrt_currentratio,
    mrt_de,
    mrt_grossmargin,
    mrt_netmargin,
    mrt_roa_yoy_growth,
    mrt_roe_yoy_growth,
    mrt_roic_yoy_growth,
    mrt_roa_industry_rank,
    mrt_roe_industry_rank,
    mrt_roic_industry_rank,
    mrt_roa_sector_rank,
    mrt_roe_sector_rank,
    mrt_roic_sector_rank,
    mrt_ncfo,
    mrt_capex,
    mrt_depamor,
    mrt_fxusd,
    mrt_capex_abs,
    mrt_ocf_margin,
    mrt_fcf_margin,
    mrt_capex_to_ocf,
    mrt_fcf_to_ocf,
    mrt_capex_to_da,
    mrt_fcf_recon_gap,
    mrt_capex_yoy_growth,
    mrt_capex_vs_5y,
    mrt_capex_to_ocf_industry_rank,
    mrt_capex_to_ocf_sector_rank,
    mrt_cash_posture,
    mrq_revenue,
    mrq_gp,
    mrq_ebit,
    mrq_ebitda,
    mrq_netinccmn,
    mrq_epsdil,
    mrq_grossmargin,
    mrq_netmargin,
    mrq_ebitdamargin,
    mrq_currentratio,
    mrq_de,
    mrq_fcf,
    mrq_grossmargin_industry_rank,
    mrq_grossmargin_sector_rank,
    mrq_netmargin_industry_rank,
    mrq_netmargin_sector_rank,
    mrq_ebitdamargin_industry_rank,
    mrq_ebitdamargin_sector_rank,
    mry_revenue,
    mry_gp,
    mry_ebit,
    mry_ebitda,
    mry_netinccmn,
    mry_epsdil,
    mry_fcf,
    mry_dps,
    mry_grossmargin,
    mry_netmargin,
    mry_ebitdamargin,
    mry_revenue_yoy_growth,
    mry_revenue_yoy_growth_industry_rank,
    mry_revenue_yoy_growth_sector_rank,
    mry_netmargin_industry_rank,
    mry_netmargin_sector_rank,
    mry_ebitdamargin_industry_rank,
    mry_ebitdamargin_sector_rank,
    ary_revenue_yoy_growth_industry_rank,
    ary_revenue_yoy_growth_sector_rank,
    ary_netmargin_industry_rank,
    ary_netmargin_sector_rank,
    ary_ebitdamargin_industry_rank,
    ary_ebitdamargin_sector_rank,
    art_capex_to_ocf_industry_rank,
    art_capex_to_ocf_sector_rank,
    art_cash_posture_disagree
)
COMMENT '{"order":26,"target":"daily_fundamentals_restated","sources":["daily_metrics","mrt","mrt_derived","mrq","mrq_derived","mry","mry_derived","ary_derived_restated","art_derived_restated","tickers"],"chunk_size":"1m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["lastupdated"],"mrt":["roa","roe","roic","revenue","gp","ebit","ebitda","netinccmn","epsdil","fcf","assetsavg","equityavg","invcapavg","currentratio","de","grossmargin","netmargin","ncfo","capex","depamor","fxusd","capex_abs","lastupdated"],"mrt_derived":["roa_yoy_growth","roe_yoy_growth","roic_yoy_growth","roa_industry_rank","roe_industry_rank","roic_industry_rank","roa_sector_rank","roe_sector_rank","roic_sector_rank","ocf_margin","fcf_margin","capex_to_ocf","fcf_to_ocf","capex_to_da","fcf_recon_gap","capex_yoy_growth","capex_vs_5y","capex_to_ocf_industry_rank","capex_to_ocf_sector_rank","cash_posture","lastupdated"],"mrq":["revenue","gp","ebit","ebitda","netinccmn","epsdil","grossmargin","netmargin","ebitdamargin","currentratio","de","fcf","lastupdated"],"mrq_derived":["grossmargin_industry_rank","grossmargin_sector_rank","netmargin_industry_rank","netmargin_sector_rank","ebitdamargin_industry_rank","ebitdamargin_sector_rank","lastupdated"],"mry":["revenue","gp","ebit","ebitda","netinccmn","epsdil","fcf","dps","grossmargin","netmargin","ebitdamargin","lastupdated"],"mry_derived":["revenue_yoy_growth","revenue_yoy_growth_industry_rank","revenue_yoy_growth_sector_rank","netmargin_industry_rank","netmargin_sector_rank","ebitdamargin_industry_rank","ebitdamargin_sector_rank","lastupdated"],"ary_derived_restated":["revenue_yoy_growth_industry_rank","revenue_yoy_growth_sector_rank","netmargin_industry_rank","netmargin_sector_rank","ebitdamargin_industry_rank","ebitdamargin_sector_rank","lastupdated"],"art_derived_restated":["capex_to_ocf_industry_rank","capex_to_ocf_sector_rank","cash_posture_disagree","lastupdated"],"tickers":["name","sector","industry","ticker"],"daily_fundamentals_restated":["lastupdated"]}}'
AS
WITH
ticker_freshness_check AS (
    SELECT
        df.ticker,
        count() as target_row_count,
        max(df.lastupdated) as target_last_updated
    FROM daily_fundamentals_restated df FINAL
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
        SELECT ticker, lastupdated FROM mrt FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM mrt_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM mrq FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM mrq_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM mry FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM mry_derived FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM ary_derived_restated FINAL
        WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
        UNION ALL
        SELECT ticker, lastupdated FROM art_derived_restated FINAL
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
    t.name AS company_name,
    t.sector AS sector,
    t.industry AS industry,
    mrt.roa AS mrt_roa,
    mrt.roe AS mrt_roe,
    mrt.roic AS mrt_roic,
    mrt.revenue AS mrt_revenue,
    mrt.gp AS mrt_gp,
    mrt.ebit AS mrt_ebit,
    mrt.ebitda AS mrt_ebitda,
    mrt.netinccmn AS mrt_netinccmn,
    mrt.epsdil AS mrt_epsdil,
    mrt.fcf AS mrt_fcf,
    mrt.assetsavg AS mrt_assetsavg,
    mrt.equityavg AS mrt_equityavg,
    mrt.invcapavg AS mrt_invcapavg,
    mrt.currentratio AS mrt_currentratio,
    mrt.de AS mrt_de,
    mrt.grossmargin AS mrt_grossmargin,
    mrt.netmargin AS mrt_netmargin,
    mrt_derived.roa_yoy_growth AS mrt_roa_yoy_growth,
    mrt_derived.roe_yoy_growth AS mrt_roe_yoy_growth,
    mrt_derived.roic_yoy_growth AS mrt_roic_yoy_growth,
    mrt_derived.roa_industry_rank AS mrt_roa_industry_rank,
    mrt_derived.roe_industry_rank AS mrt_roe_industry_rank,
    mrt_derived.roic_industry_rank AS mrt_roic_industry_rank,
    mrt_derived.roa_sector_rank AS mrt_roa_sector_rank,
    mrt_derived.roe_sector_rank AS mrt_roe_sector_rank,
    mrt_derived.roic_sector_rank AS mrt_roic_sector_rank,
    mrt.ncfo AS mrt_ncfo,
    mrt.capex AS mrt_capex,
    mrt.depamor AS mrt_depamor,
    mrt.fxusd AS mrt_fxusd,
    mrt.capex_abs AS mrt_capex_abs,
    mrt_derived.ocf_margin AS mrt_ocf_margin,
    mrt_derived.fcf_margin AS mrt_fcf_margin,
    mrt_derived.capex_to_ocf AS mrt_capex_to_ocf,
    mrt_derived.fcf_to_ocf AS mrt_fcf_to_ocf,
    mrt_derived.capex_to_da AS mrt_capex_to_da,
    mrt_derived.fcf_recon_gap AS mrt_fcf_recon_gap,
    mrt_derived.capex_yoy_growth AS mrt_capex_yoy_growth,
    mrt_derived.capex_vs_5y AS mrt_capex_vs_5y,
    mrt_derived.capex_to_ocf_industry_rank AS mrt_capex_to_ocf_industry_rank,
    mrt_derived.capex_to_ocf_sector_rank AS mrt_capex_to_ocf_sector_rank,
    mrt_derived.cash_posture AS mrt_cash_posture,
    mrq.revenue AS mrq_revenue,
    mrq.gp AS mrq_gp,
    mrq.ebit AS mrq_ebit,
    mrq.ebitda AS mrq_ebitda,
    mrq.netinccmn AS mrq_netinccmn,
    mrq.epsdil AS mrq_epsdil,
    mrq.grossmargin AS mrq_grossmargin,
    mrq.netmargin AS mrq_netmargin,
    mrq.ebitdamargin AS mrq_ebitdamargin,
    mrq.currentratio AS mrq_currentratio,
    mrq.de AS mrq_de,
    mrq.fcf AS mrq_fcf,
    mrq_derived.grossmargin_industry_rank AS mrq_grossmargin_industry_rank,
    mrq_derived.grossmargin_sector_rank AS mrq_grossmargin_sector_rank,
    mrq_derived.netmargin_industry_rank AS mrq_netmargin_industry_rank,
    mrq_derived.netmargin_sector_rank AS mrq_netmargin_sector_rank,
    mrq_derived.ebitdamargin_industry_rank AS mrq_ebitdamargin_industry_rank,
    mrq_derived.ebitdamargin_sector_rank AS mrq_ebitdamargin_sector_rank,
    mry.revenue AS mry_revenue,
    mry.gp AS mry_gp,
    mry.ebit AS mry_ebit,
    mry.ebitda AS mry_ebitda,
    mry.netinccmn AS mry_netinccmn,
    mry.epsdil AS mry_epsdil,
    mry.fcf AS mry_fcf,
    mry.dps AS mry_dps,
    mry.grossmargin AS mry_grossmargin,
    mry.netmargin AS mry_netmargin,
    mry.ebitdamargin AS mry_ebitdamargin,
    mry_derived.revenue_yoy_growth AS mry_revenue_yoy_growth,
    mry_derived.revenue_yoy_growth_industry_rank AS mry_revenue_yoy_growth_industry_rank,
    mry_derived.revenue_yoy_growth_sector_rank AS mry_revenue_yoy_growth_sector_rank,
    mry_derived.netmargin_industry_rank AS mry_netmargin_industry_rank,
    mry_derived.netmargin_sector_rank AS mry_netmargin_sector_rank,
    mry_derived.ebitdamargin_industry_rank AS mry_ebitdamargin_industry_rank,
    mry_derived.ebitdamargin_sector_rank AS mry_ebitdamargin_sector_rank,
    ary_derived_restated.revenue_yoy_growth_industry_rank AS ary_revenue_yoy_growth_industry_rank,
    ary_derived_restated.revenue_yoy_growth_sector_rank AS ary_revenue_yoy_growth_sector_rank,
    ary_derived_restated.netmargin_industry_rank AS ary_netmargin_industry_rank,
    ary_derived_restated.netmargin_sector_rank AS ary_netmargin_sector_rank,
    ary_derived_restated.ebitdamargin_industry_rank AS ary_ebitdamargin_industry_rank,
    ary_derived_restated.ebitdamargin_sector_rank AS ary_ebitdamargin_sector_rank,
    art_derived_restated.capex_to_ocf_industry_rank AS art_capex_to_ocf_industry_rank,
    art_derived_restated.capex_to_ocf_sector_rank AS art_capex_to_ocf_sector_rank,
    art_derived_restated.cash_posture_disagree AS art_cash_posture_disagree
FROM daily_metrics dm FINAL
INNER JOIN (SELECT * FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds')) AS t ON dm.ticker = t.ticker
INNER JOIN tickers_needing_update tnu ON dm.ticker = tnu.ticker
ASOF LEFT JOIN mrt FINAL ON dm.ticker = mrt.ticker AND dm.date >= mrt.date
ASOF LEFT JOIN mrt_derived FINAL ON dm.ticker = mrt_derived.ticker AND dm.date >= mrt_derived.date
ASOF LEFT JOIN mrq FINAL ON dm.ticker = mrq.ticker AND dm.date >= mrq.date
ASOF LEFT JOIN mrq_derived FINAL ON dm.ticker = mrq_derived.ticker AND dm.date >= mrq_derived.date
ASOF LEFT JOIN mry FINAL ON dm.ticker = mry.ticker AND dm.date >= mry.date
ASOF LEFT JOIN mry_derived FINAL ON dm.ticker = mry_derived.ticker AND dm.date >= mry_derived.date
ASOF LEFT JOIN ary_derived_restated FINAL ON dm.ticker = ary_derived_restated.ticker AND dm.date >= ary_derived_restated.date
ASOF LEFT JOIN art_derived_restated FINAL ON dm.ticker = art_derived_restated.ticker AND dm.date >= art_derived_restated.date
WHERE dm.date >= toDate({chunk_start_date:String}) AND dm.date <= toDate({chunk_end_date:String})
AND tnu.needs_update = 1;
