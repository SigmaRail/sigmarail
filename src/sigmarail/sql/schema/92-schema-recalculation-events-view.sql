-- =============================================================================
-- Recalculation Events View
-- Events that drive metrics recalculation (splits, spinoffs, sp500 changes, etc.)
-- Queryable by date with recalculation_start_date for lookback.
-- =============================================================================

DROP VIEW IF EXISTS recalculation_events_view;


CREATE VIEW IF NOT EXISTS recalculation_events_view AS
WITH price_first AS (
    SELECT ticker, min(date) AS first_date FROM sep GROUP BY ticker
    UNION ALL
    SELECT ticker, min(date) AS first_date FROM sfp GROUP BY ticker
),
first_per_ticker AS (
    SELECT ticker, min(first_date) AS first_price_date FROM price_first GROUP BY ticker
),
action_events AS (
    SELECT
        a.date,
        a.action,
        a.ticker,
        a.name,
        a.value,
        a.contraticker,
        coalesce(f.first_price_date, a.date) AS recalculation_start_date,
        'actions' AS source
    FROM actions a FINAL
    -- ADR 0135 rule 1: admitted tickers only, outside their shell window.
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = a.ticker
    LEFT JOIN first_per_ticker f ON f.ticker = a.ticker
    WHERE (g.gate_from IS NULL OR a.date < g.gate_from OR a.date >= g.gate_to)
      AND a.action IN (
        'split', 'spinoff', 'spinoffdividend', 'adrratiosplit', 'dividend',
        'tickerchangefrom', 'tickerchangeto', 'mergerto', 'mergerfrom',
        'acquisitionof', 'acquisitionby', 'delisted', 'bankruptcyliquidation',
        'regulatorydelisting', 'voluntarydelisting'
    )
),
sp500_events AS (
    SELECT
        date,
        action,
        ticker,
        name,
        toNullable(0.0) AS value,
        contraticker,
        date AS recalculation_start_date,
        'sp500' AS source
    FROM sp500 FINAL
    INNER JOIN (SELECT DISTINCT ticker AS gate_ticker, shell_from AS gate_from, admitted_from AS gate_to FROM admitted_tickers) AS g ON g.gate_ticker = sp500.ticker
    WHERE action IN ('added', 'removed')
      AND (g.gate_from IS NULL OR sp500.date < g.gate_from OR sp500.date >= g.gate_to)
)
SELECT * FROM action_events
UNION ALL
SELECT * FROM sp500_events;
