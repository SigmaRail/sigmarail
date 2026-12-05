-- Stored screen membership and its daily rollup (ADR 0051, 0052; issue #257).
-- Filled by sigmarail.screen_store after the screener (populate step), not by an xform_ view:
-- one range statement per mask lowers the query over every session (ADR 0051 rule 4).

CREATE TABLE IF NOT EXISTS screen_registry
(
    `screen_hash` String COMMENT 'sha256 of the canonical mask JSON (ADR 0051 rule 2)',
    `mask` String COMMENT 'The normalised mask: from, where, order_by (with the ticker tie-break) and limit, as canonical JSON',
    `sql_hash` String COMMENT 'sha256 of the range statement text that built the stored rows; a change means a rebuild (ADR 0051 rule 6)',
    `grain` LowCardinality(String) DEFAULT 'ticker' COMMENT 'Refresh grain for restatements: ticker (full history) or date (from the earliest action date) (ADR 0051 rule 6)',
    `first_session` Nullable(Date) COMMENT 'First session of the span of valid stored rows; unknown until the backfill has run. Written only by populate',
    `last_session` Nullable(Date) COMMENT 'Last session of the span of valid stored rows. Written only by populate',
    `saved_refs` Array(String) COMMENT 'Unused: references are in screen_refs (ADR 0051 rule 3, #339)',
    `run_refs` Array(String) COMMENT 'Unused: references are in screen_refs (ADR 0051 rule 3, #339)',
    `unreferenced_since` Nullable(DateTime('UTC')) COMMENT 'Unused: references are in screen_refs (ADR 0051 rule 3, #339)',
    `updated_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Version of this row'
)
ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (screen_hash);

-- One row per reference to a mask (ADR 0051 rules 3 and 5). Only the backend writes these rows,
-- so a reference never rewrites the registry row that holds the span of valid rows.
CREATE TABLE IF NOT EXISTS screen_refs
(
    `screen_hash` String COMMENT 'The mask (screen_registry.screen_hash)',
    `ref` String COMMENT 'screen:<id> for a saved screen; strategy:<ir_id>@<content_hash> for a strategy revision',
    `run` Bool COMMENT 'A revision that has run: never released, so its mask is never dropped (ADR 0051 rule 5)',
    `referenced` Bool COMMENT 'false once a saved screen or revision stopped referencing the mask',
    `ended_at` Nullable(DateTime64(3, 'UTC')) COMMENT 'When the reference ended; the mask is dropped 30 days after its last reference ends (ADR 0051 rule 5)',
    `updated_at` DateTime64(3, 'UTC') DEFAULT now64(3) COMMENT 'Version of this row'
)
ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (screen_hash, ref, run);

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
