-- Breadth per universe, S&P 500 membership per company and the McClellan series: the staging
-- rebuild (ADR 0130; #1104, #1106, #467).
--
-- Run by the Lead only, as the only writer (ADR 0085), with the populate held and no backtest
-- running.
--
-- Step 1 (this file): snapshot the eight existing tables the rebuild rewrites, as
-- <table>_before_1104, and their recorded pieces, as build_state_before_1104. They are audit
-- copies for step 4 and the restore: no transform reads them. regime_signals_canonical is the
-- large one (about 64 million rows, 3.2 GiB on disk). Drop the snapshots in a later step,
-- logged on the Operator issue.
--
-- Each snapshot step refuses (throwIf) when its snapshot already holds rows, so step 1 can't
-- run twice: once the rebuild has started, a second run would copy rebuilt rows into the
-- snapshot, and step 4 would then compare the rebuild with itself. If step 1 stops part-way,
-- drop the snapshots it made (DROP TABLE <table>_before_1104) and run it again from the start.
-- A copy spans every month of history in one insert, more than the server's default 100
-- partitions per insert block, so each copy lifts that limit for itself.
--
-- Step 2 (the populate, not this file): drop the two tables whose key changes and their
-- recorded pieces, recreate them and the new table from the schema files, register the
-- changed views, and populate full history:
--
--   sigmarail-populate --rebuild --metrics \
--     sp500_membership_periods broad_market_breadth breadth_mcclellan_daily
--
--   sp500_membership_periods is now keyed (permaticker, member_start_date) and
--   broad_market_breadth (universe, date). breadth_mcclellan_daily doesn't exist yet: DROP
--   TABLE IF EXISTS skips it and the schema load creates it.
--
-- Step 3: refresh the readers. Their tables keep their columns; their views changed (81, 82,
-- 100, 110 filter universe = 'broad_market') or their inputs did (56 reads the membership; 80
-- reads 56 and 82), so their pieces are stale. First see what is stale and why, writing
-- nothing:
--
--   sigmarail-populate --plan
--
--   then populate in schedule order:
--
--   sigmarail-populate --metrics broad_market_breadth_weekly enhanced_bear_market_signals \
--     market_regime_signals market_regime_signals_daily regime_signals_canonical market_context_daily
--
--   symbol_technical_features_daily (84) and screener_ratings_daily (178) read
--   market_regime_signals_daily. The plan shows whether their pieces are stale; if they are,
--   add them to the command above (each is about 64 million rows).
--
-- Step 4: run breadth_universe_1104_check.sql (read only) and compare what it lists with what
-- each check's comment says it should show.
--
-- Restore (only if step 4 fails and the rebuild is to be undone), run by the Lead:
--
--   R0. Stop the scheduler: scripts/data-updater.sh stop. Every populate registers the views
--       from its own image's files, so no populate may run until R1 is done.
--   R1. Revert the #1104 pull request on main, then rebuild the data-updater image from
--       origin/main (scripts/data-updater.sh build) so its view files are the ones before it.
--   R2. Put each snapshot back, for each of the eight tables:
--       EXCHANGE TABLES <table>_before_1104 AND <table>;
--       The rebuilt table now holds the name <table>_before_1104, for comparison. The two
--       rekeyed tables get their old key back with their old rows.
--   R3. Put their recorded pieces back:
--       ALTER TABLE build_state DELETE WHERE `table` IN (<the eight>, 'breadth_mcclellan_daily')
--         SETTINGS mutations_sync = 2;
--       INSERT INTO build_state SELECT * FROM build_state_before_1104;
--   R4. Drop the new table: DROP TABLE breadth_mcclellan_daily.
--   R5. Restart the scheduler (scripts/data-updater.sh up) and log each step on the Operator
--       issue. If 84 or 178 were refreshed in step 3, their inputs now differ from what they
--       were built on, so the next populate refreshes them.

CREATE TABLE IF NOT EXISTS build_state_before_1104 AS build_state;
INSERT INTO build_state_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM build_state FINAL
WHERE `table` IN ('sp500_membership_periods', 'broad_market_breadth', 'broad_market_breadth_weekly',
                  'market_regime_signals', 'market_regime_signals_daily', 'enhanced_bear_market_signals',
                  'regime_signals_canonical', 'market_context_daily')
  AND throwIf((SELECT count() FROM build_state_before_1104) > 0,
              'build_state_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS sp500_membership_periods_before_1104 AS sp500_membership_periods;
INSERT INTO sp500_membership_periods_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM sp500_membership_periods
WHERE throwIf((SELECT count() FROM sp500_membership_periods_before_1104) > 0,
              'sp500_membership_periods_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS broad_market_breadth_before_1104 AS broad_market_breadth;
INSERT INTO broad_market_breadth_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM broad_market_breadth
WHERE throwIf((SELECT count() FROM broad_market_breadth_before_1104) > 0,
              'broad_market_breadth_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS broad_market_breadth_weekly_before_1104 AS broad_market_breadth_weekly;
INSERT INTO broad_market_breadth_weekly_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM broad_market_breadth_weekly
WHERE throwIf((SELECT count() FROM broad_market_breadth_weekly_before_1104) > 0,
              'broad_market_breadth_weekly_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS market_regime_signals_before_1104 AS market_regime_signals;
INSERT INTO market_regime_signals_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM market_regime_signals
WHERE throwIf((SELECT count() FROM market_regime_signals_before_1104) > 0,
              'market_regime_signals_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS market_regime_signals_daily_before_1104 AS market_regime_signals_daily;
INSERT INTO market_regime_signals_daily_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM market_regime_signals_daily
WHERE throwIf((SELECT count() FROM market_regime_signals_daily_before_1104) > 0,
              'market_regime_signals_daily_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS enhanced_bear_market_signals_before_1104 AS enhanced_bear_market_signals;
INSERT INTO enhanced_bear_market_signals_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM enhanced_bear_market_signals
WHERE throwIf((SELECT count() FROM enhanced_bear_market_signals_before_1104) > 0,
              'enhanced_bear_market_signals_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS regime_signals_canonical_before_1104 AS regime_signals_canonical;
INSERT INTO regime_signals_canonical_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM regime_signals_canonical
WHERE throwIf((SELECT count() FROM regime_signals_canonical_before_1104) > 0,
              'regime_signals_canonical_before_1104 already holds a snapshot: step 1 has run') = 0;

CREATE TABLE IF NOT EXISTS market_context_daily_before_1104 AS market_context_daily;
INSERT INTO market_context_daily_before_1104 SETTINGS max_partitions_per_insert_block = 0
SELECT * FROM market_context_daily
WHERE throwIf((SELECT count() FROM market_context_daily_before_1104) > 0,
              'market_context_daily_before_1104 already holds a snapshot: step 1 has run') = 0;
