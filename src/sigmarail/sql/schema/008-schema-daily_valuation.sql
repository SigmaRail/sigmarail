-- kind=vendor_copy layer=L1
-- Spine copy of Sharadar `daily` valuation (PE/PB/mktcap/…). Episode B.
CREATE TABLE IF NOT EXISTS daily_valuation
(
    `ticker` String COMMENT 'kind=vendor_copy layer=L1',
    `date` Date COMMENT 'kind=vendor_copy layer=L1',
    `lastupdated` DateTime('America/New_York') DEFAULT now(),
    `ev` Nullable(Float64),
    `evebit` Nullable(Float64),
    `evebitda` Nullable(Float64),
    `marketcap` Nullable(Float64),
    `pb` Nullable(Float64),
    `pe` Nullable(Float64),
    `ps` Nullable(Float64),
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Managed transform view for target: daily_valuation
-- kind=vendor_copy layer=L1
-- Episode B: copy Sharadar daily valuation onto (ticker, date) spine.
--
DROP VIEW IF EXISTS xform_daily_valuation;

CREATE VIEW IF NOT EXISTS xform_daily_valuation (
    ticker,
    date,
    lastupdated,
    ev,
    evebit,
    evebitda,
    marketcap,
    pb,
    pe,
    ps
)
COMMENT '{"order":0,"target":"daily_valuation","sources":["daily","tickers","security_type_map","actions"],"chunk_size":"1m","grain":"date","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"daily":["ev","evebit","evebitda","marketcap","pb","pe","ps"],"tickers":["ticker","category","siccode"],"security_type_map":["security_type","admitted"],"actions":[]}}'
AS
SELECT
    d.ticker,
    d.date,
    now() AS lastupdated,
    d.ev, d.evebit, d.evebitda, d.marketcap, d.pb, d.pe, d.ps
FROM daily AS d FINAL
INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = d.ticker
WHERE (g.gate_from IS NULL OR d.date < g.gate_from OR d.date >= g.gate_to)
  AND d.date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String});
