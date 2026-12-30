# 0066. Contracts change only by the principles and the change rules; removals need the owner

- **Status:** Accepted (2026-12-05, #355), by the owner
- **Date:** 2026-12-05
- **Refined by:** [#1636](https://github.com/SigmaRail/sigmarail/issues/1636) (2026-12-28, the owner): rule 7: open issues, not a Built column, track what is built. The approvals stay.
- **Context doc:** [principles.md](../architecture/principles.md), [contracts.md](../architecture/contracts.md). Supersedes rule 2's guideline list in [0048](0048-merge-on-green-and-lead-acceptance.md); refines [0063](0063-scope-gate.md) and [0065](0065-two-issue-threads-and-owner-approvals.md) rule 8
- **Need:** owner request, 2026-12-05: "We need to circle back and look at the architecture rules and improving the overarching architecture guidance", after interfaces were redesigned and stripped down without converging on the product spec; the owner approved this proposal the same day
- **Cost:** none; documents only

## Decision

1. **One principles page, owned by the owner.** [principles.md](../architecture/principles.md) holds the design principles. Only the owner changes it. A design that seems to need breaking one stops and goes to the owner as one question.
2. **Checks load the principles.** The Architect, Quant developer, Data engineer, spec-checker and reviewer (contract angle) read them, and the spec-checker reports any conflict with them beside conflicts with records.
3. **One contract map.** [contracts.md](../architecture/contracts.md) lists each contract surface, its source of truth and its records. [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) becomes a historical analysis.
4. **Adding** to a surface needs an accepted record whose Need is on the `mvp-path` toward #33 M3, the current target (0063, 0065 rule 1).
5. **Removing, renaming or redefining** an existing part of a surface needs the owner's yes, quoted with its link in the record. Carrying out a removal an accepted record already decided needs nothing more.
6. **No reopening inside a build.** A build that conflicts with an accepted record stops and reports; it does not rewrite or work around the record.
7. **Built is tracked.** The ADR index shows whether each record is built, partly built (with its issue), not built (with its issue), deferred (0064), or process. Accepted decisions the code does not follow are listed in contracts.md as gaps for the Lead's queue.

## Why

The guidelines lived only in the Architect's role file, so builders and checkers never saw them, and the owner caught breaches after drafts existed (0042, 0045, 0058). The design document described an archived revision, so each agent rebuilt the contract from about 50 records. Accepted records went unbuilt without a trace: 0038's removal of the schema 2 tools is still not done, and the live MCP points agents at schema 2. Nothing gated removals or redefinitions once 0065 rule 8 replaced 0063 rule 3. A hard freeze of the M3 surfaces was rejected: #329, #346 and #269 add to them.

## Consequences

- `AGENTS.md`, the role files above and the `sigmarail-design-record` skill point to principles.md and contracts.md.
- The ADR index is split by area and gains a Built column.
- 0048 rule 2's guidelines are replaced by principles.md; the Lead still accepts records that keep to them (0065 rule 8), except removals, renames and redefinitions (rule 5).
- slot-authoring.md and technical-facts.md say which parts 0064 deferred.
