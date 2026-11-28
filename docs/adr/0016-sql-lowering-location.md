# 0016. SQL lowering lives in SigmaRail core, keyed by node type

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2
- **Refines:** [0010](0010-sql-lowering-with-sqlglot.md)

## Decision

Expression node classes, validation, Python evaluation and `describe()` live in the Spec package, which stays importable with Pydantic alone. SQL lowering lives in SigmaRail core (`src/sigmarail/lang/`) as a registry from node type to a function that returns a sqlglot tree. A host that registers a new node with an `sql` backend registers its lowering in the same place.

## Why

The Spec package ships into the LEAN container, where sqlglot is not installed, and `packages/sigmarail-spec/tests/test_purity.py` enforces that. ADR 0010's decision, sqlglot trees in one compiler, is unchanged; only the location of the lowering code is fixed here.

## Consequences

- A node declares `backends` in Spec; a test asserts every node declaring `sql` has a registered lowering in core.
- LEAN never needs SQL lowering: metrics are computed in the warehouse and rules evaluate in Python.
