-- Weekly Metrics Derived Table
-- This table stores weekly lagged metrics, Weinstein stages, and other derived indicators
-- that require access to previously calculated weekly values. It includes weekly-based
-- Weinstein stage detection and other weekly momentum indicators.
-- Data is populated by the weekly metrics derived transform scripts.

CREATE TABLE IF NOT EXISTS weekly_metrics_derived
(
    `ticker` String COMMENT 'Stock ticker symbol',
    `date` Date COMMENT 'Start of the week (Monday)',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'Timestamp of the last update to this record',
    `sma20w_slope` Nullable(Float64) COMMENT '1-week slope of 20-week SMA',
    `sma30w_slope` Nullable(Float64) COMMENT '1-week slope of 30-week SMA',
    `sma50w_slope` Nullable(Float64) COMMENT '1-week slope of 50-week SMA',
    `sma20w_slope_4w` Nullable(Float64) COMMENT '4-week slope of 20-week SMA',
    `sma50w_slope_4w` Nullable(Float64) COMMENT '4-week slope of 50-week SMA',
    `trend_strength_10w_20w` Nullable(Float64) COMMENT 'Trend strength between 10w and 20w SMAs (ADX-like)',
    `trend_strength_20w_50w` Nullable(Float64) COMMENT 'Trend strength between 20w and 50w SMAs',
    `momentum_4w` Nullable(Float64) COMMENT '4-week momentum: (current_week_close / 4_weeks_ago_close) - 1',
    `momentum_8w` Nullable(Float64) COMMENT '8-week momentum: (current_week_close / 8_weeks_ago_close) - 1',
    `momentum_12w` Nullable(Float64) COMMENT '12-week momentum: (current_week_close / 12_weeks_ago_close) - 1',
    `momentum_26w` Nullable(Float64) COMMENT '26-week momentum: (current_week_close / 26_weeks_ago_close) - 1',
    `momentum_acceleration_4w` Nullable(Float64) COMMENT 'Acceleration of 4-week momentum: current - previous',
    `momentum_acceleration_8w` Nullable(Float64) COMMENT 'Acceleration of 8-week momentum: current - previous',
    `momentum_acceleration_12w` Nullable(Float64) COMMENT 'Acceleration of 12-week momentum: current - previous',
    `macd_line` Nullable(Float64) COMMENT 'MACD Line: EMA(12) - EMA(26) using weekly data',
    `macd_signal` Nullable(Float64) COMMENT 'MACD Signal Line: EMA(9) of MACD Line using weekly data',
    `macd_histogram` Nullable(Float64) COMMENT 'MACD Histogram: MACD Line - Signal Line using weekly data',
    `rsi14w` Nullable(Float64) COMMENT 'Weekly RSI (14-period) calculated from weekly data',
    `stoch_k_14w` Nullable(Float64) COMMENT 'Weekly Stochastic Oscillator %K (14-period)',
    `stoch_d_14w` Nullable(Float64) COMMENT 'Weekly Stochastic Oscillator %D (3-period SMA of %K)',
    `williams_r_14w` Nullable(Float64) COMMENT 'Weekly Williams %R (14-period)',
    `bb20w_middle` Nullable(Float64) COMMENT '20-week Bollinger Band middle line (SMA)',
    `bb20w_upper` Nullable(Float64) COMMENT '20-week Bollinger Band upper line (+2 std dev)',
    `bb20w_lower` Nullable(Float64) COMMENT '20-week Bollinger Band lower line (-2 std dev)',
    `bb20w_width` Nullable(Float64) COMMENT 'Bollinger Band width: (upper - lower) / middle',
    `bb20w_position` Nullable(Float64) COMMENT 'Price position within BB: (close - lower) / (upper - lower)',
    `wcr_pct` Nullable(Float64) COMMENT 'Weekly Closing Range as a percentage. (close-low)/(high-low). 100% is a close at the high.',
    `atr_10w_pct` Nullable(Float64) COMMENT '10-week Average True Range as a percentage of the weekly closing price.',
    `perf_1w` Nullable(Float64) COMMENT '1-week split-adjusted price return ((close / lag(close, 1)) - 1)',
    `perf_4w` Nullable(Float64) COMMENT '4-week split-adjusted price return ((close / lag(close, 4)) - 1)',
    `perf_8w` Nullable(Float64) COMMENT '8-week price performance: (current_week_close / 8_weeks_ago_close - 1)',
    `perf_12w` Nullable(Float64) COMMENT '12-week price performance: (current_week_close / 12_weeks_ago_close - 1)',
    `perf_26w` Nullable(Float64) COMMENT '26-week price performance: (current_week_close / 26_weeks_ago_close - 1)',
    `total_return_1w` Nullable(Float64) COMMENT 'Dividend-adjusted 1-week total return from closeadj.',
    `total_return_4w` Nullable(Float64) COMMENT 'Dividend-adjusted 4-week total return from closeadj.',
    `total_return_8w` Nullable(Float64) COMMENT 'Dividend-adjusted 8-week total return from closeadj.',
    `total_return_12w` Nullable(Float64) COMMENT 'Dividend-adjusted 12-week total return from closeadj.',
    `total_return_26w` Nullable(Float64) COMMENT 'Dividend-adjusted 26-week total return from closeadj.',
    `perf_1w_acceleration` Nullable(Float64) COMMENT 'Acceleration of 1-week performance',
    `perf_4w_acceleration` Nullable(Float64) COMMENT 'Acceleration of 4-week performance',
    `perf_8w_acceleration` Nullable(Float64) COMMENT 'Acceleration of 8-week performance',
    `perf_12w_acceleration` Nullable(Float64) COMMENT 'Acceleration of 12-week performance',
    `stage_code` Nullable(String) COMMENT 'Weekly market stage with its letter, 1A to 4B, from the 30-week average, its 8-week change and the side of it the close is on. Reads completed weeks only. Unknown when the average or that change is unknown.',
    `stage_duration` Nullable(UInt16) COMMENT 'Completed weeks in the current stage, across a change of letter. Unknown when the stage is unknown or its start is not in the history.',
    `stage_transition_state` Tuple(
        UInt8,
        UInt8,
        UInt16,
        UInt16,
        Float64,
        Float64,
        Float64,
        UInt8) COMMENT 'Internal state the next weekly chunk resumes from: stage number, letter, weeks in the stage and in the code (0 while unknown), steepest slope, highest and lowest close of the stage, and whether the week has an average and a slope.',
    `build_id` UInt64 DEFAULT 0 COMMENT 'Populate run that wrote the row (ADR 0068 rule 10); 0 for a row written outside the populate'
)
ENGINE = ReplacingMergeTree(lastupdated)
PARTITION BY toYYYYMM(date)
ORDER BY (ticker, date)
SETTINGS index_granularity = 8192;

-- Derived Weekly Metrics Transform
-- Populates weekly_metrics_derived with derived indicators calculated from the base weekly_metrics table.
-- This includes EMAs, MACD, Bollinger Bands, momentum, performance, volatility, and oscillator metrics.
-- Expects SQL variables: chunk_start_date, chunk_end_date, and the work_* numbers that name the chunk's tickers in lineage_work
--
DROP VIEW IF EXISTS xform_weekly_metrics_derived;

CREATE VIEW IF NOT EXISTS xform_weekly_metrics_derived (
    ticker,
    date,
    lastupdated,
    sma20w_slope,
    sma30w_slope,
    sma50w_slope,
    sma20w_slope_4w,
    sma50w_slope_4w,
    trend_strength_10w_20w,
    trend_strength_20w_50w,
    momentum_4w,
    momentum_8w,
    momentum_12w,
    momentum_26w,
    momentum_acceleration_4w,
    momentum_acceleration_8w,
    momentum_acceleration_12w,
    perf_1w,
    perf_4w,
    perf_8w,
    perf_12w,
    perf_26w,
    total_return_1w,
    total_return_4w,
    total_return_8w,
    total_return_12w,
    total_return_26w,
    perf_1w_acceleration,
    perf_4w_acceleration,
    perf_8w_acceleration,
    perf_12w_acceleration,
    macd_line,
    macd_signal,
    macd_histogram,
    rsi14w,
    stoch_k_14w,
    stoch_d_14w,
    williams_r_14w,
    bb20w_middle,
    bb20w_upper,
    bb20w_lower,
    bb20w_width,
    bb20w_position,
    wcr_pct,
    atr_10w_pct,
    stage_code,
    stage_duration,
    stage_transition_state
)
COMMENT '{"order":4,"target":"weekly_metrics_derived","sources":["weekly_metrics","ema_weekly"],"chunk_size":"6m","grain":"ticker","lookback":"all","lookahead_sessions":0,"benchmarks":[],"reads":{"weekly_metrics":["high","low","close","closeadj","sma10w","sma20w","sma30w","sma50w","weekly_tr"],"ema_weekly":["ema12w","ema26w"],"weekly_metrics_derived":["lastupdated","stage_transition_state"]}}'
AS
WITH
-- The weekly market stage (ADR 0138 rules 2, 4 and 5), one completed week at a time. ClickHouse
-- lambdas have no local names, so a week runs five steps and element 9 carries a step's answer to
-- the next one.
--   state: 1 stage number, 2 letter (1 A, 2 B), 3 weeks in the stage, 4 weeks in the code (both 0
--          while unknown), 5 steepest slope of the stage, 6 and 7 its highest and lowest close,
--          8 whether the week has an average and a slope (1 no, 2 yes), 9 scratch, 10 output rows
--   week:  1 date, 2 close, 3 slope, 4 has an average and a slope, 5 direction of the average
--          (1 rising, -1 falling, 0 flat), 6 close above the average, 7 belongs to this chunk
    (state, step, week) -> multiIf(
        -- The stage this week reads. A week without an average or a slope reads none, and the
        -- next stage then has to start from a 2 or a 4.
        step = 1,
            (state.1, state.2, state.3, state.4, state.5, state.6, state.7, state.8,
             multiIf(
                 week.4 = 0, toUInt8(0),
                 week.5 = 1 AND week.6 = 1, toUInt8(2),
                 week.5 = -1 AND week.6 = 0, toUInt8(4),
                 state.1 = 2 AND week.5 != 1, toUInt8(3),
                 state.1 = 4 AND week.5 != -1, toUInt8(1),
                 state.1
             ),
             state.10),
        -- No stage, a stage that begins (its age is known only if the week before had an average
        -- and a slope), or one more week of the same stage.
        step = 2,
            multiIf(
                state.9 = 0,
                    (toUInt8(0), toUInt8(0), toUInt16(0), toUInt16(0), toFloat64(0), toFloat64(0), toFloat64(0),
                     toUInt8(if(week.4 = 1, 2, 1)), state.9, state.10),
                state.9 != state.1,
                    (state.9, toUInt8(1), toUInt16(state.8 = 2), toUInt16(state.8 = 2), week.3, week.2, week.2,
                     toUInt8(2), state.9, state.10),
                (state.1, state.2,
                 toUInt16(if(state.3 > 0, state.3 + 1, 0)), toUInt16(if(state.4 > 0, state.4 + 1, 0)),
                 state.5, greatest(state.6, week.2), least(state.7, week.2), toUInt8(2), state.9, state.10)
            ),
        -- The letter. Stages 2 and 4 compare the slope with the steepest one of the stage, and a
        -- new steepest slope goes back to A. Stages 1 and 3 move to B once, from the 5th week.
        step = 3,
            (state.1, state.2, state.3, state.4,
             multiIf(state.1 = 2, greatest(state.5, week.3), state.1 = 4, least(state.5, week.3), state.5),
             state.6, state.7, state.8,
             multiIf(
                 (state.1 = 2 AND week.3 > state.5) OR (state.1 = 4 AND week.3 < state.5), toUInt8(1),
                 (state.1 = 2 AND week.3 < state.5 / 2) OR (state.1 = 4 AND week.3 > state.5 / 2), toUInt8(2),
                 state.1 = 1 AND state.3 >= 5 AND week.6 = 1 AND state.6 > state.7
                     AND (week.2 - state.7) * 3 >= (state.6 - state.7) * 2, toUInt8(2),
                 state.1 = 3 AND state.3 >= 5 AND week.6 = 0 AND state.6 > state.7
                     AND (week.2 - state.7) * 3 <= state.6 - state.7, toUInt8(2),
                 state.2
             ),
             state.10),
        -- A change of letter is week 1 of the new code.
        step = 4,
            (state.1, state.9, state.3, toUInt16(if(state.9 != state.2, 1, state.4)),
             state.5, state.6, state.7, state.8, state.9, state.10),
        -- Step 5 writes the week, if it is one of the chunk's.
        (state.1, state.2, state.3, state.4, state.5, state.6, state.7, state.8, state.9,
         if(week.7 = 1,
            arrayPushBack(state.10, (week.1, (state.1, state.2, state.3, state.4, state.5, state.6, state.7, state.8))),
            state.10))
    ) AS stage_week_step,
-- Step 1: Get base weekly data and add lagged values needed for subsequent calculations.
base_data AS (
    SELECT
        *,
        lagInFrame(close, 1) OVER (PARTITION BY ticker ORDER BY date) AS close_lag1,
        lagInFrame(closeadj, 1) OVER (PARTITION BY ticker ORDER BY date) AS closeadj_lag1,
        lagInFrame(closeadj, 4) OVER (PARTITION BY ticker ORDER BY date) AS closeadj_lag4,
        lagInFrame(closeadj, 8) OVER (PARTITION BY ticker ORDER BY date) AS closeadj_lag8,
        lagInFrame(closeadj, 12) OVER (PARTITION BY ticker ORDER BY date) AS closeadj_lag12,
        lagInFrame(closeadj, 26) OVER (PARTITION BY ticker ORDER BY date) AS closeadj_lag26,
        lagInFrame(sma20w, 1) OVER (PARTITION BY ticker ORDER BY date) AS sma20w_lag1,
        lagInFrame(sma30w, 1) OVER (PARTITION BY ticker ORDER BY date) AS sma30w_lag1,
        lagInFrame(sma50w, 1) OVER (PARTITION BY ticker ORDER BY date) AS sma50w_lag1,
        lagInFrame(sma20w, 4) OVER (PARTITION BY ticker ORDER BY date) AS sma20w_lag4,
        lagInFrame(sma50w, 4) OVER (PARTITION BY ticker ORDER BY date) AS sma50w_lag4
    FROM (
        -- The weekly EMAs live in ema_weekly (ADR 0126), keyed like weekly_metrics by (ticker, Monday).
        SELECT wm.*, ew.ema12w AS ema12w, ew.ema26w AS ema26w
        FROM weekly_metrics AS wm FINAL
        LEFT JOIN (
            SELECT ticker, date, ema12w, ema26w
            FROM ema_weekly FINAL
            WHERE date BETWEEN toMonday(CAST({chunk_start_date:String}, 'Date')) - INTERVAL 400 DAY AND toMonday(CAST({chunk_end_date:String}, 'Date'))
              AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
        ) AS ew ON ew.ticker = wm.ticker AND ew.date = wm.date
        WHERE wm.date BETWEEN toMonday(CAST({chunk_start_date:String}, 'Date')) - INTERVAL 400 DAY AND toMonday(CAST({chunk_end_date:String}, 'Date'))
          AND wm.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    )
),

-- Step 2: Calculate MACD line, ATR, and Bollinger Band standard deviation.
metrics_step2 AS (
    SELECT
        *,
        (ema12w - ema26w) AS macd_line,
        avg(weekly_tr) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS atr_10w,
        stddevSamp(close) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS bb_stddev
    FROM base_data
),

-- Step 3: Calculate MACD Signal line: the 9-week EMA of the MACD line, alpha = 2/10, as the
-- stored EMAs compute it (213-schema-ema_weekly.sql; ADR 0057 rule 2): a recursive fold over
-- the ticker's whole series of non-NULL MACD values up to the chunk end, seeded with the SMA of
-- its first 9 non-NULL MACD values on the 9th, NULL before it (0003). The seed is this file's
-- choice (#1266): 0057 states the stored EMAs' seed, not the signal line's. Like the weekly
-- EMAs it recomputes the whole series each run (#1266; #1265 measures resuming from the stored
-- value). Closed form and centring as in 213-schema-ema_weekly.sql:
--   E(m) = beta^(m-c) * (A * beta^c + alpha * sum over 0 < j <= m of x(j) * beta^(c-j)).
macd_signal_series AS (
    SELECT ticker, date, x,
           toInt64(k) - 9 AS m9,
           intDiv(toInt64(max(k) OVER (PARTITION BY ticker)), 2) AS c,
           maxIf(sma9, k = 9) OVER (PARTITION BY ticker) AS a9
    FROM (
        SELECT ticker, date, x, k,
               avg(x) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 8 PRECEDING AND CURRENT ROW) AS sma9
        FROM (
            SELECT ticker, date, toFloat64(assumeNotNull(ema12w - ema26w)) AS x,
                   row_number() OVER (PARTITION BY ticker ORDER BY date) AS k
            FROM ema_weekly FINAL
            WHERE date <= toMonday(CAST({chunk_end_date:String}, 'Date'))
              AND ema12w IS NOT NULL AND ema26w IS NOT NULL
              AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
        )
    )
),
macd_signal_by_week AS (
    SELECT ticker, date,
           if(m9 < 0, CAST(NULL AS Nullable(Float64)),
              CAST(pow(1 - 2 / 10, m9 - c) * (a9 * pow(1 - 2 / 10, c)
                   + 2 / 10 * sum(if(m9 > 0, x * pow(1 - 2 / 10, c - m9), 0)) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW))
                   AS Nullable(Float64))) AS macd_signal
    FROM macd_signal_series
    -- The join below reads only the weeks base_data reads. QUALIFY drops the earlier weeks
    -- after the running sum, so each kept value still folds the whole history.
    QUALIFY date >= toMonday(CAST({chunk_start_date:String}, 'Date')) - INTERVAL 400 DAY
),
metrics_step3 AS (
    SELECT
        s2.*,
        sig.macd_signal AS macd_signal
    FROM metrics_step2 AS s2
    LEFT JOIN macd_signal_by_week AS sig ON sig.ticker = s2.ticker AND sig.date = s2.date
),

-- Step 4: Calculate performance, momentum, and final MACD histogram.
metrics_step4 AS (
    SELECT
        *,
        (macd_line - macd_signal) AS macd_histogram,
        (close / nullIf(lagInFrame(close, 4) OVER (PARTITION BY ticker ORDER BY date), 0)) - 1 AS momentum_4w,
        (close / nullIf(lagInFrame(close, 8) OVER (PARTITION BY ticker ORDER BY date), 0)) - 1 AS momentum_8w,
        (close / nullIf(lagInFrame(close, 12) OVER (PARTITION BY ticker ORDER BY date), 0)) - 1 AS momentum_12w,
        (close / nullIf(lagInFrame(close, 26) OVER (PARTITION BY ticker ORDER BY date), 0)) - 1 AS momentum_26w,
        (close / nullIf(close_lag1, 0)) - 1 AS perf_1w,
        (closeadj / nullIf(closeadj_lag1, 0)) - 1 AS total_return_1w,
        (closeadj / nullIf(closeadj_lag4, 0)) - 1 AS total_return_4w,
        (closeadj / nullIf(closeadj_lag8, 0)) - 1 AS total_return_8w,
        (closeadj / nullIf(closeadj_lag12, 0)) - 1 AS total_return_12w,
        (closeadj / nullIf(closeadj_lag26, 0)) - 1 AS total_return_26w
    FROM metrics_step3
),

-- Step 5: Calculate weekly RSI components (average gain and loss).
weekly_rsi_components AS (
    SELECT
        ticker,
        date,
        avg(greatest(close - close_lag1, 0)) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS avg_gain,
        avg(greatest(close_lag1 - close, 0)) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS avg_loss
    FROM base_data
),

-- Step 6: Calculate final weekly RSI.
weekly_rsi AS (
    SELECT
        ticker,
        date,
        100 - (100 / (1 + (avg_gain / nullIf(avg_loss, 0)))) AS rsi14w
    FROM weekly_rsi_components
),

-- Step 7: Calculate weekly Stochastics and Williams %R components.
weekly_oscillators_base AS (
    SELECT
        ticker,
        date,
        close,
        100 * (close - min(low) OVER w14) / nullIf(max(high) OVER w14 - min(low) OVER w14, 0) AS stoch_k_14w,
        -100 * (max(high) OVER w14 - close) / nullIf(max(high) OVER w14 - min(low) OVER w14, 0) AS williams_r_14w
    FROM base_data
    WINDOW w14 AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 13 PRECEDING AND CURRENT ROW)
),

-- Step 8: Calculate final Stochastics %D.
weekly_oscillators AS (
    SELECT
        ticker,
        date,
        stoch_k_14w,
        avg(stoch_k_14w) OVER (PARTITION BY ticker ORDER BY date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as stoch_d_14w,
        williams_r_14w
    FROM weekly_oscillators_base
),

-- Step 9: Join the bounded-window oscillator columns onto the metric chain.
stage_conditions AS (
    SELECT
        *
    FROM metrics_step4
    LEFT JOIN weekly_rsi USING (ticker, date)
    LEFT JOIN weekly_oscillators USING (ticker, date)
),

-- The state of the last stored week before this chunk, with an average or without one: a gap in the
-- averages resets the stage, so an older state must not be carried over it. No time cutoff, because
-- a stage lasts across any gap in the weekly rows.
stage_seed_state AS (
    SELECT
        wmd.ticker,
        -- ReplacingMergeTree(lastupdated) may hold several physical versions
        -- of a ticker/week while a refresh is in flight. Resolve the latest
        -- version in argMax instead of FINAL, which otherwise materializes the
        -- entire prior history for every chunk.
        argMax(wmd.stage_transition_state, (wmd.date, wmd.lastupdated)) AS state
    FROM weekly_metrics_derived AS wmd
    WHERE wmd.date < toMonday(CAST({chunk_start_date:String}, 'Date'))
      AND wmd.ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    GROUP BY wmd.ticker
    HAVING state.8 > 0
),
-- The average counts its own rows: 30 stored weeks that all have a close, or it is unknown (the
-- stored sma30w averages whatever rows exist). This reads the ticker's whole history because 38
-- stored weeks can reach further back than any fixed number of days.
stage_averages AS (
    SELECT
        ticker,
        date,
        close,
        if(count(close) OVER last_30_weeks = 30, avg(close) OVER last_30_weeks, NULL) AS average_30w
    FROM weekly_metrics FINAL
    WHERE date <= toMonday(CAST({chunk_end_date:String}, 'Date'))
      AND ticker IN (SELECT ticker FROM lineage_chunk(build_id = {work_build:String}, target = {work_target:String}, round = {work_round:UInt32}, chunk_no = {work_chunk:UInt32}, parts = {work_parts:UInt32}, part = {work_part:UInt32}))
    WINDOW last_30_weeks AS (PARTITION BY ticker ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW)
),
stage_slopes AS (
    SELECT
        ticker,
        date,
        close,
        average_30w,
        nullIf(lagInFrame(average_30w, 8) OVER (PARTITION BY ticker ORDER BY date), 0) AS average_30w_lag8,
        average_30w / average_30w_lag8 - 1 AS slope
    FROM stage_averages
),
-- The weeks to fold: this chunk's, or every week up to its end for a ticker with no stored state.
-- The Monday-normalized bounds match the output grain and prevent a Tuesday-Friday start date from
-- both seeding and recalculating the same Monday row.
stage_weeks AS (
    SELECT
        ticker,
        arraySort(week -> week.1, groupArray((
            date,
            ifNull(close, 0),
            ifNull(slope, 0),
            toUInt8(isNotNull(slope)),
            -- Above +1% rises and below -1% falls; products keep an exact 1% flat.
            multiIf(average_30w * 100 > average_30w_lag8 * 101, toInt8(1),
                    average_30w * 100 < average_30w_lag8 * 99, toInt8(-1), toInt8(0)),
            toUInt8(ifNull(close > average_30w, 0)),
            toUInt8(date >= toMonday(CAST({chunk_start_date:String}, 'Date')))
        ))) AS weeks
    FROM stage_slopes
    WHERE date >= toMonday(CAST({chunk_start_date:String}, 'Date'))
       OR ticker NOT IN (SELECT ticker FROM stage_seed_state)
    GROUP BY ticker
),
stage_folded AS (
    SELECT
        sw.ticker AS ticker,
        arrayFold(
            (state, week) -> arrayFold(
                (inner_state, step) -> stage_week_step(inner_state, step, week),
                range(1, 6),
                state
            ),
            sw.weeks,
            -- A ticker without a stored state gets the join's zeros: no stage, nothing seen.
            (
                seed.state.1, seed.state.2, seed.state.3, seed.state.4,
                seed.state.5, seed.state.6, seed.state.7, seed.state.8,
                toUInt8(0),
                CAST([], 'Array(Tuple(Date, Tuple(UInt8, UInt8, UInt16, UInt16, Float64, Float64, Float64, UInt8)))')
            )
        ).10 AS stage_rows
    FROM stage_weeks AS sw
    LEFT JOIN stage_seed_state AS seed ON sw.ticker = seed.ticker
),
stage_history AS (
    SELECT
        ticker,
        stage_row.1 AS date,
        stage_row.2 AS state,
        if(state.1 = 0, NULL, concat(toString(state.1), if(state.2 = 2, 'B', 'A'))) AS stage_code,
        nullIf(state.3, 0) AS stage_duration
    FROM stage_folded
    ARRAY JOIN stage_rows AS stage_row
),

-- Step 10: Calculate final performance accelerations.
final_calcs AS (
    SELECT
        *,
        momentum_4w - lagInFrame(momentum_4w, 1) OVER (PARTITION BY ticker ORDER BY date) as momentum_acceleration_4w,
        momentum_8w - lagInFrame(momentum_8w, 1) OVER (PARTITION BY ticker ORDER BY date) as momentum_acceleration_8w,
        momentum_12w - lagInFrame(momentum_12w, 1) OVER (PARTITION BY ticker ORDER BY date) as momentum_acceleration_12w,
        perf_1w - lagInFrame(perf_1w, 1) OVER (PARTITION BY ticker ORDER BY date) as perf_1w_acceleration
    FROM stage_conditions
),

-- Step 11: Calculate final performance accelerations.
final_data AS (
    SELECT
        *,
        perf_1w_acceleration - lagInFrame(perf_1w_acceleration, 4) OVER (PARTITION BY ticker ORDER BY date) AS perf_4w_acceleration_final,
        perf_1w_acceleration - lagInFrame(perf_1w_acceleration, 8) OVER (PARTITION BY ticker ORDER BY date) AS perf_8w_acceleration_final,
        perf_1w_acceleration - lagInFrame(perf_1w_acceleration, 12) OVER (PARTITION BY ticker ORDER BY date) AS perf_12w_acceleration_final
    FROM final_calcs
)

-- Final SELECT to insert into the derived table.
SELECT
    final_data.ticker AS ticker,                                                                                -- Ticker symbol
    final_data.date AS date,                                                                                    -- The date of the Monday of the week for the metric
    now() as lastupdated,                                                                                       -- Timestamp of the update

    -- SMA Slope & Trend Strength
    (sma20w / nullIf(sma20w_lag1, 0)) - 1 AS sma20w_slope,                                                       -- 1-week slope of the 20-week SMA
    (sma30w / nullIf(sma30w_lag1, 0)) - 1 AS sma30w_slope,                                                       -- 1-week slope of the 30-week SMA
    (sma50w / nullIf(sma50w_lag1, 0)) - 1 AS sma50w_slope,                                                       -- 1-week slope of the 50-week SMA
    (sma20w / nullIf(sma20w_lag4, 0)) - 1 AS sma20w_slope_4w,                                                     -- 4-week slope of the 20-week SMA
    (sma50w / nullIf(sma50w_lag4, 0)) - 1 AS sma50w_slope_4w,                                                     -- 4-week slope of the 50-week SMA
    abs(sma10w - sma20w) / nullIf(((sma10w + sma20w) / 2), 0) * 100 AS trend_strength_10w_20w,                   -- Pct difference between 10w and 20w SMAs, indicates trend strength
    abs(sma20w - sma50w) / nullIf(((sma20w + sma50w) / 2), 0) * 100 AS trend_strength_20w_50w,                   -- Pct difference between 20w and 50w SMAs, indicates trend strength

    -- Momentum and perf_* use split-adjusted price. total_return_* uses dividend-adjusted closeadj.
    momentum_4w,                                                                                                -- 4-week price momentum (rate of change)
    momentum_8w,                                                                                                -- 8-week price momentum
    momentum_12w,                                                                                               -- 12-week price momentum
    momentum_26w,                                                                                               -- 26-week price momentum
    momentum_acceleration_4w,                                                                                   -- 1-week acceleration of 4-week momentum
    momentum_acceleration_8w,                                                                                   -- 1-week acceleration of 8-week momentum
    momentum_acceleration_12w,                                                                                  -- 1-week acceleration of 12-week momentum
    perf_1w,                                                                                                    -- 1-week total return
    momentum_4w AS perf_4w,                                                                                     -- 4-week total return
    momentum_8w AS perf_8w,                                                                                     -- 8-week total return
    momentum_12w AS perf_12w,                                                                                   -- 12-week total return
    momentum_26w AS perf_26w,                                                                                   -- 26-week total return
    total_return_1w,
    total_return_4w,
    total_return_8w,
    total_return_12w,
    total_return_26w,
    perf_1w_acceleration,                                                                                       -- 1-week acceleration of 1-week performance
    perf_4w_acceleration_final AS perf_4w_acceleration,                                                         -- 4-week acceleration of 1-week performance
    perf_8w_acceleration_final AS perf_8w_acceleration,                                                         -- 8-week acceleration of 1-week performance
    perf_12w_acceleration_final AS perf_12w_acceleration,                                                       -- 12-week acceleration of 1-week performance

    -- Oscillators (Indicators that move between high and low bands)
    macd_line,                                                                                                  -- MACD Line (12w EMA - 26w EMA)
    macd_signal,                                                                                                -- MACD Signal Line (9w EMA of MACD Line)
    macd_histogram,                                                                                             -- MACD Histogram (MACD Line - Signal Line)
    rsi14w,                                                                                                     -- 14-week Relative Strength Index
    stoch_k_14w,                                                                                                -- 14-week Stochastic Oscillator %K
    stoch_d_14w,                                                                                                -- 3-week SMA of Stochastic %K (known as %D)
    williams_r_14w,                                                                                             -- 14-week Williams %R

    -- Bollinger Bands (Based on 20-week SMA)
    sma20w AS bb20w_middle,                                                                                     -- Middle Band (the 20-week SMA)
    sma20w + (2 * bb_stddev) AS bb20w_upper,                                                                     -- Upper Band (2 standard deviations above Middle)
    sma20w - (2 * bb_stddev) AS bb20w_lower,                                                                     -- Lower Band (2 standard deviations below Middle)
    (bb20w_upper - bb20w_lower) / nullIf(bb20w_middle, 0) AS bb20w_width,                                        -- Width of the bands as a percentage of the middle band
    (close - bb20w_lower) / nullIf(bb20w_upper - bb20w_lower, 0) AS bb20w_position,                             -- Price position within the bands (0-1), aka %B

    -- Volatility & Price Action
    (close - low) / nullIf(high - low, 0) * 100 AS wcr_pct,                                                      -- Weekly Close Range Percentage (where close is within the week's high-low range)
    (atr_10w / nullIf(close, 0)) * 100 AS atr_10w_pct,                                                          -- 10-week Average True Range as a percentage of the close price
    sh.stage_code AS stage_code,
    sh.stage_duration AS stage_duration,
    sh.state AS stage_transition_state

FROM final_data
LEFT JOIN stage_history AS sh
    ON (final_data.ticker = sh.ticker) AND (final_data.date = sh.date)
WHERE final_data.date BETWEEN toMonday(CAST({chunk_start_date:String}, 'Date')) AND toMonday(CAST({chunk_end_date:String}, 'Date'));
