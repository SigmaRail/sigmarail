-- Fundamentals on their filing date: the staging rebuild (ADR 0105 rule 7, ADR 0106; #983).
--
-- Run by the Lead only, as the only writer (ADR 0085), with no backtest running.
--
-- Step 1 (this file): snapshot the ten existing tables the rebuild rewrites, as
-- <table>_before_983. They are audit copies: no transform reads them. Drop them in a later
-- step, logged on the Operator issue.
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

CREATE TABLE IF NOT EXISTS arq_before_983 AS arq;
INSERT INTO arq_before_983 SELECT * FROM arq;

CREATE TABLE IF NOT EXISTS ary_before_983 AS ary;
INSERT INTO ary_before_983 SELECT * FROM ary;

CREATE TABLE IF NOT EXISTS art_before_983 AS art;
INSERT INTO art_before_983 SELECT * FROM art;

CREATE TABLE IF NOT EXISTS arq_derived_before_983 AS arq_derived;
INSERT INTO arq_derived_before_983 SELECT * FROM arq_derived;

CREATE TABLE IF NOT EXISTS ary_derived_before_983 AS ary_derived;
INSERT INTO ary_derived_before_983 SELECT * FROM ary_derived;

CREATE TABLE IF NOT EXISTS art_derived_before_983 AS art_derived;
INSERT INTO art_derived_before_983 SELECT * FROM art_derived;

CREATE TABLE IF NOT EXISTS daily_fundamentals_before_983 AS daily_fundamentals;
INSERT INTO daily_fundamentals_before_983 SELECT * FROM daily_fundamentals;

CREATE TABLE IF NOT EXISTS screener_fundamentals_daily_before_983 AS screener_fundamentals_daily;
INSERT INTO screener_fundamentals_daily_before_983 SELECT * FROM screener_fundamentals_daily;

CREATE TABLE IF NOT EXISTS screener_ratings_before_983 AS screener_ratings;
INSERT INTO screener_ratings_before_983 SELECT * FROM screener_ratings;

CREATE TABLE IF NOT EXISTS screener_ratings_daily_before_983 AS screener_ratings_daily;
INSERT INTO screener_ratings_daily_before_983 SELECT * FROM screener_ratings_daily;
