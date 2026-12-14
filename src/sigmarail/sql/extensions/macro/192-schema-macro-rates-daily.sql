-- =============================================================================
-- Daily FRED rate series (DGS2 by default), one row per series and date
-- =============================================================================
-- Loaded nightly by `python -m sigmarail.features.macro rates --write`; the series
-- list comes from SIGMARAIL_FRED_SERIES. FRED lists a bond-market holiday as a
-- weekday without a value; those rows are not stored, and they set available_date.
-- A decision on a session reads only rows whose available_date is before that session.
-- =============================================================================

CREATE TABLE IF NOT EXISTS ext_macro_rates_daily
(
    `date` Date32 COMMENT 'Observation date: the day the yield is for. FRED observation_date (CSV) or date (API).',
    `series_id` LowCardinality(String) COMMENT 'FRED series ID, for example DGS2 (2-year Treasury constant-maturity yield). FRED series_id.',
    `value` Float64 COMMENT 'Yield in percent, as FRED publishes it. FRED value (API) or the series column (CSV). Days without a value are not stored.',
    `available_date` Date32 COMMENT 'First weekday after date on which FRED lists a value for the series. The Federal Reserve has posted this row''s value by 4:15 pm ET on this day, after the close, so a decision on a session reads only rows whose available_date is before that session.',
    `loaded_at` DateTime COMMENT 'Time this row was loaded. Of two rows for the same series and date, the later load is kept.'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (series_id, date);
