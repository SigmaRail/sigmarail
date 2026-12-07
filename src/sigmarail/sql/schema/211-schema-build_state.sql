-- Populate lineage: one row per piece, replaced in place (ADR 0068 rules 1-3; populate-lineage.md §2; #415).
-- Nothing writes this table yet: the populate driver (#409, #412) does. The fingerprint queries that
-- fill fp and fp_cols are built by sigmarail.fingerprints. Readers use FINAL.

CREATE TABLE IF NOT EXISTS build_state
(
    `table` LowCardinality(String) COMMENT 'Table the piece belongs to: a loaded source (sep, sfp, ...) or a transform target',
    `kind` Enum8('ticker_period' = 1, 'date' = 2, 'ticker' = 3, 'table' = 4) COMMENT 'Piece kind (ADR 0068 rule 1): (table, ticker, period), (table, date), (table, ticker) or (table)',
    `ticker` String COMMENT 'Ticker of a ticker_period or ticker piece; empty for date and table pieces',
    `period_start` Date COMMENT 'First day of the piece: the month or year of a ticker_period piece, the date of a date piece; 1970-01-01 for ticker and table pieces',
    `period_end` Date COMMENT 'Last day of the piece, inclusive; equal to period_start for a date piece; 1970-01-01 for ticker and table pieces',
    `fp` UInt64 COMMENT 'Fingerprint of the piece over every value column: cityHash64 of its sorted distinct row hashes, read with FINAL, without lastupdated or build_id (ADR 0068 rule 3)',
    `fp_cols` Map(UInt64, UInt64) COMMENT 'One fingerprint per column set a reader declares, keyed by sigmarail.fingerprints.column_set_key of the set',
    `code_fp` UInt64 DEFAULT 0 COMMENT 'Hash of the view''s normalised SELECT without its COMMENT; 0 for sources',
    `input_fp` Map(String, UInt64) COMMENT 'One combined input fingerprint per source table; empty for sources',
    `build_id` String COMMENT 'The run that wrote the piece; empty for a source piece',
    `built_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'When the row was written; the version of the row'
)
ENGINE = ReplacingMergeTree(built_at)
ORDER BY (`table`, kind, ticker, period_start, period_end)
COMMENT 'Populate lineage (ADR 0068): fingerprint, input fingerprints and code hash of each piece. Written per piece, after the piece''s rows (rule 7).';
