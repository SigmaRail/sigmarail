# Architecture

Living design documents. Each states its status and the revision it describes. Decisions are recorded separately in [`../adr/`](../adr/README.md).

| Document | Status | Covers |
|---|---|---|
| [team-primer.md](team-primer.md) | Reference | read first in any role: purpose, a strategy end to end, the map of records and code, how a change flows, each role, a glossary |
| [working-rules.md](working-rules.md) | Reference | the rules moved out of `AGENTS.md` (#1061): design records, contract-first changes, the work folder and test account, the development cycle every role follows, test containers, production and LEAN |
| [principles.md](principles.md) | Accepted, owner-owned | the design principles every record, issue and pull request is checked against (ADR 0066) |
| [code-health.md](code-health.md) | Accepted, owner's decision | how code health is checked: the Architect's review of every developer task, the reviewer angles, the weekly sweep, standing CI checks |
| [contracts.md](contracts.md) | Accepted | each contract surface, its source of truth and records, how it may change, and known gaps between records and code (ADR 0066) |
| [product-spec.md](product-spec.md) | Accepted | purpose, users, the loop from idea to live, the owner's answers of 2026-12-03, daily routines, brokers, the first target (#266) |
| [system-architecture.md](system-architecture.md) | Accepted | services, layers and owners, main flows, migration away from `studio/` (ADR 0029) |
| [strategy-expression-architecture.md](strategy-expression-architecture.md) | Historical analysis | expressions, metrics, queries, rules, slots, runs, MCP surface |
| [strategy-editing.md](strategy-editing.md) | Accepted | saving, edit operations, merging, save history, admission of incomplete strategies (ADR 0026, 0027) |
| [slot-authoring.md](slot-authoring.md) | Accepted; partly deferred by 0064 | slot jobs, structured conditions, funnels and ticker checks, requirements, method library, authoring help (ADR 0054) |
| [chat-panels.md](chat-panels.md) | Plan; only panel 1 is decided | panels drawn in the chat from MCP tools: which are worth building, in what order, and what stays in Studio (ADR 0144) |
| [spy-buy-and-hold-trace.md](spy-buy-and-hold-trace.md) | Analysis | SPY buy-and-hold traced through the current code |
| [reference/spy-buy-and-hold.md](reference/spy-buy-and-hold.md) | Accepted | SPY expected results; acceptance test for the slot framework |
| [reference/liquid-universe.md](reference/liquid-universe.md) | Accepted | screening, price basis, missing history, incomplete-strategy rejection |
| [reference/daily-momentum.md](reference/daily-momentum.md) | Accepted | ranking, allocation, exits and slot reuse |
| [reference/example-strategies.md](reference/example-strategies.md) | Accepted | four example strategies beyond SPY, their capabilities, and what v3 can't express yet |
| [reference/trend-template-breakout.md](reference/trend-template-breakout.md) | Reference | one stock through `trend-template-breakout`, slot by slot and session by session; what connects the slots |
| [data-sources.md](data-sources.md) | Reference | Sharadar price bases, TICKERS rows per table, coverage dates, storage caveats |
| [populate-lineage.md](populate-lineage.md) | Accepted | how the populate decides what to rebuild: pieces, `build_state`, fingerprints, input sets, the staleness query, crashes, bootstrap (ADR 0068) |
| [technical-facts.md](technical-facts.md) | Accepted; partly deferred by 0064 | chart-derived technical facts: recipe or stored, `tech_*` tables and transforms, seeded averages, base machine (ADR 0059, 0060) |

Superseded documents carry a note at the top pointing to their replacement and should not be followed.
