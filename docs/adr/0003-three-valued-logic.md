# 0003. Treat missing data as unknown

- **Status:** Proposed
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Comparisons with a missing operand return `unknown`. `all`, `any` and `not` use three-valued logic, so `not unknown` is `unknown`. A rule fires, and a query keeps a row, only when its condition is exactly `true`. Authors handle missing data explicitly with `is_known(x)` and `coalesce(x, fallback)`.

## Why

Today a missing value makes a comparison false, so `not (close > sma50)` is true when `sma50` is missing and an exit can fire on missing data. Three-valued logic matches SQL `NULL`, so both backends agree.

## Consequences

Some existing negated filters change meaning. The grammar converter reports each one. Design: section 4.2.
