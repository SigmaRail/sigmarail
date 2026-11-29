-- Version 3 runs record their per-session decisions, slot records and orders (issue #33 M1).
-- Adding an Enum8 value is a metadata-only change; existing rows keep their values.
ALTER TABLE strategy_run_artifacts MODIFY COLUMN artifact_type Enum8(
    'summary' = 1,
    'backtest_results' = 2,
    'order_events' = 3,
    'algorithm_log' = 4,
    'live_snapshot' = 5,
    'backtest_day_snapshots' = 6,
    'accounting_ledger' = 7,
    'v3_sessions' = 8
)
