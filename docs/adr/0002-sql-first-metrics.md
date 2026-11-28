# 0002. Compute metrics SQL first

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Market-data calculations (metrics) are computed in this order of preference:

1. a stored warehouse column;
2. generated ClickHouse SQL;
3. ClickHouse extensions: SQL UDFs, array and lambda functions, executable UDFs;
4. Python outside ClickHouse, only with a recorded reason the first three are not feasible.

Metrics needed for screening must be stored or computable inside ClickHouse.

## Why

Formulas stay transparent in SQL views for researchers, screening runs across the whole market in one query, and a backtest gets every date at once.

## Consequences

- Python is primarily for rules over position, order and account state, not for recomputing market data.
- A Python metric runs only on a SQL-narrowed candidate set or after being stored.
- Every backend uses point-in-time data, tested per metric. Design: section 4.3.
