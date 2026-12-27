# 0145. Price rows stored under another company's ticker move from a reviewed list, once

- **Status:** Accepted
- **Amended:** 2026-12-26 (owner, [#1443](https://github.com/SigmaRail/sigmarail/pull/1443#issuecomment-8096975162)), by [0142](0142-vendor-tables-keyed-by-permaticker.md), from the re-key of `sep` and `sfp` (its step 3): the command is removed, and rules 1, 6, 7 and 9 with it; its rule 5 replaces rule 5 here, and the placeholder moves from `ticker` to `permaticker`. Rules 2 to 4 stay for the price rows placed here, whose move to a company needs the owner's approval. Until then this record runs as written, and any list still to apply or undo is run first
- **Date:** 2026-12-24
- **Context doc:** [data-sources.md](../architecture/data-sources.md), "Renames in stored history". Builds [0024](0024-price-history-renames.md) rule 4 for the companies on the list, and amends it and [0132](0132-renames-cover-fundamentals.md) rule 6, for these rows only: rows dated outside the numbered key's listed dates can move too, when a person has named their owner, and prices move without a rescale. Also amends 0024 rules 1 and 6 and [0135](0135-warrants-and-rights-held-out.md) rule 7: a row nobody can identify is stored under a placeholder name. Taken out of the proposed 0142 (rule 9, step 0), so it can be built first
- **Need:** owner, 2026-12-24 ([on #1439](https://github.com/SigmaRail/sigmarail/issues/1439#issuecomment-8039735574)): "I want you to resolve the discrepancies in the 53,000 rows (0.1% of all price rows) and I want you to come up with a plachold permaticker for the orphaned rows we cannot figure out"; "once you have that figured out proceed". Serves [#33](https://github.com/SigmaRail/sigmarail/issues/33) M0
- **Cost:** one command and its tests. No table, column, transform or load step. The first run changes 11,938 rows on the owner's existing yes, and about 40,000 if he agrees to the rest, then one populate of up to about 5 hours (rule 8)

## Decision

1. **One command, `sigmarail-price-reassign`,** reads a list of runs (table, ticker, first and last date, owner's ticker, evidence, confidence). A run is one ticker's rows between two dates. Without `--apply` it only reads and reports. No nightly job calls it.
2. **The stored rows decide what happens to each day of a run,** not the list:

   | The owner's ticker on that day | Result | Backup `reason` |
   |---|---|---|
   | has no row | the row moves there unchanged, if rule 3 passes | `reassigned` |
   | has the same open, high, low, close and `closeunadj` | the row is removed | `second_copy` |
   | has different prices | the whole company (rule 4) is left and reported | none |
   | no owner is named | the row takes a placeholder name (rule 5) | `unidentified` |

   "Same" means within one part in a million. Volume and `closeadj` may differ; the report counts those days and the backup keeps the values. (`PSA-PU`'s copies carry the new holder's dividend adjustment; `PSA-PU1`'s rows don't.)
3. **A moved price is never rescaled.** Two checks, each within 0.1%, or the company is left:
   - On every moved row, `close` ÷ `closeunadj` matches the splits ACTIONS lists under either ticker after that day, up to the owner's last row once the moves are made.
   - On the company's last moved row, `closeadj` ÷ `close` equals that of the owner's next row, or 1 if there is none, so no later company's dividends are in it.

   The renamer's `split_factor` isn't used: it would apply a new holder's split (`AVRX`, 2025-07-14) to rows last stored in 2018. `NSTR` fails today: its 2009–2012 closes are 0.23% above their unadjusted closes, with no split to explain it. Placeholder rows aren't checked, as no owner's splits are known; they are when a later list moves them on.
4. **A company moves whole or not at all:** one owner's rows under one ticker in one table, so `AMHI` doesn't wait for `AHIC`. The report adds the owner's other rows under that ticker, marked `added`: only days inside the owner's listed dates and outside the current holder's. (`SKYA`'s 261 rows from 2022-04-14 to 2023-04-28 are SkyAI's own and stay, though `SKYA1` was still listed; 39 from 2021 are `added`.) They follow rules 2 and 3 and take the same `reason`; the mark is only in the report. If they are declined, the company's listed rows stay too and are reported: a part would leave `BERK2` a 13-year hole, and `MATR`'s chart would still open with another company's prices from 2008.
   - An owner with no listed dates in the run's own table takes them from the other table's list, such as a fund row whose owner is listed as a stock.
   - A day that two owners named in the list for the same ticker could both claim leaves the company, until the list names that day's owner.
   - A listed day inside the current holder's listed dates (both ends included) is that holder's own row, so the whole company is left. So is one whose current holder has no first date.
5. **Placeholder:** `UNKNOWN:<TABLE>:<ticker>:<first date>` in `ticker`, such as `UNKNOWN:SEP:WBD:2026-10-07`, in capitals because populate's `--tickers` upper-cases names. It is on no ticker list, so the gate (0135 rule 4) holds it out of every price and screen table, and each populate's unlisted-ticker report names it. When the company is identified, the same command moves the rows on.
6. **Applying needs the approved report:** `--apply --approved FILE`, as in 0132. Each line is a run: its result, its dates, the list's date, and fingerprints of its rows and of the owner's rows on those days. Declined lines are taken out. The command holds the daily update's lock, checks again, and leaves any company that differs.
   - **Order.** Each run is judged as if the earlier runs that pass had moved, so `AHIC`, listed after `AMHI`, reads as second copies. It is applied only once `AHIC1` holds those rows; otherwise it is left, never moved instead.
   - **Writes,** per company: copy the rows to `price_history_backup`, write the new ones, then delete the old ones by ticker and date, never one that differs from its backup.
   - **Identity.** The backup table has no column for a file hash, and needs none. A backup row belongs to a line if table, ticker, owner, date and list date (stored in `rename_date`) match, and the line's backup rows, with its stored rows not yet backed up, give the approved fingerprint of its rows. If they don't, the line is left.
   - **After a stop,** the same file finishes. A date already backed up keeps its first `reason`. The company isn't judged again once every new row is stored or, where it has only second copies, once one of them has been deleted. While the old row is still stored as backed up, a missing new row is written from the backup, unless a later list has moved it on, and then the old one is deleted. Copies this list wrote are left out of the owner's fingerprint.
   - **While a new row is still missing,** after an early stop or an undo, the stored rows are fingerprinted and judged again, not only their backup. A company that differs is left whole: undo the file, then report again with a new list date.
   - **The renamer** finds its backups by table, old ticker, new ticker and `rename_date` (`_backup_key` in `price_renames.py`), so the command refuses a list date on which ACTIONS renames the same pair.
7. **No load step.** The vendor serves prices from about 2021-09-30. All the runs that move end by 2020, so it can't send those rows again. Of the rest, only part of `SKYA` and the `WBD` and `TALK` days can come back: fewer than 200 rows, and only if the vendor restates them or their ticker is downloaded whole. Running the command again with the same file reports any that did. Do that after a bulk load, or after old download files are put back in the data folder.
8. **Order.** With the nightly stopped: snapshot, report, the owner's yes on every row his words don't cover, apply, populate, counts on [#121](https://github.com/SigmaRail/sigmarail/issues/121). The changes reach back to 1997, so ranks and breadth rebuild over all history: up to about 5 hours (0142's estimate, not measured). `sigmarail-price-renames` runs read-only before and after; a rename whose verdict changed goes to a person.
9. **Undo** is `--undo --approved FILE`, under the same lock, then a populate. It touches only the ticker and date pairs this file's lines backed up (rule 6), never another row of the owner's. It puts back each missing old row from the backup, then deletes the new row the list wrote (none for `second_copy`). A row changed since is left and reported. After a stopped run too, this restores the exact earlier rows. The last line is undone first, and a newer list before an older one.

**First run**

| Group | Rows | Approval |
|---|---|---|
| `sep` runs that are whole already: `AIMG`, `AMHI`, `AVRX`, `AXTC`, `CAST`, `P`, `PSA-PT`, `PSA-PU`, `SSMR`, `UN`, and the `WBD` and `TALK` days | 11,938 | the owner's words above, which cover only the 53,191 listed `sep` rows; the two placeholders, see below |
| `sep` runs that wait for the rest of their company: `ACMM`, `ACOM`, `ADRX`, `AESP`, `APMC`, `BERK`, `MATR`, `OPTO`, `SK`, `SKYA`, `VRC` | 6,944, plus 15,543 `added` | his words cover the 6,944; **the 15,543 need his yes**, and the 6,944 wait for it |
| `AHIC`, once `AMHI` has moved | 209 second copies | **needs his yes** |
| `sfp`: `CTY`, `IMC` | 3,527, plus 2,098 `added` | **all need his yes** |
| Left and reported: `NSTR` (rule 3); `BIP1`, `SATS`, `TDACU` | 779; 3 | none |

- He has been asked for the rows that need his yes and has not answered. None is applied before he does.
- `AMHI`'s 209 rows are American HealthChoice's. Its own ticker, `AHIC1`, holds none, so they move there. The copy under `AHIC` stays until `AHIC1` has them.
- `ADRX` and `CAST` rest on moderate evidence but are included: both are dated long before today's holder existed. `ADRX1`'s listed dates cover the whole run, and `CAST` starts the session after `CAST2` ends, at the same price.
- `BIP1`, `SATS` and `TDACU` are one day each, moderate, and their owners already have the day. Nothing is lost by leaving them.

**Also for his yes:** he asked for a placeholder `permaticker`. `sep` has no such column yet, so the two rows carry it in `ticker` until 0142 adds one.

## Why

0024 rule 4 was never built, and it wouldn't reach these rows, which are dated when no listing covers the ticker. A list a person has reviewed is enough for a fixed set of old rows. A load step would run every night to guard fewer than 200.

## Consequences

- **Tests** (synthetic rows): each row of rule 2's table; a new holder's split and dividend; an unexplained price ratio; `added` rows declined, and days inside both companies' listed dates; a run that depends on an earlier one; a changed row, a changed owner's row and an unreadable file; a stop after each write, then a rerun, and then an undo; an undo beside the owner's own rows; a row sent again; the renamer beside these backup rows; a placeholder absent from `daily_prices`.
- The column comments in `price_renames.sql` name the three new reasons and the second use of `rename_date`.
- **Stays with [#1439](https://github.com/SigmaRail/sigmarail/issues/1439) and 0142:** tickers on neither price list (603,318 rows), other rows with two possible owners, matching new rows as they load, and moving the placeholder to `permaticker`.
