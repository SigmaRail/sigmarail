-- Five-minute volume against Sharadar daily volume, per vendor and calendar year.
-- Read-only: SELECT only. Written 2026-12-13 for the ADR 0116 cutover decision (#1189).
-- Not run yet: this session has no ClickHouse access, so check the first result before relying on it.
--
-- Run with clickhouse-client against the production database, for example:
--   clickhouse-client --param_sample_mod=20 --param_year_from=2000 --param_year_to=2026 \
--     --queries-file intraday-volume-by-year.sql --format PrettyCompactMonoBlock
--
-- sample_mod keeps one symbol in N (cityHash64 of the plain symbol), so both vendors see the same
-- symbols. 20 = 5% of symbols. Use 1 for a full scan; ext_price_5m holds about 2.4 billion bars.
--
-- Sessions come from Sharadar's daily_prices, so every year from 2000 can return rows; Alpaca columns
-- are simply absent before its bars start (about 2016). The regular session is 09:30 to 16:00 New York
-- time, except that a session listed in ext_alpaca_market_calendar uses that calendar's close, which
-- catches early closes. Sessions the calendar doesn't list use 16:00, so on an unlisted half day the
-- "regular" sum also holds after-hours bars; calendar_missing_pct shows how many pairs that covers.
-- It runs over the whole range at once; run one year at a time (year_from = year_to) if it is too heavy.
--
-- Pairs: one (vendor, symbol, session) matched to daily_prices on ticker = plain symbol and
-- date = session. A pair counts only when the bars' last regular-session close is within 1% of the
-- daily close on the same basis, so a symbol that names a different security on that date drops out.
--   MarketParquet bars are split-adjusted as of the download: compared with `close` and `volume`.
--   Alpaca bars are raw: compared with `closeunadj` and shares as traded, volume x close / closeunadj.
--
-- Columns:
--   pairs                  matched ticker-sessions
--   vol_regular_pct        sum of regular-session bar volume / sum of daily volume, in percent
--   vol_with_close_bar_pct same, plus the bar starting at the close (it holds the closing auction)
--   vol_all_hours_pct      all bars, 04:00 to 20:00 New York, / daily volume
--   median_pair_regular    median of each pair's regular-session ratio
--   pairs_under_90pct      share of pairs whose regular-session ratio is below 0.90
--   calendar_missing_pct   share of pairs whose close came from the 16:00 default, not the calendar

WITH
cal AS (
    SELECT session_date, toUnixTimestamp(session_close_utc) AS close_unix
    FROM ext_alpaca_market_calendar FINAL
    WHERE toYear(session_date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
),
tagged AS (
    SELECT
        b.source AS source,
        replaceRegexpOne(upper(b.symbol), '-DELISTED$', '') AS ticker,
        b.asset_type AS asset_type,
        b.session_date AS session_date,
        toUnixTimestamp(b.timestamp_utc) AS bar_unix,
        b.close AS close,
        b.volume AS volume,
        toUnixTimestamp(toDateTime(concat(toString(b.session_date), ' 09:30:00'), 'America/New_York')) AS open_unix,
        c.close_unix IS NULL AS calendar_missing,
        ifNull(c.close_unix,
               toUnixTimestamp(toDateTime(concat(toString(b.session_date), ' 16:00:00'), 'America/New_York'))) AS close_unix
    FROM ext_price_5m AS b FINAL
    LEFT JOIN cal AS c ON c.session_date = b.session_date
    WHERE toYear(b.session_date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
      AND (b.source = 'marketparquet' OR (b.source = 'alpaca' AND b.feed = 'sip' AND b.adjustment = 'raw'))
      AND cityHash64(replaceRegexpOne(upper(b.symbol), '-DELISTED$', '')) % {sample_mod:UInt32} = 0
),
bars AS (
    SELECT
        source, ticker, asset_type, session_date,
        sumIf(volume, bar_unix >= open_unix AND bar_unix < close_unix) AS vol_regular,
        sumIf(volume, bar_unix >= open_unix AND bar_unix <= close_unix) AS vol_with_close_bar,
        sum(volume) AS vol_all_hours,
        argMaxIf(close, bar_unix, bar_unix >= open_unix AND bar_unix < close_unix) AS last_regular_close,
        countIf(bar_unix >= open_unix AND bar_unix < close_unix) AS regular_bars,
        max(calendar_missing) AS calendar_missing
    FROM tagged
    GROUP BY source, ticker, asset_type, session_date
    HAVING regular_bars > 0
),
daily AS (
    SELECT ticker, date, source_table, close, closeunadj, volume
    FROM daily_prices FINAL
    WHERE toYear(date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
      AND volume > 0 AND close > 0 AND closeunadj > 0
      AND cityHash64(ticker) % {sample_mod:UInt32} = 0
),
pairs AS (
    SELECT
        bars.source AS source,
        toYear(bars.session_date) AS year,
        if(bars.source = 'alpaca', daily.volume * daily.close / daily.closeunadj, daily.volume) AS daily_volume,
        bars.vol_regular AS vol_regular,
        bars.vol_with_close_bar AS vol_with_close_bar,
        bars.vol_all_hours AS vol_all_hours,
        bars.calendar_missing AS calendar_missing
    FROM bars
    INNER JOIN daily ON daily.ticker = bars.ticker AND daily.date = bars.session_date
    WHERE (bars.source = 'alpaca'
           OR (bars.asset_type = 'Stock' AND daily.source_table = 'SEP')
           OR (bars.asset_type = 'ETF' AND daily.source_table = 'SFP'))
      AND abs(bars.last_regular_close / if(bars.source = 'alpaca', daily.closeunadj, daily.close) - 1) < 0.01
)
SELECT
    year,
    source,
    count() AS pairs,
    round(100 * sum(vol_regular) / sum(daily_volume), 1) AS vol_regular_pct,
    round(100 * sum(vol_with_close_bar) / sum(daily_volume), 1) AS vol_with_close_bar_pct,
    round(100 * sum(vol_all_hours) / sum(daily_volume), 1) AS vol_all_hours_pct,
    round(quantile(0.5)(vol_regular / daily_volume), 3) AS median_pair_regular,
    round(100 * countIf(vol_regular / daily_volume < 0.9) / count(), 1) AS pairs_under_90pct,
    round(100 * countIf(calendar_missing) / count(), 1) AS calendar_missing_pct
FROM pairs
GROUP BY year, source
ORDER BY year, source
SETTINGS join_use_nulls = 1;
