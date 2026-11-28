# 0008. Keep the metric registry with the module registry

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Metric definitions are registered alongside the module and dataset registry described in `packages/sigmarail-spec/docs/MODULE_ARCHITECTURE.md`, so a metric and the warehouse table that stores it have one owner.

## Why

The module registry already owns datasets, fields, joins and time alignment. A separate metric registry would duplicate ownership.

## Consequences

Promoting a metric to a stored column is a module change with its transform and parity test. Design: section 4.3.
