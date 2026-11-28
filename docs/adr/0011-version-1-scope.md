# 0011. Version 1 scope

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Version 1 of the strategy engine supports:

- US equities, daily decisions, long positions only, one account;
- backtest, optimization, paper trading and live trading.

Live deployment of a strategy requires a reconciled paper run of the same strategy hash, in addition to the existing qualifying-backtest gate.

Validation rejects anything outside this scope with a clear diagnostic until it is designed: intraday decisions, short positions, futures, options, other markets and multi-leg or pairs strategies.

## Why

A fixed scope keeps the first contracts small: one asset class, one decision cadence and no borrow or margin rules. Live is included so the design covers order lifecycle, restart and broker reconciliation from the start.

## Consequences

- Position, order and account state (A3) must cover live needs: restart recovery and broker reconciliation.
- Execution must define live order lifecycle, rejection and partial-fill handling in version 1.
- Each deferred capability needs its own decision record before it is enabled.
