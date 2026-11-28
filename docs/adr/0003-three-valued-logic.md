# 0003. Distinguish unknown fields, insufficient history and missing data

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2

## Decision

Three different situations get three different behaviors:

| Situation | Example | Behavior |
|---|---|---|
| **Field does not exist** | `sma_200d` typo; field not in the dataset | **Error at validation**, before any run |
| **Not computable yet** | 200-day average for a stock with 100 days of history | Value is **unavailable** (`NULL`). Never a shorter-window value under the longer name |
| **Expected data missing** | vendor gap; no row for an active ticker on a trading day | **Data-quality error**, found by a coverage check before the run, not per expression |

For unavailable values:

- Comparisons return `unknown`. `all`, `any` and `not` use three-valued logic, so `not unknown` is `unknown`.
- A rule fires, and a query keeps a row, only when the condition is exactly `true`.
- Each unknown is counted in the run diagnostics and rule trace by field, so it is visible, not silent.
- Authors who want different handling say so with `is_known(x)` or `coalesce(x, fallback)`.
- Every metric declares its minimum history. Its SQL returns `NULL` until that many bars exist.

## Why

New listings and short histories are normal and must not stop a market-wide screen. A shorter average labeled as the longer one silently changes meaning. This matches common practice: TA-Lib and pandas rolling windows return `NaN` until the window is full, and QuantConnect indicators report `IsReady = false` during warm-up. Three-valued logic matches SQL `NULL`, and fixes today's behavior where `not (close > sma50)` is true when `sma50` is missing.

## Consequences

- Known violations to fix: `sma200d` and similar averages in `src/sigmarail/sql/schema/02-schema-daily_metrics.sql` average whatever rows exist; `83-schema-stage_analysis.sql` converts a missing `sma200d` to `0.0`.
- Run admission gains a data-coverage check for the fields and dates a strategy needs.
