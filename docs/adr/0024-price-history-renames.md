# 0024. Keep every stored price row; the loader applies Sharadar renames

- **Status:** Accepted (2026-12-01, #78)
- **Date:** 2026-12-01
- **Context doc:** [data-sources.md](../architecture/data-sources.md) (prices and TICKERS sections); issues #71, #75

## Decision

1. **Stored price history is never lost.** The Sharadar subscription serves five years (from 2021-09-30; `years=10` and `years=full` return 403), so older rows in `sep`/`sfp` are the only copy. No row is removed unless the same date exists under the symbol that replaced it, and every removed row is kept in a backup table.
2. **The price spine keeps every SEP and SFP row.** `daily_prices`, and the marts built from it, take each row from its source table, whether or not TICKERS lists the ticker. TICKERS supplies metadata only. Where a ticker and date appear in both tables (10 tickers in production), TICKERS' `funds` label selects SFP, and otherwise SEP wins.
3. **The loader applies renames, once each, only between the same security, on the new symbol's price basis.** A rename is an ACTIONS `tickerchangefrom` row (`date`, `ticker` = new symbol, `contraticker` = old symbol). ACTIONS repeats some renames (2,821 duplicate rows in production), so the loader applies each distinct (`date`, `ticker`, `contraticker`) once.
   - **Fetch first.** When a new rename arrives, the loader downloads the new symbol's full served window before applying it, so the checks below have the vendor's current rows to compare.
   - **Candidate rows.** Old-symbol rows dated on or before the rename date. Rows after it stay with the old symbol, because a reused symbol belongs to a later company from then on.
   - **Same security, by TICKERS span.** A candidate date moves only if it lies inside the new symbol's TICKERS span (`firstpricedate` to the rename date), and the old symbol has no TICKERS row of its own, under another permaticker, covering that date. Example: MERCQ's span starts 1997-12-31, so MERC's 1997–2021 rows move; PMGMU (permaticker 633986) still covers 2021-03-01 → 2023-07-21 under its own row, so none of its rows move to PMGMU1 (634753).
   - **Same security, by overlap.** On every date where both symbols have a row, `closeunadj` must agree within $0.01 or 0.1%, whichever is larger. Any disagreement stops the whole rename.
   - **Rescale to the new basis.** Moved rows are scaled at the latest overlap date, as `splice_price_history.py` does for restated bars: `open`, `high`, `low` and `close` by new ÷ old `close`; `closeadj` by new ÷ old `closeadj`; `volume` by old ÷ new `close`. `closeunadj` is never changed. With no overlap row, the factor comes from the old symbol's ACTIONS splits dated after the candidate rows' `lastupdated`. If no factor can be established, the rename is not applied.
   - **Fill, never overwrite.** A row moves only where the new symbol has no row for that date. Old-symbol rows on dates the new symbol already has are vendor-superseded copies.
   - **Chains** (A → B → C) are applied in date order, so they end at the current symbol, and each step passes the same checks.
   - **Backup and log.** Before moving or removing rows, the loader copies them unchanged to an append-only backup table. It writes one move-log row per applied rename: old and new symbol, ACTIONS row, date range, rows moved, rows superseded, and the scale factors.
   - **Refused renames are reported, not forced.** A rename that fails a check leaves both symbols' rows where they are and is listed, with the failed check, in the load report.
4. **A reused symbol's earlier company moves to the vendor's numbered key.** When a delisted symbol is reused, Sharadar files the earlier company under a numbered key, writes no ACTIONS rename, and serves that history only under the numbered key: Sotheby's is BID1 (1997-12-31 → 2019-10-02), and BID is a 2026 SPAC. Stored rows under the bare symbol dated before its current holder's `firstpricedate` move to the numbered key when that key's TICKERS span covers them. They go through the same checks, backup and log as rule 3: fill, never overwrite, and `closeunadj` agreement wherever both keys have a row. With no covering numbered key, the rows stay and are reported.
5. **`firstpricedate` alone does not mark where a security's history starts.** For uplistings and conversions, TICKERS gives the new listing date while the same security's stored rows run up to the session before it, as with GBTC on 2024-01-11 and LEXX on 2021-01-12. Rows that are not moved by rule 3 or 4 stay, and consumers bound a symbol's history by its stored rows, not by `firstpricedate`.
6. **Securities the vendor no longer serves, with no successor** (old delistings, warrants, units), keep their rows. Screens exclude security types they don't want (ADR 0016); the data is not filtered. A symbol with no TICKERS row at all (about 865 SEP symbols) has `security_type` `unknown`, which ADR 0016 treats as a metadata gap to investigate. Survivorship analysis counts these symbols rather than excluding them.

## Why

On 2026-11-30, 1,059 SEP symbols had no TICKERS `stocks` row. Sampled ones returned no rows from the vendor. Renamed companies had their history split: the old symbol held 1997–2026 and the new one only 2021 onward (MERC → MERCQ), and marts counted the company twice for the overlap. Deleting would destroy history we can't download again. Joining TICKERS to filter prices drops delisted companies, which is survivorship bias. Applying renames where data enters keeps the raw tables matching the vendor's current symbols, so nothing downstream needs to know about renames.

Moving rows by the symbol chain alone is not safe. In 774 production pairs (renames since 2021-10 whose new symbol has stored rows), the stored old-symbol `close` differed from the vendor's new-symbol `close` at the overlap in 88 pairs, and `closeadj` in 113. The vendor had restated the price after a split, while our stored rows predate it: BNRG → BRNX on 2022-05-25 has `close` 46,200 vs 184,800 with `closeunadj` 4.40 in both, so unscaled rows would put a 4× step in the series. `closeunadj` differed in 39 pairs, which means different securities. PMGMU → PMGMU1 joins two permatickers with overlapping spans and different prices on the same day (10.09 vs 9.98).

Leaving the old rows in place puts two securities under one key, and consumers disagree about which one it means. On 2026-12-01, 292 symbols had stored rows dated before their current holder's `firstpricedate` (about 231,000 rows):

- **214 were renamed away (rule 3).** EchoStar became ECHO on 2026-06-24, and Strive took over SATS on 2026-10-20. `daily_prices` and `screener_price_tech_daily` still held EchoStar's 2008–2026-06-23 rows under SATS as well as under ECHO. A v3 backtest's Universe picked SATS on 2025-08-26. LEAN's map file, built from TICKERS, starts SATS on 2026-10-20 and so delivered no bar, and the decision failed on a missing price.
- **27 are reused symbols with a numbered key (rule 4).** Examples are BID/BID1, LIME/LIME1 and AMAC/AMAC1. `sep` already holds BID1's 5,474 rows, and the bare-symbol rows duplicate them.
- **47 are one security whose stored history runs up to its later `firstpricedate` (rule 5).** These rows are correct. LEAN's map files currently cut them off.
- **4 are unexplained** (SSMR, NSTR, APMC, AESP) and are reported.

## Consequences

- `daily_prices` drops its TICKERS join (#72 added the label filter there).
- A one-off backfill applies all existing distinct ACTIONS renames to stored rows, with backups, the move log and a report of refused renames. A full rebuild of the price marts follows once.
- Each daily load fetches the window of any newly renamed symbol, applies that day's renames, then rebuilds the price marts for the affected tickers.
- Derived tables follow every move. The per-ticker refresh of ADR 0031 runs for both the old and the new key, and it replaces a ticker's rows rather than upserting them, so dates its source no longer has are removed from `daily_prices` and the `screener_*_daily` marts.
- The LEAN fork's `ClickHouseMapFileProvider` starts a symbol's map file at its first stored bar, not at TICKERS `firstpricedate` (rule 5). That change waits until the backfill has run, because until then SATS's first stored bar is EchoStar's.
- The backfill and every production delete or move need the owner's approval for that run.
- `sep`/`sfp` are no longer a verbatim mirror of each download. The backup tables and the move log are the lineage record of every move and its scale factors.
- Moving `daily_metrics` and `weekly_metrics` onto `daily_prices`, instead of each re-joining `sep`/`sfp`, is outside this record and needs its own.
