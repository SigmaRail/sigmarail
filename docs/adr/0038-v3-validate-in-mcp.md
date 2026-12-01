# 0038. SigmaRail MCP validates a version 3 document without saving; the schema 2 tools are removed

- **Status:** Accepted (2026-12-01, #131)
- **Date:** 2026-12-01
- **Context doc:** [strategy-editing.md](../architecture/strategy-editing.md), sections 3.2 and 5. Builds on 0025, 0027 and 0029; answers #123.

## Decision

1. **One validate tool.** `ValidateSigmaRailStrategy(tenantId, document)` is a GraphQL query. It returns `diagnostics`, `runnable` (no diagnostics) and the rule descriptions. It never saves, needs no hash, and works on documents that have no `ir_id` yet.
2. **Same diagnostics as Save, by construction.** Validate and Save call the same service function, `document_diagnostics` (Spec `edits.diagnose`). An outline failure that Save would refuse comes back as diagnostics with code `invalid_outline`, and `runnable` is false. A schema 2 document returns `unsupported_version`.
3. **No separate lint.** In version 3, runtime-contract checks are part of the diagnostics, and any diagnostic blocks running (0027 rule 3). A second tool with other output would give agents two answers.
4. **The schema 2 tools are removed** with their GraphQL fields and service code, in the change that adds the validate tool (0025 rule 4): `LintSigmaRailStrategy`, `ValidateSigmaRailStrategyPipeline`, `Compile`/`DecompileSigmaRailStrategyPipeline`, `Compile`/`DecompileSigmaRailStrategyPortfolio`, `CompileSigmaRailStrategyPreset`, `ComposeSigmaRailStrategyDocument`, `GetSigmaRailStrategyPipelineSchema`, `GetSigmaRailStrategyPortfolioSchema`, `GetSigmaRailStrategyPresets`, `GetSigmaRailStrategySetupRecipes` and `GetSigmaRailStrategyPositionFields` (replaced by `GetSigmaRailStrategyAuthoring`). Other tools that take strategy documents (`DiffSigmaRailStrategies`, templates, factors) are kept only if they accept version 3, and are otherwise removed in the same change.

## Why

Today an agent can only see a version 3 document's problems by saving it, which writes a revision and changes the hash others are editing against (0026). Validation should be a read. Sharing one function, not copying the checks, keeps Studio, Save and Validate from drifting (0029). Removing the schema 2 tools now stops agents from authoring documents that nothing can run.

## Consequences

- A test asserts that Validate and Save return the same diagnostics for the same documents, complete and incomplete.
- The MCP README and tool descriptions describe the version 3 workflow only: authoring, validate, save or edit, submit.
- Agents with cached tool lists keep old tools until their next session.
