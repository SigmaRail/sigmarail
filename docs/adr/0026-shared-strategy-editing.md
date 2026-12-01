# 0026. People and agents edit one strategy document; runs keep their own copy

- **Status:** Accepted (2026-11-30, #85)
- **Date:** 2026-11-30
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.12; refines its `strategy.patch` row. Builds on 0009, 0014 and 0025.

## Decision

1. **Studio is a full authoring tool, shared with agents.** A person may build a whole strategy in Studio, an agent may build it through SigmaRail MCP, or both may work on it together. Studio is not only for review.
2. **A strategy is one editable document.** Saving updates it. Saving never creates a `-vN` copy. A run, optimization or deployment records the exact document it used (its stored copy and content hash), which is what makes results reproducible (0014). A named version, when wanted, is an optional label on a save.
3. **Every save names the content hash it replaces.** A save without it, or with a hash that is no longer current, is refused with the current hash. This applies to Studio, MCP and the REST API. Creating a new strategy needs no hash.
4. **Studio merges by rule when someone else saved.** When the stored document changes during an edit, Studio compares three documents: the one the edit started from, the local edits and the stored one. Changes to different rules (matched by `id`), params, defs, allocation fields and other parts combine automatically. Only changes to the same item ask the person to choose.
5. **Agents edit with small operations, applied in one step.** An MCP edit tool takes operations addressed by ID, never by position: add a rule after `a1`, move `p2`, remove `r1`, set `alpha.rules[id=a2].when`, set `portfolio.allocation.max_positions`, set `params.target`. The server reads the document, applies the operations, validates and saves in one transaction against the given hash. It returns the new hash, the diagnostics and each touched rule's readable description. `sigmarail-spec` defines the operations and a pure function that applies them.
6. **Each save is kept in a history.** The history records the document, its hash, who saved it (person or agent) and when. It provides attribution and undo.

## Why

The simplest model that solves the actual problems. Today a save through MCP collides with unsaved Studio edits, a save without `expected_hash` overwrites silently, and every save of a strategy with runs creates a new `-vN`, so iterating leaves dozens of copies. Runs already store the strategy they ran (`strategy_snapshot`, `strategy_content_hash`), so saved copies add nothing to reproducibility. Rejected: a separate shared draft with revision numbers, an operation log and server-side merging with live push. That is the Google Docs and Figma model, and it costs far more than one person working with an agent needs. It can be added later if use shows a need.

## Consequences

- The backend stops creating `-vN` on save and requires the base hash. Existing `-vN` strategies stay as they are.
- Deployments and optimizations use their recorded copy, not the current document. Any that store only a hash also store the copy.
- SigmaRail MCP gains the edit tool. `SaveSigmaRailStrategy` requires `expectedHash` for an existing strategy.
- Studio keeps its periodic check for newer saves and adds the merge; a reload no longer discards local edits.
- The goal text on #33 is corrected to match rule 1.
