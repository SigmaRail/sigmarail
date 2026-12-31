-- One row per rename and table applied to stored fundamentals (ADR 0132, rule 4).
-- Created by `sigmarail-fundamentals-renames --apply`. An audit table, not part of the data
-- contract: no transform reads it.
-- Each covered table also has an append-only backup, <table>_rename_backup, made from the
-- table's own columns.
CREATE TABLE IF NOT EXISTS fundamentals_rename_log
(
    `source_table` LowCardinality(String) COMMENT 'sf1, daily, metrics, sf2, sf3, sf3a or events',
    `rename_date` Date COMMENT 'ACTIONS tickerchangefrom date, or the first session after the old symbol\'s last price when ACTIONS doesn\'t list the rename',
    `old_ticker` String COMMENT 'The symbol given up: ACTIONS contraticker, or the one TICKERS still lists',
    `new_ticker` String COMMENT 'The symbol taken: ACTIONS ticker, or the admitted one',
    `rows_moved` UInt64 COMMENT 'Keys moved to the new symbol',
    `rows_superseded` UInt64 COMMENT 'Keys removed because the new symbol already had them, with the same values or in a row the vendor sent after the rename',
    `rows_not_resent` UInt64 COMMENT 'sf3 keys removed and not moved: the vendor sent their quarter again under the new symbol without them',
    `periods_agreed` UInt32 COMMENT 'sf1 periods both symbols held, all with the same revenue, assets and net income',
    `actions_row` String COMMENT 'The evidence, as JSON: the ACTIONS tickerchangefrom row (date, action, ticker, contraticker, name, contraname), or, when ACTIONS doesn\'t list the rename, evidence = shared_permaticker with date, permaticker, ticker and contraticker',
    `applied_at` DateTime('America/New_York') DEFAULT now()
)
ENGINE = MergeTree
ORDER BY (source_table, rename_date, old_ticker, new_ticker);

-- One row per completed `sigmarail-fundamentals-renames --apply` over every rename. The daily
-- load applies renames only once this has a row, so a hand run that stopped leaves it reporting.
CREATE TABLE IF NOT EXISTS fundamentals_rename_runs
(
    `renames_checked` UInt32 COMMENT 'Renames the run checked',
    `renames_applied` UInt32 COMMENT 'Renames the run applied',
    `finished_at` DateTime('America/New_York') DEFAULT now()
)
ENGINE = MergeTree
ORDER BY finished_at;
