# 0120. The query API serves optional modules' declared datasets; FRED daily rates carry the date they are posted

- **Status:** Accepted (2026-12-14, [#1230](https://github.com/SigmaRail/sigmarail/pull/1230)), by the Lead (ADR 0065 rule 8); the Need is the owner's direct request (#1228)
- **Date:** 2026-12-14
- **Context doc:** [contracts.md](../architecture/contracts.md), ClickHouse tables and transforms, and GraphQL operations and SigmaRail MCP tools (`RunSigmaRailCoreQuery` passes the query through); `docs/QUERY_API.md`; `docs/OPTIONAL_DATA_MODULES.md`. Applies 0021 (source field names), 0096 rule 1 (data date under `at_close`) and 0071 rule 5's standard (known by the close). Issue #1228, pull request #1230.
- **Need:** the owner's request of 2026-12-14 to bring FRED's 2-year Treasury yield into SigmaRail nightly with the load and populate tooling, filed by the owner as [#1228](https://github.com/SigmaRail/sigmarail/issues/1228) for a regime study's rate test. Not a #33 milestone gap.
- **Cost:** one table, `ext_macro_rates_daily`, about 12,600 rows per series (DGS2 from 1976). One public CSV fetch per series per night, a few rows after the first full load (about 210 KB). No populate change, no core table touched. Maintenance: one loader (`fred_rates.py`) and a second catalog path in `query.py`.

## Decision

1. **Module datasets in the query API.** An optional module offers a table to `src/sigmarail/query.py` only by listing it under `datasets` in its `manifest.json`, with time key, as-of semantics, source IDs and a classification for every column. Names, types and comments come from its generated `contract.json`. A table missing from the contract, or a column without a classification, is an error, not a guess.
   - Its dataset ID is `sigmarail.<module>.<table>`; a query names `module_id` `sigmarail.<module>` and reads that module's datasets only. Module datasets declare no joins.
   - `list_datasets` lists core and module datasets, each row with its own `module_id`. The reply's top-level `module_id` stays `sigmarail.core`. Core queries are unchanged.
2. **`ext_macro_rates_daily`**, in the `macro` module: one row per `(series_id, date)`, long format, so another daily H.15 yield series (`DGS10`, `DGS3MO`) is configuration (`SIGMARAIL_FRED_SERIES`, default `DGS2`), not schema. A series of another frequency or release, such as CPI, does not fit rules 3–4 and needs its own record. `date`, `series_id` and `value` (percent) are the FRED API's observation names (the CSV calls `date` `observation_date`); each column comment names its source or formula (0021). `ReplacingMergeTree(loaded_at)`; each night refetches from 10 days before the latest stored date, so reruns never duplicate a row.
3. **`available_date`** is the first weekday after `date` that the series lists with a value. A weekday FRED lists blank (a bond-market holiday) is not stored. The newest row gets the next weekday, and the next night's refetch re-derives it.
4. **Point-in-time reads.** The Federal Reserve posts these values (H.15) at 4:15 pm ET, by `available_date` at the latest, after that day's close. So a decision on session D reads only rows with `available_date` **before** D. That holds under `at_close` (data through D's close, 0096) and under `before_open`. Joining on `available_date <= D` under `at_close` would read a value posted 15 minutes after the decision.
5. **`as_of_date` is refused on this dataset; a date range still filters `date`.** On core `observation_time` datasets, `as_of_date = D` returns rows dated D, which are known at D's close (0096). A rates row dated D is published after the close of the next business day, so the same filter would return a value unknown on D.
   - A module dataset whose values are published after their date names that column as `available_key` in its manifest (`available_date` here). `describe_dataset` serves the key, and the query API refuses `as_of_date` on any dataset that names one.
   - A date range keeps its meaning: observation dates. A point-in-time read adds `available_date` before D (rule 4).
   - The API does not pick a "latest known" row for the caller. The fact is a field, and the caller's filter chooses (principles 3–4).

## Left out

- No join into `market_context_daily` or any strategy `row` or `mkt` field.
- No ALFRED vintages: yields are market observations and rarely revised. CPI and GDP keep `OPTIONAL_DATA_MODULES.md`'s exploratory label.
- No other module offers a dataset until its manifest declares one.

## Consequences

- Adding a module dataset is a manifest entry plus the regenerated contract; it adds to the query surface, so it needs its own record's Need (0066).
- The `available_date` column comment and the module guide state rule 4's timing, not "first session usable" (code-health review of #1230).
- Production lists the macro dataset before the module schema is applied; `sigmarail-schema --module macro --apply` runs before the first nightly load.
