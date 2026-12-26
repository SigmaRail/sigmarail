-- Which security held which ticker, and when (ADR 0142 rule 2). `sigmarail.ticker_identity.build_table`
-- fills it at the end of each full daily load, from TICKERS, ACTIONS and the vendor's numbered keys, as a
-- second table swapped in whole. Only `window_fetched` is carried over from the rows before.
--
-- It says who held a name, not who owns a stored row, so a join on ticker and date alone is wrong:
--   * A held name with no known first day reads as held from the start, though its security was first priced
--     years later. A reader applies ADR 0142 rule 4 (Life): no price is a security's own from before its first
--     price in TICKERS.
--   * One security can have two rows for a name, each with its own evidence. A reader counts each security once.
CREATE TABLE IF NOT EXISTS ticker_identity
(
    `permaticker` String COMMENT 'The security, as TICKERS numbers it. Empty for a holder ACTIONS shows and no list identifies; the placeholder itself where ticker is one (ADR 0145).',
    `ticker` String COMMENT 'A name the security held: a ticker, a numbered key or a stored placeholder.',
    `held_from` Nullable(Date) COMMENT 'The first day it held the name, where a rename records it, or a placeholder''s first stored day; NULL where unknown.',
    `held_to` Nullable(Date) COMMENT 'The last day it held the name: the day before a rename took it away, or a delisted security''s last price, or the end of the prices that carry on after it (ADR 0142 rule 4); NULL where it still holds it or the day is unknown.',
    `evidence` LowCardinality(String) COMMENT 'What the row rests on, joined by +: tickers, rename (ACTIONS), numbered_key (a delisted security''s key with its number removed) or unidentified (a stored placeholder).',
    `window_fetched` Nullable(Date) COMMENT 'The day the window the vendor serves for the name was last downloaded after this security''s rename; NULL where no such download is recorded: there was none, or it was made before this column existed.'
)
ENGINE = MergeTree
ORDER BY (ticker, permaticker)
SETTINGS index_granularity = 8192
COMMENT 'Which security held each ticker, and when: one row per permaticker, ticker and span (ADR 0142 rule 2). It says who held a name, not who owns a stored row: a reader also applies rule 4 (Life, from the first price in TICKERS) and counts each security once.';
