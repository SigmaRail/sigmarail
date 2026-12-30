# 0131. One heal after the price load, from each ticker's oldest loaded row

- **Status:** Accepted (2026-12-19, #1296). Owner, 2026-12-19, asked "Do you accept ADR 0131, including removing the --no-splice flag and the repair_price_splice module?": "Yes, accept 0131". The yes covers the removals under ADR 0066 rule 5: `load.py --no-splice` (replaced by `--no-heal`), `repair_price_splice.py`, the pre-load splice and the rename step's splice.
- **Amended:** 2026-12-26 (owner, [#1443](https://github.com/SigmaRail/sigmarail/pull/1443#issuecomment-8096975162)), by [0142](0142-vendor-tables-keyed-by-permaticker.md), from the re-key of `sep` and `sfp` (its step 3): rule 2, a row under a placeholder has its own edge, which follows the placeholder; rule 3, the heal writes by `permaticker`, not `ticker`. Rules 1, 4 and 5 stay
- **Amended:** 2026-12-30 ([#1682](https://github.com/SigmaRail/sigmarail/issues/1682)), rule 3: a px or R within the rounding tolerance of 1 counts as exactly 1, so a dividend changes only `closeadj`, never open, high, low, close or volume
- **Date:** 2026-12-19
- **Context doc:** [data-sources.md](../architecture/data-sources.md) (prices); [ADR 0024](0024-price-history-renames.md) rule 1
- **Need:** owner, 2026-12-19: "we should just have one heal, it should happen after the load and before the populate"; "it should start from the oldest updated row for a ticker in the sep or sfp load".
- **Cost:** adds the held-heal record and one command. The record is a JSON file per stopped heal in `splice-held/` under the data folder, named `<table>-<target>-<YYYYMMDD>.json`. It lists the heal's factors (one per healed ticker), its month windows and the windows written: about 100 bytes per healed ticker plus under a kilobyte of windows (48 months each). It needs no upkeep: none exists until a heal stops part-way, and `heal_price_breaks --resume-held --apply` deletes it once every window is written. Removes the pre-load splice, the rename step's splice and the repair-splice module. The heal reads one edge row pair per loaded ticker; its run time on a full load has not been measured.

## Decision

1. **One heal, after every load step and before populate.** It runs once `sigmarail-load` has written every `sep`/`sfp` download, the rename fetch included. A failed heal fails the load (exit 1), so populate does not run.
2. **Each ticker's edge is its oldest row in this load's downloads.** That is the minimum `date` for the ticker across every `sep`/`sfp` file the load wrote, whether it came from the API or a bulk file. There is no probe of the vendor's window.
3. **Rows from the edge on are never written.** The heal measures the step between the loaded row at the edge and the stored row before it. Where the basis changed, it rescales only that ticker's stored rows dated before the edge: OHLC × px, volume ÷ px, `closeadj` × px·R. `closeunadj` and each row's `lastupdated` stay as stored. Split and spinoff edges are skipped.
4. **The incremental cursor reads only the vendor's stamps.** It reads `lastupdated` values at midnight, so a stamp we wrote can never move it.
5. **A heal that stops part-way is held.** The windows it wrote are recorded. While any record exists, every later heal, of either table, is refused until `heal_price_breaks --resume-held --apply` writes the remaining windows, once each.

## Why

There were two rescalers. One ran before the load against an assumed window start, and one ran inside the rename step. Each had its own anchor, so a restatement could be scaled twice, or at a date that was not the vendor's edge. The vendor's own oldest row in a load is the one place where served data meets stored data. Anchoring there makes a nightly increment a no-op (px = 1 at the newest date). A full re-send from the window start, or from the listing date, heals at the right seam. A bulk-file reload anchors at its own oldest row.

Checked on staging restamps since 2026-11-01. In partial restatements the vendor re-sent from a later date, for example sep 2,812 of 4,491 groups. Every sampled partial edge had px ≈ 1, so nothing was written (8 of 8, largest step 1.00024).

## Consequences

- `load.py --no-splice` is replaced by `--no-heal`. `repair_price_splice.py` is removed.
- Tests prove that rows on or after the edge come out byte-identical, `lastupdated` included.
- Rows that the old splices stamped are left as they are. Correcting them is a separate, owner-approved step.
