-- How each load of SEP and SFP kept the rows older than the vendor's window on the vendor's basis
-- (ADR 0131). Created by the load, by the rename and reassign commands and by `sigmarail-repair-price-steps --apply`; `sigmarail-price-runs` lists them. These are audit and
-- work tables, not part of the data contract: no transform reads them.

-- One row per state a run reached. A run with `ready` and no `done` stopped part-way: the next load finishes it.
CREATE TABLE IF NOT EXISTS price_adjustment_run
(
    `run_id` String COMMENT 'UTC start time and table',
    `source_table` LowCardinality(String) COMMENT 'sep or sfp',
    `kind` LowCardinality(String) COMMENT 'load (a vendor file), held (a held ticker whose events came later), repair (stored steps) or restore (a saved copy put back)',
    `state` LowCardinality(String) COMMENT 'ready (factors and older rows are saved) or done (applied, or given up)',
    `file` String COMMENT 'The vendor file of a load, the reason given for a repair, or the run a restore puts back',
    `incoming_rows` UInt64 COMMENT 'Rows of the file, held in <table>_incoming until the run is done',
    `incoming_hash` UInt64 COMMENT 'Sum over a hash of every value of those rows',
    `saved_rows` UInt64 COMMENT 'Rows saved in price_adjustment_rows',
    `saved_hash` UInt64 COMMENT 'Sum over a hash of every value of the saved rows; they are compared with it before use',
    `at` DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (source_table, run_id, at);

-- The factors of a run: rows dated from from_date up to, not including, to_date.
CREATE TABLE IF NOT EXISTS price_adjustment_factor
(
    `run_id` String,
    `source_table` LowCardinality(String),
    `ticker` String,
    `from_date` Date COMMENT 'First date the factors apply to',
    `to_date` Date COMMENT 'First date after them: for a load, the oldest row of the ticker in the file',
    `px_factor` Float64 COMMENT 'open, high, low and close multiplier (volume is divided by it)',
    `tr_factor` Float64 COMMENT 'closeadj multiplier',
    `shared_rows` UInt32 COMMENT 'Dates in both copies the factors were measured on',
    `status` LowCardinality(String) COMMENT 'apply, held (not applied), correction (older rows were already right) or unshared (no date in both copies)',
    `note` String COMMENT 'Why',
    `evidence` String COMMENT 'For a held ticker: the prices it was judged on, as JSON, so that a later load can judge it again'
)
ENGINE = MergeTree
ORDER BY (run_id, ticker, from_date);

-- The rows a run rescales, as they were stored before it. The scaled rows are computed from these.
CREATE TABLE IF NOT EXISTS price_adjustment_rows
(
    `run_id` String,
    `ticker` String,
    `date` Date,
    `open` Float64,
    `high` Float64,
    `low` Float64,
    `close` Float64,
    `volume` Float64,
    `closeadj` Float64,
    `closeunadj` Float64,
    `lastupdated` DateTime('America/New_York')
)
ENGINE = MergeTree
PARTITION BY run_id
ORDER BY (ticker, date);

-- What a person has to look at: steps between two stored rows that no split, dividend or spinoff explains, and
-- tickers whose factor was not applied. Rows are only added; the latest per kind, ticker and date says how it stands.
CREATE TABLE IF NOT EXISTS price_breaks
(
    `source_table` LowCardinality(String),
    `kind` LowCardinality(String) COMMENT 'break (an unexplained step) or held (older rows not changed)',
    `ticker` String,
    `date` Date COMMENT 'The later row of the step; for a held ticker, its oldest row in the file',
    `px_step` Float64 COMMENT 'Step in close beyond splits; 1 is none',
    `tr_step` Float64 COMMENT 'Step in closeadj against close beyond dividends; 1 is none',
    `status` LowCardinality(String) COMMENT 'open (every load reports it), repaired, applied (a held factor) or accepted (a person said it is right)',
    `note` String COMMENT 'Why it is held, or the reason it was accepted',
    `run_id` String,
    `found_at` DateTime64(6, 'UTC') DEFAULT now64(6)
)
ENGINE = MergeTree
ORDER BY (source_table, ticker, date, kind, found_at);
