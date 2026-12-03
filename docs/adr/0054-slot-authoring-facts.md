# 0054. Studio's slot authoring is built from Spec facts: slot jobs, condition trees, requirements and methods

- **Status:** Proposed
- **Date:** 2026-12-02
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) (the UI and delivery). Builds on 0003, 0006, 0026, 0027, 0038 and 0040. Refines [strategy-editing.md §3.3](../architecture/strategy-editing.md#33-rule-descriptions). Issue #259.

## Decision

1. **Slot jobs are Spec data.** `GetSigmaRailStrategyAuthoring` gains one entry per slot, generated from the Spec's slot definitions:
   - the question the slot answers;
   - the namespaces its rules read;
   - the effects it may return;
   - what no matching rule means (0006).

   Studio's slot headers render this entry and add no text of their own.
2. **Conditions are a view of the AST, not a new format.** `edits.conditions(expr)` turns a boolean expression into a tree. An `all` becomes lines, an `any` becomes a group, and every other boolean node is a leaf. A leaf carries:
   - its AST path;
   - its `describe()` text;
   - the fields and params it reads;
   - for a comparison, its two operands.

   Each leaf's group (trend, strength, range position, liquidity, volatility, fundamentals, classification, …) is the `group` of the first field it reads. `FieldSpec` gains `group`. The document is unchanged. Edits still go through 0026 operations on the AST.
3. **One condition evaluation, shared by the funnel and the ticker check.** Given a document, a decision date and optionally one ticker, SigmaRail core returns each leaf's value per ticker (true, false or unknown, 0003) and, for a comparison, its operand values.
   - **Universe `where`:** one SQL scan over the screener (0002, 0018), using the normalised mask of 0051.
   - **Alpha rules reading only `row`, `param`, `def`, `mkt` and `regime`:** the same scan over the Universe's members.
   - **Rules that read `pos`, `acct`, `order` or `cand`:** a run supplies the values. The run trace records each leaf's value and operands for each rule it evaluates.

   The funnel is a set of facts per leaf, in document order: the rows left after it, the rows it alone removes (binding), and whether it removes none of them (redundant). Nothing is sampled.
4. **Requirements are facts, not a lint.** Spec lists each slot's requirements, each with an id, a slot, text, the record it comes from, and a check over the document. There are two kinds:
   - **`run` requirements** are the existing diagnostics. Examples: an empty slot, or an Execution target no rule matches (0006). They block runs (0027).
   - **`coverage` requirements** say only that the document contains something or doesn't. Examples: a `security_type` filter (0016), a `closeunadj` floor (0020), a liquidity floor, a stop, an exit for each setup, a buy stop for a pivot setup.

   A coverage requirement never blocks a run and never names a method. Validate returns both kinds, and diagnostics stay the only run gate (0038 rule 3).
5. **Methods are version 3 edit operations with sources.** The Spec holds a method catalog: one file per method under `packages/sigmarail-spec/methods/`. Each file declares:
   - its sources and the slots it fills;
   - its params and the data fields it requires;
   - how it differs from its sources;
   - the 0026 operations that insert it, with rule ids and param names prefixed by the method id.

   Inserting a method applies those operations against a base hash, like any edit. Nothing is applied implicitly. The catalog replaces the schema 2 setup recipes that 0038 rule 4 removes.
6. **Agent proposals are operations shown as a diff.** A plain-language request returns 0026 operations and the diff they would make. The diff is applied only when the person accepts it.

## Why

The owner wants each slot to explain itself, conditions to show which one binds, the minimum to be visible, and well-known methods to be at hand. If Studio wrote any of that itself, it would drift from the Spec: slot text from 0006, groups from the catalog, and method rules that never pass validation. Deriving it all from the AST and the catalog keeps one source and leaves documents unchanged. Making the issue's minimums blocking would choose behaviour for authors. `etf-momentum-rotation`, an accepted example, has no Risk rule and would stop running. So only what the runtime can't execute blocks, and everything else is a stated fact.

## Consequences

- Spec work: `conditions`, `FieldSpec.group`, slot jobs, requirements, and the method catalog with tests that apply every method. Core work: condition evaluation. The runtime trace gains condition values. MCP adds a methods query and a requirements field on Validate. Studio implements slot-authoring.md.
- `GetSigmaRailStrategySetupRecipes` and the schema 2 recipes are removed as 0038 rule 4 already says. Methods start from the v3 examples.
