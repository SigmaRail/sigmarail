# 0145. Price rows stored under another company's ticker move from a reviewed list, once

- **Status:** Proposed
- **Date:** 2026-12-24
- **Context doc:** [data-sources.md](../architecture/data-sources.md), "Renames in stored history". Builds [0024](0024-price-history-renames.md) rule 4 for the companies on the list, and amends it and [0132](0132-renames-cover-fundamentals.md) rule 6, for these rows only: rows dated outside the numbered key's listed dates can move too, when a person has named their owner, and prices move without a rescale. Also amends 0024 rules 1 and 6 and [0135](0135-warrants-and-rights-held-out.md) rule 7: a row nobody can identify is stored under a placeholder name. Taken out of the proposed 0142 (rule 9, step 0), so it can be built first
- **Need:** owner, 2026-12-24 ([on #1439](https://github.com/SigmaRail/sigmarail/issues/1439#issuecomment-8039735574)): "I want you to resolve the discrepancies in the 53,000 rows (0.1% of all price rows) and I want you to come up with a plachold permaticker for the orphaned rows we cannot figure out"; "once you have that figured out proceed". Serves [#33](https://github.com/SigmaRail/sigmarail/issues/33) M0
- **Cost:** one command and its tests. No table, column, transform or load step. The first run moves or removes about 23,000 rows, or 40,000 with the `added` ones, then one populate of up to about 5 hours (rule 8)

## Decision

1. **One command, `sigmarail-price-reassign`,** reads a list of runs (table, ticker, first and last date, owner's ticker, evidence, confidence). A run is one ticker's rows between two dates. Without `--apply` it only reads and reports. No nightly job calls it.
2. **The stored rows decide what happens to each day of a run,** not the list:

   | The owner's ticker on that day | Result | Backup `reason` |
   |---|---|---|
   | has no row | the row moves there unchanged, if rule 3 passes | `reassigned` |
   | has the same open, high, low, close and `closeunadj` | the row is removed | `second_copy` |
   | has different prices | the whole run is left and reported | none |
   | no owner is named | the row takes a placeholder name (rule 5) | `unidentified` |

   "Same" means within one part in a million. Volume and `closeadj` may differ; the report counts those days and the backup keeps the values. (`PSA-PU`'s copies carry the new holder's dividend adjustment; `PSA-PU1`'s rows don't.)
3. **A moved price is never rescaled.** On every moved row, `close` ÷ `closeunadj` must match the splits ACTIONS lists under either ticker after that day, up to the company's last row. On that last row `closeadj` must equal `close`, so no later company's dividends are in it. If either fails, the run is left. The renamer's `split_factor` isn't used: for rows last stored in 2018 it would apply the new holder's split (`AVRX`, 2025-07-14) to the old company's prices. `NSTR` fails this test today: its 2009–2012 closes are 0.23% above their unadjusted closes, with no split to explain it.
4. **A company moves whole or not at all.** The report adds the owner's other rows still under the same ticker, on days inside the owner's listed dates (0024 rule 4), and marks them `added`. Otherwise `BERK2` would have a 13-year hole, and `MATR`'s chart would still open with another company's prices from 2008.
5. **Placeholder:** `UNKNOWN:<TABLE>:<ticker>:<first date>` in `ticker`, such as `UNKNOWN:SEP:WBD:2026-10-07`, in capitals because populate's `--tickers` upper-cases names. It is on no ticker list, so the gate (0135 rule 4) holds it out of every price and screen table, and each populate's unlisted-ticker report names it. When the company is identified, the same command moves the rows on.
6. **Applying needs the approved report:** `--apply --approved FILE`, as in 0132. Each line holds the run, its result, row counts and a fingerprint of its rows and the owner's rows on those days. The command holds the daily update's lock, checks again, and leaves any run that differs. For each run it copies the rows to `price_history_backup`, writes the new ones, then deletes the old ones by ticker and date, never one newer than its backup. `rename_date` holds the list's date, so the renamer, which looks up its backups by that date, doesn't take these rows for its own. Rows this list has already backed up count as approved, so a stopped run finishes with the same file.
7. **No load step.** The vendor serves prices from about 2021-09-30. All the runs that move end by 2020, so it can't send those rows again. Of the rest, only part of `SKYA` and the `WBD` and `TALK` days can come back: fewer than 200 rows, and only if the vendor restates them or their ticker is downloaded whole. Running the command again with the same file reports any that did. Do that after a bulk load, or after old download files are put back in the data folder.
8. **Order.** With the nightly stopped: snapshot, report, owner's yes, apply, populate, counts on [#121](https://github.com/SigmaRail/sigmarail/issues/121). The changes reach back to 1997, so ranks and breadth rebuild over all history: up to about 5 hours (0142's estimate, not measured). `sigmarail-price-renames` runs read-only before and after; a rename whose verdict changed goes to a person. **To undo:** delete the rows under the new name, except for `second_copy`, put the backup rows back, and populate.

**First run**

| Group | Rows | Approval |
|---|---|---|
| `sep` runs that are whole already: `AIMG`, `AMHI`, `AVRX`, `AXTC`, `CAST`, `P`, `PSA-PT`, `PSA-PU`, `SSMR`, `UN`, and the `WBD` and `TALK` days | 11,938 | the owner's words above; the two placeholders, see below |
| `sep` runs that wait for the rest of their company: `ACMM`, `ACOM`, `ADRX`, `AESP`, `APMC`, `BERK`, `MATR`, `OPTO`, `SK`, `SKYA`, `VRC` | 6,944, plus 15,543 `added` | **his yes on the 15,543** |
| `AHIC`, once `AMHI` has moved | 209 second copies | **his yes** |
| `sfp`: `CTY`, `IMC` | 3,527, plus 2,098 `added` | **his yes** |
| Left and reported: `NSTR` (rule 3); `BIP1`, `SATS`, `TDACU` | 779; 3 | none |

- `AMHI`'s 209 rows are American HealthChoice's. Its own ticker, `AHIC1`, holds none, so they move there. The copy under `AHIC` stays until `AHIC1` has them.
- `ADRX` and `CAST` rest on moderate evidence but are included: both are dated long before today's holder existed. `ADRX1`'s listed dates cover the whole run, and `CAST` starts the session after `CAST2` ends, at the same price.
- `BIP1`, `SATS` and `TDACU` are one day each, moderate, and their owners already have the day. Nothing is lost by leaving them.

**Also for his yes:** he asked for a placeholder `permaticker`. `sep` has no such column yet, so the two rows carry it in `ticker` until 0142 adds one.

## Why

0024 rule 4 was never built, and it wouldn't reach these rows, which are dated when no listing covers the ticker. A list a person has reviewed is enough for a fixed set of old rows. A load step would run every night to guard fewer than 200.

## Consequences

- **Tests** (synthetic rows): each row of rule 2's table; a new holder's split; an unexplained price ratio; an incomplete company; a changed row, a changed owner's row and an unreadable file; a stop after each write, then a rerun; a row sent again; undo; the renamer beside these backup rows; a placeholder absent from `daily_prices`.
- The column comments in `price_renames.sql` name the three new reasons and the second use of `rename_date`.
- **Stays with [#1439](https://github.com/SigmaRail/sigmarail/issues/1439) and 0142:** tickers on neither price list (603,318 rows), other rows with two possible owners, matching new rows as they load, and moving the placeholder to `permaticker`.
