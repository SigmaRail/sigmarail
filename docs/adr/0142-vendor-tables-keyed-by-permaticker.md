# 0142. Vendor tables are keyed by permaticker, and read by current ticker through a view

- **Status:** Proposed
- **Date:** 2026-12-24
- **Context doc:** [data-sources.md](../architecture/data-sources.md). When built, replaces [0024](0024-price-history-renames.md) rules 3 and 4 and [0132](0132-renames-cover-fundamentals.md) (proposed). Amends 0024 rules 1, 2 and 6, [0135](0135-warrants-and-rights-held-out.md) rules 4 and 7 (rows with no known security move to a side table, which the unlisted report also reads), [0131](0131-one-heal-after-the-price-load.md) (the heal writes by `permaticker`) and [0068](0068-lineage-fingerprints.md) rules 5 and 8 (source rows can move to a side table; a source's key comes from its stored table)
- **Need:** owner, 2026-12-24 ([#1439](https://github.com/SigmaRail/sigmarail/issues/1439)): "Honestly we need to move to a solution that uses the permaticker as the key rather than the ticker"; "please ensure the correct data that should be present after a rename is there, records under the old name should be removed."; and on scope, "lets definitely start with the vendors tables and get them all working, then explore changing the sigmarail transforms". Serves [#33](https://github.com/SigmaRail/sigmarail/issues/33) M0
- **Cost:** ten tables re-keyed, each with a view and a side table; `ticker_identity`; changes to the load, heal, splice, lineage source reads and unlisted report. Derived tables are rebuilt only where a row moved or was set aside. No transform, gate, LEAN, Spec, MCP or Studio change

## Decision

1. **Key.** `permaticker` replaces `ticker` in the sorting key of `sep`, `sfp`, `sf1`, `daily`, `metrics`, `events`, `sf2`, `sf3`, `sf3a` and `actions`. `ticker` stays as a column, as the vendor sent it. `ticker_classification_daily`, which a SigmaRail transform writes, is unchanged. So are `tickers` (already keyed this way), `sf3b` (no ticker) and `sp500` ([0130](0130-mcclellan-series-by-universe.md) decision 3).
2. **Identity.** `ticker_identity` holds one row per `permaticker`, `ticker`, first date, last date and evidence, built from TICKERS, ACTIONS renames and the vendor's numbered keys. Each share class and fund is its own security.
3. **New rows.** Only TICKERS carries `permaticker`, so the load reads it first and matches each row by its current ticker. A price or valuation row outside that security's dates goes through rule 4.
4. **Stored rows** go to the first of these that fits: the ticker's current holder, when the date is inside its dates (`sf1` counts from `firstquarter`, less 0132's allowance); the one security known to have used the name on that date; or the current holder, if no other security is known to have used the name and, for prices and valuation, the row joins the holder's own with no gap over ten days.
5. **Unknown is held, never guessed.** A row with no match, or more than one, goes unchanged to `<table>_set_aside` with the reason. Nothing derived reads it. Each load retries rows set aside in the last 30 days and reports the count; older ones are retried by command.
6. **One row per security and date; the newer copy is kept.** This is 0132 rule 3 as revised in [#1430](https://github.com/SigmaRail/sigmarail/pull/1430), applied to each pair of rows that meet on the new key. The other row is set aside with its reason and not retried.
   - With the same values, the row under the current ticker is kept. Prices count as the same if `closeunadj` agrees (0024).
   - With different values, the later `lastupdated` is kept, whichever name it is under. (0132 refuses the rename when the old-name row is later.) In tables without that column, the row under the current ticker is kept if it is inside 0132's re-sent window, on 0132's terms for `events`. An old `sf3` holding missing from a quarter the vendor sent again is set aside too, because its units differ.
   - Anything else is a conflict: the row under the current ticker stays in use, and a person decides.
   - The load runs the same tests when the vendor re-sends a renamed security. If different filings meet on one key, that table's key is widened first.
7. **Readers keep today's names.** The stored table becomes `<table>_by_permaticker`. A view takes the old name, with the same columns and the security's current ticker as `ticker`, and applies `FINAL` itself, so transforms, the ticker gate and LEAN need no edit. Everything that writes, and whatever needs the name as sent, uses the stored table. The lineage's source fingerprints take the key and engine from the stored table, which a view doesn't have, and name each piece by the current ticker. So a rename rebuilds the new ticker's pieces and removes the old one's, and a piece with no moved row keeps its fingerprint.
8. **The transforms' own keys are a separate, later decision,** explored once this works. Derived tables keep `ticker`.
9. **Migration.** Each step is checked alone, after #1430's approved run. The Lead runs it with the nightly stopped, each table copied first, and a line on [#121](https://github.com/SigmaRail/sigmarail/issues/121) ([0133](0133-work-folder-staging-channel.md)).
   1. Build `ticker_identity` and a read-only report of what rules 4 to 6 would do to each table. **Step 3 waits for the owner's yes on this report.**
   2. The load works out `permaticker` for new rows and reports it, with no key change, until five loads in a row have no unexplained row.
   3. Re-key one table at a time, starting with those no transform reads. Rows before must equal rows kept plus rows set aside. Prices that join from an old name are rescaled by 0024's factors here; after that, 0131's heal does it. Rebuild the derived pieces the lineage marks, and compare a sample of securities with no moved row, and the gate's verdicts. To go back, restore the copy and reload the days since.
   4. Remove `sigmarail-price-renames`, the load's rename step and 0132's moves. **Old copies are dropped only with the owner's yes.**
10. **Finished when** all ten tables are re-keyed and load each night, and derived results are unchanged except where a row moved or was set aside, or in ranks and breadth that count such a row.

## Why

A ticker is only a security's current name, so moving rows after each rename never finishes. The vendor's number is one to one with the current ticker, with no blanks. In `sep`, 97.5% of rows fall inside the current holder's dates, and at least 656,509 (1.4%) would be set aside, most of them of tickers on no price list. The counts and the per-table detail are [on #1439](https://github.com/SigmaRail/sigmarail/issues/1439#issuecomment-8038424085).

Rejected: adding the column but keeping the ticker key, because duplicates stay; and leaving the tables as delivered with an identity layer above, because old-name rows stay and every read decides ownership again.

## Consequences

- The view's cost was timed on `sep` only, with a stand-in: 3.0 s against 2.0 s by key. Step 3 times each real view.
- A renamed security's classification snapshots stay under its old ticker, as today.
- New runs can differ where a ticker had another company's rows or lacked its own, so evidence for a strategy still under consideration is run again before the next decision on it. Saved runs keep their captured inputs ([0014](0014-run-input-capture.md)).
