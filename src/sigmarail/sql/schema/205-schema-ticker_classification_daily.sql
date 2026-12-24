-- Point-in-time ticker classification (SigmaRail core, ADR 0047).
-- `tickers` is current-state (ORDER BY permaticker; FINAL = today's attributes),
-- so joining it stamps today's labels onto all history. This table snapshots the
-- Sharadar classification labels per (ticker, date) so consumers can ASOF-join for
-- the last-known label at any historical date. A snapshot is written once, for the
-- newest data date, from that night's `tickers`; nothing rewrites it (ADR 0047 rule 3).
CREATE TABLE IF NOT EXISTS ticker_classification_daily
(
    `ticker` LowCardinality(String) COMMENT 'Ticker symbol.',
    `date` Date COMMENT 'Snapshot date: the data date whose labels the row records. The 1970-01-01 seed row carries the classification known when the ticker was first seeded; rows before the ADR 0047 deployment were written later than their date. observed_on says which rows are genuine.',
    `sector` String COMMENT 'Sector: SIC-based classification approximating GICS (from tickers.sector).',
    `industry` String COMMENT 'Industry: SIC-based classification approximating GICS (from tickers.industry).',
    `famaindustry` String COMMENT 'Fama-French industry classification (from tickers.famaindustry).',
    `sicsector` String COMMENT 'SIC sector (from tickers.sicsector).',
    `sicindustry` String COMMENT 'SIC industry (from tickers.sicindustry).',
    `exchange` LowCardinality(String) COMMENT 'Primary exchange (from tickers.exchange). Empty on rows written before ADR 0047 unless backfilled.',
    `category` LowCardinality(String) COMMENT 'Security category (from tickers.category), the input of security_type (ADR 0016). Empty on rows written before ADR 0047 unless backfilled.',
    `observed_on` Date COMMENT 'New York date on which the tickers row was read (ADR 0047). 1970-01-01 on rows written before ADR 0047: their read date is not known.',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: ticker_classification_daily
-- =============================================================================
-- Point-in-time ticker classification snapshot (SigmaRail core, ADR 0047).
-- Expects parameters: chunk_start_date, chunk_end_date
--
-- Emits one row per ticker of the newest data date in daily_metrics, from today's
-- tickers, and only when that date is inside the chunk and has no snapshot yet. Any
-- other date, including every date a restatement, ticker-scoped or full refresh
-- touches, emits nothing, so a snapshot is written once and never rewritten
-- (ADR 0047 rule 3). A ticker never seeded also gets a 1970-01-01 seed row from
-- today's tickers. ~12k rows a night.
-- =============================================================================
DROP VIEW IF EXISTS xform_ticker_classification_daily;

CREATE VIEW IF NOT EXISTS xform_ticker_classification_daily (
    ticker,
    date,
    sector,
    industry,
    famaindustry,
    sicsector,
    sicindustry,
    exchange,
    category,
    observed_on,
    lastupdated
)
COMMENT '{"order":2,"target":"ticker_classification_daily","sources":["daily_metrics","tickers","security_type_map","actions"],"chunk_size":"1m","grain":"date","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":[],"tickers":["ticker","exchange","category","sicsector","sicindustry","famaindustry","sector","industry","siccode"],"ticker_classification_daily":[],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
WITH
current_tickers AS (
    SELECT * FROM admitted_tickers
),
-- The newest data date, when it falls in this chunk and has no snapshot yet.
newest AS (
    SELECT newest_date
    FROM (
        SELECT max(date) AS newest_date
        FROM daily_metrics
        WHERE date >= toDate({chunk_start_date:String})
    )
    WHERE newest_date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
      AND newest_date NOT IN (
          SELECT DISTINCT date FROM ticker_classification_daily WHERE date >= toDate({chunk_start_date:String})
      )
),
-- Seed today's classification at the beginning of the timeline for tickers never
-- seeded, so an ASOF lookup finds a label before their first snapshot. The seed is
-- not point-in-time (its observed_on is far from its date).
seed_rows AS (
    SELECT
        t.ticker AS ticker,
        toDate('1970-01-01') AS date,
        t.sector AS sector,
        t.industry AS industry,
        t.famaindustry AS famaindustry,
        t.sicsector AS sicsector,
        t.sicindustry AS sicindustry,
        t.exchange AS exchange,
        t.category AS category,
        toDate(now('America/New_York')) AS observed_on,
        now() AS lastupdated
    FROM current_tickers AS t
    LEFT ANTI JOIN (
        SELECT ticker
        FROM ticker_classification_daily
        WHERE date = toDate('1970-01-01')
    ) AS seeded USING (ticker)
)
SELECT
    dm.ticker AS ticker,
    dm.date AS date,
    t.sector AS sector,
    t.industry AS industry,
    t.famaindustry AS famaindustry,
    t.sicsector AS sicsector,
    t.sicindustry AS sicindustry,
    t.exchange AS exchange,
    t.category AS category,
    toDate(now('America/New_York')) AS observed_on,
    now() AS lastupdated
FROM daily_metrics dm FINAL
INNER JOIN current_tickers AS t ON dm.ticker = t.ticker
WHERE dm.date IN (SELECT newest_date FROM newest)
  AND NOT startsWith(dm.ticker, '^')
UNION ALL
SELECT ticker, date, sector, industry, famaindustry, sicsector, sicindustry, exchange, category, observed_on, lastupdated
FROM seed_rows;
