-- Lineage of every rename applied to stored SEP/SFP rows (ADR 0024, rule 3), and of the
-- rows a reviewed list moved (ADR 0145). Created by `sigmarail-price-renames --apply` and
-- `sigmarail-price-reassign --apply`; the second writes only the backup. These are audit tables, not
-- part of the data contract: no transform reads them.

-- Append-only copy of each stored row a rename or a reviewed list moved or removed, unchanged.
CREATE TABLE IF NOT EXISTS price_history_backup
(
    `source_table` LowCardinality(String) COMMENT 'sep or sfp',
    `ticker` String COMMENT 'Symbol the row was stored under (the old symbol)',
    `date` Date COMMENT 'Price date',
    `open` Float64,
    `high` Float64,
    `low` Float64,
    `close` Float64,
    `volume` Float64,
    `closeadj` Float64,
    `closeunadj` Float64,
    `lastupdated` DateTime('America/New_York') COMMENT 'Original lastupdated of the stored row',
    `new_ticker` String COMMENT 'Symbol the rename or the list moved this security to, or a placeholder name (UNKNOWN:...)',
    `rename_date` Date COMMENT 'ACTIONS tickerchangefrom date, or the first session after the old symbol\'s last bar when ACTIONS doesn\'t list the rename; for reassigned, second_copy and unidentified, the date of the reviewed list',
    `reason` LowCardinality(String) COMMENT 'moved (copied to the new symbol, rescaled) or superseded (the new symbol already had this date), by a rename; reassigned (moved unchanged to its owner), second_copy (removed, the owner has the same prices) or unidentified (moved unchanged to a placeholder name), by a reviewed list',
    `backed_up_at` DateTime('America/New_York') DEFAULT now()
)
ENGINE = MergeTree
ORDER BY (source_table, ticker, date, backed_up_at);

-- One row per applied rename.
CREATE TABLE IF NOT EXISTS price_rename_log
(
    `source_table` LowCardinality(String) COMMENT 'sep or sfp',
    `rename_date` Date COMMENT 'ACTIONS tickerchangefrom date, or the first session after the old symbol\'s last bar when ACTIONS doesn\'t list the rename',
    `old_ticker` String COMMENT 'The symbol given up: ACTIONS contraticker, or the one TICKERS still lists',
    `new_ticker` String COMMENT 'The symbol taken: ACTIONS ticker, or the admitted one',
    `first_date` Date COMMENT 'Earliest row moved or removed',
    `last_date` Date COMMENT 'Latest row moved or removed',
    `rows_moved` UInt32 COMMENT 'Rows copied to the new symbol',
    `rows_superseded` UInt32 COMMENT 'Rows removed because the new symbol already had the date',
    `rows_kept` UInt32 COMMENT 'Rows on or before the rename date left with the old symbol by the TICKERS span check',
    `px_factor` Float64 COMMENT 'open, high, low and close multiplier (volume is divided by it)',
    `tr_factor` Float64 COMMENT 'closeadj multiplier',
    `factor_source` LowCardinality(String) COMMENT 'overlap, splits, or none (nothing moved)',
    `factor_date` Nullable(Date) COMMENT 'Overlap date the factors were measured on',
    `actions_row` String COMMENT 'The evidence, as JSON: the ACTIONS tickerchangefrom row (date, action, ticker, contraticker, name, contraname), or, when ACTIONS doesn\'t list the rename, evidence = shared_permaticker with date, permaticker, ticker and contraticker',
    `applied_at` DateTime('America/New_York') DEFAULT now()
)
ENGINE = MergeTree
ORDER BY (source_table, rename_date, old_ticker, new_ticker);
