# 0113. Screener and Strategy → Universe edit one version 3 query; screen versions 1 and 2 and runs of older versions are retired

- **Status:** Accepted (2026-12-13, #1140), by the Lead (ADR 0065 rule 8); removals approved by the owner (#1139 outcomes 4–5)
- **Date:** 2026-12-13
- **Context doc:** [strategy-expression-architecture.md §4.4 Queries](../architecture/strategy-expression-architecture.md#44-queries); [slot-authoring.md §2](../architecture/slot-authoring.md#2-screen-layout). Builds on 0025, 0026, 0051 rule 1, 0071, 0104 and 0107. Issue #1140, part of #1139.
- **Need:** the owner's request of 2026-12-13 ([#1139](https://github.com/SigmaRail/sigmarail/issues/1139)): "Deliver one version 3 implementation used by both, then remove everything older." Its outcomes 4–5 are the owner's yes to the removals below (ADR 0066): "Only version 3 templates remain for screens and strategies. Runs of earlier versions are removed, so no comparison mixes versions." and "The version 1 and 2 readers, writers and editors are deleted."
- **Cost:** one webapp component replaces two editors; one data migration of saved screens and one deletion of older runs, each run once by the Lead after an export to the backup folder; no new table, column or populate step. Net code removed.

## Decision

1. **One query.** A saved screen's `spec` is a version 3 query, the same object as a strategy's `universe.query` (0051 rule 1).
2. **One editor.** The condition rows, counts, sort, limit and the Expression editor dialog (0107) are one webapp component that edits a query value. Screener saves it as a screen; Strategy → Universe saves it through 0026 edit operations. Rows come from `sigmarailQueryPreview` (0104) and counts from 0114's reader, on both screens. Both read the one `row` catalog (0071 rule 1), so a field added to it, once it passes 0071 rule 5's check, is a dated field on both screens, on every date and shown the same way; neither screen adds a field of its own (owner, [#1139](https://github.com/SigmaRail/sigmarail/issues/1139), 2026-12-13).
3. **Screen to strategy is a copy.** "Use in strategy" sets `universe.query` to the screen's query unchanged. Nothing is converted at that moment.
4. **Built-in templates are version 3.** Each built-in screen that `screen_to_v3_query` converts today is written once as a version 3 query in the template catalog; its version 1 or 2 body is deleted. One that doesn't convert is retired and listed on the build issue with its refusal: today 13 of the catalog's 42, 7 of 25 at version 2 (the count #1139 gives) and 6 of 17 at version 1. Strategy templates that are not version 3 are deleted.
5. **Saved screens migrate once.** A data migration converts each stored version 1 or 2 screen with the same function. A screen that doesn't convert keeps its row unchanged but is no longer listed or opened, and is named on the build issue.
6. **Runs of older versions are removed.** Every backtest whose `strategy_snapshot` is not a version 3 document is deleted: its reference row and its ClickHouse results by `run_id`. Its `screen_refs` run rows are marked no longer referenced, so 0051 rule 5's 30-day drop applies to masks nothing else references. Risk sign-offs and Validator decisions are append-only and stay.
7. **Older code is removed.** The version 1 and 2 screen model (`UniverseQueryV1`), `UniverseTreeEditor` and the screener's version 1 path, `screen_to_v3_query` once rules 4–5 have run, and these MCP tools and their fields: `CompileSigmaRailScreen`, `GetSigmaRailScreenSchema`, `ProbeSigmaRailScreen`, `GetSigmaRailScreenSectorRange` and `PreviewSigmaRailScreen`'s `spec` form. `SaveSigmaRailScreen`, `GetSigmaRailScreenPresets` and `PreviewSigmaRailScreenPreset` take and return version 3 queries. A tool is removed only once its version 3 counterpart is served to both clients (principle 8): `PreviewSigmaRailQuery` for rows, 0114's reader for counts and per-sector counts over a range, `ValidateSigmaRailStrategy` and the catalog tools for checking and fields.

## Why

Two editors over two formats meant a change to one never reached the other, and a screen became a Universe only through a converter. With one query and one component, a screen and a Universe are the same object end to end (principle 6). Removing older runs keeps every comparison within one version.

## Consequences

- Supersedes 0025 rule 3 for runs and the two schema 2 screens, 0104 rule 5's legacy `spec` form, and 0071 rule 7's per-template "usable" answer, which every remaining template meets.
- Saved screens register their masks as 0051 rule 5 says, now for all of them.
- The deletion in rule 6 and the migration in rule 5 write to production and are run by the Lead.
