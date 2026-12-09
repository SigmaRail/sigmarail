# 0083. The Spec ships a glossary of strategy concepts; one GraphQL field and MCP tool serve it

- **Status:** Accepted (2026-12-08, #676), by the Lead (ADR 0065 rule 8); amended (#715): optional `example`
- **Date:** 2026-12-08
- **Context doc:** [contracts.md](../architecture/contracts.md), GraphQL operations and SigmaRail MCP tools. Follows [0074](0074-serve-v3-examples.md)'s pattern for Spec package data; applies principle 8. Issue #664.
- **Need:** #33 M3, the all-slots MVP (#267), and the owner's teaching priority of 2026-12-08 (#673): insight, setup, candidate, target, R, raw and adjusted prices, data date and decision session, unknown, terminal, `once` and priority are defined only in records written for developers. Studio's glossary and hovers (#672) need one source that agents read too.
- **Build order:** queued after 0081 and 0082 are built, per the scope critic (LATER), so its entries can cite them.
- **Cost:** none stored; one JSON file of about 40 entries in the Spec wheel, one loader, one GraphQL field, one MCP operation, two tests

## Decision

1. **One file.** `packages/sigmarail-spec/glossary.json` lists entries `{id, term, definition, records, fields, see_also}`, plus an optional `example` (see the amendment below):
   - `definition`: two or three plain sentences for a person, saying what the concept is and, where a newcomer would assume otherwise, what it is not (an expiring insight sells nothing; a cooldown blocks nothing unless a rule reads it).
   - `records`: the accepted records that decide it; `fields`: the `ns.name` fields and action types that express it; `see_also`: other entry ids.
   - Run-result words are entries too: the allocation `Decision` statuses, `stopped_by`, `also_true`, `side_changed`, `unsized` (0061 rule 2, 0042, 0050).
2. **Package data and one loader,** as 0074 rules 2–3: `build.py` copies it into `src/sigmarail_spec/data/`, and `sigmarail_spec.glossary.entries()` reads it.
3. **One read operation.** `sigmarailGlossary(tenantId: ID!)` returns `{entries: [...]}`; Apollo MCP serves it as `GetSigmaRailGlossary`, and `GetSigmaRailStrategyAuthoring`'s description names it.
4. **Tests.** A Spec test checks every `fields` entry against the field catalogs and action types, and every `see_also` id; a repository test checks every `records` id is an accepted record.
5. **The method catalog is not part of this record.** 0054 rule 5 and its Consequences ("MCP adds a methods query") already decide it, and 0064 keeps rule 5. Serving it is a build issue following 0074's shape.

6. **Amendment (2026-12-08, #715): an optional worked example.** An entry may carry `example`: one or two plain sentences that show the concept with names and numbers. For example, R: "Bought at $100 with a first stop at $92: the risk is $8 a share. At a close of $116, `pos.r` is 2."
   - The numbers may be illustrative, or may quote a served example strategy (0074) by its rule ids and values.
   - Like `definition`, an example states only behaviour a record decides (0081 rule 2) and only what the runtime does.
   - It cites no backtest result: no date, ticker or fill from a run. Those change when data is restated or costs change, and nothing would catch the text going stale.
   - `sigmarailGlossary` returns it with the entry, and Studio shows it under the definition. No test checks its content. The Architect reviews it as domain truth (0085), as for `definition`.

## Why

Field text (0082) says what one value means; a concept such as R or "data date versus decision session" spans fields, slots and records, so it needs its own entry. One file like 0074's examples is small enough to return whole. Rejected: folding it into the authoring payload, already large, which an agent would load to look up one word; writing it in Studio, which MCP would never see.

## Consequences

- Build issue (to queue), LATER per the scope critic: queued with #672 (walk step 7) and written after 0081 and 0082 land, so entries cite them. Studio's glossary page and hovers are #672. Serving the method catalog (0054) is a separate build issue.
- The amendment adds `example` because the Learn content review (#715, intro-3) found that stop, R, priority, `once`, unknown and drawdown were defined but never shown. The worked examples existed only in the Learn Storybook fixtures (#687), which MCP never sees. It is built with this record (#682). The fixture examples that meet rule 6 move into `glossary.json`. One that cites a run result, such as "On 06-11 r0 sold RBRK", is rewritten or dropped.
- Additions only. An entry that would describe a behaviour no record decides waits for that record (0081 rule 2).
