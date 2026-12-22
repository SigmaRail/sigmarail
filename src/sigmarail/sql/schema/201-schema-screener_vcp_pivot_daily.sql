-- =============================================================================
-- VCP pivot satellite: successive contractions, dry-up and breakout (Phase 2, finding V4)
-- =============================================================================
-- Reference: tests/support/vcp_zigzag_reference.py; tests/test_131_vcp_pivot_daily.py compares every
--   published column with it.
-- Populated by: xform_screener_vcp_pivot_daily, below. It is on hold (#1240): the stored rows stop at
--   2026-10-21 and carry build_id 0, so nothing records which run wrote them.
-- `atr_14` is deliberately not a column here: screener_price_tech_daily already owns that name.
--
-- Why a separate table: VCP as specified is a *sequence* — successive swing highs and lows with each
-- pullback compressing roughly by half, on drying volume, confirmed by a volume breakout. Every
-- shipped vcp_* column is a per-date *level* proxy ("current 5d vs current 90d"), which is finding
-- V4: nothing compared contraction i+1 to i. Those columns stay exactly as they are (392 files
-- reference has_vcp_setup); this table adds the sequence alongside them.
--
-- Design rule: **facts stay facts, judgements stay flags.** Leg depths, the pivot line and its
-- confirmation date, per-leg volume and ATR envelopes are reported as measured. The UInt8 flags are
-- separate, parameterised judgements (VcpConfig), so a messy base degrades into flags being false
-- plus numbers that show why — never into a confidently wrong breakout level.
-- =============================================================================

CREATE TABLE IF NOT EXISTS screener_vcp_pivot_daily
(
    `ticker` LowCardinality(String) COMMENT 'Stock or ETF ticker symbol',
    `date` Date COMMENT 'Trading session (matches screener_price_tech_daily.date)',
    `zigzag_threshold_pct` Nullable(Float64) COMMENT 'Reversal threshold that confirmed the last swing at this date (ATR-scaled when configured, so it varies)',
    `contraction_count` UInt8 DEFAULT 0 COMMENT 'Counted contractions (<= max_contractions, newest last)',
    `contraction_depths` Array(Float32) COMMENT 'Counted leg depths, newest last: (H_i - L_i) / H_i',
    `leg_depths` Array(Float32) COMMENT 'Every completed leg including noise below the floor — the raw facts',
    `leg_days` Array(UInt16) COMMENT 'Sessions per counted leg, newest last',
    `leg_highs` Array(Float32) COMMENT 'High pivot price per counted leg, newest last',
    `ignored_legs` UInt8 DEFAULT 0 COMMENT 'Legs below the noise floor: reported in leg_depths, not counted',
    `contraction_depth_last` Nullable(Float32) COMMENT 'Most recent counted leg depth',
    `contraction_depth_prev` Nullable(Float32) COMMENT 'Previous counted leg depth',
    `contraction_ratio` Nullable(Float32) COMMENT 'last / prev; <= 1 compressing, ~0.5 is Node D halving',
    `first_leg_depth` Nullable(Float32) COMMENT 'Depth of the first counted leg — the base opener',
    `base_high` Nullable(Float32) COMMENT 'High that opened the counted base',
    `base_depth` Nullable(Float32) COMMENT 'base_high to the newest confirmed low, as a fraction',
    `days_in_base` UInt16 DEFAULT 0 COMMENT 'Sessions from the base-opening high to this date',
    `last_pivot_low` Nullable(Float32) COMMENT 'Newest confirmed swing low',
    `pivot_line` Nullable(Float32) COMMENT 'Most recent *confirmed* swing high — the level to break',
    `pivot_line_date` Nullable(Date) COMMENT 'Date of that high',
    `pivot_confirm_date` Nullable(Date) COMMENT 'Date it became knowable (always after pivot_line_date): the point-in-time proof',
    `days_since_pivot` Nullable(UInt16) COMMENT 'Sessions since that high',
    `dist_to_pivot_pct` Nullable(Float32) COMMENT 'close / pivot_line - 1 at this date',
    `leg_volume_ratios` Array(Float32) COMMENT 'Per counted leg: leg mean volume / 50d baseline, market-neutral',
    `volume_dryup_ratio` Nullable(Float32) COMMENT 'Newest leg volume ratio — supply absorbed when falling',
    `breakout_volume_ratio` Nullable(Float32) COMMENT 'volume / avg_vol_50d at this date',
    `leg_atr_ratios` Array(Float32) COMMENT 'Per counted leg: leg mean ATR / 50d baseline — the Substack envelope read',
    `depths_descending` UInt8 DEFAULT 0 COMMENT 'Strictly shallower each leg',
    `depths_descending_tol` UInt8 DEFAULT 0 COMMENT 'Shallower within level_tolerance (Lo-Mamaysky-Wang style)',
    `highs_descending` UInt8 DEFAULT 0 COMMENT 'Strictly lower highs',
    `highs_descending_tol` UInt8 DEFAULT 0 COMMENT 'Lower highs within tolerance',
    `lows_ascending` UInt8 DEFAULT 0 COMMENT 'Strictly higher lows',
    `lows_ascending_tol` UInt8 DEFAULT 0 COMMENT 'Higher lows within tolerance — the measured split discriminant',
    `halving` UInt8 DEFAULT 0 COMMENT 'Newest leg within 0.40-1.60x the previous (Node D "roughly half")',
    `max_contraction_ratio_ok` UInt8 DEFAULT 0 COMMENT 'Every leg <= 0.70x the previous',
    `first_leg_deep_enough` UInt8 DEFAULT 0 COMMENT 'First leg >= 10%',
    `legs_long_enough` UInt8 DEFAULT 0 COMMENT 'Every leg >= 5 sessions',
    `base_long_enough` UInt8 DEFAULT 0 COMMENT 'Base >= 30 sessions',
    `base_qualified` UInt8 DEFAULT 0 COMMENT 'Base at most 35% deep and at most 260 sessions (one year) long, with at least two legs',
    `wide_and_loose` UInt8 DEFAULT 0 COMMENT 'Final contraction > 15% — not a tight pivot',
    `has_shakeout` UInt8 DEFAULT 0 COMMENT 'A leg 1.25x deeper than its predecessor',
    `volume_dryup_compressing` UInt8 DEFAULT 0 COMMENT 'Per-leg volume ratios declining',
    `atr_contracting` UInt8 DEFAULT 0 COMMENT 'Per-leg ATR envelope shrinking (independent of % depth)',
    `breakout` UInt8 DEFAULT 0 COMMENT 'close > pivot_line',
    `breakout_clear` UInt8 DEFAULT 0 COMMENT 'close > pivot_line * 1.005 — clearance, not a hair',
    `breakout_event` UInt8 DEFAULT 0 COMMENT 'The cross itself: close > pivot_line AND prev_close <= pivot_line',
    `breakout_on_volume` UInt8 DEFAULT 0 COMMENT 'breakout with volume >= breakout_volume_mult x avg_vol_50d',
    `pivot_proximity_band` UInt8 DEFAULT 0 COMMENT '2 = within 4% of the pivot, 1 = within 8%, else 0',
    `execution_state` LowCardinality(String) DEFAULT '' COMMENT 'pre_breakout | breakout | early_post_breakout | extended | overextended | damaged | forming | none',
    `lastupdated` DateTime DEFAULT now() COMMENT 'ReplacingMergeTree version column',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (date, ticker)
SETTINGS index_granularity = 8192
COMMENT 'VCP sequence facts (contractions, pivot line, per-leg volume/ATR) plus parameterised flags; the level proxies on screener_price_tech_daily are unchanged.';

-- Managed transform view for target: screener_vcp_pivot_daily
-- =============================================================================
-- TRANSFORM: materialize screener_vcp_pivot_daily from the L7 px spine
-- =============================================================================
-- Reads screener_price_tech_daily, so it runs after it.
--
-- Base length: a base is at most 260 sessions, one year (max_base_bars; owner, 2026-12-21, #1240).
--
-- The swing fold is path-dependent: it carries a running extreme and a confirmation state. Each
-- emitted row therefore folds its own trailing window of trail_bars sessions, ending at that row, and
-- the chunk only selects which rows are written. Two runs that split the dates differently write the
-- same rows, provided the lookback covers the window plus the volume and ATR baseline before it:
-- 520 + 50 = 570 sessions, about 830 calendar days.
--
-- trail_bars is twice max_base_bars so that a base longer than a year is measured at its real length
-- and fails base_qualified. A window as short as the cap would cut such a base to its last year and
-- pass it.
--
-- Memory: the fold takes each bar's high and low as arguments and the steps carry plain arrays, not
-- the bar tuples. Measured read-only on staging, 2026-12-21, every ticker, 2026-12-14..18, 4 threads:
-- 1.92 GiB, 41 s.
--
-- Fold order: condition 1 tests the UPDATED running low (min(plo, low_i)) and condition 2 the updated
-- running high. Testing the stale extreme fails on a bar that sets a new extreme and reverses in the
-- same session; test_wide_bar_known_answer holds that case.
DROP VIEW IF EXISTS xform_screener_vcp_pivot_daily;

CREATE VIEW IF NOT EXISTS xform_screener_vcp_pivot_daily (
    ticker,
    date,
    zigzag_threshold_pct,
    contraction_count,
    contraction_depths,
    leg_depths,
    leg_days,
    leg_highs,
    ignored_legs,
    contraction_depth_last,
    contraction_depth_prev,
    contraction_ratio,
    first_leg_depth,
    base_high,
    base_depth,
    days_in_base,
    last_pivot_low,
    pivot_line,
    pivot_line_date,
    pivot_confirm_date,
    days_since_pivot,
    dist_to_pivot_pct,
    leg_volume_ratios,
    volume_dryup_ratio,
    breakout_volume_ratio,
    leg_atr_ratios,
    depths_descending,
    depths_descending_tol,
    highs_descending,
    highs_descending_tol,
    lows_ascending,
    lows_ascending_tol,
    halving,
    max_contraction_ratio_ok,
    first_leg_deep_enough,
    legs_long_enough,
    base_long_enough,
    base_qualified,
    wide_and_loose,
    has_shakeout,
    volume_dryup_compressing,
    atr_contracting,
    breakout,
    breakout_clear,
    breakout_event,
    breakout_on_volume,
    pivot_proximity_band,
    execution_state
)
COMMENT '{"order":131,"target":"screener_vcp_pivot_daily","sources":["screener_price_tech_daily"],"chunk_size":"1w","max_memory_usage":6500000000,"max_memory_usage_for_user":7000000000,"on_hold":true,"grain":"ticker","lookback":"850d","lookahead_sessions":0,"benchmarks":[],"reads":{"screener_price_tech_daily":["high","low","close","volume","sma200d","avg_vol_50d","atr_14"]}}'
AS
WITH
    -- Parameters of the shipped reference defaults. Kept as literals rather than hidden constants so
    -- the mapping to VcpConfig is auditable in one glance.
    0.05  AS thr_pct,
    0.015 AS level_tolerance,
    0.70  AS max_contraction_ratio,
    0.10  AS first_leg_min_depth,
    5     AS min_contraction_days,
    30    AS base_duration_min,
    0.15  AS wide_and_loose_depth,
    0.005 AS breakout_clearance,
    0.04  AS pre_breakout_pct,
    0.05  AS extended_pct,
    0.50  AS overextended_sma200_pct,
    1.40  AS breakout_volume_mult,
    0.35  AS max_base_depth,
    260   AS max_base_bars,        -- one year
    50    AS volume_baseline_bars,
    40    AS halving_lo,
    160   AS halving_hi,
    125   AS shakeout_factor_pct,
    4     AS max_contractions,
    520   AS trail_bars,           -- twice max_base_bars; see the header

    -- Rows this chunk must publish.
    emit AS
    (
        SELECT ticker, date
        FROM screener_price_tech_daily FINAL
        WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String})
    ),

    -- Every bar of every emitting ticker, ascending. `arraySort` is required: groupArray preserves
    -- scan order, which is not date order.
    bars AS
    (
        SELECT
            ticker,
            arraySort(
                x -> tupleElement(x, 1),
                groupArray(
                    tuple(
                        date,
                        toFloat64(assumeNotNull(high)),
                        toFloat64(assumeNotNull(low)),
                        toFloat64(assumeNotNull(close)),
                        toFloat64(assumeNotNull(volume)),
                        toFloat64(assumeNotNull(avg_vol_50d)),
                        toFloat64(assumeNotNull(atr_14)),
                        toFloat64(assumeNotNull(sma200d))
                    )
                )
            ) AS b
        FROM screener_price_tech_daily FINAL
        WHERE ticker IN (SELECT ticker FROM emit)
          -- Covers trail_bars plus the baseline before it (see the header), for the emitting tickers
          -- only.
          AND date >= toDate({chunk_start_date:String}) - INTERVAL 850 DAY
          -- Upper bound too: without it an EARLY chunk reads from its own lookback all the way to
          -- the present. The 1997 chunk asked for 1997-04-15..2026-09-23, ~62M bars across 8,468
          -- tickers, and blew the memory limit -- the first chunk of the full-history backfill.
          -- Bounding at the chunk end is also more correct: a point-in-time fold must never read
          -- past the rows it is emitting.
          AND date <= toDate({chunk_end_date:String})
        GROUP BY ticker
    ),

    -- Per-ticker bar/volume/ATR arrays. The zigzag fold itself runs per emitted row over the
    -- trailing `trail_bars` window (in `exploded` below), which is what makes the transform
    -- chunk-invariant: every emitted date's pivot history is computed from exactly the same
    -- trailing bars regardless of where the populate chunk began.
    folded AS
    (
        SELECT
            ticker,
            -- One plain array per input, built once per ticker. The steps below carry only what they
            -- read: carrying the bar tuples (b) copied all eight fields of every bar into every
            -- emitted row.
            arrayMap(v -> tupleElement(v, 1), b) AS dates,
            arrayMap(v -> tupleElement(v, 2), b) AS highs,
            arrayMap(v -> tupleElement(v, 3), b) AS lows,
            arrayMap(v -> tupleElement(v, 4), b) AS closes,
            arrayMap(v -> tupleElement(v, 5), b) AS vols,
            arrayMap(v -> tupleElement(v, 6), b) AS base_vols,
            arrayMap(v -> tupleElement(v, 7), b) AS atrs,
            arrayMap(v -> tupleElement(v, 8), b) AS sma200s
        FROM bars
    ),

    -- One row per (ticker, bar): the derivation runs per emitted bar, over the pivots *confirmed by
    -- then*, which is exactly the reference's point-in-time contract.
    exploded AS
    (
        SELECT
            ticker,
            dates,
            vols,
            atrs,
            pos,
            greatest(1, toInt64(pos) - trail_bars + 1) AS wstart,
            dates[pos] AS date,
            closes[pos] AS close,
            vols[pos] AS volume,
            base_vols[pos] AS avg_vol_50d,
            sma200s[pos] AS sma200d,
            if(pos > 1, closes[pos - 1], closes[pos]) AS prev_close,
            -- Trailing-window fold: seeded from the bar at wstart and iterated to pos, so every pivot
            -- it emits is already confirmed by pos and needs no further filter.
            tupleElement(
                arrayFold(
                    (acc, hi, lo, i) -> multiIf(
                        tupleElement(acc, 1) = 0,
                          multiIf(
                            hi >= if(lo < tupleElement(acc, 6), lo, tupleElement(acc, 6)) * (1 + thr_pct),
                              (toInt8(1), toUInt32(i), hi,
                               if(hi > tupleElement(acc, 4), hi, tupleElement(acc, 4)),
                               if(hi > tupleElement(acc, 4), toUInt32(i), tupleElement(acc, 5)),
                               if(lo < tupleElement(acc, 6), lo, tupleElement(acc, 6)),
                               if(lo < tupleElement(acc, 6), toUInt32(i), tupleElement(acc, 7)),
                               arrayPushBack(tupleElement(acc, 8),
                                 tuple(CAST('low' AS String),
                                       if(lo < tupleElement(acc, 6), toUInt32(i), tupleElement(acc, 7)),
                                       if(lo < tupleElement(acc, 6), lo, tupleElement(acc, 6)),
                                       toUInt32(i)))),
                            lo <= if(hi > tupleElement(acc, 4), hi, tupleElement(acc, 4)) * (1 - thr_pct),
                              (toInt8(-1), toUInt32(i), lo,
                               if(hi > tupleElement(acc, 4), hi, tupleElement(acc, 4)),
                               if(hi > tupleElement(acc, 4), toUInt32(i), tupleElement(acc, 5)),
                               if(lo < tupleElement(acc, 6), lo, tupleElement(acc, 6)),
                               if(lo < tupleElement(acc, 6), toUInt32(i), tupleElement(acc, 7)),
                               arrayPushBack(tupleElement(acc, 8),
                                 tuple(CAST('high' AS String),
                                       if(hi > tupleElement(acc, 4), toUInt32(i), tupleElement(acc, 5)),
                                       if(hi > tupleElement(acc, 4), hi, tupleElement(acc, 4)),
                                       toUInt32(i)))),
                              (toInt8(0), tupleElement(acc, 2), tupleElement(acc, 3),
                               if(hi > tupleElement(acc, 4), hi, tupleElement(acc, 4)),
                               if(hi > tupleElement(acc, 4), toUInt32(i), tupleElement(acc, 5)),
                               if(lo < tupleElement(acc, 6), lo, tupleElement(acc, 6)),
                               if(lo < tupleElement(acc, 6), toUInt32(i), tupleElement(acc, 7)),
                               tupleElement(acc, 8))
                          ),
                        tupleElement(acc, 1) = 1,
                          if(hi > tupleElement(acc, 3),
                             (toInt8(1), toUInt32(i), hi,
                              tupleElement(acc, 4), tupleElement(acc, 5), tupleElement(acc, 6), tupleElement(acc, 7), tupleElement(acc, 8)),
                             if(lo <= tupleElement(acc, 3) * (1 - thr_pct),
                                (toInt8(-1), toUInt32(i), lo,
                                 tupleElement(acc, 4), tupleElement(acc, 5), tupleElement(acc, 6), tupleElement(acc, 7),
                                 arrayPushBack(tupleElement(acc, 8),
                                   tuple(CAST('high' AS String), tupleElement(acc, 2), tupleElement(acc, 3), toUInt32(i)))),
                                acc)),
                          if(lo < tupleElement(acc, 3),
                             (toInt8(-1), toUInt32(i), lo,
                              tupleElement(acc, 4), tupleElement(acc, 5), tupleElement(acc, 6), tupleElement(acc, 7), tupleElement(acc, 8)),
                             if(hi >= tupleElement(acc, 3) * (1 + thr_pct),
                                (toInt8(1), toUInt32(i), hi,
                                 tupleElement(acc, 4), tupleElement(acc, 5), tupleElement(acc, 6), tupleElement(acc, 7),
                                 arrayPushBack(tupleElement(acc, 8),
                                   tuple(CAST('low' AS String), tupleElement(acc, 2), tupleElement(acc, 3), toUInt32(i)))),
                                acc))
                    ),
                    -- Iterate from the SECOND bar of the trailing window, exactly as the
                    -- reference does over 0-based bars: folding from the first index would let
                    -- the opening bar confirm a pivot at itself.
                    -- Each bar's high and low are folded as arguments, not looked up inside the lambda:
                    -- a lambda that captures an array copies all of it for every folded bar.
                    arraySlice(highs, toUInt64(wstart + 1), toUInt64(pos - wstart)),
                    arraySlice(lows, toUInt64(wstart + 1), toUInt64(pos - wstart)),
                    arraySlice(arrayEnumerate(dates), toUInt64(wstart + 1), toUInt64(pos - wstart)),
                    -- Seeded with the WINDOW's first bar high/low (phi = highs[wstart],
                    -- plo = lows[wstart]) — positions stay absolute indices into the ticker's arrays.
                    (toInt8(0), toUInt32(wstart), highs[wstart],
                     highs[wstart], toUInt32(wstart),
                     lows[wstart], toUInt32(wstart),
                     CAST([] AS Array(Tuple(String, UInt32, Float64, UInt32))))
                ),
                8
            ) AS pv
        FROM folded
        -- Only the chunk's own bars are exploded. The fold still processes the trailing window per
        -- emitted bar (path-dependent), but exploding all bars materialised ~31M rows for a
        -- one-week chunk. Pure optimisation: identical emitted rows, far fewer of them.
        ARRAY JOIN arrayFilter(
            i -> dates[i] >= toDate({chunk_start_date:String})
                 AND dates[i] <= toDate({chunk_end_date:String}),
            arrayEnumerate(dates)
        ) AS pos
    ),

    -- High→low leg starts. The `if` guards the neighbour lookup: ClickHouse does not guarantee
    -- short-circuit evaluation, so an unguarded pivots[i+1] would be an out-of-bounds read.
    legged AS
    (
        SELECT
            *,
            arrayFilter(
                i -> if(i < length(pv),
                        tupleElement(pv[i], 1) = 'high' AND tupleElement(pv[i + 1], 1) = 'low',
                        toUInt8(0)),
                arrayEnumerate(pv)
            ) AS leg_starts
        FROM exploded
    ),

    -- Every completed leg as (depth, high_price, low_price, high_pos, low_pos).
    legs AS
    (
        SELECT
            *,
            arrayMap(
                i -> tuple(
                    (tupleElement(pv[i], 3) - tupleElement(pv[i + 1], 3)) / tupleElement(pv[i], 3),
                    tupleElement(pv[i], 3),
                    tupleElement(pv[i + 1], 3),
                    tupleElement(pv[i], 2),
                    tupleElement(pv[i + 1], 2)
                ),
                leg_starts
            ) AS all_legs
        FROM legged
    ),

    -- The counted window: the newest `max_contractions` legs (Node D's 2-4). No noise floor in v1
    -- (VcpConfig.min_leg_depth defaults to 0), so counted == all_legs.
    counted AS
    (
        SELECT
            *,
            arraySlice(all_legs, -1 * max_contractions) AS c_legs,
            arrayMap(x -> tupleElement(x, 1), arraySlice(all_legs, -1 * max_contractions)) AS depths
        FROM legs
    ),

    -- Last confirmed swing high = the pivot line (the level to break).
    pivot_line AS
    (
        SELECT
            *,
            arraySlice(arrayFilter(p -> tupleElement(p, 1) = 'high', pv), -1) AS ph
        FROM counted
    ),

    derived AS
    (
        SELECT
            ticker,
            date,
            dates,
            pos,
            close,
            prev_close,
            volume,
            avg_vol_50d,
            sma200d,
            pv,
            all_legs,
            c_legs,
            depths,
            length(depths) AS n,
            -- Gated on n >= 1 for the same reason the reference returns early when it has no completed
            -- leg: without a contraction there is no base, so there is no meaningful pivot line. Left
            -- ungated, the SQL publishes a level the reference reports as None (and every dependent
            -- column — distance, proximity band, breakout flags, execution state — diverges with it).
            if(n >= 1 AND length(ph) > 0, tupleElement(ph[1], 3), NULL) AS piv_price,
            if(n >= 1 AND length(ph) > 0, tupleElement(ph[1], 2), NULL) AS piv_pos,
            if(n >= 1 AND length(ph) > 0, tupleElement(ph[1], 4), NULL) AS piv_confirm,
            -- per-leg volume ratios: leg mean over the 50-bar baseline at the leg's start.
            -- Plain Array(Nullable(Float64)) — not an array of tuples: the flags index it directly.
            arrayMap(
                l -> arrayAvg(arraySlice(vols,
                                         toUInt32(tupleElement(l, 4)),
                                         toUInt32(tupleElement(l, 5) - tupleElement(l, 4) + 1)))
                     / nullIf(arrayAvg(arraySlice(vols,
                                         toUInt32(greatest(1, toInt32(tupleElement(l, 4)) - volume_baseline_bars)),
                                         toUInt32(tupleElement(l, 4) - greatest(1, toInt32(tupleElement(l, 4)) - volume_baseline_bars) + 1))), 0),
                c_legs
            ) AS vol_ratios,
            -- per-leg ATR envelope ratios, same shape
            arrayMap(
                l -> arrayAvg(arraySlice(atrs,
                                         toUInt32(tupleElement(l, 4)),
                                         toUInt32(tupleElement(l, 5) - tupleElement(l, 4) + 1)))
                     / nullIf(arrayAvg(arraySlice(atrs,
                                         toUInt32(greatest(1, toInt32(tupleElement(l, 4)) - volume_baseline_bars)),
                                         toUInt32(tupleElement(l, 4) - greatest(1, toInt32(tupleElement(l, 4)) - volume_baseline_bars) + 1))), 0),
                c_legs
            ) AS atr_ratios
        FROM pivot_line
    ),

    flags AS
    (
        SELECT
            *,
            -- shape relations, strict and LMW-tolerance variants
            -- Every relational flag is guarded on arity, because `arrayAll` over an empty range is
            -- vacuously TRUE while the reference fails CLOSED (its early return leaves the defaults,
            -- all False). Without the guard, 0- and 1-leg rows claim properties they cannot have.
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 1) < tupleElement(c_legs[i], 1),
                     range(1, n))) AS depths_descending,
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 1) <= tupleElement(c_legs[i], 1) * (1 + level_tolerance),
                     range(1, n))) AS depths_descending_tol,
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 2) < tupleElement(c_legs[i], 2),
                     range(1, n))) AS highs_descending,
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 2) <= tupleElement(c_legs[i], 2) * (1 + level_tolerance),
                     range(1, n))) AS highs_descending_tol,
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 3) > tupleElement(c_legs[i], 3),
                     range(1, n))) AS lows_ascending,
            toUInt8(n >= 1 AND arrayAll(i -> tupleElement(c_legs[i + 1], 3) >= tupleElement(c_legs[i], 3) * (1 - level_tolerance),
                     range(1, n))) AS lows_ascending_tol,
            toUInt8(n >= 2 AND arrayAll(i -> tupleElement(c_legs[i + 1], 1) <= tupleElement(c_legs[i], 1) * max_contraction_ratio,
                     range(1, n))) AS max_contraction_ratio_ok,
            toUInt8(n >= 2 AND arrayAll(i -> tupleElement(c_legs[i + 1], 1) <= tupleElement(c_legs[i], 1) * shakeout_factor_pct / 100,
                     range(1, n))) AS no_leg_deeper_than_prev_x,
            if(n >= 2,
               tupleElement(c_legs[n], 1) / nullIf(tupleElement(c_legs[n - 1], 1), 0),
               NULL) AS ratio,
            if(n >= 1, tupleElement(c_legs[1], 1), NULL) AS first_depth,
            if(n >= 1, tupleElement(c_legs[n], 1), NULL) AS last_depth,
            if(n >= 2, tupleElement(c_legs[n - 1], 1), NULL) AS prev_depth,
            if(n >= 1, tupleElement(c_legs[1], 2), NULL) AS base_high,
            if(n >= 1, tupleElement(c_legs[n], 3), NULL) AS last_low,
            if(n >= 1, pos - tupleElement(c_legs[1], 4), 0) AS days_in_base,
            arrayMap(x -> toUInt16(tupleElement(x, 5) - tupleElement(x, 4)), c_legs) AS leg_day_counts,
            arrayMap(x -> tupleElement(x, 2), c_legs) AS leg_high_prices,
            toUInt16(0) AS ignored_legs,   -- v1: no noise floor configured, so nothing is ignored
            -- volume / ATR contraction sequences: same arity guard, and the reference requires
            -- len(ratios) >= 2 before it will call either sequence contracting.
            toUInt8(length(vol_ratios) >= 2 AND arrayAll(i -> ifNull(vol_ratios[i + 1], 1e18) < ifNull(vol_ratios[i], -1e18),
                     range(1, length(vol_ratios)))) AS volume_dryup_compressing,
            toUInt8(length(atr_ratios) >= 2 AND arrayAll(i -> ifNull(atr_ratios[i + 1], 1e18) < ifNull(atr_ratios[i], -1e18),
                     range(1, length(atr_ratios)))) AS atr_contracting
        FROM derived
    )

SELECT
    ticker AS ticker,
    date AS date,
    thr_pct AS zigzag_threshold_pct,
    toUInt8(n) AS contraction_count,
    arrayMap(x -> toFloat32(x), depths) AS contraction_depths,
    arrayMap(x -> toFloat32(tupleElement(x, 1)), all_legs) AS leg_depths,   -- every leg, incl. any beyond the counted window
    arrayMap(x -> toFloat32(x), leg_day_counts) AS leg_days,
    arrayMap(x -> toFloat32(x), leg_high_prices) AS leg_highs,
    toUInt8(ignored_legs) AS ignored_legs,
    if(last_depth IS NULL, NULL, toFloat32(last_depth)) AS contraction_depth_last,
    if(prev_depth IS NULL, NULL, toFloat32(prev_depth)) AS contraction_depth_prev,
    if(ratio IS NULL, NULL, toFloat32(ratio)) AS contraction_ratio,
    if(first_depth IS NULL, NULL, toFloat32(first_depth)) AS first_leg_depth,
    if(base_high IS NULL, NULL, toFloat32(base_high)) AS base_high,
    if(last_low IS NULL, NULL, toFloat32((base_high - last_low) / base_high)) AS base_depth,
    toUInt16(days_in_base) AS days_in_base,
    if(last_low IS NULL, NULL, toFloat32(last_low)) AS last_pivot_low,
    if(piv_price IS NULL, NULL, toFloat32(piv_price)) AS pivot_line,
    if(piv_pos IS NULL, NULL, dates[piv_pos]) AS pivot_line_date,
    if(piv_confirm IS NULL, NULL, dates[piv_confirm]) AS pivot_confirm_date,
    if(piv_pos IS NULL, NULL, toUInt16(pos - piv_pos)) AS days_since_pivot,
    if(piv_price IS NULL, NULL, toFloat32(close / piv_price - 1)) AS dist_to_pivot_pct,
    arrayMap(x -> toFloat32(assumeNotNull(x)), vol_ratios) AS leg_volume_ratios,
    if(length(vol_ratios) = 0, NULL, toFloat32(assumeNotNull(vol_ratios[length(vol_ratios)]))) AS volume_dryup_ratio,
    if(avg_vol_50d > 0, toFloat32(volume / avg_vol_50d), NULL) AS breakout_volume_ratio,
    arrayMap(x -> toFloat32(assumeNotNull(x)), atr_ratios) AS leg_atr_ratios,
    toUInt8(depths_descending) AS depths_descending,
    toUInt8(depths_descending_tol) AS depths_descending_tol,
    toUInt8(highs_descending) AS highs_descending,
    toUInt8(highs_descending_tol) AS highs_descending_tol,
    toUInt8(lows_ascending) AS lows_ascending,
    toUInt8(lows_ascending_tol) AS lows_ascending_tol,
    toUInt8(if(n >= 2, ratio >= halving_lo / 100 AND ratio <= halving_hi / 100, 0)) AS halving,
    toUInt8(n >= 2 AND max_contraction_ratio_ok) AS max_contraction_ratio_ok,
    toUInt8(first_depth >= first_leg_min_depth) AS first_leg_deep_enough,
    toUInt8(length(leg_day_counts) > 0 AND arrayAll(d -> d >= min_contraction_days, leg_day_counts)) AS legs_long_enough,
    toUInt8(days_in_base >= base_duration_min) AS base_long_enough,
    toUInt8(n >= 2 AND (base_high - last_low) / base_high <= max_base_depth AND days_in_base <= max_base_bars) AS base_qualified,
    toUInt8(last_depth > wide_and_loose_depth) AS wide_and_loose,
    toUInt8(n >= 2 AND NOT no_leg_deeper_than_prev_x) AS has_shakeout,
    toUInt8(volume_dryup_compressing) AS volume_dryup_compressing,
    toUInt8(atr_contracting) AS atr_contracting,
    toUInt8(piv_price IS NOT NULL AND close > piv_price) AS breakout,
    toUInt8(piv_price IS NOT NULL AND close > piv_price * (1 + breakout_clearance)) AS breakout_clear,
    toUInt8(piv_price IS NOT NULL AND close > piv_price AND prev_close <= piv_price) AS breakout_event,
    toUInt8(piv_price IS NOT NULL AND close > piv_price
            AND avg_vol_50d > 0 AND volume / avg_vol_50d >= breakout_volume_mult) AS breakout_on_volume,
    toUInt8(if(piv_price IS NULL, 0,
               multiIf(abs(close / piv_price - 1) <= 0.04, 2,
                       abs(close / piv_price - 1) <= 0.08, 1, 0))) AS pivot_proximity_band,
    -- Lifecycle state. Order matters: damage and blow-off dominate, because a damaged base or a name
    -- 50% past its 200-day average is not a buy point at any price. has_shakeout is reported as a
    -- flag but does NOT by itself damage the base (decision dec-f8739dd6e92867ec).
    multiIf(
        n = 0 OR piv_price IS NULL, 'none',
        last_depth > wide_and_loose_depth, 'damaged',
        NOT (n >= 2 AND (base_high - last_low) / base_high <= max_base_depth AND days_in_base <= max_base_bars), 'forming',
        sma200d > 0 AND close > sma200d * (1 + overextended_sma200_pct), 'overextended',
        close > piv_price AND prev_close <= piv_price, 'breakout',
        close > piv_price, if(close / piv_price - 1 > extended_pct, 'extended', 'early_post_breakout'),
        close / piv_price - 1 >= -pre_breakout_pct, 'pre_breakout',
        'forming'
    ) AS execution_state
FROM flags
WHERE date BETWEEN toDate({chunk_start_date:String}) AND toDate({chunk_end_date:String});
