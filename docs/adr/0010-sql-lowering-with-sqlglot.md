# 0010. Lower expressions to SQL through sqlglot

- **Status:** Accepted; location refined by [0016](0016-sql-lowering-location.md)
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.2 to 4.4

## Decision

Each expression node's `lower_sql()` returns a sqlglot expression tree, not a string. One compiler assembles queries as sqlglot trees and renders them with the ClickHouse dialect, with literals as typed ClickHouse query parameters. It replaces the four string-building compilers (`sigmarail_bool_expr.py`, `query_compile.py`, `query.py`, `table_query_v1.py`). Ibis is not adopted.

## Why

- sqlglot is already a pinned core dependency, used for `where_sql` parsing, joins and SQL view lineage.
- Building trees instead of f-strings makes generated SQL inspectable and checkable. The lineage generator can read compiled screens with the same code it uses for warehouse views.
- Ibis would add a second translation layer: our JSON AST to Ibis, then Ibis to SQL, which Ibis itself does through sqlglot. Its strengths (several engines, a Python dataframe API) do not apply: ClickHouse is the engine and agents author JSON.
- ClickHouse-specific features the warehouse relies on, such as `FINAL`, `LEFT ANY JOIN`, typed parameters, array functions and UDFs, need escape hatches in a portable layer but are direct in sqlglot.

## Consequences

- Generated SQL is tested by parsing it back with sqlglot and comparing trees, and by running it against fixtures.
- Ibis can still be used in a research notebook. It is not part of the compiler.
