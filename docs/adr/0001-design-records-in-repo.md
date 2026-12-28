# 0001. Record design decisions in the repository

- **Status:** Accepted
- **Date:** 2026-11-28
- **Refined by:** [#1636](https://github.com/SigmaRail/sigmarail/issues/1636) (2026-12-28, the owner): design changes are decided in the issue and the record arrives in the pull request that builds it.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md)

## Decision

Architecture and design decisions live in this repository: living design in `docs/architecture/`, one decision per file in `docs/adr/`. Design changes are reviewed as pull requests. Work items are GitHub issues labeled `design` that cite the decision records they implement.

## Why

Earlier agent work made design decisions inside chat sessions that were never written down or reviewed, so it was unclear what had been decided. Records next to the code are versioned with it and reviewable line by line.

## Consequences

- An agent changing a strategy, expression, metric, slot or run contract reads the relevant accepted records first.
- A change that conflicts with an accepted record needs a new record that supersedes it.
- Records stay short so a task loads only the ones it needs.
