# 0007. Require explicit run settings

- **Status:** Proposed
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Every run states its dates or live mode, cash, benchmark, data snapshot, fees and slippage, and brokerage in a run spec separate from the strategy. There are no fallback values. Optimization varies only parameters declared in the strategy; LEAN `GetParameter` carries only run identity.

## Why

Runs currently fall back to 2022 dates and $100,000, and optimization overrides behavior outside the strategy document, so runs cannot be reproduced from the document.

## Consequences

Every submit path builds a complete run spec. Design: sections 4.10 and 4.11.
