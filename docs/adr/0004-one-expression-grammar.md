# 0004. Use one expression and query grammar

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

One set of typed node classes in `sigmarail_spec.expr` serves metrics, screener and data queries, rule conditions and action values. One `ref` node with namespaces replaces `col`, `pos` and aliases. Literals are typed (number, string, boolean). Each node declares its backends (`sql`, `python`). The universe, data, table and legacy filter grammars are removed.

## Why

At least eight grammars currently describe the same ideas with different names, literal rules and operators, and they disagree between SQL and Python.

## Consequences

No converters or migration tools are built. Screens and strategies that are still needed are rewritten directly in the new grammar. Frontend editors render from node schemas instead of hand-written per-node code. Design: sections 3.1 to 3.2, 4.2 and 4.4.
