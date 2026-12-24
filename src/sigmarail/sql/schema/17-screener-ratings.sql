-- ============================================================================
-- Screener Ratings Table Schema (CONSOLIDATED)
-- ============================================================================
-- Purpose: Pre-calculated fundamental ratings, methodology scores, and screen flags
--
-- This consolidated table combines what would have been 3 separate tables:
-- 1. Fundamental ratings (growth, valuation, health, profitability, dividend)
-- 2. Methodology scores (Weinstein, O'Neil, Minervini)
-- 3. Screen flags (fundamental screens, patterns, environment)
--
-- Consolidation Benefits:
-- - ONE table instead of 3 (fewer JOINs in queries)
-- - ONE transform to maintain (66-screener-ratings-3m.sql)
-- - All ratings calculated together (share CTEs, atomic updates)
-- - Follows existing pattern (daily_fundamentals consolidates MRT/MRQ/ARY/ARQ)
--
-- Attribution:
-- - Growth Rating: O'Neil CAN SLIM "E" (Earnings) and "S" (Sales)
-- - Weinstein Score: our own score of the weekly market stage (ADR 0138); the stage is Stan Weinstein's (1988)
-- - O'Neil Score: William O'Neil's CAN SLIM system (1988)
-- - Minervini Score: Mark Minervini's SEPA framework (2013)
-- - High Growth Momentum: SigmaRail near-term / multi-year / margin blend (CAN SLIM / Minervini oriented)
--
-- Dependencies:
-- - daily_fundamentals: as-reported growth and the ART ratings inputs (ADR 0105, 0106 rule 1)
-- - daily: pe, pb, ps of the previous session (ADR 0106 rule 2)
-- - ticker_classification_daily: the industry label as of the session (ADR 0106 rule 3)
-- - technical_ratings: setup_quality_rating, technical_composite
-- - stage_analysis: stage_code, stage_quality (the weekly market stage as of the session, ADR 0138)
-- - industry_group_strength: Industry rankings
-- The market flag is_bull_market is on screener_ratings_daily (ADR 0106 rule 4).
-- - daily_metrics_derived: VCP breakout signals (Minervini)
--
-- Storage: ~100 MB per year (~35 columns × ~8000 tickers × 252 days)
-- ============================================================================

CREATE TABLE IF NOT EXISTS screener_ratings
(
    `ticker` String COMMENT 'Equity ticker symbol',
    `date` Date COMMENT 'Trading session date',
    `growth_rating` Nullable(Float32) COMMENT 'Long-term steady growth rating (0-100) - 3-year EPS/Revenue CAGR, YoY acceleration [O\'Neil CAN SLIM "E" & "S"]',
    `valuation_rating` Nullable(Float32) COMMENT 'Valuation rating (0-100): the average of absolute buckets of DAILY pe, pb and ps from the previous session within seven days (ADR 0106 rule 2); a ratio that is unknown, zero, negative or not finite is left out; unknown when none is usable',
    `health_rating` Nullable(Float32) COMMENT 'Financial health rating (0-100): current ratio of the as-reported trailing year (art_currentratio) times 20, clamped to 0-100; unknown when the ratio is unknown',
    `profitability_rating` Nullable(Float32) COMMENT 'Profitability rating (0-100): return on equity of the as-reported trailing year (art_roe) times 200, clamped to 0-100; unknown when ROE is unknown',
    `dividend_rating` Nullable(Float32) COMMENT 'Dividend quality rating (0-100) - Yield, payout ratio, growth consistency; not computed yet, so NULL',
    `high_growth_momentum_rating` Nullable(Float32) COMMENT 'High-growth momentum (0-100) - SigmaRail blend of ARQ YoY/QoQ growth, 3y CAGR, and TTM margins [CAN SLIM / Minervini oriented]',
    `fundamental_composite` Nullable(Float32) COMMENT 'Average of 5 core ratings (0-100) - growth, valuation, health, profitability, dividend; excludes high_growth_momentum (specialty rating); the uncomputed dividend pillar counts 0; NULL when any other pillar is NULL',
    `weinstein_score` Nullable(Float32) COMMENT 'Stage quality rescaled so that 90 reads 100, on our own scale. Unknown when the weekly market stage is unknown.',
    `oneil_score` Nullable(Float32) COMMENT 'O\'Neil CAN SLIM score (0-100) - Growth + RS rating quality [William O\'Neil 1988]',
    `minervini_score` Nullable(Float32) COMMENT 'Minervini SEPA score (0-100) - (Weinstein + O\'Neil + VCP setup) / 3 [Mark Minervini 2013]',
    `overall_score` Nullable(Float32) COMMENT 'Overall quality score (0-100); NULL if non-finite (NaN/Inf)',
    `classification` Nullable(Enum8('STRONG_BUY' = 1, 'BUY' = 2, 'WATCHLIST' = 3, 'MONITOR' = 4, 'AVOID' = 5)) COMMENT 'Overall classification based on composite scores',
    `screen_eps_yearly` Nullable(Bool) COMMENT 'Passes yearly EPS growth screen (25%+ 3-year) [O\'Neil "A"]',
    `screen_eps_quarterly` Nullable(Bool) COMMENT 'Passes quarterly EPS growth screen (25%+ QoQ) [O\'Neil "C"]',
    `screen_revenue_yearly` Nullable(Bool) COMMENT 'Passes yearly revenue growth screen (25%+ 3-year) [O\'Neil "S"]',
    `screen_revenue_quarterly` Nullable(Bool) COMMENT 'Passes quarterly revenue growth screen (25%+ QoQ)',
    `screen_combo_yearly` Nullable(Bool) COMMENT 'Passes both EPS + Revenue yearly screens [Minervini]',
    `screen_combo_quarterly` Nullable(Bool) COMMENT 'Passes both EPS + Revenue quarterly screens [Minervini]',
    `screens_passed` UInt8 COMMENT 'Count of fundamental screens passed (0-6)',
    `has_vcp_setup` Nullable(Bool) COMMENT 'Has Volatility Contraction Pattern forming [Minervini]',
    `has_vcp_breakout` Nullable(Bool) COMMENT 'Has VCP breakout signal [Minervini]',
    `is_leading_industry` Nullable(Bool) COMMENT 'Industry in top quartile (industry_group_rank >= 75; percent_rank of industry avg RS, higher = stronger). The industry is the ticker\'s label in the latest classification snapshot on or before the session. No genuine snapshot exists before late 2026, so past sessions use, in effect, today\'s industry labels; classification_pit is the guard (ADR 0047 rule 4, 0106 rule 3)',
    `is_stage_2_advancing` Nullable(Bool) COMMENT 'True when the weekly market stage is 2, with either letter. Reads completed weeks only. Unknown when the stage is unknown.',
    `lastupdated` DateTime DEFAULT now() COMMENT 'Timestamp when this record was calculated and inserted',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192
COMMENT 'Consolidated ratings table - fundamental ratings, methodology scores, and screen flags';

-- ============================================================================
-- Usage Examples:
-- ============================================================================

-- Example 1: Find Minervini SEPA candidates
-- SELECT ticker, date, minervini_score, screens_passed, has_vcp_setup
-- FROM screener_ratings_daily
-- WHERE date = today()
--   AND minervini_score >= 7.5
--   AND screens_passed >= 2
--   AND has_vcp_setup = true
--   AND is_bull_market = true
-- ORDER BY minervini_score DESC
-- LIMIT 20;

-- Example 2: Find O'Neil CAN SLIM candidates
-- SELECT ticker, date, oneil_score, growth_rating, classification
-- FROM screener_ratings
-- WHERE date = today()
--   AND oneil_score >= 7.0
--   AND growth_rating >= 8.0
--   AND classification IN ('STRONG_BUY', 'BUY')
-- ORDER BY oneil_score DESC
-- LIMIT 20;

-- Example 3: Find Weinstein Stage 2 candidates
-- SELECT ticker, date, weinstein_score, is_stage_2_advancing, is_leading_industry
-- FROM screener_ratings
-- WHERE date = today()
--   AND weinstein_score >= 7.0
--   AND is_stage_2_advancing = true
-- ORDER BY weinstein_score DESC
-- LIMIT 20;

-- ============================================================================

-- Managed transform view for target: screener_ratings
-- Screener Ratings Transform - Fundamental ratings and methodology scores
-- Rating Scale: 0-100 (IBD-aligned)
--
-- overall_score is Nullable(Float32): non-finite raw values become NULL.
-- Every rating, score and flag is NULL when an input it reads is unavailable (ADR 0003, #508).
--
DROP VIEW IF EXISTS xform_screener_ratings;

CREATE VIEW IF NOT EXISTS xform_screener_ratings (
    ticker,
    date,
    growth_rating,
    valuation_rating,
    health_rating,
    profitability_rating,
    dividend_rating,
    high_growth_momentum_rating,
    fundamental_composite,
    weinstein_score,
    oneil_score,
    minervini_score,
    overall_score,
    classification,
    screen_eps_yearly,
    screen_eps_quarterly,
    screen_revenue_yearly,
    screen_revenue_quarterly,
    screen_combo_yearly,
    screen_combo_quarterly,
    screens_passed,
    has_vcp_setup,
    has_vcp_breakout,
    is_leading_industry,
    is_stage_2_advancing,
    lastupdated
)
COMMENT '{"order":82,"target":"screener_ratings","sources":["daily_fundamentals","stage_analysis","daily_metrics_derived","technical_ratings","daily","ticker_classification_daily","industry_group_strength"],"chunk_size":"3m","grain":"date","lookback":"7d","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_fundamentals":["arq_revenue_growth_yoy","arq_eps_growth_yoy","arq_fcf_growth_yoy","arq_eps_growth_qoq","arq_eps_acceleration_qoq","arq_revenue_growth_qoq","arq_revenue_acceleration_qoq","ary_eps_growth_3y_cagr","ary_revenue_growth_3y_cagr","art_roe","art_currentratio","art_grossmargin","art_netmargin"],"stage_analysis":["stage_code","stage_quality"],"daily_metrics_derived":["vcp_volume_dryup_5d_90d","vcp_proximity_90d","vcp_atr_compression_5d_90d","vcp_consolidation_days_5pct_30d","breakout_signal"],"technical_ratings":["technical_composite"],"daily":["pb","pe","ps"],"ticker_classification_daily":["sicindustry"],"industry_group_strength":["industry_group_rank"]}}'
AS
SELECT
    ticker,
    date,
    growth_rating,
    valuation_rating,
    health_rating,
    profitability_rating,
    dividend_rating,
    high_growth_momentum_rating,
    fundamental_composite,
    weinstein_score,
    oneil_score,
    minervini_score,
    CAST(if(isFinite(_overall_raw), toFloat32(_overall_raw), NULL) AS Nullable(Float32)) AS overall_score,
    classification,
    screen_eps_yearly,
    screen_eps_quarterly,
    screen_revenue_yearly,
    screen_revenue_quarterly,
    screen_combo_yearly,
    screen_combo_quarterly,
    screens_passed,
    has_vcp_setup,
    has_vcp_breakout,
    is_leading_industry,
    is_stage_2_advancing,
    lastupdated
FROM (
    SELECT
        df.ticker AS ticker,
        df.date AS date,

        -- Unavailable inputs (ADR 0003, #508): an input the source has no value for (no row,
        -- NULL, NaN or Inf) is read as NULL, and a rating or score with any unavailable input
        -- is NULL, never 0, so no data is never mistaken for a real zero. least/greatest
        -- skip NULL arguments (ClickHouse >= 24.12), so every clamp checks its input first.
        -- The joins run with join_use_nulls = 0: a missing row of a table whose column is not
        -- Nullable is told by its empty key (`sa.ticker = ''`) or, for DAILY, by a row date
        -- outside the seven days before the session.
        if(isFinite(df.ary_eps_growth_3y_cagr), df.ary_eps_growth_3y_cagr, NULL) AS _eps_cagr,
        if(isFinite(df.ary_revenue_growth_3y_cagr), df.ary_revenue_growth_3y_cagr, NULL) AS _rev_cagr,
        if(isFinite(df.arq_eps_growth_yoy), df.arq_eps_growth_yoy, NULL) AS _eps_yoy,
        if(isFinite(df.arq_revenue_growth_yoy), df.arq_revenue_growth_yoy, NULL) AS _rev_yoy,
        if(isFinite(df.arq_eps_growth_qoq), df.arq_eps_growth_qoq, NULL) AS _eps_qoq,
        if(isFinite(df.arq_revenue_growth_qoq), df.arq_revenue_growth_qoq, NULL) AS _rev_qoq,
        if(isFinite(df.arq_fcf_growth_yoy), df.arq_fcf_growth_yoy, NULL) AS _fcf_yoy,
        if(isFinite(df.art_grossmargin), df.art_grossmargin, NULL) AS _gross_margin,
        if(isFinite(df.art_netmargin), df.art_netmargin, NULL) AS _net_margin,
        if(isFinite(df.art_currentratio), df.art_currentratio, NULL) AS _current_ratio,
        if(isFinite(df.art_roe), df.art_roe, NULL) AS _roe,
        if(sa.ticker = '', NULL, sa.stage_quality) AS _stage_quality,
        if(tr.ticker = '', NULL, tr.technical_composite) AS _technical_composite,

        -- Growth Rating (0-100 scale): long-term steady growth from 3y CAGRs
        if(isNull(_eps_cagr) OR isNull(_rev_cagr), NULL,
            least(100.0, greatest(0.0, (_eps_cagr * 100) + (_rev_cagr * 100)) / 2.0)
        ) AS growth_rating,

        -- Valuation Rating (0-100): cheaper absolute PE/PB/PS → higher score.
        -- Source: DAILY's pe, pb and ps from the ticker's latest row dated before the session
        -- and at most seven days back (ADR 0106 rule 2): a ratio's fundamentals side steps on
        -- the filing date's own row, so that row is known only from the next session.
        -- Transparent CASE buckets; no industry-relative ranks.
        -- Negative/zero/non-finite ratios are excluded from the average; if none
        -- is usable the rating is unavailable (NULL).
        (
            if(dd.date < df.date - 7 OR dd.pe IS NULL OR NOT isFinite(dd.pe) OR dd.pe <= 0, 0.0,
                multiIf(
                    dd.pe < 10, 100.0,
                    dd.pe < 15, 85.0,
                    dd.pe < 20, 70.0,
                    dd.pe < 25, 55.0,
                    dd.pe < 35, 40.0,
                    dd.pe < 50, 25.0,
                    10.0
                )
            ) +
            if(dd.date < df.date - 7 OR dd.pb IS NULL OR NOT isFinite(dd.pb) OR dd.pb <= 0, 0.0,
                multiIf(
                    dd.pb < 1, 100.0,
                    dd.pb < 2, 85.0,
                    dd.pb < 3, 70.0,
                    dd.pb < 5, 55.0,
                    dd.pb < 8, 40.0,
                    dd.pb < 15, 25.0,
                    10.0
                )
            ) +
            if(dd.date < df.date - 7 OR dd.ps IS NULL OR NOT isFinite(dd.ps) OR dd.ps <= 0, 0.0,
                multiIf(
                    dd.ps < 1, 100.0,
                    dd.ps < 2, 85.0,
                    dd.ps < 4, 70.0,
                    dd.ps < 6, 55.0,
                    dd.ps < 10, 40.0,
                    dd.ps < 15, 25.0,
                    10.0
                )
            )
        ) / nullIf(
            if(dd.date < df.date - 7 OR dd.pe IS NULL OR NOT isFinite(dd.pe) OR dd.pe <= 0, 0, 1) +
            if(dd.date < df.date - 7 OR dd.pb IS NULL OR NOT isFinite(dd.pb) OR dd.pb <= 0, 0, 1) +
            if(dd.date < df.date - 7 OR dd.ps IS NULL OR NOT isFinite(dd.ps) OR dd.ps <= 0, 0, 1),
            0
        ) AS valuation_rating,

        if(isNull(_current_ratio), NULL, least(100.0, greatest(0.0, _current_ratio * 20))) AS health_rating,
        -- Clamped at 0 as well: a negative ROE is the bottom of the 0-100 scale, not below it.
        if(isNull(_roe), NULL, least(100.0, greatest(0.0, _roe * 200))) AS profitability_rating,
        -- Not computed yet: unavailable, not 0.
        CAST(NULL AS Nullable(Float64)) AS dividend_rating,

        -- High Growth Momentum (0-100): SigmaRail near-term / multi-year / margin blend.
        --   ~40% near-term: ARQ YoY EPS+Rev (primary), QoQ secondary, FCF YoY +
        --                   acceleration flags
        --   ~30% multi-year: ARY 3y EPS+Rev CAGR
        --   ~30% margins: TTM gross/net (fractions → 0-100; net scaled ×200 so ~50%→100)
        -- Each part is NULL when any of its inputs is, and so is the blend.
        (
            0.70 * (
                if(isNull(_eps_yoy), NULL, least(100.0, greatest(0.0, _eps_yoy * 100))) +
                if(isNull(_rev_yoy), NULL, least(100.0, greatest(0.0, _rev_yoy * 100)))
            ) / 2.0 +
            0.20 * (
                if(isNull(_eps_qoq), NULL, least(100.0, greatest(0.0, _eps_qoq * 100))) +
                if(isNull(_rev_qoq), NULL, least(100.0, greatest(0.0, _rev_qoq * 100)))
            ) / 2.0 +
            0.10 * if(isNull(_fcf_yoy), NULL, least(100.0, greatest(0.0, _fcf_yoy * 100)))
        ) + (df.arq_eps_acceleration_qoq + df.arq_revenue_acceleration_qoq) * 5.0 AS _hgm_near,
        (
            if(isNull(_eps_cagr), NULL, least(100.0, greatest(0.0, _eps_cagr * 100))) +
            if(isNull(_rev_cagr), NULL, least(100.0, greatest(0.0, _rev_cagr * 100)))
        ) / 2.0 AS _hgm_multi,
        (
            if(isNull(_gross_margin), NULL, least(100.0, greatest(0.0, _gross_margin * 100))) +
            if(isNull(_net_margin), NULL, least(100.0, greatest(0.0, _net_margin * 200)))
        ) / 2.0 AS _hgm_margin,
        if(isNull(_hgm_near) OR isNull(_hgm_multi) OR isNull(_hgm_margin), NULL,
            least(100.0, greatest(0.0,
                0.40 * least(100.0, greatest(0.0, _hgm_near)) +
                0.30 * least(100.0, greatest(0.0, _hgm_multi)) +
                0.30 * least(100.0, greatest(0.0, _hgm_margin))
            ))
        ) AS high_growth_momentum_rating,

        -- Fundamental composite: average of 5 core pillars (excludes HGM specialty). The
        -- dividend pillar is not computed and has always counted 0 here; it still does, so the
        -- composite keeps its values. It is NULL when any computed pillar is unavailable.
        (
            growth_rating +
            valuation_rating +
            health_rating +
            profitability_rating +
            0.0
        ) / 5.0 AS fundamental_composite,

        if(isNull(_stage_quality), NULL, least(100.0, _stage_quality * 100.0 / 90.0)) AS weinstein_score,
        if(isNull(_eps_cagr), NULL, least(100.0, greatest(0.0, _eps_cagr * 100))) AS oneil_score,

        -- A breakout decides the component on its own; otherwise both inputs must be known.
        multiIf(
            dmd.breakout_signal = 1, 100.0,
            dmd.breakout_signal IS NULL OR dmd.vcp_consolidation_days_5pct_30d IS NULL, NULL,
            dmd.vcp_consolidation_days_5pct_30d >= 10, 75.0,
            dmd.vcp_consolidation_days_5pct_30d >= 5, 50.0,
            0.0
        ) AS _vcp_component,
        if(isNull(weinstein_score) OR isNull(oneil_score) OR isNull(_vcp_component), NULL,
            least(100.0, greatest(0.0, (weinstein_score + oneil_score + _vcp_component) / 3.0))
        ) AS minervini_score,

        if(isNull(_technical_composite) OR isNull(fundamental_composite), NULL,
            least(100.0, greatest(0.0, (_technical_composite * 0.6) + (fundamental_composite * 0.4)))
        ) AS _overall_raw,

        if(isFinite(_overall_raw),
            multiIf(
                _overall_raw >= 80, 'STRONG_BUY',
                _overall_raw >= 65, 'BUY',
                _overall_raw >= 50, 'WATCHLIST',
                _overall_raw >= 35, 'MONITOR',
                'AVOID'
            ),
            NULL
        ) AS classification,

        -- Screen flags: unknown (NULL) when an input is unavailable; AND is three-valued.
        (_eps_cagr >= 0.25) AS screen_eps_yearly,
        (_eps_qoq >= 0.25) AS screen_eps_quarterly,
        (_rev_cagr >= 0.25) AS screen_revenue_yearly,
        (_rev_qoq >= 0.25) AS screen_revenue_quarterly,
        (_eps_cagr >= 0.25 AND _rev_cagr >= 0.25) AS screen_combo_yearly,
        -- Reads revenue twice, as it always has; the EPS leg is a separate defect, not #508's.
        (_rev_qoq >= 0.25 AND _rev_qoq >= 0.25) AS screen_combo_quarterly,

        -- Count of screens known to pass; an unknown screen is not counted.
        CAST(
            ifNull(screen_eps_yearly, false) +
            ifNull(screen_eps_quarterly, false) +
            ifNull(screen_revenue_yearly, false) +
            ifNull(screen_revenue_quarterly, false) +
            ifNull(screen_combo_yearly, false) +
            ifNull(screen_combo_quarterly, false)
        AS UInt8) AS screens_passed,

        (
            dmd.vcp_atr_compression_5d_90d <= 0.40
            AND dmd.vcp_volume_dryup_5d_90d <= 0.70
            AND dmd.vcp_proximity_90d >= 0.90
        ) AS has_vcp_setup,
        (dmd.breakout_signal = 1) AS has_vcp_breakout,
        -- industry_group_rank = percent_rank of industry avg RS **across industries** (0-100,
        -- higher = stronger). The cut below is the top quartile OF INDUSTRY GROUPS, which is what
        -- "leading industry group" means: measured 2026-09-23 there were 298 industries with ranks
        -- evenly spread (p25 = 25, p50 = 50, p75 = 75) and 25.2% of industries passed >= 75.
        -- Because industry sizes differ this is NOT a quartile of tickers — it passes ~63% of the
        -- ticker-weighted universe (ticker-weighted p75 was 80.1 that day). For a ticker-level
        -- quartile, cut at the ticker-weighted p75 computed per date instead of the literal 75.
        -- Missing rank => unknown (NULL); a rule fires only on true, so it still fails closed.
        (igs.industry_group_rank >= 75) AS is_leading_industry,
        (left(sa.stage_code, 1) = '2') AS is_stage_2_advancing,

        now() AS lastupdated

    FROM daily_fundamentals df FINAL
    LEFT JOIN stage_analysis sa FINAL ON df.ticker = sa.ticker AND df.date = sa.date
    LEFT JOIN daily_metrics_derived dmd FINAL ON df.ticker = dmd.ticker AND df.date = dmd.date
    LEFT JOIN technical_ratings tr FINAL ON df.ticker = tr.ticker AND df.date = tr.date
    -- No row in the seven days before the session: the three ratios are unknown (0003).
    ASOF LEFT JOIN (
        SELECT ticker, date, pe, pb, ps FROM daily FINAL
        WHERE date >= toDate({chunk_start_date:String}) - 7 AND date < toDate({chunk_end_date:String})
    ) AS dd ON df.ticker = dd.ticker AND df.date > dd.date
    -- The industry label as of the session: the latest snapshot on or before it (ADR 0047
    -- rule 2, 0106 rule 3). Before late 2026 that is a seed row carrying today's label, with
    -- classification_pit false on the screener rows.
    ASOF LEFT JOIN (
        SELECT ticker, date, sicindustry FROM ticker_classification_daily FINAL
        WHERE date <= toDate({chunk_end_date:String})
          AND ticker IN (
              SELECT ticker FROM daily_fundamentals FINAL
              WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
          )
    ) AS c ON df.ticker = c.ticker AND df.date >= c.date
    LEFT JOIN industry_group_strength igs FINAL
        ON df.date = igs.date AND c.sicindustry = igs.industry
    WHERE df.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
) AS _sr_inner;
