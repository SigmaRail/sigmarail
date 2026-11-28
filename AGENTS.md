# SigmaRail repository guidance

This repository contains the SigmaRail implementation. Its `packages/sigmarail-spec/` Python
package is the canonical data and strategy contract source.

## Ownership

- `packages/sigmarail-spec/` owns versioned schemas, expression and strategy ASTs, compiler and
  decompiler contracts, generated capability documents, and package tests.
- `src/sigmarail/` owns ClickHouse schema, transforms, loading, population, and data/query services.
- `src/sigmarail_lab/` owns SigmaRail's LEAN integration and runtime adapters.
- `studio/` owns Studio UI, API, MCP adapter, and authoring experience. It consumes Spec and does
  not define independent strategy semantics.
- `trading_lab/` owns LEAN project templates and runners. Its `sigmarail_spec/` subset is generated
  from `packages/sigmarail-spec/` and must not be edited by hand.
- `packages/` contains deployable services and frontend packages. Services in this repository
  should consume the local Spec package; downstream projects use a published, pinned PyPI version.

## Contract-first changes

Strategies have exactly five fixed slots: universe selection, alpha, portfolio construction, risk
management, and execution. User-authored documents express SigmaRail semantics; the compiler maps
them to the supported runtime. Do not add arbitrary LEAN class selection, undocumented fields,
extra slots, or UI-only strategy behavior. If a capability cannot be expressed in the Spec contract,
update the Spec, examples, generated documents, and tests before wiring consumers.

### Strategy behavior is authored as composable Spec nodes

- The versioned strategy Spec is the source of truth for strategy behavior. A rule is composed from
  typed expression nodes and explicit action nodes; expressions describe conditions and values, and
  actions describe effects. The runtime interprets these structures rather than selecting behavior
  through strategy-specific Python branches or UI-only settings.
- Studio and MCP must author and edit the same structures that the Spec validates and the runtime
  executes. UI controls are editors for Spec nodes, not a second source of strategy semantics. Every
  behavior-affecting control must round-trip to the versioned Spec and have a documented meaning.
- Strategy documents may select only stable IDs from an explicitly host-approved implementation
  catalog. They must never name Python modules, import paths, or arbitrary callables. New executable
  behavior requires a trusted implementation registered by the host and a typed Spec node that
  composes with existing nodes.
- A new strategy starts with empty slots and is an inert draft. The SPY Buy-and-Hold strategy is a
  reference model users can build by explicitly adding rules; it is not an implicit starter. An
  editor may save an incomplete draft with empty slots. Strategy validation warns for each
  unconfigured slot; backtest, optimization, and live-run admission must reject the incomplete
  strategy with slot-specific errors shown in Studio. A compiled document without its authored `pipeline_document` is
  unverifiable and must also be rejected until it is explicitly migrated or re-authored; compiled
  framework parameters alone cannot prove that a slot choice was intentional. A deliberate no-op is
  valid only as an explicit, documented slot choice.
  Any default, including a framework operational default, must be serialized in the strategy
  document and shown in Studio; the compiler and LEAN adapter must not silently invent a
  strategy-affecting value. Preserve whether a value was seeded or explicitly authored when that
  distinction matters for editing and migration.
- Before adding or changing an expression or action, define its result type, composition rules,
  allowed slots and sites, required context, missing-data behavior, backend support, and versioning.
  Document representative JSON and human-readable examples. Do not claim equivalent behavior across
  SQL, Python, and LEAN unless parity is implemented and tested.
- A strategy behavior change is complete only when the Spec, generated capability/catalog data, Studio
  and MCP authoring paths, runtime interpreter, documentation, and relevant round-trip and execution
  tests agree. Identify unsupported slot behavior as a contract gap instead of filling it with a
  hardcoded default.

The root `spec/` contains SigmaRail implementation manifests. The package's
`packages/sigmarail-spec/spec/` contains Spec package inputs and schemas; keep those roles distinct.

## Changes consumed by Lean

When a change affects a versioned contract or capability consumed by Lean, use the
`$sigmarail-lean-contract-change` skill to coordinate the two repositories.

- Update the canonical contract in `packages/sigmarail-spec/` first. Include affected examples and
  tests, then regenerate capability documents and the LEAN subset with the tools below; do not edit
  generated copies by hand.
- State the contract version, compatibility or migration impact, and whether Lean needs a matching
  runtime change. Do not describe a capability as supported end to end until Lean has implemented and
  validated it.
- For a handoff to Lean, identify the contract change, generated artifacts, required runtime work,
  and validation still outstanding. If Lean consumes a published package, verify its actual pin
  before proposing a coordinated version update; do not assume publication has happened.

## Working and validation rules

### Completion and delivery

- For an approved implementation plan, carry every acceptance criterion through to evidence. Do not
  stop at a design, code edit, passing unit test, or status update when the requested outcome also
  includes committing, merging, deploying, or checking the live application.
- Inspect the active checkout and preserve pre-existing work. Dirty files do not automatically
  block delivery: isolate the task or stage only its files/hunks. Never reset, stash, or include
  unrelated user changes just to make a commit easier.
- Before reporting completion, report implementation, validation, commit SHA, merge state, deployment
  state, runtime revision, and user-visible verification separately. If a required CI, CODEOWNER, or
  human review gate remains, identify it and its exact next action; do not claim the task is complete.
- Use the `$sigmarail-delivery` skill when the request includes full plan execution, a commit/merge,
  a Docker Compose update, a live URL, or end-to-end verification.

- Continue active work in the checkout where it already lives. If it is in the primary checkout on
  `main`, stay there; do not move its changes into a worktree.
- For new serial work, use the primary checkout on `main` when it is available and has no unrelated
  changes that could be affected.
- Use a per-repository worktree when the user requests one, another active task occupies the primary
  checkout, or the work needs isolation for parallel development or review.
- Before editing, inspect Git status and state which checkout will be used. Preserve existing changes;
  do not move, stash, reset, or discard them to change checkouts.
- Follow the nearest component guidance and existing focused validation commands. Use synthetic
  data for tests; do not write to production ClickHouse or perform live broker actions.
- Follow `CODEOWNERS`; require green CI and an independent review of the exact commit SHA before
  merging.
- For workstation browser checks against the primary Docker Compose runtime, use the UI at
  `http://127.0.0.1:4300/` and its health endpoint at `http://127.0.0.1:4300/health`. The API is
  published locally at `http://127.0.0.1:5001/`. Confirm the active Compose port mappings when
  working with another deployment. Use local endpoints for workstation checks; public test URLs
  vary by deployment and belong in personal or environment-specific settings, not these shared
  repository instructions.
- Do not write production ClickHouse data or run production load, Populate, rebuild, or broker
  operations without explicit authorization.
- Regenerate Spec artifacts with `packages/sigmarail-spec/tools/build.py` and the LEAN subset with
  `packages/sigmarail-spec/tools/sync_lean_vendor.py`; review generated diffs.
- Do not commit credentials, local runtime output, or user data.
