-- One-time backfill for ADR 0047 (#175): exchange and category on snapshot rows written
-- before ADR 0047.
--
-- Run by the Operator once, after the schema apply has added exchange, category and
-- observed_on to ticker_classification_daily, and before the screener refresh. It needs
-- the owner's approval and a snapshot of the table first (AGENTS.md).
--
-- Rows written before ADR 0047 carry the labels of the `tickers` row read when they were
-- written, not of their date. They get today's exchange and category the same way, so
-- security_type keeps its current meaning for history instead of turning `unknown`.
-- observed_on stays 1970-01-01 (not known), so classification_pit stays false on them.
--
-- Idempotent: only rows with an empty category and an unknown observed_on are rewritten,
-- and only from a tickers row that has a category. A rewritten row keeps its date and
-- labels; its lastupdated moves one second so the ReplacingMergeTree keeps it.
INSERT INTO ticker_classification_daily
    (ticker, date, sector, industry, famaindustry, sicsector, sicindustry, exchange, category, observed_on, lastupdated)
SELECT
    c.ticker, c.date, c.sector, c.industry, c.famaindustry, c.sicsector, c.sicindustry,
    t.exchange, t.category, c.observed_on, c.lastupdated + 1
FROM ticker_classification_daily AS c FINAL
INNER JOIN (
    SELECT ticker, argMax(exchange, lastupdated) AS exchange, argMax(category, lastupdated) AS category
    FROM tickers FINAL
    WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds') AND category != ''
    GROUP BY ticker
) AS t ON t.ticker = c.ticker
WHERE c.category = ''
  AND c.observed_on = toDate('1970-01-01');
