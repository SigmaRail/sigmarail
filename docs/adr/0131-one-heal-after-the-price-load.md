# 0131. One heal after the price load, from each ticker's oldest loaded row

- **Status:** Accepted (2026-12-19, #1296). Owner, 2026-12-19, asked "Do you accept ADR 0131, including removing the --no-splice flag and the repair_price_splice module?": "Yes, accept 0131". The yes covers the removals under ADR 0066 rule 5: `load.py --no-splice` (replaced by `--no-heal`), `repair_price_splice.py`, the pre-load splice and the rename step's splice.
- **Amended:** 2026-12-26 (owner, [#1443](https://github.com/SigmaRail/sigmarail/pull/1443#issuecomment-8096975162)), by [0142](0142-vendor-tables-keyed-by-permaticker.md), from the re-key of `sep` and `sfp` (its step 3): rule 2, a row under a placeholder has its own edge, which follows the placeholder; rule 3, the heal writes by `permaticker`, not `ticker`. Rules 1, 4 and 5 stay
- **Amended:** 2026-12-30 ([#1682](https://github.com/SigmaRail/sigmarail/issues/1682)), rule 3: a px or R within the rounding tolerance of 1 counts as exactly 1, so a dividend changes only `closeadj`, never open, high, low, close or volume
- **Amended:** 2026-12-30 (owner, [#1682](https://github.com/SigmaRail/sigmarail/issues/1682#issuecomment-8231785125)), rules 1, 3 and 5, and rules 6 to 9 added: the adjustment stays for good and runs inside every write of a `sep` or `sfp` file. It is measured from the dates that both the stored rows and the file have, not from one row pair, and applied only where a recorded split, dividend or spinoff explains it. A stopped load is finished by the next one, not held for a command. `heal_price_breaks`, `splice_price_history` and the held-heal files are removed. `--no-heal` skips only the check. Rules 2 and 4 stay
- **Date:** 2026-12-19
- **Context doc:** [data-sources.md](../architecture/data-sources.md) (prices); [ADR 0024](0024-price-history-renames.md) rule 1
- **Need:** owner, 2026-12-19: "we should just have one heal, it should happen after the load and before the populate"; "it should start from the oldest updated row for a ticker in the sep or sfp load".
- **Cost:** four small tables (`price_adjustment_run`, `price_adjustment_factor`, `price_adjustment_rows`, `price_breaks`), two holding tables (`sep_incoming`, `sfp_incoming`) and two commands (repair, and runs). Each file is inserted twice, once into the holding table. Measured on a private server with synthetic rows (39 million stored), a load of a 520,000-row file took 9 seconds with 20 tickers adjusted and 12 seconds with 400, inserts included. A full five-year file of 9.8 million rows and 7,500 tickers, 375 of them adjusted, took 59 seconds. The highest memory seen was under 300 MiB. The staging server was not timed.

## Decision

1. **The adjustment is part of loading a price file.** Every write of a `sep` or `sfp` file, the rename fetch included, puts that file's tickers' older rows on the file's basis before the next step starts. It can't be switched off.
2. **Each ticker's edge is its oldest row in the file.** There is no probe of the vendor's window.
3. **The factor is the vendor's own, measured on shared dates, and an event must explain it.** Before the insert, the file's prices are divided by the stored ones on every date that both have, or on those before an event when the vendor restated only them, so rounding averages out. The factor is applied only if all of this holds; a wrong factor would spoil good history, so any doubt holds the ticker:
   - The traded price, `closeunadj`, is the same in both copies on every shared date. An adjustment never changes it, so a change means the vendor corrected rows. If the three oldest shared dates are unchanged, the older rows need nothing and the ticker is not held.
   - The shared dates agree on one factor, up to the date of an event or to the last shared date.
   - The splits, dividends and spinoffs that `actions` records from there on account for that factor. For a dividend, the vendor's own number is applied, not the recorded one, unless rounding hides it. A spinoff recorded without its value explains nothing, because its size is not known.
   - With only one or two shared dates, the step at the edge confirms it too.

   Only stored rows dated before the edge are rescaled: OHLC × the price factor, volume ÷ it, `closeadj` × its own factor. `closeunadj` and `lastupdated` stay as stored. A dividend or spinoff changes `closeadj` only. A factor that rounding alone explains is exactly 1, and that ticker is not written; a small dividend is still carried, because it is measured over many dates. Rows under a placeholder identity are never in a file, so they are never rescaled.

   A held ticker's older rows stay as they are, and the other tickers go on. Every later load judges it again on what it was held for, with the events recorded since, and reports it until it can be carried, or a person repairs or accepts it. If the vendor adjusts it again before that, its older rows still stay as they are, and no later load carries it by itself: the dates in both copies then show only the second factor. A person resolves it.
4. **The incremental cursor reads only the vendor's stamps.** It reads `lastupdated` values at midnight, so a stamp we wrote can never move it.
5. **Each factor is applied exactly once.** The factors and a copy of the rows they change are saved before the price table is touched, and the scaled rows are always computed from that copy. So finishing a stopped load repeats the same values, never the scaling. The next load, rename or reassignment finishes it first. If the values of the saved copy or of the file's rows are not the ones the run recorded, that table's load stops and nothing more is written to it. The error names the two commands of rule 9 that recover it.
6. **A check follows each load.** It looks at the step at the edge of every ticker in the file, changed or not, at the steps 5 to 14 days old (`actions` can lack newer events) and at the rows where a rename or a reassignment joined two histories. A step that no split, dividend or spinoff explains is recorded in `price_breaks` and reported by every load until it is repaired or accepted, whatever the load before it did.
   - A break or a held ticker doesn't fail the load: one ticker must not stop the others' night. The load prints `PRICE CHECK: these tickers need a person` with the list, and exits 0. `daily-update.sh` repeats the count and the tickers in its final summary.
   - The load exits 1 when it can't be trusted itself: a file that did not load, an incomplete copy, a second writer.
   - `sigmarail-price-renames` and `sigmarail-price-reassign`, run by hand, exit 1 for a break in the tickers they were given.
7. **Rows that are already wrong are repaired by a command.** `sigmarail-repair-price-steps` finds them and only reads. With `--apply` it needs the owner's reason in `SIGMARAIL_OWNER_APPROVED_REBUILD`, copies the rows first, compares the copy's content with the table and applies them as rule 5 does. It repairs a step only where a recorded event explains it, and leaves and counts every other one.
8. **One writer at a time.** A load, rename, reassignment, repair or restore holds a lock while it writes prices, in every container that shares the data volume. A second one is refused before it changes anything.
9. **Saved copies can be used.** A load's copy stays 14 days, and as long as a ticker in it is held or has an open break. A repair's or restore's copy stays. `sigmarail-price-runs` lists runs and open items. It finishes a stopped load from its file, gives one up, restores the rows a run changed, and accepts a break. All but the finish need the owner's reason, as in rule 7 ([how to use it](../architecture/data-sources.md#older-prices-after-a-load)).

## Why

There were two rescalers. One ran before the load against an assumed window start, and one ran inside the rename step. Each had its own anchor, so a restatement could be scaled twice, or at a date that was not the vendor's edge. The vendor's own oldest row in a load is the one place where served data meets stored data. Anchoring there makes a nightly increment a no-op (px = 1 at the newest date). A full re-send from the window start, or from the listing date, heals at the right seam. A bulk-file reload anchors at its own oldest row.

The first version measured the step at the edge from one row pair and the day's corporate action. That dropped small dividends as rounding, took rounding as a factor for low prices, divided a dividend by a price before later splits, and skipped edges on an event day (#1682). The vendor's old and new copies of the same dates give its adjustment directly.

Checked on staging restamps since 2026-11-01. In partial restatements the vendor re-sent from a later date, for example sep 2,812 of 4,491 groups. Every sampled partial edge had px ≈ 1, so nothing was written (8 of 8, largest step 1.00024).

## Consequences

- `load.py --no-splice` is replaced by `--no-heal`, which skips only the check of rule 6. `repair_price_splice.py`, `heal_price_breaks.py` and `splice_price_history.py` are removed.
- Tests prove that rows on or after the edge are the vendor's, and that the same file loaded twice, or a load stopped before any one of its writes, gives the same rows as one whole load.
- Rows that older loads left wrong stay until the owner approves a repair.
- A vendor correction of `closeunadj` on a shared date that reaches the oldest shared dates holds its ticker until a person accepts or repairs it, even if no older row needed a change.
- A stored row inside the vendor's window that the vendor no longer sends keeps its old basis.
