# 0006. Define what no matching rule means per slot

- **Status:** Proposed
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

| Slot | No matching rule means |
|---|---|
| Universe | not included |
| Alpha | no new insight |
| Portfolio | no change to the position or working orders |
| Risk | no change |
| Execution | not runnable: every target must match a rule |

## Why

Today "hold" in buy-and-hold is not authored; Python code retains positions. Explicit semantics make holding and retrying a rejected order expressible as rules.

## Consequences

Portfolio and Risk rules need position and pending-order state. Design: sections 4.6 and 4.7.
