-- Holdout test for ADR 0117: does allocating MarketParquet's missing volume by a fitted slot shape
-- beat scaling every bar by the same factor? Read-only: SELECT only. Written 2026-12-13; not run yet.
--
-- The shape is fitted on fit_from..fit_to and tested on test_year, which must lie outside the fit
-- years. year_from and year_to must cover both. For example, fit on 2020-2026 and test on 2016 to see
-- how a recent shape holds up on older years:
--   clickhouse-client --param_sample_mod=20 --param_year_from=2016 --param_year_to=2026 \
--     --param_fit_from=2020 --param_fit_to=2026 --param_test_year=2016 \
--     --param_tier_low=20000000 --param_tier_high=150000000 \
--     --queries-file intraday-volume-correction-holdout.sql --format PrettyCompactMonoBlock
--
-- Each method estimates each slot's consolidated volume from MarketParquet's bars and Sharadar's daily
-- volume, and is scored against Alpaca's SIP volume for the same slot:
--   none     MarketParquet's volume as it is
--   uniform  every slot x (daily volume / MarketParquet's session total)
--   shape    MarketParquet's slot volume + the session's missing volume (daily - MarketParquet's
--            total) x the fitted share of that slot, shares renormalized over the slots where the
--            session has MarketParquet bars (a correction cannot create bars)
-- Both corrections sum to the daily volume, which Alpaca's own bars reach to about 99%, so about 1%
-- of error is the floor. Slots and tiers are those of intraday-volume-shape.sql.
--
-- Columns, per tier and slot, then 'all' slots per tier:
--   pairs, sip_volume       slots scored and their SIP shares
--   err_none, err_uniform, err_shape   sum |estimate - SIP| / sum SIP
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
,
shape AS (
    SELECT
        tier, slot,
        (sum(sip_volume) - sum(mp_volume)) / sum(sum(sip_volume) - sum(mp_volume)) OVER (PARTITION BY tier) AS share
    FROM slots
    WHERE year BETWEEN {fit_from:UInt16} AND {fit_to:UInt16}
    GROUP BY tier, slot
),
test AS (
    SELECT
        s.tier AS tier, s.slot AS slot, s.mp_volume AS mp_volume, s.sip_volume AS sip_volume,
        s.daily_raw AS daily_raw, s.mp_total AS mp_total,
        if(s.mp_volume > 0, greatest(ifNull(sh.share, 0), 0), 0) AS raw_share,
        sum(if(s.mp_volume > 0, greatest(ifNull(sh.share, 0), 0), 0)) OVER (PARTITION BY s.ticker, s.session_date) AS share_total
    FROM slots AS s
    LEFT JOIN shape AS sh ON sh.tier = s.tier AND sh.slot = s.slot
    WHERE s.year = {test_year:UInt16}
      AND s.year NOT BETWEEN {fit_from:UInt16} AND {fit_to:UInt16}
),
scored AS (
    SELECT
        tier, slot, sip_volume,
        mp_volume AS est_none,
        mp_volume * daily_raw / mp_total AS est_uniform,
        if(share_total > 0, mp_volume + (daily_raw - mp_total) * raw_share / share_total, mp_volume * daily_raw / mp_total) AS est_shape
    FROM test
    WHERE mp_total > 0
)
SELECT
    tier,
    if(grouping(slot) = 1, 'all', slot) AS slot,
    count() AS pairs,
    round(sum(sip_volume)) AS sip_volume,
    round(sum(abs(est_none - sip_volume)) / sum(sip_volume), 4) AS err_none,
    round(sum(abs(est_uniform - sip_volume)) / sum(sip_volume), 4) AS err_uniform,
    round(sum(abs(est_shape - sip_volume)) / sum(sip_volume), 4) AS err_shape
FROM scored
GROUP BY GROUPING SETS ((tier, slot), (tier))
ORDER BY tier, slot
SETTINGS join_use_nulls = 1;
