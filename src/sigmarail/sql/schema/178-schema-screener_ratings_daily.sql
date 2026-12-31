-- =============================================================================
-- TABLE: screener_ratings_daily
-- kind=delivery_projection layer=L7
-- =============================================================================
-- Sparse OK. Columns match 91-schema-daily-screener ratings block.
-- Populated by: sql/transform/metrics/122-screener-ratings-daily.sql
-- entities.yaml: skipped for M2 (Episode A2).
-- =============================================================================

CREATE TABLE IF NOT EXISTS screener_ratings_daily
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `date` Date COMMENT 'Trading date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'ReplacingMergeTree version column',
    `technical_rating` Nullable(Float32) COMMENT 'From technical_ratings',
    `setup_quality_rating` Nullable(Float32) COMMENT 'From technical_ratings',
    `technical_composite` Nullable(Float32) COMMENT 'From technical_ratings',
    `growth_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `valuation_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `health_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `profitability_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `dividend_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `high_growth_momentum_rating` Nullable(Float32) COMMENT 'From screener_ratings',
    `fundamental_composite` Nullable(Float32) COMMENT 'From screener_ratings',
    `weinstein_score` Nullable(Float32) COMMENT 'From screener_ratings',
    `oneil_score` Nullable(Float32) COMMENT 'From screener_ratings',
    `minervini_score` Nullable(Float32) COMMENT 'From screener_ratings',
    `overall_score` Nullable(Float32) COMMENT 'From screener_ratings',
    `classification` Nullable(Enum8('STRONG_BUY' = 1, 'BUY' = 2, 'WATCHLIST' = 3, 'MONITOR' = 4, 'AVOID' = 5)) COMMENT 'From screener_ratings',
    `screen_eps_yearly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screen_eps_quarterly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screen_revenue_yearly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screen_revenue_quarterly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screen_combo_yearly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screen_combo_quarterly` Nullable(Bool) COMMENT 'From screener_ratings',
    `screens_passed` UInt8 COMMENT 'From screener_ratings',
    `has_vcp_setup` Nullable(Bool) COMMENT 'From screener_ratings',
    `has_vcp_breakout` Nullable(Bool) COMMENT 'From screener_ratings',
    `is_bull_market` Nullable(Bool) COMMENT 'Market in bull regime: weekly_allocation_fraction >= 0.50 in market_regime_signals_daily for the session; unknown without a row (ADR 0106 rule 4)',
    `is_leading_industry` Nullable(Bool) COMMENT 'From screener_ratings: industry_group_rank >= 75 for the ticker\'s industry label in the latest classification snapshot on or before the session. Past sessions use, in effect, today\'s industry labels; classification_pit is the guard (ADR 0047 rule 4, 0106 rule 3)',
    `is_stage_2_advancing` Nullable(Bool) COMMENT 'From screener_ratings',
    `accumulation_distribution_rating` Nullable(UInt8) COMMENT 'From accumulation_distribution_rating',
    `volume_score` Nullable(Float32) COMMENT 'ADR volume_score',
    `pocket_pivot_score` Nullable(Float32) COMMENT 'ADR pocket_pivot_score',
    `volume_ratio_score` Nullable(Float32) COMMENT 'ADR volume_ratio_score',
    `obv_score` Nullable(Float32) COMMENT 'ADR obv_score',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (permaticker, date)
SETTINGS index_granularity = 8192
COMMENT 'L7 delivery_projection: ratings slice for daily_screener_v2 (Episode A2 M2)';

-- Managed transform view for target: screener_ratings_daily
-- =============================================================================
-- TRANSFORM: Populate screener_ratings_daily (L7 delivery_projection)
-- =============================================================================
-- Sparse: inserts only when screener_ratings has rows in the chunk.
-- Empty source → 0-row insert (valid).
-- A ticker-date with no technical_ratings or accumulation_distribution_rating row gets NULL
-- for those columns, not 0 (ADR 0003, #508). The joins run with join_use_nulls = 0, so the
-- missing row is told by its empty key.
--
-- =============================================================================
DROP VIEW IF EXISTS xform_screener_ratings_daily;

CREATE VIEW IF NOT EXISTS xform_screener_ratings_daily (
    `permaticker`,
    `ticker`,
    `date`,
    `lastupdated`,
    `technical_rating`,
    `setup_quality_rating`,
    `technical_composite`,
    `growth_rating`,
    `valuation_rating`,
    `health_rating`,
    `profitability_rating`,
    `dividend_rating`,
    `high_growth_momentum_rating`,
    `fundamental_composite`,
    `weinstein_score`,
    `oneil_score`,
    `minervini_score`,
    `overall_score`,
    `classification`,
    `screen_eps_yearly`,
    `screen_eps_quarterly`,
    `screen_revenue_yearly`,
    `screen_revenue_quarterly`,
    `screen_combo_yearly`,
    `screen_combo_quarterly`,
    `screens_passed`,
    `has_vcp_setup`,
    `has_vcp_breakout`,
    `is_bull_market`,
    `is_leading_industry`,
    `is_stage_2_advancing`,
    `accumulation_distribution_rating`,
    `volume_score`,
    `pocket_pivot_score`,
    `volume_ratio_score`,
    `obv_score`
)
COMMENT '{"order":122,"target":"screener_ratings_daily","sources":["screener_ratings","technical_ratings","accumulation_distribution_rating","market_regime_signals_daily","admitted_tickers"],"chunk_size":"1w","grain":"date","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"screener_ratings":["growth_rating","valuation_rating","health_rating","profitability_rating","dividend_rating","high_growth_momentum_rating","fundamental_composite","weinstein_score","oneil_score","minervini_score","overall_score","classification","screen_eps_yearly","screen_eps_quarterly","screen_revenue_yearly","screen_revenue_quarterly","screen_combo_yearly","screen_combo_quarterly","screens_passed","has_vcp_setup","has_vcp_breakout","is_leading_industry","is_stage_2_advancing"],"technical_ratings":["technical_rating","setup_quality_rating","technical_composite"],"accumulation_distribution_rating":["volume_score","pocket_pivot_score","volume_ratio_score","obv_score","accumulation_distribution_rating"],"market_regime_signals_daily":["weekly_allocation_fraction"],"admitted_tickers":["permaticker","ticker"]}}'
AS
SELECT
    t.permaticker AS permaticker,
    sr.ticker AS ticker,
    sr.date AS date,
    now() AS lastupdated,
    if(tr.ticker = '', NULL, tr.technical_rating) AS technical_rating,
    if(tr.ticker = '', NULL, tr.setup_quality_rating) AS setup_quality_rating,
    if(tr.ticker = '', NULL, tr.technical_composite) AS technical_composite,
    sr.growth_rating,
    sr.valuation_rating,
    sr.health_rating,
    sr.profitability_rating,
    sr.dividend_rating,
    sr.high_growth_momentum_rating,
    sr.fundamental_composite,
    sr.weinstein_score,
    sr.oneil_score,
    sr.minervini_score,
    sr.overall_score,
    sr.classification,
    sr.screen_eps_yearly,
    sr.screen_eps_quarterly,
    sr.screen_revenue_yearly,
    sr.screen_revenue_quarterly,
    sr.screen_combo_yearly,
    sr.screen_combo_quarterly,
    sr.screens_passed,
    sr.has_vcp_setup,
    sr.has_vcp_breakout,
    -- One value per session, as transform 82 computed it before ADR 0106 rule 4.
    if(mrs.date = toDate(0), NULL, mrs.weekly_allocation_fraction >= 0.50) AS is_bull_market,
    sr.is_leading_industry,
    sr.is_stage_2_advancing,
    if(adr.ticker = '', NULL, adr.accumulation_distribution_rating) AS accumulation_distribution_rating,
    if(adr.ticker = '', NULL, adr.volume_score) AS volume_score,
    if(adr.ticker = '', NULL, adr.pocket_pivot_score) AS pocket_pivot_score,
    if(adr.ticker = '', NULL, adr.volume_ratio_score) AS volume_ratio_score,
    if(adr.ticker = '', NULL, adr.obv_score) AS obv_score
FROM screener_ratings AS sr FINAL
LEFT JOIN technical_ratings AS tr FINAL
    ON sr.ticker = tr.ticker AND sr.date = tr.date
   AND tr.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
LEFT JOIN accumulation_distribution_rating AS adr FINAL
    ON sr.ticker = adr.ticker AND sr.date = adr.date
   AND adr.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
LEFT JOIN market_regime_signals_daily AS mrs FINAL
    ON sr.date = mrs.date
   AND mrs.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
INNER JOIN admitted_tickers AS t ON sr.ticker = t.ticker
WHERE sr.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String};
