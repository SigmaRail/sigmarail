-- Five-minute bars from intraday vendors stay outside SigmaRail's Sharadar-owned core schema.
-- Each row is kept as the vendor delivered it, so `source`, `feed`, `adjustment` and `asset_type` are part of the key.
CREATE TABLE IF NOT EXISTS ext_price_5m
(
    `source` LowCardinality(String) COMMENT 'Vendor that delivered the bar: marketparquet or alpaca',
    `symbol` String COMMENT 'Vendor symbol as delivered, not a Sharadar ticker. MarketParquet marks delisted stocks with a -DELISTED suffix' CODEC(ZSTD(3)),
    `asset_type` LowCardinality(String) COMMENT 'Vendor asset class as delivered: Stock or ETF for MarketParquet, empty when the vendor supplies none. MarketParquet lists some symbols in both its stock and ETF files on the same day',
    `timestamp_utc` DateTime('UTC') COMMENT 'Start of the five-minute bar in UTC' CODEC(DoubleDelta, ZSTD(3)),
    `session_date` Date COMMENT 'New York calendar date of the bar' CODEC(ZSTD(3)),
    `open` Float64 COMMENT 'First trade price of the bar, on the basis named by adjustment' CODEC(ZSTD(3)),
    `high` Float64 COMMENT 'Highest trade price of the bar, on the basis named by adjustment' CODEC(ZSTD(3)),
    `low` Float64 COMMENT 'Lowest trade price of the bar, on the basis named by adjustment' CODEC(ZSTD(3)),
    `close` Float64 COMMENT 'Last trade price of the bar, on the basis named by adjustment' CODEC(ZSTD(3)),
    `volume` Float64 COMMENT 'Shares traded in the bar as the vendor reports them. MarketParquet volume is split-adjusted and omits some trades in recent years' CODEC(ZSTD(3)),
    `trade_count` Nullable(UInt32) COMMENT 'Number of trades in the bar when the vendor supplies it' CODEC(ZSTD(3)),
    `vwap` Nullable(Float64) COMMENT 'Volume-weighted average price of the bar when the vendor supplies it' CODEC(ZSTD(3)),
    `feed` LowCardinality(String) COMMENT 'Vendor feed: sip or iex for Alpaca, marketparquet for the MarketParquet archive',
    `adjustment` LowCardinality(String) COMMENT 'raw for prices as traded, otherwise the vendor adjustment, for example split',
    `adjusted_as_of` Nullable(Date) COMMENT 'Date on which the vendor adjustment was current. NULL for raw bars',
    `ingested_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Load time. A later row replaces an earlier one with the same key' CODEC(ZSTD(3))
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(session_date)
ORDER BY (source, symbol, timestamp_utc, feed, adjustment, asset_type);

-- One row per completed unit of work, so an interrupted load resumes where it stopped.
CREATE TABLE IF NOT EXISTS ext_price_5m_load_log
(
    `source` LowCardinality(String) COMMENT 'Vendor: marketparquet or alpaca',
    `unit` String COMMENT 'What was loaded: a file name for MarketParquet, or session date, feed and adjustment for Alpaca',
    `session_date` Date COMMENT 'New York session date the unit covers',
    `bars` UInt64 COMMENT 'Bars written for the unit',
    `detail` String COMMENT 'File size, or symbol and request counts',
    `loaded_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Completion time'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (source, unit);

-- Same definition as the Alpaca extension, repeated so this schema can be applied on its own.
CREATE TABLE IF NOT EXISTS ext_alpaca_market_calendar
(
    `session_date` Date COMMENT 'US equity session date in America/New_York',
    `session_open_utc` DateTime64(3, 'UTC') COMMENT 'Alpaca calendar regular-session open converted to UTC',
    `session_close_utc` DateTime64(3, 'UTC') COMMENT 'Alpaca calendar close in UTC, including early closes',
    `ingested_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Calendar retrieval timestamp'
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(session_date)
ORDER BY session_date;
