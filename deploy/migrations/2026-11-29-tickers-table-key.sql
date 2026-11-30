-- #71: key tickers by (`table`, permaticker), as Sharadar TICKERS is.
--
-- ORDER BY cannot be changed in place, so build a re-keyed copy and swap it in.
-- The copy reads every stored row version without FINAL, so a stocks/funds row
-- that survives in an unmerged part comes back. The rest return on the next
-- TICKERS reload (stocks + funds), which must follow this migration.
--
-- Afterwards: reload TICKERS, then rebuild daily_prices and the marts built
-- from it over full history. The previous table is kept as
-- tickers_before_table_key until the rebuild has been verified.

CREATE TABLE tickers_table_key AS tickers
ENGINE = ReplacingMergeTree(lastupdated)
ORDER BY (`table`, permaticker)
SETTINGS index_granularity = 8192
COMMENT 'Central metadata for all securities. Provides ticker symbols, company names, exchange, industry classifications, and status. Sourced from Sharadar TICKERS table.';

INSERT INTO tickers_table_key SELECT * FROM tickers;

EXCHANGE TABLES tickers AND tickers_table_key;

RENAME TABLE tickers_table_key TO tickers_before_table_key;
