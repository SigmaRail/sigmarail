# 0132. Renames also move fundamentals, and every rename not yet logged is applied

- **Status:** Proposed
- **Date:** 2026-12-19
- **Context doc:** [data-sources.md](../architecture/data-sources.md) (renames in stored history). Amends [ADR 0024](0024-price-history-renames.md) rules 1 and 3 and its daily-load consequence; [ADR 0131](0131-one-heal-after-the-price-load.md) is unchanged. Report: [#1301](https://github.com/SigmaRail/sigmarail/issues/1301#issuecomment-7872841706)
- **Need:** owner, 2026-12-19, asked whether 0024 should be extended so renames also cover fundamentals (`sf1` and the tables split the same way): "yes, extend 0024 to cover fundamentals" ([#1301](https://github.com/SigmaRail/sigmarail/issues/1301#issuecomment-7872894359)). Asked the same day about the rule for unlogged renames, rule 4 numbered keys and the one-off backfill: "yes on all three" (relayed by the Lead; to be quoted on [#1301](https://github.com/SigmaRail/sigmarail/issues/1301)).
- **Cost:** one append-only backup table per source table (`sf1_rename_backup` and so on, the source's columns plus the rename) and one `fundamentals_rename_log`. Backup of at most about 1.3M rows, about 54,900 of them from `sf1` (about 16 MiB). A per-ticker rebuild of the fundamentals and valuation chain for about 900 symbols, estimated 10–15 min, about 1 h at worst.

## Decision

1. **Stored fundamentals are never lost.** 0024 rule 1 now covers `sf1`, `daily`, `metrics`, `sf2`, `sf3`, `sf3a` and `events`. The vendor serves `sf1` only from 2021-09-30, so older rows are the only copy. A row is removed only where the new symbol already has the same key, and only after it is copied unchanged to that table's backup.
2. **One check per rename decides all seven tables.** Candidates are old-symbol rows dated on or before the ACTIONS rename date; later rows stay with the symbol's next holder (2,780 `sf1` keys today). The pair is the same company only if, on every `sf1` key both symbols hold (`dimension`, `calendardate`, `reportperiod`), `revenue`, `assets` and `netinc` agree. Any disagreement, or no shared key, refuses the rename in every table, and the load report lists it. Nothing is rescaled.
3. **Fill, never overwrite.** An old-only key moves to the new symbol (10,653 `sf1` keys today). An old key the new symbol already holds is a superseded copy and is removed (40,087 `sf1` keys today). Each table keeps its own key, with the ticker swapped.
4. **Log once per rename and table.** One `fundamentals_rename_log` row per rename and table: old and new symbol, the ACTIONS row, keys moved and keys removed. Chains apply in date order, as in 0024.
5. **Every rename not yet in its log is processed.** This replaces the 30-day lookback, for prices and fundamentals alike, so a rename the vendor sends late is handled like a fresh one. A refused rename stays out of the log and is checked again on the next load. It runs in the load's rename step, under the same apply switch as prices.
6. **Rule 4 numbered keys (open).** Bare-symbol rows that belong to a numbered key with no ACTIONS rename (32 `sf1` pairs, such as BID to BID1) are not moved by this record. Whether they are moved now or later is still with the owner.

## Why

Prices moved to the new symbol in the 2026-12-02 backfill; fundamentals stayed under the old one. The renamed company reads unknown before its first new-symbol filing (124,039 sessions across 57 tickers), and a later holder of the old symbol reads the old company's filings with no end (23,964 sessions across 200 symbols). The vendor re-sends a renamed company only inside its served window, so the older rows can only be moved, never downloaded again. The other six tables follow the `sf1` verdict, so one pair is never moved in one table and refused in another; `sf1` is the table where the report confirmed each pair by matching values. The 30-day window missed Ansys (renamed 2025-07-17, re-sent 2026-11) for good.

## Consequences

- The per-ticker refresh (ADR 0031) rebuilds both symbols of each applied rename: `arq`, `ary`, `art`, `mrq`, `mrt`, `mry`, their `_derived` and `_restated` tables, `daily_fundamentals`, `daily_fundamentals_restated`, `screener_fundamentals_daily`, and from `daily`, `daily_valuation`, `screener_price_tech_daily` and `screener_ratings`; from `sf2` and `sf3a`, `ownership_signals_daily`. Nothing reads `metrics`, `sf3` or `events` today; they move so the raw tables match the vendor's symbols.
- One-off backfill: approved in principle by the owner's yes above. It runs only after this record is Accepted and merged, with the Lead's snapshot first and each action logged on #121. No stored row is moved or removed before then.
- Open point, rule 4. Recommendation: later. It also covers prices, and its price build ([#229](https://github.com/SigmaRail/sigmarail/pull/229)) is still open; extend that build to these tables once it lands, as its own step.
