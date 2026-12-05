-- Stored screen membership and its daily rollup (ADR 0051, 0052; issue #257).
-- Filled by sigmarail.screen_store after the screener (populate step), not by an xform_ view:
-- one range statement per mask lowers the query over every session (ADR 0051 rule 4).

CREATE TABLE IF NOT EXISTS screen_registry
(
    `screen_hash` String COMMENT 'sha256 of the canonical mask JSON (ADR 0051 rule 2)',
    `mask` String COMMENT 'The normalised mask: from, where, order_by (with the ticker tie-break) and limit, as canonical JSON',
    `sql_hash` String COMMENT 'sha256 of the range statement text that built the stored rows; a change means a rebuild (ADR 0051 rule 6)',
    `grain` LowCardinality(String) DEFAULT 'ticker' COMMENT 'Refresh grain for restatements: ticker (full history) or date (from the earliest action date) (ADR 0051 rule 6)',
    `first_session` Nullable(Date) COMMENT 'First stored session; unknown until the backfill has run',
    `last_session` Nullable(Date) COMMENT 'Last stored session',
    `saved_refs` Array(String) COMMENT 'Saved screens and current strategy revisions that reference the mask',
    `run_refs` Array(String) COMMENT 'Strategy revisions that have run with the mask; a mask a run references is never dropped',
    `unreferenced_since` Nullable(DateTime('UTC')) COMMENT 'When the last saved reference stopped referencing it; dropped 30 days later unless a run references it',
    `updated_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Version of this row'
)
ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (screen_hash);

CREATE TABLE IF NOT EXISTS screen_membership
(
    `screen_hash` String COMMENT 'The mask (screen_registry.screen_hash)',
    `date` Date COMMENT 'Session date of the screener row',
    `ticker` String COMMENT 'Member ticker',
    `position` UInt32 COMMENT '1-based place under order_by and the ticker tie-break; rows after limit are not stored (ADR 0051 rule 3)'
)
ENGINE = MergeTree
PARTITION BY toYear(date)
ORDER BY (screen_hash, date, position);

CREATE TABLE IF NOT EXISTS screen_metrics_daily
(
    `screen_hash` String COMMENT 'The mask (screen_registry.screen_hash)',
    `date` Date COMMENT 'Session date',
    `members` UInt32 COMMENT 'Members on the session',
    `entries` UInt32 COMMENT 'Members on the session that were not members on the prior session',
    `exits` UInt32 COMMENT 'Members on the prior session that are not members on the session',
    `ew_return` Nullable(Float64) COMMENT 'Mean of closeadj(D) / closeadj(prior) - 1 over the prior session''s members priced on both sessions; unknown if none (equal-weight, held from the prior session, ADR 0052)',
    `ew_unpriced` UInt32 COMMENT 'Prior-session members the mean leaves out (no known closeadj on either session)',
    `rs_rating_p10` Nullable(Float64) COMMENT '10th percentile of members'' rs_rating (exact, inclusive)',
    `rs_rating_p25` Nullable(Float64) COMMENT '25th percentile of members'' rs_rating',
    `rs_rating_p50` Nullable(Float64) COMMENT 'Median of members'' rs_rating',
    `rs_rating_p75` Nullable(Float64) COMMENT '75th percentile of members'' rs_rating',
    `rs_rating_p90` Nullable(Float64) COMMENT '90th percentile of members'' rs_rating',
    `rs_rating_known` UInt32 COMMENT 'Members with a known rs_rating',
    `classification_pit_members` UInt32 COMMENT 'Members whose screener row has classification_pit true (ADR 0047)',
    `computed_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'When the row was computed'
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYear(date)
ORDER BY (screen_hash, date);

CREATE TABLE IF NOT EXISTS screen_metrics_sector_daily
(
    `screen_hash` String COMMENT 'The mask (screen_registry.screen_hash)',
    `date` Date COMMENT 'Session date',
    `sector` String COMMENT 'Point-in-time sector of the member''s screener row, as stored (blank when unknown); readers apply ADR 0016 rule 5 labels',
    `security_type` LowCardinality(String) COMMENT 'Point-in-time security_type of the member''s screener row (ADR 0047)',
    `members` UInt32 COMMENT 'Members with this sector and security_type on the session',
    `entries` UInt32 COMMENT 'Of those, members that were not members on the prior session',
    `exits` UInt32 COMMENT 'Prior-session members with this sector and security_type on the prior session that are not members on the session',
    `computed_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'When the row was computed'
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYear(date)
ORDER BY (screen_hash, date, sector, security_type);
