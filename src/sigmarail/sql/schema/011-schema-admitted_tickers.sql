-- The ticker gate (ADR 0135). Every derived table takes its tickers from `admitted_tickers`.
-- `admitted_tickers` is a table that holds the result of the view `admitted_tickers_definition`,
-- the gate's one definition (rule 12).
--
-- security_type_map names every vendor `category` (ADR 0021) and the one `siccode` rule, by
-- mapping version (ADR 0016 rule 1). The newest version is the one in force; a new vendor
-- category is a new version, never an edit of an old one. A blank category, or one the newest
-- version does not name, falls to its fallback row (ADR 0135 rule 5).
CREATE TABLE IF NOT EXISTS security_type_map
(
    `mapping_version` UInt16 COMMENT 'Mapping version; the newest one is in force (ADR 0016 rule 1).',
    `match_on` LowCardinality(String) COMMENT 'What the row matches: category (tickers.category), siccode (tickers.siccode, compared as a number) or fallback (any category the version does not name, or a blank one).',
    `value` String COMMENT 'The category or siccode matched; empty on the fallback row.',
    `security_type` LowCardinality(String) COMMENT 'The security type the row gives.',
    `admitted` UInt8 COMMENT '1 when derived tables keep the type, 0 when the gate holds it out (ADR 0135).',
    `lastupdated` DateTime('America/New_York') DEFAULT now() COMMENT 'When the row was written.'
)
ENGINE = ReplacingMergeTree(lastupdated)
ORDER BY (mapping_version, match_on, value)
SETTINGS index_granularity = 8192
COMMENT 'Vendor category and siccode to security type, by mapping version, and whether derived tables keep the type (ADR 0016, ADR 0135).';

-- Mapping version 2 (ADR 0135 rules 2, 3 and 5). Written once: the schema load runs this on
-- every apply, and it inserts nothing when version 2 exists.
INSERT INTO security_type_map (mapping_version, match_on, value, security_type, admitted)
SELECT 2, match_on, value, security_type, admitted
FROM values(
    'match_on String, value String, security_type String, admitted UInt8',
    ('category', 'Domestic Common Stock', 'common_stock', 1),
    ('category', 'Domestic Common Stock Primary Class', 'common_stock', 1),
    ('category', 'Domestic Common Stock Secondary Class', 'common_stock', 1),
    ('category', 'Canadian Common Stock', 'common_stock', 1),
    ('category', 'Canadian Common Stock Primary Class', 'common_stock', 1),
    ('category', 'Canadian Common Stock Secondary Class', 'common_stock', 1),
    ('category', 'ADR Common Stock', 'adr', 1),
    ('category', 'ADR Common Stock Primary Class', 'adr', 1),
    ('category', 'ADR Common Stock Secondary Class', 'adr', 1),
    ('category', 'ETF', 'etf', 1),
    ('category', 'ETMF', 'etf', 1),
    ('category', 'ETN', 'etn', 1),
    ('category', 'CEF', 'cef', 1),
    ('category', 'IDX', 'index', 1),
    ('category', 'UNIT', 'unit', 1),
    ('category', 'MF', 'other', 1),
    ('category', 'ETD', 'etd', 0),
    ('category', 'Domestic Preferred Stock', 'preferred', 0),
    ('category', 'ADR Preferred Stock', 'preferred', 0),
    ('category', 'CEF Preferred', 'preferred', 0),
    ('category', 'Canadian Preferred Stock', 'preferred', 0),
    ('category', 'Domestic Common Stock Warrant', 'warrant', 0),
    ('category', 'ADR Common Stock Warrant', 'warrant', 0),
    ('category', 'Canadian Common Stock Warrant', 'warrant', 0),
    ('category', 'CEF Warrant', 'warrant', 0),
    ('siccode', '6770', 'blank_check', 0),
    ('fallback', '', 'unknown', 0)
)
WHERE (SELECT count() FROM security_type_map WHERE mapping_version = 2) = 0;

-- The gate's definition (ADR 0135 rule 1): the ticker-list rows of the price tables, admitted types only,
-- with each ticker's security_type and its shell window. A reader joins on ticker and drops
-- rows dated in [shell_from, admitted_from); both are NULL for a ticker with no window.
--
-- Shell window (rule 3): the merger date is the ticker's first `spacmerger` action; failing
-- that, its first `tickerchangefrom` after its first unit split (a same-day `tickerchangefrom`
-- a unit symbol, base || 'U' or base || '.U', and `tickerchangeto` the base) and within 1,100
-- days of it. The window runs from its latest `listed` action on or before the merger date to
-- the day before. No `listed` row, no window.
DROP VIEW IF EXISTS admitted_tickers_definition;

CREATE VIEW IF NOT EXISTS admitted_tickers_definition AS
WITH
map AS (
    SELECT match_on, value, security_type, admitted
    FROM security_type_map FINAL
    WHERE mapping_version = (SELECT max(mapping_version) FROM security_type_map)
),
merger_by_action AS (
    SELECT ticker, min(date) AS merger_date
    FROM actions FINAL
    WHERE action = 'spacmerger'
    GROUP BY ticker
),
unit_split AS (
    SELECT f.ticker AS ticker, min(f.date) AS split_date
    FROM (SELECT ticker, date, contraticker FROM actions FINAL WHERE action = 'tickerchangefrom') AS f
    INNER JOIN (SELECT ticker, date, contraticker FROM actions FINAL WHERE action = 'tickerchangeto') AS b
        ON b.ticker = f.ticker AND b.date = f.date
    WHERE f.contraticker IN (concat(b.contraticker, 'U'), concat(b.contraticker, '.U'))
    GROUP BY f.ticker
),
merger_by_split AS (
    SELECT s.ticker AS ticker, min(c.date) AS merger_date
    FROM unit_split AS s
    INNER JOIN (SELECT ticker, date FROM actions FINAL WHERE action = 'tickerchangefrom') AS c
        ON c.ticker = s.ticker
    WHERE c.date > s.split_date AND c.date <= s.split_date + 1100
    GROUP BY s.ticker
),
merger AS (
    SELECT
        if(a.ticker != '', a.ticker, s.ticker) AS ticker,
        if(a.ticker != '', a.merger_date, s.merger_date) AS merger_date
    FROM merger_by_split AS s
    FULL OUTER JOIN merger_by_action AS a ON a.ticker = s.ticker
),
shell_window AS (
    SELECT m.ticker AS ticker, max(l.date) AS shell_from, any(m.merger_date) AS admitted_from
    FROM merger AS m
    INNER JOIN (SELECT ticker, date FROM actions FINAL WHERE action = 'listed') AS l
        ON l.ticker = m.ticker
    WHERE l.date <= m.merger_date
    GROUP BY m.ticker
),
typed AS (
    SELECT
        t.*,
        multiIf(
            sic.security_type != '', sic.security_type,
            cat.security_type != '', cat.security_type,
            (SELECT any(security_type) FROM map WHERE match_on = 'fallback')
        ) AS security_type,
        multiIf(
            sic.security_type != '', sic.admitted,
            cat.security_type != '', cat.admitted,
            (SELECT any(admitted) FROM map WHERE match_on = 'fallback')
        ) AS admitted
    FROM (SELECT * FROM tickers FINAL WHERE `table` IN ('SEP', 'stocks', 'SFP', 'funds')) AS t
    LEFT JOIN (SELECT value, security_type, admitted FROM map WHERE match_on = 'category') AS cat
        ON cat.value = t.category
    LEFT JOIN (
        SELECT toFloat64(value) AS siccode_number, security_type, admitted FROM map WHERE match_on = 'siccode'
    ) AS sic
        ON sic.siccode_number = toFloat64OrZero(t.siccode)
)
SELECT
    typed.* EXCEPT (admitted),
    if(w.ticker = '', CAST(NULL, 'Nullable(Date)'), CAST(w.shell_from, 'Nullable(Date)')) AS shell_from,
    if(w.ticker = '', CAST(NULL, 'Nullable(Date)'), CAST(w.admitted_from, 'Nullable(Date)')) AS admitted_from
FROM typed
LEFT JOIN shell_window AS w ON w.ticker = typed.ticker
WHERE typed.admitted = 1;

-- The stored gate (ADR 0135 rule 12): the definition's columns and rows, nothing added. Every
-- reader reads this table; only ticker_gate.write_gate fills it, once per run before the first
-- transform, in a new table that it swaps in. Until rule 12 the name was the view: the schema
-- loader runs the DROP VIEW only while the name is still a view, and creates the table after the
-- definition, only if none exists, so loading the schema again never empties the stored rows.
DROP VIEW IF EXISTS admitted_tickers;

CREATE TABLE IF NOT EXISTS admitted_tickers
ENGINE = MergeTree
ORDER BY ticker
EMPTY AS SELECT * FROM admitted_tickers_definition;
