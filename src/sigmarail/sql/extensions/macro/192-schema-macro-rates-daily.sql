-- =============================================================================
-- Daily FRED rate series (DGS2 by default), one row per series and date
-- =============================================================================
-- Loaded nightly by `python -m sigmarail.features.macro rates --write`; the series
-- list comes from SIGMARAIL_FRED_SERIES. FRED lists a bond-market holiday as a
-- weekday without a value; those rows are not stored, and they set available_date.
-- Point-in-time joins use available_date, not date.
-- =============================================================================

CREATE TABLE IF NOT EXISTS ext_macro_rates_daily
(
    `date` Date32,
    `series_id` LowCardinality(String) COMMENT 'FRED series id, e.g. DGS2',
    `value` Float64 COMMENT 'Percent, as published by FRED',
    `available_date` Date32 COMMENT 'First session the value is usable: next business day after date',
    `loaded_at` DateTime COMMENT 'Load time; ReplacingMergeTree version'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (series_id, date);
