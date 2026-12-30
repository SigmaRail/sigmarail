-- =============================================================================
-- TABLE: screener_core_daily
-- kind=delivery_projection layer=L7
-- =============================================================================
--
-- PURPOSE: The part of the daily price screener that decides which rows exist: labels, market
--          value, traded close, returns and ratios of closes, stage and ranks (#1682). A corrected
--          price or a changed label or rank rewrites it. A split does too, until those ratios are
--          calculated exactly. A dividend doesn't. From daily_metrics it reads only which ticker
--          and date rows exist.
--          Every column has the name, type and value it has in screener_price_tech_daily.
-- ENGINE: ReplacingMergeTree(lastupdated, is_deleted), one partition a year. A stock's rows are
--          replaced by inserts: the new rows, then a marker for each key that no longer exists
--          (sigmarail.replace_rows). Read it with FINAL, which leaves out the marked keys.
-- KEY: (permaticker, date), so a renamed stock's rows are replaced under the key they had. Two
--          tickers of one permaticker on one date are refused before a write (sigmarail.stock_key).
--          For one ticker, look its permaticker up first: a condition on ticker reads every row.
-- Populated by: the transform view below. It is on hold: no populate writes the table until the
--          price screener reads it. `python -m sigmarail.component_fill` fills it.
-- =============================================================================

CREATE TABLE IF NOT EXISTS screener_core_daily
(
    `permaticker` String COMMENT 'The vendor''s identifier for the security (tickers.permaticker). It stays the same when the ticker changes.',
    `ticker` String COMMENT 'The security''s current ticker, on every date',
    `date` Date COMMENT 'Trading date',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'ReplacingMergeTree version column',
    `company_name` String COMMENT 'Company name (from tickers)',
    `sector` String COMMENT 'Sector (Sharadar tickers.sector) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `industry` String COMMENT 'Industry (Sharadar tickers.industry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `exchange` LowCardinality(String) COMMENT 'Primary exchange (Sharadar tickers.exchange) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `currency` String COMMENT 'Trading currency (from tickers)',
    `category` LowCardinality(String) COMMENT 'Security category (Sharadar tickers.category) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `security_type` LowCardinality(String) DEFAULT 'unknown' COMMENT 'Instrument type from the security-type mapping table (ADR 0016 mapping v2, ADR 0135): the point-in-time category''s type (ADR 0047) when the mapping admits it, the ticker list''s current type when it does not, and unknown when the row has no dated classification: common_stock, adr, etf, etn, cef, index, unit, other (MF only), unknown',
    `marketcap` Nullable(Float64) COMMENT 'Market capitalization in USD millions (Sharadar DAILY marketcap); NULL where DAILY has no row',
    `famaindustry` String COMMENT 'Fama-French industry (Sharadar tickers.famaindustry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `sicsector` String COMMENT 'SIC sector (Sharadar tickers.sicsector) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none',
    `sicindustry` String COMMENT 'SIC industry (Sharadar tickers.sicindustry) as of the data date: the latest ticker_classification_daily snapshot on or before it (ADR 0047); empty when there is none; the key joining industry_group_strength',
    `classification_pit` Bool DEFAULT false COMMENT 'True when the classification snapshot this row read was observed within one session of its date: observed_on on or after the snapshot date and no later than the next weekday (ADR 0047 rule 4). False for a seed, a backfill, a rewritten row or no snapshot. Never unknown.',
    `sma10d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma20d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma50d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma150d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma200d_trend` Nullable(Float64) COMMENT 'From daily_metrics_derived.sma200d_trend',
    `sma50d_slope_20d` Nullable(Float64) COMMENT 'From daily_metrics_derived.sma50d_slope_20d',
    `sma200d_slope_20d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_5d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_10d` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_1m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_3m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_6m` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `perf_1y` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma50` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma150` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma200` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `price_vs_sma20` Nullable(Float64) COMMENT 'From daily_metrics_derived',
    `sma200d_rising_30d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma200d_rising_150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma20d_crossover_up` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma20d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma50d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `price_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma50d_above_sma150d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma50d_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `sma150d_above_sma200d` Nullable(UInt8) COMMENT 'From daily_metrics_derived',
    `stage_code` Nullable(String) COMMENT 'Weekly market stage with its letter, 1A to 4B, from the 30-week average, its 8-week change and the side of it the close is on. Reads completed weeks only. Unknown when the average or that change is unknown.',
    `stage_duration` Nullable(UInt32) COMMENT 'Completed weeks in the current stage, across a change of letter. Unknown when the stage is unknown or its start is not in the history.',
    `rs_rating` Nullable(Float64) COMMENT 'From relative_strength.rs_rating',
    `rs_rating_1m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_1m (1-month horizon RS rating, shared universe)',
    `rs_rating_3m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_3m (3-month horizon RS rating, shared universe)',
    `rs_rating_6m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_6m (6-month horizon RS rating, shared universe)',
    `rs_rating_12m` Nullable(Float64) COMMENT 'From relative_strength.rs_rating_12m (12-month horizon RS rating, shared universe)',
    `sma10d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma21d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma50d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `sma200d_rs_rating` Nullable(Float64) COMMENT 'From relative_strength',
    `avg_rs_rating` Nullable(Float64) COMMENT 'From industry_group_strength',
    `industry_group_rank` Nullable(Float64) COMMENT 'From industry_group_strength, for the ticker\'s industry label in the latest classification snapshot on or before the session. Past sessions use, in effect, today\'s industry labels; classification_pit is the guard (ADR 0047 rule 4, 0106 rule 3)',
    `closeunadj` Nullable(Float64) COMMENT 'Close - unadjusted, as traded (Sharadar SEP/SFP closeunadj via daily_prices)',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate',
    `is_deleted` UInt8 DEFAULT 0 COMMENT '1 for a marker: the permaticker and date no longer have a row. A read with FINAL leaves markers out'
)
ENGINE = ReplacingMergeTree(lastupdated, is_deleted)
PARTITION BY toYear(date)
ORDER BY (permaticker, date)
SETTINGS index_granularity = 8192
COMMENT 'L7 delivery_projection: labels, market value, returns, stage and ranks of the daily price screener, one row per permaticker and date';

-- Managed transform view for target: screener_core_daily
DROP VIEW IF EXISTS xform_screener_core_daily;

CREATE VIEW IF NOT EXISTS xform_screener_core_daily (
    `permaticker`,
    `ticker`,
    `date`,
    `lastupdated`,
    `company_name`,
    `sector`,
    `industry`,
    `exchange`,
    `currency`,
    `category`,
    `security_type`,
    `marketcap`,
    `famaindustry`,
    `sicsector`,
    `sicindustry`,
    `classification_pit`,
    `sma10d_trend`,
    `sma20d_trend`,
    `sma50d_trend`,
    `sma150d_trend`,
    `sma200d_trend`,
    `sma50d_slope_20d`,
    `sma200d_slope_20d`,
    `perf_5d`,
    `perf_10d`,
    `perf_1m`,
    `perf_3m`,
    `perf_6m`,
    `perf_1y`,
    `price_vs_sma50`,
    `price_vs_sma150`,
    `price_vs_sma200`,
    `price_vs_sma20`,
    `sma200d_rising_30d`,
    `sma200d_rising_150d`,
    `sma20d_crossover_up`,
    `price_above_sma20d`,
    `price_above_sma50d`,
    `price_above_sma150d`,
    `price_above_sma200d`,
    `sma50d_above_sma150d`,
    `sma50d_above_sma200d`,
    `sma150d_above_sma200d`,
    `stage_code`,
    `stage_duration`,
    `rs_rating`,
    `rs_rating_1m`,
    `rs_rating_3m`,
    `rs_rating_6m`,
    `rs_rating_12m`,
    `sma10d_rs_rating`,
    `sma21d_rs_rating`,
    `sma50d_rs_rating`,
    `sma200d_rs_rating`,
    `avg_rs_rating`,
    `industry_group_rank`,
    `closeunadj`
)
COMMENT '{"order":126,"target":"screener_core_daily","sources":["daily_metrics","daily_metrics_derived","daily_prices","daily","tickers","security_type_map","actions","ticker_classification_daily","relative_strength","industry_group_strength","stage_analysis"],"chunk_size":"1w","grain":"ticker","scoped_chunk_size":"12m","lookback":"all","lookahead_sessions":0,"benchmarks":[],"on_hold":true,"reads":{"daily_metrics":[],"daily_metrics_derived":["sma10d_trend","sma20d_trend","sma50d_trend","sma150d_trend","sma200d_trend","sma50d_slope_20d","sma200d_slope_20d","perf_5d","perf_10d","perf_1m","perf_3m","perf_6m","perf_1y","price_vs_sma50","price_vs_sma150","price_vs_sma200","price_vs_sma20","sma200d_rising_30d","sma200d_rising_150d","sma20d_crossover_up","price_above_sma20d","price_above_sma50d","price_above_sma150d","price_above_sma200d","sma50d_above_sma150d","sma50d_above_sma200d","sma150d_above_sma200d"],"daily_prices":["closeunadj"],"daily":["marketcap"],"tickers":["permaticker","ticker","name","currency","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[],"ticker_classification_daily":["sector","industry","famaindustry","sicsector","sicindustry","exchange","category","observed_on","lastupdated"],"relative_strength":["rs_rating","rs_rating_12m","rs_rating_6m","rs_rating_3m","rs_rating_1m","sma10d_rs_rating","sma21d_rs_rating","sma50d_rs_rating","sma200d_rs_rating"],"industry_group_strength":["avg_rs_rating","industry_group_rank"],"stage_analysis":["stage_code","stage_duration"]}}'
AS
SELECT
    t.permaticker AS permaticker,
    dm.ticker AS ticker,
    dm.date AS date,
    now() AS lastupdated,
    coalesce(t.name, '') AS company_name,
    c.sector AS sector,
    c.industry AS industry,
    c.exchange AS exchange,
    coalesce(t.currency, '') AS currency,
    c.category AS category,
    multiIf(
        c.category = '', 'unknown',
        stc.admitted = 1, stc.security_type,
        t.security_type
    ) AS security_type,
    -- Unmatched LEFT JOIN rows carry the key default (''), not NULL.
    if(dly.ticker = '', NULL, dly.marketcap) AS marketcap,
    c.famaindustry AS famaindustry,
    c.sicsector AS sicsector,
    c.sicindustry AS sicindustry,
    -- ADR 0047 rule 4. An unmatched ASOF row carries the key default (ticker '').
    -- A seed is never point-in-time, though its date and its observed_on can both be 1970-01-01.
    c.ticker != ''
        AND c.date > toDate('1970-01-01')
        AND c.observed_on >= c.date
        AND c.observed_on <= addDays(c.date, multiIf(toDayOfWeek(c.date) = 5, 3, toDayOfWeek(c.date) = 6, 2, 1))
        AS classification_pit,
    dmd.sma10d_trend,
    dmd.sma20d_trend,
    dmd.sma50d_trend,
    dmd.sma150d_trend,
    dmd.sma200d_trend AS `sma200d_trend`,
    dmd.sma50d_slope_20d AS `sma50d_slope_20d`,
    dmd.sma200d_slope_20d,
    dmd.perf_5d,
    dmd.perf_10d,
    dmd.perf_1m,
    dmd.perf_3m,
    dmd.perf_6m,
    dmd.perf_1y,
    dmd.price_vs_sma50,
    dmd.price_vs_sma150,
    dmd.price_vs_sma200,
    dmd.price_vs_sma20,
    dmd.sma200d_rising_30d AS `sma200d_rising_30d`,
    dmd.sma200d_rising_150d AS `sma200d_rising_150d`,
    dmd.sma20d_crossover_up AS `sma20d_crossover_up`,
    dmd.price_above_sma20d AS `price_above_sma20d`,
    dmd.price_above_sma50d AS `price_above_sma50d`,
    dmd.price_above_sma150d AS `price_above_sma150d`,
    dmd.price_above_sma200d AS `price_above_sma200d`,
    dmd.sma50d_above_sma150d AS `sma50d_above_sma150d`,
    dmd.sma50d_above_sma200d AS `sma50d_above_sma200d`,
    dmd.sma150d_above_sma200d AS `sma150d_above_sma200d`,
    sta.stage_code AS `stage_code`,
    sta.stage_duration AS `stage_duration`,
    rs.rs_rating,
    rs.rs_rating_1m,
    rs.rs_rating_3m,
    rs.rs_rating_6m,
    rs.rs_rating_12m,
    rs.sma10d_rs_rating,
    rs.sma21d_rs_rating,
    rs.sma50d_rs_rating,
    rs.sma200d_rs_rating,
    igs.avg_rs_rating,
    igs.industry_group_rank,
    dp.closeunadj
FROM daily_metrics AS dm FINAL
LEFT JOIN daily_metrics_derived AS dmd FINAL
    ON dm.ticker = dmd.ticker AND dm.date = dmd.date
   AND dmd.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dmd.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN daily_prices AS dp FINAL
    ON dm.ticker = dp.ticker AND dm.date = dp.date
   AND dp.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dp.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN daily AS dly FINAL
    ON dm.ticker = dly.ticker AND dm.date = dly.date
   AND dly.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND dly.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
INNER JOIN admitted_tickers AS t
    ON dm.ticker = t.ticker
-- ADR 0047: classification as Sharadar listed it on the data date, the latest snapshot
-- on or before it. A ticker with none reads empty labels and classification_pit false.
-- The right side is the chunk's snapshots plus each ticker's latest one before the
-- chunk, which is all an ASOF lookup in the chunk can pick; it keeps the join small.
-- UNION ALL matches columns by position; the second part's names differ from the
-- source columns so no alias shadows a column it reads.
ASOF LEFT JOIN (
    SELECT ticker, date, sector, industry, exchange, category, famaindustry, sicsector, sicindustry, observed_on
    FROM ticker_classification_daily FINAL
    WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    UNION ALL
    SELECT
        ticker,
        max(date) AS last_date,
        argMax(sector, (date, lastupdated)) AS last_sector,
        argMax(industry, (date, lastupdated)) AS last_industry,
        argMax(exchange, (date, lastupdated)) AS last_exchange,
        argMax(category, (date, lastupdated)) AS last_category,
        argMax(famaindustry, (date, lastupdated)) AS last_famaindustry,
        argMax(sicsector, (date, lastupdated)) AS last_sicsector,
        argMax(sicindustry, (date, lastupdated)) AS last_sicindustry,
        argMax(observed_on, (date, lastupdated)) AS last_observed_on
    FROM ticker_classification_daily
    WHERE date < toDate({chunk_start_date:String})
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    GROUP BY ticker
) AS c
    ON c.ticker = dm.ticker AND dm.date >= c.date
LEFT JOIN (
    -- ADR 0135 rule 2: the newest mapping version's category rows. A point-in-time
    -- category the mapping does not admit takes the ticker list's current type. A row with
    -- no dated category reads 'unknown' (rule 6), whatever the ticker list says today.
    SELECT value AS category, security_type, admitted
    FROM security_type_map FINAL
    WHERE match_on = 'category'
      AND mapping_version = (SELECT max(mapping_version) FROM security_type_map)
) AS stc
    ON c.category = stc.category
LEFT JOIN relative_strength AS rs FINAL
    ON dm.ticker = rs.ticker AND dm.date = rs.date
   AND rs.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND rs.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
LEFT JOIN industry_group_strength AS igs FINAL
    ON dm.date = igs.date AND c.sicindustry = igs.industry
   AND igs.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
-- The weekly market stage as stage_analysis reads it on the session (ADR 0138 rule 7).
LEFT JOIN stage_analysis AS sta FINAL
    ON dm.ticker = sta.ticker AND dm.date = sta.date
   AND sta.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
   AND sta.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
WHERE dm.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
  AND dm.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}));
