# 0074. The Spec ships its version 3 examples; one GraphQL field and MCP tool serve them

- **Status:** Accepted (2026-12-08, #652), by the Lead (ADR 0065 rule 8)
- **Date:** 2026-12-08
- **Context doc:** [example-strategies.md](../architecture/reference/example-strategies.md) (the examples and their tests); [contracts.md](../architecture/contracts.md), GraphQL operations and SigmaRail MCP tools. Applies 0029 and principle 8. Issue #430.
- **Need:** #33 M3, the all-slots MVP (#267): a person writing it starts from a blank draft that validates with 9–11 problems and nothing to copy (#430, confirmed live by the owner). #431 has New strategy start from an example or blank; the schema 2 setup recipes it first named can't be saved or run (0025), so the version 3 examples are the only starting point.
- **Cost:** none stored; about 40 KB of JSON in the Spec wheel, a manifest of five lines, one loader, one GraphQL field, one MCP operation and one test

## Decision

1. **A manifest beside the examples.** `packages/sigmarail-spec/examples/v3/manifest.json` lists each example in display order as `{id, description}`: `id` is the file's stem, `description` one plain sentence on what the strategy does. The name stays the document's `name`. No document field is added, so documents and their hashes don't change. Every file has an entry and every entry a file; a Spec test checks both.
2. **The examples are package data.** `tools/build.py` copies the manifest (in `_render_documents`, beside its other generated outputs) and the files it lists into `src/sigmarail_spec/data/examples/v3/`, which the wheel already ships (`data/**/*.json`), and `build.py --check` fails when the copy is stale. `examples/v3/` stays the source the tests and docs cite.
3. **One loader.** `sigmarail_spec.examples.list_v3_examples()` returns, in manifest order, `{id, name, description, document}` read with `importlib.resources`. Consumers read examples only through it, never through a path into the Spec folder.
4. **One read operation.** The backend adds `sigmarailStrategyExamples(tenantId: ID!)`, a `GenericScalar` returning `{examples: [{id, name, description, document}]}` from the loader, with the tenant check every SigmaRail field has. Apollo MCP serves it as `GetSigmaRailStrategyExamples` (`get-sigmarail-strategy-examples.graphql`), and `GetSigmaRailStrategyAuthoring`'s description names it as a starting point. Five documents are small enough to return whole, so there is no per-example field.
5. **Starting from one is a copy.** Studio and agents copy `document` into a new draft and save it as their own strategy (0026); the served example is never edited in place. Each served document validates with no diagnostics; a backend test checks every one through the same validation Save uses.

## Why

The examples exist and pass validation and runtime tests, but only the backend image's raw `COPY` of the Spec folder reaches them, and nothing serves them. Alternatives rejected:
- **A `description` field in the document:** a version 3 document contract change, heavier than a starting list needs.
- **The existing `sigmarailTemplates(kind: "strategy")`:** it serves schema 2 presets that 0025 and 0038 retire; serving version 3 documents there redefines an operation, which needs the owner (0066).
- **Moving the files into `src/`:** about 30 tests, docs and webapp fixtures cite `examples/v3/`; a generated copy keeps them and costs one build step.
- **Reading the backend's copied folder:** ties the backend to the Spec's checkout layout, which #430 rules out.

## Consequences

- Spec: the manifest, the `build.py` copy and check, the loader, a test. Backend: the field and a test. MCP: one operation file. Studio's New strategy picker is #431.
- `sigmarailTemplates` and the setup recipes are unchanged; removing their schema 2 parts stays with #123.
- Adding an example means adding its file and a manifest line, then running `build.py`.
