# 0054. Studio's slot authoring is built from Spec facts: slot jobs, condition trees, requirements and methods

- **Status:** Accepted (2026-12-02, #261), by the Lead (ADR 0048); partly deferred by 0064
- **Refined by:** [0090](0090-slot-profile.md) (2026-12-09, #810): rule 1's sentence "Studio's headers render this entry" no longer holds. The slot header is retired, and the Learn sidecar renders the entry, with each slot's profile. The questions were rewritten in plain words, with the owner's yes as quoted in 0090. [0072](0072-execution-covers-every-side.md) (2026-12-08, #635): rule 4's Execution `coverage` item is a `run` diagnostic, `uncovered_side`.
- **Date:** 2026-12-02
- **Context doc:** [slot-authoring.md](../architecture/slot-authoring.md) covers the UI and delivery. Builds on 0003, 0006, 0026, 0027 and 0040. Refines 0038 rule 1: Validate's result gains `requirements`. Refines [strategy-editing.md §3.3](../architecture/strategy-editing.md#33-rule-descriptions). Issue #259.
- **Amended:** 2026-12-14 (#1214), accepted by the owner 2026-12-14 ("Accept them"); rule 2, for Learn siblings; the owner, 2026-12-14: "when showing the Learning section for a field or a operator or condiftion ... they should be in context of sibling learn topics such that if you mousing over fields or operators, the learn topic gets context for the field or operator". `FieldSpec.group` is built as rule 2 says, on every catalog (about 335 fields), from one served table `{id, title, meaning}` of about 12 groups (trend, strength, range position, liquidity, volatility, fundamentals, classification, …, `other`). `v3_authoring()` serves each field's `group` and the table, and MCP's authoring answer carries them. A Learn field topic shows its siblings: the fields of the same group and unit, in catalog order (for `px.high`: open, low, close and their dividend-adjusted forms; for `px.sma50d`: the other averages, not the 30-day high). Unit splits the group so a sibling list stays short; a Spec test fails when a field has no group or a group and unit pair holds more than 15 fields. Group and namespace are Learn topics too (`group:<id>`, `namespace:<ns>`, with `row` split by its source prefix). Additions only: no document, hash or behaviour change.
- **Amended:** 2026-12-24 (#683), rule 5, accepted by the Lead 2026-12-24 (ADR 0065 rule 8): the edit operation `insert_method` inserts a method. Need: #267 deliverable 2, the reusable rule modules, kept by 0064; and the owner's request of 2026-12-24 for better slot filling through an assistant (#683). Cost: Spec, backend and MCP files only; no table, rows or backfill.

## Decision

1. **Slot jobs are Spec data.** Each slot definition (`rules/slots.py`) gains authored copy: the question the slot answers. `GetSigmaRailStrategyAuthoring` returns one entry per slot with:
   - that question;
   - the namespaces its rules read;
   - the effects it may return;
   - what no matching rule means (0006).

   Studio's headers render this entry and add no text of their own.
2. **Conditions are a view of the AST, not a new format.** `edits.conditions(expr)` turns a boolean expression into a tree:
   - **Lines and groups:** an `all` gives lines, an `any` gives a "one of" group, and a `not` over an `all` or an `any` gives a negated group.
   - **Leaves:** every other boolean node is a leaf.
   - **Def refs:** a `def` ref is a leaf named after the def, and it can be expanded to the def's own tree.

   A leaf carries its AST path, its `describe()` text, the fields and params it reads and, for a comparison, its two operands. Its group (trend, strength, range position, liquidity, volatility, fundamentals, classification, …) is the `group` of the first field it reads, or `other` when it reads no field. `FieldSpec` gains `group`. The document is unchanged, and edits still go through 0026 operations.
3. **One condition evaluation, shared by the funnel and the ticker check.** For a document, a decision date and optionally one ticker, SigmaRail core returns:
   - every leaf's value per row (true, false or unknown, 0003), evaluated without short-circuiting;
   - for a comparison, the operand values.

   Where the values come from:
   - **Universe `where`:** one SQL scan of the screener (0002, 0018), over the normalised mask of proposed 0051.
   - **Alpha rules that read only `row`, `param`, `def`, `mkt` and `regime`:** the same scan, over the Universe's members.
   - **Rules that read `pos`, `acct`, `order` or `cand`:** a run supplies the values. The run trace records every leaf's value and operands for each rule it evaluates.

   The funnel gives facts for each line of the top-level `all`, in document order:
   - the rows left after the line;
   - the rows the line alone removes;
   - whether the line is redundant, meaning it removes no row on its own.

   Inside a group, a leaf reports its true, false and unknown counts. Nothing is sampled.
4. **Requirements are facts, not a lint.** The Spec lists each slot's requirements, each with an id, a slot, text, a machine check over the document, and the record where the feature is defined. There are two kinds:
   - **`run`:** exactly the diagnostics that exist today. These are `missing_query`, `missing_ticker`, `empty_slot` (Universe, Alpha, Portfolio, Execution), `missing_value` for each allocation field, and expression, action and setup-name checks. They block runs (0027).
   - **`coverage`:** states only whether the document contains something. Examples are a `security_type` filter, a `closeunadj` floor, an exit for each setup, and an Execution rule for each order side the slots can produce. A coverage requirement never blocks a run and never names a method.

   Diagnostics stay the only run gate (0038 rule 3). Coverage items never block runs. A static diagnostic for an order that no Execution rule can match is designed separately, in #262. Until it lands, the run-time `NotRunnable` (0006) stays.
5. **Methods are version 3 edit operations with sources.** The Spec holds a method catalog: one file per method under `packages/sigmarail-spec/methods/`. Each file declares:
   - its sources and the slots it fills;
   - its params and the data fields it requires;
   - how it differs from its sources;
   - the 0026 operations that insert it.

   The file writes rule ids and param names already prefixed with the method id, so nothing is rewritten when it is inserted. Inserting applies the operations against a base hash, like any edit. Nothing is applied implicitly, and a name collision is refused. Before a method enters the catalog, its builder verifies each cited source. A method with no verified source ships without a citation and is marked `unverified`. The catalog replaces the schema 2 setup recipes.

   **`insert_method`** (amended 2026-12-24, #683) is the 0026 operation that inserts a method: `{op: "insert_method", method: "<id>"}`, sent through `EditSigmaRailStrategy` with the base hash. It acts on the document as it stands at that point in the batch, and a failure applies nothing.
   - It never replaces a named part. It is refused when a rule id, param or def the method writes is already there, or when the document already has the query, regime or allocation field the method sets.
   - It is refused when the method is unknown, or when a method it requires isn't inserted. Any declared regime, the author's own included, meets a requirement for `regime_gate`.
   - A missing `reads_fields` field is not refused: diagnostics report it, and they block the run.
   - One exception to never replacing: a method that adds Risk rules switches Risk from none to rules. Nothing is lost, since that form holds no rules.
   - The `set_*` operations are unchanged. They are the author's explicit edits and may replace a value.
6. **Agent proposals are operations shown as a diff.** This record adds no agent runtime. A plain-language request goes to the person's own Claude through SigmaRail MCP. The agent's 0026 operations appear in Studio as a diff on the shared document, and Studio applies them only when the person accepts. An in-app chat panel would need its own record.

## Why

The owner wants each slot to explain itself, conditions that show which one binds, a visible minimum, and well-known methods to hand. If Studio wrote any of that itself, it would drift from the Spec: slot text from 0006, groups from the catalog, method rules that fail validation. Deriving it all from the AST and the catalog keeps one source and leaves documents unchanged.

Making the issue's minimums blocking would choose behaviour for authors. `etf-momentum-rotation`, an accepted example, has no Risk rule and would stop running. So only today's diagnostics block, and the rest are stated facts.

## Consequences

- **Spec:** slot questions, `conditions`, `FieldSpec.group` in every catalog, requirements, and the method catalog with tests. Each change refreshes the Spec lock.
- **Core and runtime:** condition evaluation in core. The runtime evaluates every leaf and traces the values.
- **MCP and Studio:** MCP adds a methods query and `requirements` on Validate. Studio implements slot-authoring.md.
- 0038 rule 4 already removes `GetSigmaRailStrategySetupRecipes` and the schema 2 recipes, together with their copies in `studio/` and the generated `trading_lab` subset. This record doesn't move that deadline. If they remain when methods land, that stage removes them.
