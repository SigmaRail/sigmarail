-- Fundamentals on their filing date: the staging rebuild (ADR 0105 rule 7, ADR 0106; #983).
--
-- Run by the Lead only, as the only writer (ADR 0085), with no backtest running.
--
-- Step 1 (this file): snapshot the ten existing tables the rebuild rewrites, as
-- <table>_before_983, and their recorded pieces, as build_state_before_983. They are audit
-- copies: no transform reads them. Drop them in a later step, logged on the Operator issue.
--
-- Each snapshot step refuses (throwIf) when its snapshot already holds rows, so step 1 can't
-- run twice: once the rebuild has started, a second run would copy rebuilt rows into the
-- snapshot, and ADR 0106's "is_bull_market equals its values before the rebuild" check would
-- then compare the rebuild with itself. If step 1 stops part-way, drop the snapshots it made
-- (DROP TABLE <table>_before_983) and run it again from the start.
--
-- Step 2 and 3 (the populate, not this file): one command drops the ten tables and their
-- recorded pieces, recreates them and the three new tables from the schema files, registers
-- the changed views, and populates full history in schedule order:
--
--   sigmarail-populate --rebuild --metrics \
--     arq ary art arq_derived ary_derived art_derived ary_derived_restated art_derived_restated \
--     daily_fundamentals daily_fundamentals_restated screener_fundamentals_daily \
--     screener_ratings screener_ratings_daily
--
--   The three new tables (ary_derived_restated, art_derived_restated,
--   daily_fundamentals_restated) don't exist yet: DROP TABLE IF EXISTS skips them and the schema
--   load creates them. screener_ratings is recreated without is_bull_market (ADR 0106 rule 4);
--   screener_ratings_daily keeps it.
--
--   mrq, mry, mrt and their _derived tables are not rebuilt (ADR 0105 rule 7).
--
-- Step 4: check the done criteria of ADR 0105 and ADR 0106 (Consequences).
--
-- Restore (only if step 4 fails and the rebuild is to be undone), run by the Lead:
--
--   R0. Stop the scheduler: scripts/data-updater.sh stop. Every populate registers the views
--       from its own image's files, so no populate may run until R1 is done.
--   R1. Revert #983 on main, then rebuild the data-updater image from origin/main
--       (scripts/data-updater.sh build) so its view files are the ones before #983.
--   R2. Put each snapshot back, for each of the ten tables:
--       EXCHANGE TABLES <table>_before_983 AND <table>;
--       The rebuilt table now holds the name <table>_before_983, for comparison.
--   R3. Put their recorded pieces back:
--       ALTER TABLE build_state DELETE WHERE `table` IN (<the ten>, 'ary_derived_restated',
--         'art_derived_restated', 'daily_fundamentals_restated') SETTINGS mutations_sync = 2;
--       INSERT INTO build_state SELECT * FROM build_state_before_983;
--   R4. Drop the three new tables: DROP TABLE ary_derived_restated, art_derived_restated,
--       daily_fundamentals_restated.
--   R5. Restart the scheduler (scripts/data-updater.sh up) and log each step on the
--       Operator issue (#121).

CREATE TABLE IF NOT EXISTS build_state_before_983 AS build_state;
INSERT INTO build_state_before_983 SELECT * FROM build_state FINAL
WHERE `table` IN ('arq', 'ary', 'art', 'arq_derived', 'ary_derived', 'art_derived', 'daily_fundamentals', 'screener_fundamentals_daily', 'screener_ratings', 'screener_ratings_daily')
  AND throwIf((SELECT count() FROM build_state_before_983) > 0,
              'build_state_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS arq_before_983 AS arq;
INSERT INTO arq_before_983 SELECT * FROM arq
WHERE throwIf((SELECT count() FROM arq_before_983) > 0,
              'arq_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS ary_before_983 AS ary;
INSERT INTO ary_before_983 SELECT * FROM ary
WHERE throwIf((SELECT count() FROM ary_before_983) > 0,
              'ary_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS art_before_983 AS art;
INSERT INTO art_before_983 SELECT * FROM art
WHERE throwIf((SELECT count() FROM art_before_983) > 0,
              'art_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS arq_derived_before_983 AS arq_derived;
INSERT INTO arq_derived_before_983 SELECT * FROM arq_derived
WHERE throwIf((SELECT count() FROM arq_derived_before_983) > 0,
              'arq_derived_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS ary_derived_before_983 AS ary_derived;
INSERT INTO ary_derived_before_983 SELECT * FROM ary_derived
WHERE throwIf((SELECT count() FROM ary_derived_before_983) > 0,
              'ary_derived_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS art_derived_before_983 AS art_derived;
INSERT INTO art_derived_before_983 SELECT * FROM art_derived
WHERE throwIf((SELECT count() FROM art_derived_before_983) > 0,
              'art_derived_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS daily_fundamentals_before_983 AS daily_fundamentals;
INSERT INTO daily_fundamentals_before_983 SELECT * FROM daily_fundamentals
WHERE throwIf((SELECT count() FROM daily_fundamentals_before_983) > 0,
              'daily_fundamentals_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS screener_fundamentals_daily_before_983 AS screener_fundamentals_daily;
INSERT INTO screener_fundamentals_daily_before_983 SELECT * FROM screener_fundamentals_daily
WHERE throwIf((SELECT count() FROM screener_fundamentals_daily_before_983) > 0,
              'screener_fundamentals_daily_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS screener_ratings_before_983 AS screener_ratings;
INSERT INTO screener_ratings_before_983 SELECT * FROM screener_ratings
WHERE throwIf((SELECT count() FROM screener_ratings_before_983) > 0,
              'screener_ratings_before_983 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS screener_ratings_daily_before_983 AS screener_ratings_daily;
INSERT INTO screener_ratings_daily_before_983 SELECT * FROM screener_ratings_daily
WHERE throwIf((SELECT count() FROM screener_ratings_daily_before_983) > 0,
              'screener_ratings_daily_before_983 already holds a snapshot: step 1 has run') = 0;
