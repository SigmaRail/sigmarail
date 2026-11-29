# 0021. Exposed fields keep their source field name

- **Status:** Accepted (decided by the owner, 2026-11-29)
- **Date:** 2026-11-29
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.3

## Decision

A column that carries a provider field into another table, such as the screener, a view or an MCP result, uses that field's name from the original provider table verbatim. Examples: `closeunadj` from Sharadar SEP/SFP and `marketcap` from Sharadar DAILY.

A new name is allowed only for a genuinely new computation. An existing SigmaRail name for the same formula is reused (for example `adv20_dollar`). The column COMMENT states the source table and field, or the formula and its inputs.

## Why

Invented names hide provenance. The screener's unadjusted close was first exposed as `close_raw`, so nobody could tell where it came from without reading the SQL. Every value has to be traceable back to its original field.

## Consequences

- `close_raw` is renamed to `closeunadj`.
- New screener, catalog and MCP fields are reviewed against the provider's field names.
