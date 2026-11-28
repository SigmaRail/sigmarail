# 0009. Start strategy document version 3

- **Status:** Proposed
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Define a clean strategy document version 3 with `params`, `defs`, `schedule` and five slot rule lists, instead of extending schema 2 with `slot_rules_version`.

## Why

Schema 2 mixes legacy behavior fields with the new slot format, which is a large source of confusion for agents and the UI.

## Consequences

Schema 2 documents stay readable for migration and pinned legacy runs only. Design: section 4.7.
