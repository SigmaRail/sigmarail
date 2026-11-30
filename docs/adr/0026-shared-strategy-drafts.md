# 0026. People and agents edit one shared strategy draft, one change at a time

- **Status:** Accepted (2026-11-30, #85)
- **Date:** 2026-11-30
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.12; refines its `strategy.patch` row. Builds on 0009 and 0025.

## Decision

1. **Studio is a full authoring tool, shared with agents.** A person may build a whole strategy in Studio, an agent may build it through SigmaRail MCP, or both may work on it together. Studio is not only for review.
2. **Each strategy has one working draft, separate from its saved versions.** Studio and MCP edits go to the draft. The draft has a revision number and a log of each change, recording who made it (person or agent), when, and the operation. **Save version** turns the draft into a saved version. The existing rules still apply: a strategy with runs is saved as a new `-vN`, and saved versions are never changed.
3. **Edits are small operations that name what they change by ID, not by position.** Rules are addressed by slot and rule `id`, params and defs by name, and other parts by their field path. Examples: add a rule after `a1`, move `p2`, remove `r1`, set `alpha.rules[id=a2].when`, set `portfolio.allocation.max_positions`, set `params.target`. Plain JSON Patch array indices are not used, because a reorder in Studio would redirect an agent's patch to the wrong rule.
4. **Every operation names the draft revision it was made against.** The server applies it if nothing it touches has changed since that revision. It merges with changes to other rules and other parts. If the same item changed, it returns a conflict naming that item and the current revision, and the caller re-reads and retries.
5. **Every operation returns the result.** It returns the new revision, the document's diagnostics (paths as in `strategy.validate`), and the readable description of each rule it touched.
6. **The Spec owns the operations; the backend owns the draft.** `sigmarail-spec` defines the operation schema and a pure function that applies one to a document. The backend stores drafts and their logs and enforces revisions. Studio and MCP both call the same backend service. Studio's editor sends the same operations, so a person's edits merge with an agent's in the same way.
7. **Whole-document writes remain for creating and importing a strategy.** Like edits, they must name the revision or content hash they replace. A save that names none never overwrites an existing strategy.

## Why

Today Studio and MCP save whole documents. A save from MCP collides with any unsaved Studio edits, so the only choice is to reload and lose them. A save that sends no `expected_hash` silently overwrites. Each save of a strategy with runs creates a new `-vN`, so an agent iterating through saves leaves dozens of versions behind. Small operations with diagnostics let an agent fix one problem at a time without resending the whole document. They also give a change history a person can read and attribute. Addressing by ID keeps a person's reorder from breaking an agent's edit.

## Consequences

- SigmaRail MCP gains tools to read a draft, apply operations, and save a version. Whole-document save stays for new strategies and imports, with a required base.
- Studio edits the draft, shows changes made by others as they arrive and who made them, and keeps unsaved local changes that don't conflict.
- Runs, optimizations and deployments always use a saved version, never a draft (0007, 0014).
- How drafts are stored and how Studio learns of new revisions (polling or push) are implementation choices, recorded in the PR that builds them.
- The goal text on #33 ("the UI is for review") is corrected to match rule 1.
