# 0027. Saving accepts an incomplete strategy; running requires a valid one

- **Status:** Accepted (2026-11-30, #86)
- **Date:** 2026-11-30
- **Context doc:** [strategy-editing.md](../architecture/strategy-editing.md), section 3; implements the "warnings at validation, errors at admission" check in [reference/liquid-universe.md](../architecture/reference/liquid-universe.md). Follows 0026.

## Decision

1. **A save needs only a valid outline.** The document is a JSON object with `kind: sigmarail.strategy` and `version: 3`. It has `name`, `params`, `defs`, `schedule`, the five slots and `portfolio.allocation`, each the right JSON type. Every rule is an object whose `id` matches `^[a-z][a-z0-9_]{0,62}$` and is unique within its slot. A document that fails the outline is refused.
2. **Everything else is a diagnostic, not a refusal.** This covers empty slots, a rule with no condition or no action, missing allocation limits, unknown fields and type errors. A save returns the diagnostics with the new hash.
3. **Starting a run needs zero diagnostics.** Backtest, optimization and deployment admission refuse a document with any diagnostic, before any job or deployment record is created. This is unchanged for backtests and is added for optimization.

## Why

Under 0026 a person and an agent build a strategy one change at a time, and almost every intermediate state is incomplete. Today a version 3 document can't be saved until it passes every check, so work in progress can't be shared. The outline is the minimum that rule-ID edits (0026 rule 5) and Studio's merge (0026 rule 4) need to work.

## Consequences

- Saved strategies may not be runnable. Studio and MCP show a strategy's diagnostics and whether it can run.
- Admission stays the only gate for running. It already exists for backtests and is added for optimization.
