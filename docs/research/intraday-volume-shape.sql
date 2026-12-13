-- Where MarketParquet's five-minute volume falls short of Alpaca's consolidated (SIP) volume, by
-- slot of the session, year, dollar-volume tier and price band. Measurement for ADR 0117 (estimating
-- the shape of the missing volume). Read-only: SELECT only. Written 2026-12-13; not run yet.
--
-- Run with clickhouse-client against the production database, one year at a time if it is heavy:
--   clickhouse-client --param_sample_mod=20 --param_year_from=2016 --param_year_to=2026 \
--     --param_tier_low=20000000 --param_tier_high=150000000 \
--     --queries-file intraday-volume-shape.sql --format PrettyCompactMonoBlock
--
-- Only ticker-sessions with bars from both vendors count, so it returns rows only where Alpaca's SIP
-- bars are loaded (from 2024-10-31 today; from 2016 once #1192's backfill runs).
-- Slots come from ext_alpaca_market_calendar (open and close per session, early closes included):
--   a_pre        bars before the open
--   b_open       the bar starting at the open
--   c_regular_NN regular bars by 30-minute block after the open (00 to 12), less the open and last bars
--   d_last       the last regular bar (starting five minutes before the close)
--   e_close      the bar starting at the close; it holds the closing auction
--   f_post       bars after the close bar
-- Tiers cut the session's daily dollar volume (Sharadar volume x close) at tier_low and tier_high.
--
-- Columns:
--   pairs              ticker-sessions with this slot in either vendor
--   mp_volume, sip_volume  summed shares as traded
--   sip_over_mp        sip_volume / mp_volume
--   missing_share      this slot's part of the group's missing volume (sip - mp), summing to 1 per
--                      year, tier and price band: the shape ADR 0117 would allocate by
--   sip_share          this slot's part of the group's SIP volume, for comparison
WITH
cal AS (
    SELECT session_date, toUnixTimestamp(session_open_utc) AS open_unix, toUnixTimestamp(session_close_utc) AS close_unix
    FROM ext_alpaca_market_calendar FINAL
    WHERE toYear(session_date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
),
-- Every bar of both vendors, tagged with its slot class. Sessions missing from the calendar drop out,
-- so half days are never mistaken for full days.
tagged AS (
    SELECT
        b.source AS source,
        replaceRegexpOne(upper(b.symbol), '-DELISTED$', '') AS ticker,
        b.asset_type AS asset_type,
        b.session_date AS session_date,
        toUnixTimestamp(b.timestamp_utc) AS bar_unix,
        b.close AS close,
        b.volume AS volume,
        c.open_unix AS open_unix,
        c.close_unix AS close_unix,
        multiIf(
            bar_unix < c.open_unix, 'a_pre',
            bar_unix = c.open_unix, 'b_open',
            bar_unix = c.close_unix - 300, 'd_last',
            bar_unix = c.close_unix, 'e_close',
            bar_unix > c.close_unix, 'f_post',
            concat('c_regular_', leftPad(toString(intDiv(bar_unix - c.open_unix, 1800)), 2, '0'))
        ) AS slot
    FROM ext_price_5m AS b FINAL
    INNER JOIN cal AS c ON c.session_date = b.session_date
    WHERE toYear(b.session_date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
      AND (b.source = 'marketparquet' OR (b.source = 'alpaca' AND b.feed = 'sip' AND b.adjustment = 'raw'))
      AND cityHash64(replaceRegexpOne(upper(b.symbol), '-DELISTED$', '')) % {sample_mod:UInt32} = 0
),
sessions AS (
    SELECT
        source, ticker, asset_type, session_date,
        sum(volume) AS vol_all_hours,
        argMaxIf(close, bar_unix, bar_unix >= open_unix AND bar_unix < close_unix) AS last_regular_close
    FROM tagged
    GROUP BY source, ticker, asset_type, session_date
    HAVING countIf(bar_unix >= open_unix AND bar_unix < close_unix) > 0
),
daily AS (
    SELECT ticker, date, source_table, close, closeunadj, volume
    FROM daily_prices FINAL
    WHERE toYear(date) BETWEEN {year_from:UInt16} AND {year_to:UInt16}
      AND volume > 0 AND close > 0 AND closeunadj > 0
      AND cityHash64(ticker) % {sample_mod:UInt32} = 0
),
-- Ticker-sessions where both vendors have bars and each vendor's last regular close is within 1% of
-- the daily close on its own basis. Volumes are converted to shares as traded: MarketParquet's
-- split-adjusted volume x close / closeunadj (exact while no split fell between its download and the
-- daily row's adjustment), Alpaca's as delivered.
paired AS (
    SELECT
        mp.ticker AS ticker,
        mp.session_date AS session_date,
        toYear(mp.session_date) AS year,
        d.close / d.closeunadj AS to_raw,
        d.volume * d.close / d.closeunadj AS daily_raw,
        mp.vol_all_hours * d.close / d.closeunadj AS mp_total,
        al.vol_all_hours AS sip_total,
        multiIf(d.volume * d.close < {tier_low:Float64}, 'low', d.volume * d.close < {tier_high:Float64}, 'mid', 'high') AS tier,
        multiIf(d.closeunadj < 10, 'under_10', d.closeunadj < 100, '10_to_100', '100_up') AS price_band
    FROM sessions AS mp
    INNER JOIN sessions AS al ON al.ticker = mp.ticker AND al.session_date = mp.session_date AND al.source = 'alpaca'
    INNER JOIN daily AS d ON d.ticker = mp.ticker AND d.date = mp.session_date
    WHERE mp.source = 'marketparquet'
      AND ((mp.asset_type = 'Stock' AND d.source_table = 'SEP') OR (mp.asset_type = 'ETF' AND d.source_table = 'SFP'))
      AND abs(mp.last_regular_close / d.close - 1) < 0.01
      AND abs(al.last_regular_close / d.closeunadj - 1) < 0.01
),
slots AS (
    SELECT
        b.year AS year, b.tier AS tier, b.price_band AS price_band, b.ticker AS ticker, b.session_date AS session_date,
        t.slot AS slot,
        sumIf(t.volume, t.source = 'marketparquet') * b.to_raw AS mp_volume,
        sumIf(t.volume, t.source = 'alpaca') AS sip_volume,
        any(b.mp_total) AS mp_total,
        any(b.sip_total) AS sip_total,
        any(b.daily_raw) AS daily_raw
    FROM tagged AS t
    INNER JOIN paired AS b ON b.ticker = t.ticker AND b.session_date = t.session_date
    GROUP BY year, tier, price_band, ticker, session_date, slot, b.to_raw
)
SELECT
    year, tier, price_band, slot,
    count() AS pairs,
    round(sum(mp_volume)) AS mp_volume,
    round(sum(sip_volume)) AS sip_volume,
    round(sum(sip_volume) / nullIf(sum(mp_volume), 0), 3) AS sip_over_mp,
    round((sum(sip_volume) - sum(mp_volume))
          / sum(sum(sip_volume) - sum(mp_volume)) OVER (PARTITION BY year, tier, price_band), 4) AS missing_share,
    round(sum(sip_volume) / sum(sum(sip_volume)) OVER (PARTITION BY year, tier, price_band), 4) AS sip_share
FROM slots
GROUP BY year, tier, price_band, slot
ORDER BY year, tier, price_band, slot;
