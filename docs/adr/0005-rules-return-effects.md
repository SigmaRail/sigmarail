# 0005. Rule actions return effects

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

A rule is a condition plus ordered actions. Actions are pure: they return typed effects such as `TargetWeight(symbol, 0.95)` and never change state. The slot applies effects. One `Rule` model and one `RuleSet` executor, which returns a trace, replace the current two models and two executors.

## Why

Pure rules can be tested with plain inputs and expected outputs, run outside LEAN, and explain every decision through their trace.

## Consequences

Current `apply(context)` actions are rewritten as `effects(context)`. Design: section 4.5.
