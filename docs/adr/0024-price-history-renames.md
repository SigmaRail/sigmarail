# 0024. Keep every stored price row; the loader applies Sharadar renames

- **Status:** Proposed
- **Date:** 2026-11-30
- **Context doc:** [data-sources.md](../architecture/data-sources.md) (prices and TICKERS sections); issues #71, #75

## Decision

1. **Stored price history is never lost.** The Sharadar subscription serves five years (from 2021-09-30; `years=10` and `years=full` return 403), so older rows in `sep`/`sfp` are the only copy. No row is removed unless the same date exists under the symbol that replaced it, and every removed row is kept in a backup table.
2. **The price spine keeps every SEP and SFP row.** `daily_prices`, and the marts built from it, take each row from its source table, whether or not TICKERS lists the ticker. TICKERS supplies metadata only. Where a ticker and date appear in both tables (10 tickers in production), TICKERS' `funds` label selects SFP, and otherwise SEP wins.
3. **The loader applies renames.** For each ACTIONS `tickerchangefrom` row (`date`, `ticker` = new symbol, `contraticker` = old symbol), `load.py` moves the old symbol's stored rows dated on or before the rename date to the new symbol, as Sharadar does:
   - A row is moved only where the new symbol has no row for that date. Old-symbol rows that duplicate a date the new symbol already has are vendor-superseded copies.
   - Rows after the rename date stay with the old symbol, because a reused symbol belongs to a later company from then on.
   - Renames are applied in date order, so chains (A → B → C) end at the current symbol.
   - Before moving or removing rows, the loader copies them to an append-only backup table, recording the action that caused the change.
4. **Securities the vendor no longer serves, with no successor** (old delistings, warrants, units), keep their rows. Screens exclude security types they don't want (ADR 0016); the data is not filtered.

## Why

On 2026-11-30, 1,059 SEP symbols had no TICKERS `stocks` row. Sampled ones returned no rows from the vendor. Renamed companies had their history split: the old symbol held 1997–2026 and the new one only 2021 onward (MERC → MERCQ), and marts counted the company twice for the overlap. Deleting would destroy history we can't download again. Joining TICKERS to filter prices drops delisted companies, which is survivorship bias. Applying renames where data enters keeps the raw tables matching the vendor's current symbols, so nothing downstream needs to know about renames.

## Consequences

- `daily_prices` drops its TICKERS join (#72 added the label filter there). `daily_metrics` and `weekly_metrics` read from `daily_prices` instead of re-joining `sep`/`sfp`, as the transform's own comment already plans.
- A one-off backfill applies all existing ACTIONS renames to stored rows, with backups. A full rebuild of the price marts follows once.
- Each daily load applies that day's renames, then rebuilds the price marts for the affected tickers.
- `sep`/`sfp` are no longer a verbatim mirror of each download. The backup tables are the lineage record of every move.
