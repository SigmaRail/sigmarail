-- A backtest's results as rows (ADR 0162): four result tables and the marker of a finished load.
-- Applied by `python -m sigmarail.features.run_results`, which creates what is missing. These are
-- not core schema tables: the core schema holds provider data only, and its files are a locked
-- Spec source. Read every table with FINAL. Unknown is NULL, never filled. A copied column keeps
-- its source's spelling; a worked-out column is snake_case with its formula in the comment.

CREATE TABLE IF NOT EXISTS run_order_event
(
    run_id String COMMENT 'The run, as strategy_runs.run_id',
    seq UInt32 COMMENT 'The row''s number in the run, from 1: one number space shared with run_cash_event and run_close. By session; within one, order events timed at midnight (LEAN''s own), then its cash events, then the other order events by (time, order id, place in the order), then the close',
    order_ref UInt32 COMMENT 'Which rows are one order: the seq of the order''s first event',
    time DateTime('America/New_York') COMMENT 'The event''s time in the session record',
    session Date COMMENT 'The New York date of time',
    submitted_for Date COMMENT 'The session the order was decided for: the record''s submitted_for',
    ticker LowCardinality(String) COMMENT 'The record''s symbol',
    order_type LowCardinality(Nullable(String)) COMMENT 'The record''s order_type; null for an order LEAN placed itself, such as a delisting sale',
    status LowCardinality(String) COMMENT 'The event''s status: pending, partially_filled, filled, canceled or rejected',
    expired UInt8 COMMENT '1 on the cancel event of an order the record marks expired, else 0',
    quantity Nullable(Int32) COMMENT 'Shares ordered, signed; null for an order open across a split of its ticker, whose stored shares were rescaled',
    fill_quantity Int32 COMMENT 'Shares filled by this event, signed',
    fill_price Nullable(Float64) COMMENT 'USD a share for this event''s fill; null when the event filled no shares',
    fee Nullable(Float64) COMMENT 'USD charged by this event: the event''s fee',
    slippage Nullable(Float64) COMMENT 'USD of slippage in this event''s fill: the event''s costs.slippage; null when the record has none',
    setup LowCardinality(Nullable(String)) COMMENT 'The entry setup the order carries: the record''s setup',
    tag Nullable(String) COMMENT 'The order''s tag, as the record holds it',
    BrokerId Array(String) COMMENT 'LEAN''s Order.BrokerId: the brokerage''s own ids for the order; empty for every backtest',
    loaded_at DateTime DEFAULT now() COMMENT 'When the row was loaded; the newest row of a key is the one read'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (run_id, seq);

CREATE TABLE IF NOT EXISTS run_cash_event
(
    run_id String COMMENT 'The run, as strategy_runs.run_id',
    seq UInt32 COMMENT 'The row''s number in the run, from 1: one number space shared with run_order_event and run_close',
    session Date COMMENT 'The session the event took effect: the record''s session',
    ticker LowCardinality(String) COMMENT 'The record''s symbol',
    type LowCardinality(String) COMMENT 'dividend or split',
    amount Nullable(Float64) COMMENT 'USD the event added. A dividend: the record''s distribution x quantity_after. A split: the cash paid for a part of a share, which is the session''s cash change across its events (their shared cash_after minus the cash just before them) less its dividends. Null when it can''t be told apart: a dividend of a ticker that splits the same session, a split when more than one held ticker splits and cash is left, or a figure is missing',
    split_factor Nullable(Float64) COMMENT 'The record''s split_factor, old shares per new share; null for a dividend',
    quantity_after Int32 COMMENT 'Shares held after the session''s events: the record''s quantity_after. An event of shares never held has no row',
    loaded_at DateTime DEFAULT now() COMMENT 'When the row was loaded; the newest row of a key is the one read'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (run_id, seq);

CREATE TABLE IF NOT EXISTS run_close
(
    run_id String COMMENT 'The run, as strategy_runs.run_id',
    session Date COMMENT 'The session whose close this is',
    seq UInt32 COMMENT 'The row''s number in the run, from 1: one number space shared with run_order_event and run_cash_event',
    equity Nullable(Float64) COMMENT 'USD account value at the close: the record''s equity',
    cash Nullable(Float64) COMMENT 'USD cash at the close, settled plus unsettled: the record''s cash',
    benchmark_closeunadj Nullable(Float64) COMMENT 'The benchmark''s unadjusted close that session: the record''s benchmark close when its price basis is raw, else null',
    benchmark_distribution Nullable(Float64) COMMENT 'USD a share the benchmark paid with this ex-date: the sum of the record''s benchmark dividends that session; null when none',
    benchmark_split_factor Nullable(Float64) COMMENT 'The benchmark''s split that session, old shares per new share: the product of the record''s benchmark split factors; null when none',
    loaded_at DateTime DEFAULT now() COMMENT 'When the row was loaded; the newest row of a key is the one read'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (run_id, session);

CREATE TABLE IF NOT EXISTS run_trade
(
    run_id String COMMENT 'The run, as strategy_runs.run_id',
    trade_index UInt32 COMMENT 'The row''s place in LEAN''s closedTrades list, from 0',
    ticker LowCardinality(String) COMMENT 'The trade''s first symbol in LEAN''s list: symbols[0].value',
    quantity Float64 COMMENT 'LEAN''s quantity: shares of the lot this sale closed, unsigned',
    entryPrice Float64 COMMENT 'LEAN''s entryPrice, USD a share',
    exitPrice Float64 COMMENT 'LEAN''s exitPrice, USD a share',
    profitLoss Float64 COMMENT 'LEAN''s profitLoss, USD before fees',
    totalFees Float64 COMMENT 'LEAN''s totalFees, USD',
    entry_session Date COMMENT 'The New York date of LEAN''s entryTime',
    exit_session Date COMMENT 'The New York date of LEAN''s exitTime',
    entry_seq Nullable(UInt32) COMMENT 'The seq of the first fill event in run_order_event with the trade''s ticker, entry_session, entryPrice and side; null when none matches',
    exit_seq Nullable(UInt32) COMMENT 'The seq of the first fill event in run_order_event with the trade''s ticker, exit_session, exitPrice and opposite side; null when none matches',
    setup LowCardinality(Nullable(String)) COMMENT 'The setup of the order entry_seq belongs to; null when entry_seq is null',
    loaded_at DateTime DEFAULT now() COMMENT 'When the row was loaded; the newest row of a key is the one read'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (run_id, trade_index);

CREATE TABLE IF NOT EXISTS run_result_load
(
    run_id String COMMENT 'The run whose rows passed their checks; a run with no row here is not loaded',
    projector_version UInt16 COMMENT 'The version of the function that built the rows',
    rows UInt32 COMMENT 'Rows in run_order_event, run_cash_event and run_close together: the highest seq',
    trades UInt32 COMMENT 'Rows in run_trade',
    sessions_cash_unchecked UInt32 COMMENT 'Sessions whose cash could not be rebuilt from the rows because a figure was missing',
    record_created_at DateTime COMMENT 'created_at of the stored session record the rows were built from; a different value now means the load is stale',
    record_sha256 String COMMENT 'SHA-256 of the session record''s JSON bytes, as hex',
    loaded_at DateTime DEFAULT now() COMMENT 'When the load finished; the newest row of a run is the one read'
)
ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY run_id;
