---
name: sigmarail-lean-contract-change
description: Coordinate a versioned SigmaRail contract or capability change with the Lean runtime. Use when a requested change can affect strategy schemas, ASTs, slots, capabilities, or runtime compatibility across these repos.
---

# Coordinate a SigmaRail and Lean contract change

Keep SigmaRail's canonical contract and Lean's runtime support aligned, and state clearly when only one side has been implemented or validated.

## Before editing

- Read the root and nearest `AGENTS.md` files for both repositories. The canonical Spec package is `sigmarail/packages/sigmarail-spec/`; Lean consumes its versioned contract.
- Identify the requested behavior, affected contract version or reference, compatibility expectations, and observable definition of done. Use existing examples and tests to resolve conventions; surface any semantic gap instead of inventing fields or behavior.
- Inspect Git status and select the active checkout for each affected repo under its checkout policy. Continue existing work in place, preserve unrelated changes, and do not move, stash, reset, or discard work to change checkouts.
- Decide whether Lean actually needs a runtime change. A SigmaRail-only contract or data change does not automatically require edits to Lean.

## Contract and consumer sequence

1. Make required contract changes in `sigmarail/packages/sigmarail-spec/` before adding runtime support. Update the relevant schemas, AST/compiler behavior, examples, and tests.
2. Regenerate contract artifacts with `packages/sigmarail-spec/tools/build.py` and the LEAN subset with `packages/sigmarail-spec/tools/sync_lean_vendor.py`. Review the generated diff; do not hand-edit generated copies.
3. If Lean must support the change, implement only behavior expressed by the versioned contract. Preserve the five contract-defined slots and their boundaries. If Lean's dependency is a published package, verify its actual version pin and compatibility path before proposing a bump; do not assume publication or change a pin without establishing that it is needed.
4. Validate each changed repo using its own guidance: focused Spec checks and generation in SigmaRail; relevant runtime checks in Lean, including a Release build and smoke backtest when runtime or container behavior changes. Report checks that were not run.

## Handoff

Report the contract version/reference, which repos and artifacts changed, the dependency pin or release coordination if applicable, validation performed per repo, and unresolved work. Claim end-to-end support only after both the contract and required runtime have been validated. Do not publish packages or images, change hosted runtimes, or perform production or broker operations without explicit authorization.
