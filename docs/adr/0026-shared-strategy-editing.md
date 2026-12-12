# 0026. People and agents edit one strategy document; runs keep their own copy

- **Status:** Accepted (2026-11-30, #85)
- **Date:** 2026-11-30
- **Amended:** 2026-12-11 (#1004), rule 7, accepted by the Lead 2026-12-11 (ADR 0065 rule 8, #1033): a served version hash carries the time that version was first saved. Need: the product designer's Done-when line 3 on #1004: "A version is named by when it was saved, not only by its hash." It is on the M3 path. On Deploy a person picks the version to promote and paper trade from a list that reads "version #24258416" (`PromotePanel.tsx`), and can't tell one version from another. Cost: six `*_saved_at` keys on five answers where a person chooses or names a version, and their MCP operations; one grouped lookup per answer, `api.graphql` descriptions, and the webapp's hand-written types (`types.ts`); no new store.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.12; refines its `strategy.patch` row. Builds on 0009, 0014 and 0025.

## Decision

1. **Studio is a full authoring tool, shared with agents.** A person may build a whole strategy in Studio, an agent may build it through SigmaRail MCP, or both may work on it together. Studio is not only for review.
2. **A strategy is one editable document.** Saving updates it. Saving never creates a `-vN` copy. A run, optimization or deployment records the exact document it used (its stored copy and content hash), which is what makes results reproducible (0014). A named version, when wanted, is an optional label on a save.
3. **Every save names the content hash it replaces.** A save without it, or with a hash that is no longer current, is refused with the current hash. This applies to Studio, MCP and the REST API. Creating a new strategy needs no hash.
4. **Studio merges by rule when someone else saved.** When the stored document changes during an edit, Studio compares three documents: the one the edit started from, the local edits and the stored one. Changes to different rules (matched by `id`), params, defs, allocation fields and other parts combine automatically. Only changes to the same item ask the person to choose.
5. **Agents edit with small operations, applied in one step.** An MCP edit tool takes operations addressed by ID, never by position: add a rule after `a1`, move `p2`, remove `r1`, set `alpha.rules[id=a2].when`, set `portfolio.allocation.max_positions`, set `params.target`. The server reads the document, applies the operations, validates and saves in one transaction against the given hash. It returns the new hash, the diagnostics and each touched rule's readable description. `sigmarail-spec` defines the operations and a pure function that applies them.
6. **Each save is kept in a history.** The history records the document, its hash, who saved it (person or agent) and when. It provides attribution and undo.
7. **A served version hash carries when that version was first saved** (amended 2026-12-11, #1004).
   - Where a person chooses or names a version, the backend serves beside its content hash the time that version was first saved. That is in GraphQL and the SigmaRail MCP alike; all of these are inside `GenericScalar` answers, so `api.graphql` changes only in descriptions. (Corrected 2026-12-12, #1034: the record first gave the run list's `ir_content_hash` to `sigmarailBacktestRuns`, which serves `strategy_content_hash`; the backend's REST run list in `sigmarail_bridge`, which Studio's Backtests tab reads, serves `ir_content_hash`. Both get the key; neither is in `studio/`.) The keys:

     | Answer | Hash served today | Added beside it |
     |---|---|---|
     | `sigmarailBacktestRuns`, every row | `strategy_content_hash` | `strategy_content_saved_at` |
     | the backend's REST run list (`/api/backtests/runs`, `sigmarail_bridge`), a completed run | `ir_content_hash` | `ir_content_saved_at` |
     | `sigmarailBacktestJob` | `strategy_content_hash` | `strategy_content_saved_at` |
     | a deployment (0103 rule 2) | `strategy_content_hash` | `strategy_content_saved_at` |
     | `sigmarailStrategyEvidence` | `versions[].content_hash`, `current_content_hash` | `versions[].saved_at`, `current_saved_at` |

     Deploy names the version to promote from the deployment's hash, so the gate needs no key of its own. A run list's unfinished job rows serve no hash today and stay as they are. The other hashes (optimizations, `spec_ir_content_hash`, `base_strategy_content_hash`, the report's provenance) are technical detail and stay bare until a page names a version by them.
   - **The value:** the `created_at` of the earliest rule 6 history entry of that strategy with that content hash, in UTC. The first save, because a version's name should never change. A later save of the same content, as after an undo, doesn't rename it.
   - **Scope.** The lookup goes through the strategy the answer already resolved for the caller, by its record, never by `ir_id` or hash alone, so it can't read another workspace's history. A shared strategy has one history, so everyone who can see it sees the same time.
   - **No entry, no time.** A hash with no history entry serves null: a version saved before the history existed. That is 53 of the 118 backtest records in staging's database on 2026-12-11. The backend doesn't substitute another time, such as when the run started. Studio says the version's save time isn't on record and shows the hash.
   - Clients show the time as served, in the person's time zone. The hash stays the version's identity: clients match versions by hash, never by time, and show the hash behind the version's id control.

## Why

The simplest model that solves the actual problems. Today a save through MCP collides with unsaved Studio edits, a save without `expected_hash` overwrites silently, and every save of a strategy with runs creates a new `-vN`, so iterating leaves dozens of copies. Runs already store the strategy they ran (`strategy_snapshot`, `strategy_content_hash`), so saved copies add nothing to reproducibility. Rejected: a separate shared draft with revision numbers, an operation log and server-side merging with live push. That is the Google Docs and Figma model, and it costs far more than one person working with an agent needs. It can be added later if use shows a need.

## Consequences

- The backend stops creating `-vN` on save and requires the base hash. Existing `-vN` strategies stay as they are.
- Deployments and optimizations use their recorded copy, not the current document. Any that store only a hash also store the copy.
- SigmaRail MCP gains the edit tool. `SaveSigmaRailStrategy` requires `expectedHash` for an existing strategy.
- Studio keeps its periodic check for newer saves and adds the merge; a reload no longer discards local edits.
- The goal text on #33 is corrected to match rule 1.
