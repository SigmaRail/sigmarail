# 0071. The version 3 `screener` source reads the screener's sibling tables, so a built-in screen is a Universe query

- **Status:** Proposed
- **Date:** 2026-12-08
- **Context doc:** [strategy-expression-architecture.md §4.4 Queries](../architecture/strategy-expression-architecture.md#44-queries); [contracts.md](../architecture/contracts.md), Universe queries and Screener fields. Builds on 0003, 0004, 0014, 0015, 0021, 0039, 0047 and 0051 (rule 1: a screen and a Universe query are one mask). Issue #482.
- **Need:** #267's Universe is the "Minervini trend template", and the built-in `minervini_trend_template` reads `technical_rating`, `setup_quality_rating` and `high_growth_momentum_rating` from `screener_ratings_daily`, which no version 3 query can read, so the MVP's Universe can't come from its screen (#482). Product spec #266 answer 5(c): ideas → screens → strategies → backtests.
- **Cost:** no new table, column, backfill or populate step. Queries that read a sibling field add one `LEFT ANY JOIN` on `(ticker, date)` per sibling table read; masks that read them take longer in 0051's nightly refresh, which already logs each mask's time (no estimate yet). The `row` catalog grows from 119 fields to about 350. Three build issues (below), one point-in-time audit per table, and a lock refresh with regenerated Spec documents.

## Decision

1. **One field list.** This extends the source of 0051 rule 1's mask; existing masks and their rows don't change. The `screener` source (`lang/screener.py`) is the spine `screener_price_tech_daily` plus its sibling tables keyed by `(ticker, date)`: `screener_ratings_daily`, `screener_fundamentals_daily`, `screener_ownership_daily` and `screener_stage_weekly_daily`, the tables Screens resolves today (`UNIVERSE_TABLES`, `src/sigmarail/universe.py`). Its `row` catalog is generated from all five, so Screens and a version 3 query read one list. No new field names (0021).
2. **Joins are the lowering's job.** `query_to_sql` and the range statement (0051 rule 4) join only the sibling tables a query reads, left on `(ticker, date)` for the same session, with `join_use_nulls = 1` so a miss is NULL, not a type default. History nodes (0039) read the joined row the same way; their range lowering stays deferred (0064). Refs stay `row.<field>`, so the mask hash rule is unchanged. A rewrite of a sibling table's rows counts as a screener rewrite under 0051 rule 6 for every mask that reads it.
3. **Names and types.** A name on the spine wins over a sibling's (`sector`, `industry`, `company_name` stay 0047's point-in-time spine fields; `sma200d_trend`, `sma50d_slope_20d` likewise). `Enum8` columns are text with their labels; `Date` columns are ISO text as `date` is; `DateTime` storage columns are excluded. A column whose name looks priced declares its basis (0015) or is excluded until it does, under the existing `PRICED_NAME` check.
4. **Missing is a fact, not a default.** A ticker with no sibling row on a date has every field from that table unknown (0003). The platform neither fills nor drops it; the author's query chooses with `is_known` or `coalesce`.
5. **Point in time.** A sibling table joins only if its row for a date is known by that session's close. The build checks each of the four; one that fails stays out of the catalog, and its fields are listed on #482 as the stated difference.
6. **Not joined:** `screener_forecast_models_daily`. Its key includes `model_type`, so joining it would pick a model for the author. Templates that read its fields (`growth_rate_pct`, `fwd_*`) stay unusable in a strategy until a record decides how a query chooses the model.
7. **"Usable in a strategy" is computed per template row, never stored.** The screen → version 3 conversion (now `screenToV3Query.ts`) moves to the Spec, and the backend's template list returns each row's result: usable, or the reason with the field and its place ("second sort key", "filter 2"). Studio and SigmaRail MCP read the same answer (principle 8).

## Why

A screen and a Universe query are one mask (0051 rule 1), but the version 3 catalog was generated from the spine only, so every built-in screen that reads a rating or ownership field is refused. Copying those columns onto the spine would duplicate storage and a populate step; joining at query time is what Screens already does. A stored "can run" flag would go stale whenever the catalog or a template changed.

## Consequences

- **Build issues:** (a) Spec catalog over the four tables, `screener_ratings_daily` first (the MVP's need), with types, bases and the point-in-time check (rules 1, 3, 5); (b) per-table joins in `query_sql.py` and `query_range_sql.py` for history-free masks, with range-equals-per-date tests, and sibling rewrites in the refresh (rule 2); (c) conversion in the Spec and the per-row result in the template list's GraphQL and MCP (rule 7). #483 (hidden default sort key) stays its own issue.
- Runs keep their own copy: the capture (0014) holds the sibling fields a query reads.
- Once built-in screens are saved as version 3 screens they register (0051 rule 5); #509's switch of `universe_members`/`universe_history` to stored membership follows this record.
