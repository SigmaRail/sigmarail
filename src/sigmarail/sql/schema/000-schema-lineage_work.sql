-- The populate's work set (ADR 0127): one row per piece a chunk rebuilds. Planned by
-- INSERT ... SELECT (sigmarail.lineage.plan_work_sql); the transforms read a chunk's tickers
-- through lineage_chunk. Rows are kept: a run's rows say what it rebuilt and in which chunk.
-- First in the schema manifest, because the transform views read it.

CREATE TABLE IF NOT EXISTS lineage_work
(
    `build_id` String COMMENT 'The populate run that planned the piece (build_state.build_id)',
    `target` LowCardinality(String) COMMENT 'Transform target the piece belongs to',
    `round` UInt32 COMMENT 'Planning round of the target in this run: 0 or 1 for stale pieces, one more for each self-reach round (ADR 0127 rule 6)',
    `chunk_no` UInt32 COMMENT 'Chunk that rebuilds the piece, from 1 in run order; 0 for a survey-round piece or an orphan piece, which no chunk rebuilds',
    `ticker` String COMMENT 'Ticker of the piece; empty for a date piece',
    `period_start` Date COMMENT 'First day of the piece',
    `period_end` Date COMMENT 'Last day of the piece, inclusive',
    `cause` LowCardinality(String) COMMENT 'Why the piece is rebuilt: new, code, input:<source>, orphan, manual, run for a plain populate, or planned for a component fill\'s record of what it was planned from: planned and a permaticker for each admitted ticker, then planned alone, with no ticker, when its planning finished',
    `chunk_start` Date COMMENT 'First day of the chunk''s date range (the view''s chunk_start_date)',
    `chunk_end` Date COMMENT 'Last day of the chunk''s date range (the view''s chunk_end_date)',
    `planned_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'When the piece was planned',
    `done_at` DateTime64(3, 'UTC') DEFAULT toDateTime64(0, 3, 'UTC') COMMENT 'When its chunk finished; 1970 while it has not. A record only: staleness is read from build_state'
)
ENGINE = ReplacingMergeTree(done_at)
ORDER BY (build_id, target, round, chunk_no, ticker, period_start)
COMMENT 'Populate work set (ADR 0127): the pieces each chunk of a run rebuilds. Rows are never deleted.';

-- A chunk's tickers, or one hash part of them after a memory failure (ADR 0127 rules 3 and 5):
-- part k of p parts holds the tickers with cityHash64(ticker) % p = k.
DROP VIEW IF EXISTS lineage_chunk;

CREATE VIEW IF NOT EXISTS lineage_chunk AS
SELECT DISTINCT ticker
FROM lineage_work
WHERE build_id = {build_id:String}
  AND target = {target:String}
  AND round = {round:UInt32}
  AND chunk_no = {chunk_no:UInt32}
  AND cityHash64(ticker) % {parts:UInt32} = {part:UInt32};
