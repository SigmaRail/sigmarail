-- kind=vendor_copy layer=L1
-- Unified equity+fund OHLCV spine: every SEP and SFP row (ADR 0024 rule 2).
-- Episode B: L3 (01/03) may later read this instead of re-joining L0.
CREATE TABLE IF NOT EXISTS daily_prices
(
    `ticker` String COMMENT 'kind=vendor_copy layer=L1 ticker',
    `date` Date COMMENT 'kind=vendor_copy layer=L1 session date',
    `lastupdated` DateTime('America/New_York') DEFAULT now(),
    `source_table` LowCardinality(String) COMMENT 'SEP or SFP',
    `open` Nullable(Float64) COMMENT 'Split-adjusted open',
    `high` Nullable(Float64) COMMENT 'Split-adjusted high',
    `low` Nullable(Float64) COMMENT 'Split-adjusted low',
    `close` Nullable(Float64) COMMENT 'Split-adjusted close',
    `volume` Nullable(Float64) COMMENT 'Split-adjusted volume',
    `closeadj` Nullable(Float64) COMMENT 'Fully adjusted close',
    `closeunadj` Nullable(Float64) COMMENT 'Unadjusted close',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: daily_prices
-- kind=vendor_copy layer=L1
-- ADR 0024 rule 2, as ADR 0135 rule 1 amends it: the price spine keeps every SEP
-- and SFP row of an admitted ticker (admitted_tickers), outside its shell window. Where a ticker and
-- date appear in both tables, a TICKERS funds label selects SFP, and
-- otherwise SEP wins.
--
DROP VIEW IF EXISTS xform_daily_prices;

CREATE VIEW IF NOT EXISTS xform_daily_prices (
    ticker,
    date,
    lastupdated,
    source_table,
    open,
    high,
    low,
    close,
    volume,
    closeadj,
    closeunadj
)
COMMENT '{"order":0,"target":"daily_prices","sources":["sep","tickers","security_type_map","actions","sfp"],"chunk_size":"1m","grain":"ticker","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"sep":["open","high","low","close","volume","closeadj","closeunadj"],"tickers":["ticker","category","siccode"],"sfp":["open","high","low","close","volume","closeadj","closeunadj"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
SELECT
    p.ticker,
    p.date,
    now() AS lastupdated,
    'SEP' AS source_table,
    p.open, p.high, p.low, p.close, p.volume, p.closeadj, p.closeunadj
FROM sep AS p FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = p.ticker
WHERE (g.gate_from IS NULL OR p.date < g.gate_from OR p.date >= g.gate_to)
  AND p.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
  AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
  -- A fund's row on a date SFP also has comes from SFP.
  AND NOT (
      p.ticker IN (SELECT ticker FROM admitted_tickers WHERE `table` IN ('SFP', 'funds'))
      AND (p.ticker, p.date) IN (
          SELECT ticker, date FROM sfp FINAL
          WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
            AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
      )
  )
UNION ALL
SELECT
    p.ticker,
    p.date,
    now() AS lastupdated,
    'SFP' AS source_table,
    p.open, p.high, p.low, p.close, p.volume, p.closeadj, p.closeunadj
FROM sfp AS p FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = p.ticker
WHERE (g.gate_from IS NULL OR p.date < g.gate_from OR p.date >= g.gate_to)
  AND p.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
  AND p.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
  -- Any other ticker's row on a date SEP also has comes from SEP.
  AND NOT (
      p.ticker NOT IN (SELECT ticker FROM admitted_tickers WHERE `table` IN ('SFP', 'funds'))
      AND (p.ticker, p.date) IN (
          SELECT ticker, date FROM sep FINAL
          WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
            AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
      )
  );
