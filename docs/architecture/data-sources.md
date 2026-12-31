# Source data: Sharadar tables and their semantics

**Status:** Reference. Describes production as checked on 2026-11-29 (main f777f01). Facts about the source data that the code does not make obvious. When a fact here changes, update this page in the same PR.

Field names follow the source ([ADR 0021](../adr/0021-source-field-names.md)): a column exposed elsewhere keeps its Sharadar name.

## Prices: SEP (stocks) and SFP (funds)

| Field | Meaning | Use for |
|---|---|---|
| `closeunadj` | The close as traded that day. Never rewritten. | Price floors and anything compared with a price someone could have paid ([ADR 0020](../adr/0020-membership-floors.md)) |
| `close` (and `open`, `high`, `low`, `volume`) | Adjusted for splits and stock dividends; rewritten backward after each such action | Returns and indicators that must be continuous across splits |
| `closeadj` | Also adjusted for cash dividends and spinoffs | Total-return series |

`close × volume` is split-invariant, so it equals traded price × traded shares (`adv20_dollar`). Coverage: 1997-12-31 onward.

Sharadar rewrites a ticker's whole history after a split (`close` and the rest) or a cash dividend (`closeadj` only), and restamps `lastupdated` on many rows it does not change. The nightly `sigmarail-populate` therefore plans its refresh from values, not timestamps ([ADR 0031](../adr/0031-ticker-scoped-refresh.md), [ADR 0032](../adr/0032-refresh-from-action-date.md)). [ADR 0068](../adr/0068-lineage-fingerprints.md) (Accepted) replaces this detection with recorded fingerprints; [populate-lineage.md](populate-lineage.md) has that design. Until it is built, the rules below apply:

- A ticker is restated when its SEP/SFP prices differ from `daily_metrics`, or SEP/SFP has a row that `daily_metrics` or `daily_prices` lacks on a date the table already covers. Its action date is the last differing or missing row, or an older month where the source-to-stored `closeadj` ratio shifts. Both comparisons cover full history, one ticker range at a time.
- A ticker is also restated when `daily_metrics` or `daily_prices` holds a row whose ticker and date neither SEP nor SFP has any more, which is what a rename leaves behind for the old symbol ([ADR 0024](../adr/0024-price-history-renames.md)). TICKERS labels play no part in this check. Its action date is the first such stale row. Each target declared session-dated in `refresh_scope.SESSION_DATED_TARGETS` (`daily_prices`, `daily_metrics`, `daily_metrics_derived`, `screener_price_tech_daily`, `broad_market_constituents`), whose rows come one-for-one from SEP/SFP session rows, replaces rather than upserts. Calendar-dated targets such as `weekly_metrics` (dated by the week's Monday) are never checked: it finds its own stale keys, widens its refresh to rewrite those tickers (or, for date-scoped targets, every ticker) from the first stale date, and after the refresh deletes exactly the stale keys. Because each target checks itself, a run that stops partway leaves its stale keys in place for the next run to find. The nightly log reports each removal as `STALE ROWS REMOVED from <table>: <rows> row(s) of <n> ticker(s) …`.
- Transforms with `"grain": "ticker"` (they store adjusted price levels or read forward windows) rewrite restated tickers over their full history.
- Date-grain transforms rewrite all tickers from the earliest action date, and so does every transform that reads one, directly or through other targets (`refresh_scope.date_scoped_targets`), because a rank such as `rs_rating` changes for every ticker from that date. Every price-derived transform also rewrites all tickers from its own latest stored date for new sessions.
- A per-ticker transform that reads no date-grain output (`daily_prices`, `daily_metrics`, `daily_metrics_derived`, `weekly_metrics`, `relative_strength_base`) depends only on each ticker's own prices: it rewrites the restated tickers over their history and every other ticker from its latest stored date only (#402). The session spine `daily_price_sequence` holds dates, not prices, so reading it does not make a transform date-scoped (`refresh_scope.SESSION_SPINE_TARGETS`). A restated benchmark (`"benchmarks"`) still rewrites every ticker.
- A per-ticker transform (`grain: ticker`) reads the tickers of its chunk from `lineage_work` through `lineage_chunk(…)` (ADR 0127). A range longer than a year runs in batches of 250 tickers over 3,650-day chunks, in planned runs and in `--force-refresh` runs; the batches are numbered in SQL from the SEP/SFP tickers with rows within a month of the range. Each statement reads its lookback for every ticker in its chunk (400 days for `daily_metrics_derived`), so short date chunks of every ticker cost as much as long ones (#238). On a memory error, such a transform splits its chunk's tickers by hash, two parts then four, up to 64, and keeps the dates; a part of one ticker, or of 64 parts, that still fails, and every date-grain transform, halves the dates instead.
- `sigmarail-populate --metrics all --plan` logs the plan and each transform's range without writing anything. The plan line gives its size by cause, for example `12 restated ticker(s) (price diff 9, ratio break 1, first_missing 2, stale 1)`, so an oversized plan shows what put the tickers in it (#402).
- A planned run records its plan and the targets still to refresh in `refresh-plan-unfinished-<database>.json` under the data root (or `SIGMARAIL_REFRESH_STATE_DIR`) and removes each target as it completes. A run that stops part way, even after `daily_metrics` has already caught up with the source, leaves the file; the next run merges it into each remaining target's plan and counts those tickers as `unfinished` (#404). The restated tickers run to the plan's end date, so no calendar period (a week of `weekly_metrics`) is split between the scoped and the all-ticker run.

`daily_prices` is SigmaRail's raw price spine built from SEP and SFP. It keeps every SEP and SFP row whether or not TICKERS lists the ticker ([ADR 0024](../adr/0024-price-history-renames.md) rule 2). TICKERS only settles a ticker and date found in both tables: a `funds` label selects SFP, and otherwise SEP wins. The coverage check expects every SEP and SFP key in it. LEAN reads raw bars from it and applies Sharadar splits and dividends itself, through factor files built from ACTIONS (#67).

### Renames in stored history

The subscription serves about five years, so stored rows older than that are the only copy. `sigmarail-price-renames` applies each distinct ACTIONS `tickerchangefrom` rename to stored SEP/SFP rows ([ADR 0024](../adr/0024-price-history-renames.md), rule 3). It moves the old symbol's rows to dates the new symbol lacks, rescales them to the new symbol's basis, and removes old rows the new symbol already covers. It refuses renames between different securities. Without `--apply` it only reads and reports; the printed report lists the first `--limit` refused renames, and `--report FILE` writes every result. With `--apply` it copies every removed row to `price_history_backup` first and writes one `price_rename_log` row per rename, with its ACTIONS row, so no rename is applied twice. Those two audit tables are defined in `src/sigmarail/sql/operations/price_renames.sql`.

Both rename commands also find a rename that ACTIONS doesn't list, when TICKERS shows it: the company's price label (`stocks` or `funds`) has the new symbol, its `fundamentals` or `insiders` label still has the old one under the same permaticker, and the new symbol is an admitted ticker. An investor's code (`holdings_investor`) is not such a label. A pair that ACTIONS lists, in either direction, is left to ACTIONS. The rename is dated on the first stored session after the old symbol's last bar. It passes every check above, and also needs a day with a row under both symbols. It is refused when the evidence can't settle whose the old rows are: another company has held the old symbol since the new symbol's first price date, a row was sent before the company took the old symbol, or the vendor sent rows under the new symbol before the old one stopped. The log's `actions_row` then holds `"evidence": "shared_permaticker"` and the permaticker, in place of an ACTIONS row.

The daily load never moves such a rename, and neither does a hand run with `--apply` that doesn't name it. They report it, for prices and for fundamentals, with the rows it would move or the check that refuses it, on every run while TICKERS shows it and no hand run has moved it. Only a hand run that names it with `--renames OLD:NEW` moves it, so a refusal that clears later moves nothing by itself. For fundamentals that run also needs the list approved for it (`--approved`). Once ACTIONS lists the rename, it is applied like any other. TICKERS stops showing the rename once every label has the new symbol; from then on the two commands read it from `price_rename_log`, so prices must move before that load.

`--renames OLD:NEW` (repeated or comma-separated) keeps a run of either command to the named renames. It stops before any row moves if a pair is no known rename, or if a rename linked to it that isn't named still has rows to move.

Each full daily load (`sigmarail-load --download`) also runs a rename step after loading, before the CSV backup. For each rename dated in the last 30 days that is not in `price_rename_log`, it downloads the new symbol's whole served window from SEP and SFP and loads it, so the checks see the vendor's current rows (rule 3, "Fetch first"). Then it runs the same checks on those renames and prints the report. The step only reads unless `--apply-renames` is passed. The daily update script passes it, so the nightly load moves the rows of each rename that passes its checks and reports the refused ones. `--no-renames` skips the step. Scoped (`--tickers`) and bulk (`--years`) loads skip it. If a download or load in the step fails, `sigmarail-load` exits 1, so populate does not run.

`sigmarail-fundamentals-renames` does the same for stored fundamentals ([ADR 0132](../adr/0132-renames-cover-fundamentals.md)): `sf1`, `daily`, `metrics`, `sf2`, `sf3`, `sf3a` and `events`. One check decides all seven tables: on every `sf1` period both symbols hold, `revenue`, `assets` and `netinc` must agree. With no shared period, or any difference, the rename is refused in every table and reported again on the next run. A period stored as 0 for all three values is not compared. The rename is also refused when a stored row under the old symbol might belong to another company: one that held the symbol later but already existed at the rename, or one that no record names (rule 2). A rename that passes moves the company's own rows under the old symbol, up to the rename, to its current symbol; only the ticker changes. Where the current symbol already holds the row, its row stays and the old copy is removed, if the values are the same or the vendor sent the current symbol's row after the rename (rule 3 says how each table shows that). If the values differ without that, the rename is refused and both rows stay. In `sf3`, a holding the vendor left out when it sent that quarter again is removed and not moved. Without `--apply` it only reads what is stored and reports; `--report FILE` also writes the list. `--apply` needs that list, once approved, as `--approved FILE`, and moves only the renames on it whose rows are still the same; it prints and leaves the others. It first copies every such row to `<table>_rename_backup`, checks that the stored rows still equal that copy before it removes any, and writes one `fundamentals_rename_log` row per rename and table (`src/sigmarail/sql/operations/fundamentals_renames.sql`). Before any of that, `--apply` downloads and loads ACTIONS, TICKERS and the renamed companies' served rows, and stops if ACTIONS or TICKERS is not served.

The full daily load runs this step after the price rename step, under the same `--no-renames` and `--apply-renames` switches. It covers every rename not yet logged, not only the last 30 days. It first downloads the served window of the seven tables for a renamed symbol that was not fetched yet. The first move is made by hand: until a `sigmarail-fundamentals-renames --apply --approved FILE` over every rename has completed with none left for a new approval and none unfinished, the nightly step moves nothing, even with `--apply-renames`. It still downloads and loads those source rows, and reports the renames. Each completed run by hand is a row in `fundamentals_rename_runs`. A failure stops the load before populate only if rows had started to change.

### Older prices after a load

Each load of a `sep` or `sfp` file also puts the stored rows older than the file on the file's basis ([ADR 0131](../adr/0131-one-heal-after-the-price-load.md)). It prints `OLDER SEP ROWS` with what it changed. If a ticker is held or has a price step that no event explains, it ends with `PRICE CHECK: these tickers need a person` and still exits 0. The nightly update repeats the count and the tickers as `Price check:`, just before its last line. Those tickers are listed after every load until they are repaired or accepted.

`sigmarail-price-runs` lists stopped runs, open items and saved copies, and changes nothing. With `--apply` it does one of these, holding the daily update's lock. All but `--finish` also need the owner's reason in `SIGMARAIL_OWNER_APPROVED_REBUILD`. It exits 2 when it refuses.

| When | Command |
| --- | --- |
| A load stopped part-way | Nothing: the next load, rename or reassignment finishes it |
| The load says that a run cannot be finished by itself, and its file is still in the data folder | `--finish RUN --file FILE --apply`. A file with other rows is refused |
| The same, and the file is gone | `--abandon RUN --apply` puts the older rows back from the saved copy and holds their tickers. Then download and load the same dates again: the stopped load may have written only part of its file |
| A finished run changed rows wrongly | `--restore RUN [--tickers A,B] --apply` puts back the rows it changed. It is refused for rows that were changed again since. It prints the run that undoes the restore |
| A reported step or held ticker is right as it is | `--accept sep:TICKER:DATE --apply` stops its reports |

Don't edit the `price_adjustment_*`, `price_breaks` or `*_incoming` tables by hand. After an abandon or a restore, populate the changed tickers again.

`sigmarail-repair-price-steps` finds the rows that older loads left wrong. It only reads unless it has `--apply` and the owner's reason. A load's saved copy is dropped 14 days after the load, unless one of its tickers is still open; a repair's copy stays.

### Rows stored under another company's ticker

Some stored SEP and SFP rows belong to an earlier company whose ticker was later given to another, and no ACTIONS rename explains them. `sigmarail-price-reassign` moves them from a list a person has reviewed ([ADR 0145](../adr/0145-misfiled-price-rows.md)). No nightly job calls it.

- **Report** (reads only): `sigmarail-price-reassign --runs LIST.csv --list-date YYYY-MM-DD --report FILE.jsonl`. The list has one line per run, with the columns `table` (`sep` or `sfp`), `ticker`, `first_date`, `last_date`, `owner`, `evidence` and `confidence`. A blank `owner` gives the rows a placeholder name, `UNKNOWN:<TABLE>:<ticker>:<first date>`. The list's date marks its backup rows, so each list needs its own; a date on which ACTIONS renames a listed pair is refused. The report file must be new: an existing one is never replaced, because an undo needs its approved file. A company is left if a listed day falls inside the listed dates of the company that holds the ticker now.
- **Apply:** take the declined lines out of the report file, then `--apply --approved FILE.jsonl`. `--approved` alone checks the file against the stored rows without writing. A company moves whole or not at all, so taking out one of its lines leaves all of it. Prices are never rescaled. After a stop, run the same command with the same file. Until every new row is written, each run of the command checks the stored rows again, so an apply after an undo leaves a company whose rows have changed; undo the file, then write a new report with a new list date.
- **Undo:** `--undo --approved FILE.jsonl` puts back the rows that file moved or removed, and no others. Undo a newer list before an older one.

Both writes hold the daily update's lock, copy each row to `price_history_backup` before changing it, and need a populate afterwards.

### Which security each stored row belongs to

Only TICKERS carries `permaticker`. `sigmarail-ticker-identity` reports, for `sep`, `sfp`, `sf1`, `daily`, `metrics`, `events`, `sf2`, `sf3` and `sf3a`, what is known of each stored row's owner ([ADR 0142](../adr/0142-vendor-tables-keyed-by-permaticker.md), step 1). The report stores nothing and cannot write: every query runs with ClickHouse's `readonly` setting. No nightly job calls it.

**`ticker_identity`** stores which security held which ticker, and when: one row per security, ticker and span (rule 2 of the same record). No transform reads it.

- **When it is built:** at the end of each full daily load (`--download` without `--tables`, `--tickers`, `--years`, `--start-date` or `--end-date`, with every table arrived), from TICKERS, ACTIONS, the numbered keys and the stored prices. The load prints `TICKER IDENTITY:` with the counts, or why it didn't build it.
- **How to read it:** it says who held a name, not who owns a stored row, so don't join on ticker and date alone. A reader applies rule 4 (Life): no price is a security's own from before its first price in TICKERS, and a name with no known first day reads as held from the start. A reader also counts each security once, because one security can have two rows for a name.
- **Time limits:** the build runs in a process of its own, stopped after 15 minutes, and the server stops any of its queries after 4. The 15 minutes are provisional until a load that brings a quarter of `sf3` has been measured.
- **If it fails or is stopped:** the load prints `TICKER IDENTITY FAILED:` and goes on; the rows before it stay. It also refuses to replace them when the ticker list is empty, a listed security would have no row, or a row would repeat. The table must exist first: the schema creates it, the load never does.
- **`held_from` and `held_to`** are the first and last day the security held the name, empty where unknown or still held. For a delisted security the last day is its last price, or the end of the prices that carry straight on after it. One security can have two rows for one name that end a day apart, where a rename and the numbered key give different days. Both stay, because each records different evidence.
- **`window_fetched`** is the day a rename fetch last downloaded the name's served window. The load notes it in `renamed_windows_fetched.json` in its data folder until the table has it, so a failed build loses nothing. Only the security whose rename caused the fetch gets the day, and it keeps it when another takes the name. Empty means that no such fetch is recorded: there was none, or it was made before this column existed.
- **A row with no `permaticker`** is a holder ACTIONS shows and no list identifies. A stored `UNKNOWN:` name has a row of its own, with evidence `unidentified`.

**The owner of each new row.** After a full daily load has built `ticker_identity`, it gives each row it wrote to the nine tables a known security, or a placeholder with the reason (rules 3 to 6). It only reads: neither is stored yet.

- **Which rows:** those in the downloaded files, and those the load's renames moved, each once. A key in a file but not in the table must be in a rename backup, or it is unaccounted for. The files' keys are also counted on their own, and the renames say how many rows they moved: a row in either count that was not judged is unaccounted for too (`not_judged`). Rows a crashed earlier load moved are not included.
- **Who gets a row:** the ticker's current holder, if the row falls in its life. A row inside a stored placeholder's run gets that placeholder even if the holder could own it, and the report lists it for review. A moved row is judged as the full report judges a stored one. Both use the same SQL.
- **Reasons for a placeholder:** `no_current_holder`, `two_current_holders`, `outside_life`, `stored_run`, `start_unproven` (only the two-year start covers it, and the ownership terms fail), `refused_rename`, and the full report's unmatched outcomes. Its name is provisional, and the count of new ones is the most there can be: stored rows with no owner have no placeholder yet.
- **The report:** `new-rows-<time>.txt` and `.json` in the log folder's `identity/<mode>` folder; the load prints the text. A load with `--mode test` has a count of its own, so it never counts towards production's or breaks it. The JSON lists each ticker's owners by dates.
- **The count (rule 9 step 2):** five loads in a row must count. A load counts if it is a full daily load, every download succeeded, the rename steps' own included, both rename steps finished, its report finished, every row is accounted for and it brought a later price session than the last one counted. A row unaccounted for, or a change to the code that matches rows (`MATCHING_CODE`), starts the count again. A load that doesn't qualify changes nothing. The first line of the report says which, and names a download or step that failed.
- **If it fails:** it runs in a process of its own, stopped after 15 minutes (`JUDGE_SECONDS`), and the server stops any of its queries after 4 minutes. The load prints `NEW ROWS' OWNERS FAILED` and goes on.

The full report counts each stored row under one outcome, with example tickers for each:

| Outcome | Meaning |
|---|---|
| `one_owner` | One known security could own it. |
| `one_owner_life_unknown` | One security could own it, but only because nothing dates that security's start. |
| `proven_backup`, `proven_stamp` | Two could own it, and a logged rename's backup row, a reviewed list or the vendor's stamp says which. |
| `proven_elsewhere` | Only in `sep`, `sfp` and `daily`: every other security that could own it has a row of its own that day, in the same table, under another ticker, at a different `closeunadj` (`daily`: `marketcap`), and none at the same one, blank or 0. Different means by more than $0.01 and more than 0.1%. |
| `proven_prices` | Only in `sf1`, `sf2`, `sf3`, `sf3a` and `events`: every `sep` and `sfp` row under the ticker within ten days of the row's date is the same security's. A price row without a proven owner, one only the stamp proves, or one under a name that isn't its owner's ticker today, stops this proof. So does a price from before its owner last took the name, if another security that could own that price held the name that day. It settles no row from before the first price of another security that could own it. A possible owner that isn't known, or has no first price in TICKERS, counts against the proof both ways. |
| `refused_rename` | One security owns it, but it is under the old name of a rename that is refused in this table, or a name before that one, so it gets a placeholder name. |
| `two_could_own`, `proofs_disagree`, `no_owner` | Unmatched: nothing says which of two, the proofs name different securities, or no known security could own it. |
| `not_worked_out` | The name has more than 64 holders. Listed, not counted for or against anyone. |
| `placeholder` | Already under an `UNKNOWN:` name. |

A delisted security could own rows up to its last price in TICKERS, or in `sf1`, `sf2`, `sf3`, `sf3a` and `events` until 92 days after another security takes the name, or until `sep` or `sfp` has a price under the name that no known security explains. Where TICKERS' date is too early, the prices that carry straight on are its own too, and its life ends with them in every table: rows in `sep` or `sfp` with no gap over ten days, the first within ten times the price on that last day, under a name it never gave up, or had taken back by the first of them, and nobody else could own then, with no placeholder's row among them. The report works these carry-ons out from the stored rows on every run and lists them. One with no last price in TICKERS ends when another security first takes the name after its last quarter: the day before in the price and valuation tables, 92 days after in the other five. With no such taking, or no last quarter, its end is unknown and it could own any later row.

A proof only chooses among securities that could own the row. A logged move proves the owner only where exactly one known security took the name on the rename's date.

It also reports:

- Per table, the rows given to a delisted security more than 92 days after its last price, or with no last price (`after_last_price`). A later holder that TICKERS and ACTIONS don't name can't be seen there. Only the fundamentals tables can have any.
- Tickers two securities held on one day (none expected), all of them in the JSON.
- Renames the vendor recorded under a name whose holder today started after the rename. Such a rename is given to nobody: its holder reads `unidentified`.
- Per table: owned rows that only the two-year start covers.
- Per table, `backed_up`: the rows under an old name that a rename would move to the backup, because the security has the same row under its ticker today, or under a later of its old names. Names of a refused rename are left out.
- For `sf3`, `not_resent`: holdings under an old name, in a quarter the vendor has sent again under the ticker of today, that were not among what it sent. A row a rename moved there doesn't count as sent.
- The refused renames, with the test each failed: 20 in the text, all in the JSON. They are worked out from the stored rows of the security itself, so another company's rows under either name refuse nothing, and having no day or filing in common refuses nothing. In `sep` and `sfp`: `closeunadj` disagrees on more than half of the days both names have; a split has no ratio to rescale by; or the factor on the last of those days is more than 1% from what the splits in ACTIONS give, under any name the security had (`splits_disagree`). Splits listed on one date with ratios within 1% are one split; one listed with ratios further apart, or with none, has no usable ratio. A split dated while another known security held the name is left out if this one had given the name up by then or its life had ended. Otherwise it counts only if ACTIONS has a split that day under another name this security held then, and has no usable ratio if not. In the other seven tables, together: the `sf1` filings disagree on more than half of the periods both names have, or no company that had the old name explains some of its rows. The name a delisted security had before its key was numbered (XYZ of XYZ1) is tested too, without a rename in ACTIONS. Its date is the day after the last price in TICKERS, or missing where there is none. In those seven tables it is refused for any row no known security could own, unless the row is dated within 92 days after the security's life ends.
- With `--json`, every name and holder (`identity_spans`), up to 200,000; the text says where a longer list is cut.
- Per table, the runs of unmatched rows at gaps of 10, 100 and 400 days. A run becomes one placeholder: 10 days is the rule for `sep`, `sfp`, `daily` and `metrics`, and 100 is proposed for the other five.
- Per table, each rule it does not apply and which count that makes too high or too low.
- Per table, the table's own row count beside the sum of the pieces.

The report starts with `INCOMPLETE`, names each reason, and the command exits 1 when: a table's pieces don't add up to its rows; a table can't be read (the tables that finished are kept); the refused renames can't be worked out, so that refused rows are counted under the other outcomes, the proven ones included; the prices' owners can't be worked out, so that the other five tables are not read; one piece needs more price spans than one query is told of (9,000; raise `--pieces`), which has the same effect; more than 9,000 names are under refused renames; or the queries for the names and their holders fail, or one piece needs more than 9,000 of them, in which case nothing is counted and the JSON is still written.

- **Run:** `sigmarail-ticker-identity --json FILE.json`. The file must be new. `--tables` reads only some tables. It prints a line per piece as it goes.
- **Memory:** each table is read in pieces, a range of its tickers at a time (`--pieces`, 32 unless set), and each query is held to `--max-memory` bytes (1.5 GB unless set) and 1 thread. The heaviest piece measured on staging on 2026-12-26 took 0.8 GB, the same on a second run. If a query runs out of memory, raise `--pieces` or `--max-memory`. A read-only client can't store the names and holders between queries, so the command reads them once and sends each piece its share as query parameters.
- **Order:** the owners of the `sep` and `sfp` prices come first, for the five tables they prove rows in, then the refused renames, then each table. A row's other possible owner may have its row under a ticker of another piece, so each query also reads the other names of the securities its own tickers could belong to, and no more. `--skip-rename-checks` leaves the refused renames out: the report says so first, every table says that `refused_rename` is too low and the other outcomes too high by the same rows, and the command still exits 0.

## TICKERS: one row per security per source table

TICKERS has one row for each Sharadar table a security appears in. The `table` column says which: `stocks`, `funds`, `fundamentals`, `insiders` and `holdings_investor` (older rows use `SEP`, `SFP`, `SF1`). Each row has its own `lastupdated`. `holdings_investor` rows are investment managers, not securities.

- `tickers` is keyed by (`table`, `permaticker`) (#71). Keyed by `permaticker` alone, a later `fundamentals` or `insiders` row replaced a security's `stocks` row. `daily_prices` then lost 5,813 SEP tickers, mostly delisted.
- Within `stocks` and `funds`, each ticker has exactly one row. A reader that wants one row per security filters ``table IN ('SEP', 'stocks', 'SFP', 'funds')``; `tests/test_tickers_table_filter.py` enforces this.
- A delisted company's ticker gets a numeric suffix when the symbol is reused (for example `ABAT1`); ACTIONS records ticker changes.
- The daily load downloads only the `stocks` and `funds` rows.
- TICKERS holds today's labels only. The classification fields (`sector`, `industry`, `exchange`, `category`, `famaindustry`, `sicsector`, `sicindustry`) are kept point-in-time in `ticker_classification_daily` ([ADR 0047](../adr/0047-pit-classification.md)). Each night the transform writes the newest data date's snapshot from that night's TICKERS, once, with the date it was read (`observed_on`). Nothing rewrites a snapshot, and `--rebuild` refuses the table. The screener, and `screener_ratings` for `is_leading_industry` ([ADR 0106](../adr/0106-fundamental-ratings-read-point-in-time-inputs.md) rule 3), read each field from the latest snapshot on or before its date, and `classification_pit` says whether that snapshot was observed within one session of its date (approximated as no later than the next weekday). Rows written before ADR 0047, and the 1970-01-01 seeds, read `classification_pit` false. Their `exchange` and `category` come from the one-time backfill in `src/sigmarail/sql/operations/classification_backfill_0047.sql`.

  History has gaps ([#996](https://github.com/SigmaRail/sigmarail/issues/996)). Rows exist only for 1997-12-31 to 2000-10-11 and from 2024-10-21 on: a full-history run under the view before ADR 0047 stopped at 2000-10-11 on 2026-12-02, and earlier runs had written only from 2024-10-21. All of them read `classification_pit` false. Genuine snapshots start 2026-12-02. Until #996 was fixed the populate deleted snapshot rows it hadn't written, so 2026-12-07 holds 3 rows and 2026-12-08 and 2026-12-10 none; 2026-12-09 was never written. Those four sessions can't be recovered, because a snapshot is read from that night's TICKERS. A session in a gap reads the latest earlier snapshot, or the 1970-01-01 seed. The populate now never deletes snapshot rows, and it stops the run when the newest date's snapshot holds fewer than 90% of the tickers the view writes for it.

## DAILY: valuation

`marketcap` is in USD millions. Coverage: 1998-12-01 onward, so it is NULL before then. It also lags SEP by about two sessions (2026-11-25 against SEP's 2026-11-27 on 2026-11-29).

`pe`, `pb` and `ps` divide the row's close by fundamentals that step on the filing date's own row, which can be after that close ([ADR 0106](../adr/0106-fundamental-ratings-read-point-in-time-inputs.md) rule 2). Measured on 2025's ART filings whose revenue moved by more than 15%: `ps` steps on the filing date's row in 2,401 of 2,707, and none was seen stepping earlier (#983). So `screener_ratings` reads the three from the ticker's latest DAILY row dated before the session and at most seven days back; with none they are unknown. `daily_valuation` is not read by the ratings.

## ACTIONS: corporate actions

Coverage: 1997-12-31 onward, with future-dated rows for announced actions. The largest action types are `dividend`, `relation`, `listed`, `delisted`, `split`, `tickerchangefrom`/`tickerchangeto`, `acquisitionby`/`acquisitionof`, `initiated` and `bankruptcyliquidation`.

## SF1: fundamentals

Indexed by `dimension` (6 values: as-reported and most-recent, by quarter, trailing twelve months and year) and `calendardate` (1990-06-30 onward). `reportperiod` is the fiscal period end. The filing date is the column `date` (the source's `datekey`), and it is real only for the as-reported (AR) dimensions; the most-recent (MR) dimensions carry the period end and are restated.

As-reported fundamentals are keyed on their filing date ([ADR 0105](../adr/0105-fundamentals-on-their-filing-date.md)):

- **One row per filing** (rule 1). `arq`, `ary` and `art` hold one row per ticker, filing date and `reportperiod`, sorted in that order, with `calendardate` kept as a column. A refiling of a period is a second row. A row filed before its own `reportperiod` is not loaded; the populate counts and logs those.
- **What a session knows** (rule 2). On session D the known filings are those dated before D: a filing made on D counts from the next session. The current period is the latest `reportperiod` among them, and each period takes the values of its latest known filing. `daily_fundamentals` reads each dimension that way and names the filing in use with `<dim>_datekey` and `<dim>_filings`, the count of known filings of the current period (rule 4).
- **Growth** (rule 3). `arq_derived`, `ary_derived` and `art_derived` have one row per ticker and filing date. Each compares periods by `calendardate`, each with the values known on that date, and is unknown when the earlier period has no known filing.
- **Restated columns** (rule 5). The `mrq_*`, `mry_*` and `mrt_*` columns, the as-reported industry and sector ranks, `art_cash_posture_disagree`, `company_name`, `sector` and `industry` show values not known on their date. They live in `daily_fundamentals_restated`, built from `ary_derived_restated` and `art_derived_restated` for the ranks. `screener_fundamentals_daily` reads both tables and serves every column, so Screens keeps them; they stay out of the `row` catalog.

A ticker-date with no SF1 value (a fund, a filer without that dimension, or a field SF1 leaves empty) is NULL in `daily_fundamentals` and `screener_fundamentals_daily`, and every rating, score and flag in `screener_ratings` and `screener_ratings_daily` that reads it is NULL too, never 0 ([ADR 0003](../adr/0003-three-valued-logic.md), #508). A reported zero stays 0.

SF1 writes 0, not empty, in most of its trailing-year value columns when it has no figure. The `art` and `mrt` views turn such a 0 into NULL, each field by its own test on the same SF1 row ([ADR 0139](../adr/0139-blank-trailing-figures-read-unknown.md) rule 1), so in the trailing-year fields the sentence above holds for these: revenue, gross profit, EBIT, EBITDA, net income, diluted earnings per share, the gross and net margins, the three returns and their averages, debt to equity, operating cash flow, capital spending, free cash flow, and depreciation and amortization. A value other than 0 is served as stored. A reported zero stays 0 with three exceptions. Earnings per share of 0 reads unknown where there is no share count, or net income divided by the share count is 0.005 or more, as a profit or a loss. Depreciation and amortization of 0 reads unknown where the source has no EBIT or EBITDA figure for the trailing year, or EBITDA and EBIT differ by more than rounding. For the three averages (assets, equity, invested capital), a value of 0 always reads unknown. `currentratio` and `fxusd`, and every quarterly and annual field, are served as SF1 stores them: a 0 there can still be a blank. An unknown trailing return or capital spending over operating cash flow has no industry or sector rank and is not counted among its peers (rule 3).

`dividend_rating` is not computed yet, so it is always NULL; `fundamental_composite` still counts that pillar as 0, as it always has.

## Point in time

What is known by a session's close, and under what rule ([ADR 0071](../adr/0071-screener-source-reads-sibling-tables.md) rule 5, #622). A screener sibling column joins the version 3 `row` catalog only if every source column its lineage reaches is listed here, and every transform on the way that declares anything but `lookahead_sessions` 0 is listed too. A transform's entry stops the walk there. A transform can be listed column by column (`transform.column`, `*` as a wildcard); then a column of it with no entry stays out. An entry can name the transforms it holds for, written `daily.pe for screener_ratings`; read by any other transform, that column counts as not listed ([ADR 0106](../adr/0106-fundamental-ratings-read-point-in-time-inputs.md) rule 2). The Spec holds the same list (`sigmarail_spec.lang.point_in_time.POINT_IN_TIME`), and a package test keeps the two equal.

Not listed, so kept out:

- SF1's restated dimensions (MRQ, MRY, MRT), the as-reported ranks and `art_cash_posture_disagree`, and today's labels, all in `daily_fundamentals_restated` ([ADR 0105](../adr/0105-fundamentals-on-their-filing-date.md) rule 5). The `screener_fundamentals_daily` columns that read them stay out of the catalog; Screens still shows them.
- `screener_ratings_daily.is_bull_market`. Its market lineage counts broad-market membership by today's labels ([#1012](https://github.com/SigmaRail/sigmarail/issues/1012)).
- DAILY's other columns, and its `pe`, `pb` and `ps` read by anything but `screener_ratings`.
- `ownership_signals_daily.insider_cluster_buy_flag`. Its 7-day cluster counts filings up to 6 days after the anchor filing, so it can be 1 on a session because of filings made later.

| Entry | Known by the session's close because |
|---|---|
| `sep.*` | SEP session rows: a session's prices and volume, known at its close; `closeadj` on ADR 0015's basis. |
| `sfp.*` | SFP session rows, as SEP's, for funds. |
| `tickers.ticker` | TICKERS' `ticker` key. Its labels are point in time by ADR 0047, not by this list. |
| `ownership_signals_daily.inst_*` | Institutional holdings (SF3A) count from 45 days after the quarter ends, the 13F deadline. That is an approximation: a late or amended 13F also shows from day 45. |
| `ownership_signals_daily.insider_*_90d` | Insider trades (SF2) filed in the 90 days up to the session, counted by filing date. |
| `ownership_signals_daily.insider_days_since_open_buy` | The latest insider open-market buy filed on or before the session. |
| `ownership_signals_daily.insider_last_filingdate` | The latest insider filing date on or before the session. |
| `stage_analysis` | Weekly bars (`weekly_metrics`, which declares `lookahead_sessions` 5, and `weekly_metrics_derived`) are keyed by the week's Monday but hold the completed week; `stage_analysis` reads them only from that week's Friday. Its other inputs are daily rows on or before the session, with point-in-time sector labels (#168). |
| `arq` | SF1's quarters as reported (ARQ), one row per filing, keyed on the filing date and counted from the session after it (ADR 0105 rules 1 and 2). A later filing of the same quarter is another row. One limit: the vendor can correct an as-reported row in place, and the earlier value can't be recovered. |
| `ary` | SF1's years as reported (ARY), as ARQ's. |
| `art` | SF1's trailing 12 months as reported (ART), as ARQ's. |
| `ticker_classification_daily` | Each ticker's labels as of the session (ADR 0047). Before labels were recorded daily (December 2026), its rows carry today's labels; `classification_pit` is false on them. |
| `daily.pe for screener_ratings` | DAILY's P/E from the ticker's latest row before the session, at most seven days back. DAILY moves its ratios on the filing date itself, so the session before is read (ADR 0106 rule 2). |
| `daily.pb for screener_ratings` | DAILY's P/B, read as its P/E. |
| `daily.ps for screener_ratings` | DAILY's P/S, read as its P/E. |
| `actions.* for arq, arq_derived, art, art_derived, ary, ary_derived, broad_market_constituents, daily_fundamentals_restated, daily_metrics, daily_valuation, mrq_derived, mrt_derived, mry_derived, relative_strength_base` | Not a value: read only through the ticker gate (ADR 0135), which decides which rows exist, from today's ticker list and actions. See The ticker gate. |
| `security_type_map.* for arq, arq_derived, art, art_derived, ary, ary_derived, broad_market_constituents, daily_fundamentals_restated, daily_metrics, daily_valuation, mrq_derived, mrt_derived, mry_derived, relative_strength_base` | Not a value: read only through the ticker gate (ADR 0135), which decides which rows exist, from today's ticker list and actions. See The ticker gate. |
| `tickers.siccode for arq, arq_derived, art, art_derived, ary, ary_derived, broad_market_constituents, daily_fundamentals_restated, daily_metrics, daily_valuation, mrq_derived, mrt_derived, mry_derived, relative_strength_base` | Not a value: read only through the ticker gate (ADR 0135), which decides which rows exist, from today's ticker list and actions. See The ticker gate. |
| `tickers.category for arq, arq_derived, art, art_derived, ary, ary_derived, daily_fundamentals_restated, daily_metrics, daily_valuation, mrq_derived, mrt_derived, mry_derived, relative_strength_base` | Not a value: read only through the ticker gate (ADR 0135), which decides which rows exist, from today's ticker list and actions. See The ticker gate. |
| `admitted_tickers.permaticker for screener_fundamentals_daily, screener_ownership_daily, screener_ratings_daily, screener_stage_weekly_daily` | Not a dated fact: an identifier lookup. The ticker gate's stored list gives a row's ticker its permanent identifier, the row's key. The gate is the one these views' rows already pass (ADR 0135). See The ticker gate. |
| `admitted_tickers.ticker for screener_fundamentals_daily, screener_ownership_daily, screener_ratings_daily, screener_stage_weekly_daily` | Not a dated fact: an identifier lookup. The ticker gate's stored list gives a row's ticker its permanent identifier, the row's key. The gate is the one these views' rows already pass (ADR 0135). See The ticker gate. |

### The ticker gate

The `actions`, `security_type_map` and `tickers` entries in the table above are not values known by the close. They are the ticker gate's reads ([ADR 0135](../adr/0135-warrants-and-rights-held-out.md) rules 9 and 10): `admitted_tickers` decides which tickers and dates a derived table has rows for, and no value on a row comes from it. Each entry names the transforms it holds for; read by any other transform, those columns count as not listed.

The two `admitted_tickers` entries (proposed, #1682) are an identifier lookup. Once copied to the new key, each of the four delivery views takes its key, `permaticker`, from the gate's stored list by `ticker`, and no other column. The gate is the one their rows already pass through the tables they read.

The gate reads today's ticker list, security-type mapping and actions, so a past session's rows are chosen by today's answer. The kind of security was nearly always known on the day, so this is rarely look-ahead. Where it is:

- A ticker that became a shell company later carries `siccode` 6770 today, and its earlier operating history is held out too: a few dozen tickers.
- About 40 blank-check companies that merged before 2021-09-30, and 6 with no listing action, keep their shell months, while blank-check companies that liquidated are held out. A backtest can hold a shell in those months only if it later merged.
- A ticker whose category has moved between a kind we keep and a kind we hold out gets today's answer for all its history. Labels are recorded daily only from December 2026, so earlier moves can't be counted.
- A ticker with no ticker-list entry is held out by today's list.

So a backtest's tickers are the kinds of security SigmaRail carries, judged by today's list.

## Five-minute bars

Two vendors supply five-minute bars, stored as delivered in `ext_price_5m` ([INTRADAY_BARS.md](../INTRADAY_BARS.md)). Neither is a source of daily bars. Measured on 2026-11-30:

| | MarketParquet archive | Alpaca, consolidated (SIP) feed |
|---|---|---|
| Coverage | 2000-01-03 to 2026-11-27, 2.37 billion bars | from about 2016; nothing on 2015-06-15 |
| Hours | 04:00 to 20:00 New York time; little pre-market in 2000 | 04:00 to 20:00 New York time |
| Timestamps | New York wall-clock bar starts, labelled UTC | true UTC bar starts |
| Price basis | split-adjusted as of the download, and adjusted for spin-offs case by case; never for cash dividends | as traded (`raw`) by default |
| Volume | incomplete in recent years: 100% of the daily total in 2008, 95% in 2016, 78% in 2026 | equals Sharadar's daily volume (median ratio 1.00) |
| Delisted stocks | kept as `<SYMBOL>-DELISTED`, often under a different ticker than Sharadar's | kept under the plain symbol |
| Symbol naming | a security's history is filed under a later symbol (Symantec in 2016 is `NLOK`) | the symbol on the session date when requested with `asof`; without it, today's symbol |

- **Agreement.** Over 200 symbols and nine sessions to 2026-11-27, regular-session open, high, low and close agree within a cent on 99.99% of bars, and bar times agree across clock changes and the half day. Alpaca's volume is higher: 8% in the regular session, 26% in the 16:00 bar that holds the closing auction, and 24% after hours.
- **Auctions.** The first regular bar's open and the last regular bar's close are trades, not the official opening and closing prices, which stay Sharadar's.
- **Symbols.** MarketParquet covers 67% of Sharadar's stocks on 2008-09-12 (95% of dollar volume), 80% in 2016 and 2021 (98% and 99.6%), and 92% in 2026, counting matches by name, by suffix, and by same-day close and volume. Merrill Lynch, Wachovia, Washington Mutual and Bear Stearns common stock were not found. Preferred shares are named differently by each vendor.
- **Spin-offs.** Against Alpaca's split-adjusted bars, MarketParquet's prices differ by a constant factor for stocks that later spun off a business: GE 0.623 (0.599 before 2019), DD 0.418, IBM 0.956, MMM 0.836, T 0.755, XPO 0.594 (8 sessions from 2016 to 2022, about 175 symbols each, measured 2026-11-30).
- **Half days.** MarketParquet's ETF files have no after-hours bars on early-close days.

## Analyst estimates

The `analyst_estimates` module ([optional data modules](../OPTIONAL_DATA_MODULES.md)) stores
Street consensus snapshots and reported actuals from the public Dolt earnings dataset
(vendor `zacks_dolt`, CC BY-SA 4.0). Snapshots are weekly and almost all are dated on a weekend.
The feed carries no publication times, so `available_at` is derived; anything that cannot be
dated keeps the zero default and is left out of historical projections.

| Table | `available_at` |
|---|---|
| `ext_analyst_estimates_analyst_consensus_asof` | the end of `asof_date` (23:59:59.999 New York), so a snapshot first counts at the next session's close |
| `ext_analyst_estimates_analyst_actuals` | the end of the earlier of: the ticker's first snapshot after the last one in which the quarter was still the current EPS quarter (that snapshot + 7 days when none follows), and the SF1 `date` of the quarter's ARQ row (the SEC filing date) |

- Both actuals rules trail the earnings release, by up to a week, and never precede it. Measured on
  production 2026-12-01: the roll dates 140,000 of 169,063 actuals (median 33 days after quarter
  end), the filing date 129,495 (median 39), and together 158,499; most of the 10,564 left are
  before the snapshot history begins (2017-10-26).
- MR dimensions are ignored for filing dates: their `date` is the report period, not a filing.
- The Vera-era tables `analyst_consensus_asof` and `analyst_actuals` were copied into the module
  tables with these rules by `deploy/migrations/2026-12-01-analyst-estimates-module-tables.sql`.
  A loader that records publication times directly should replace the derivation.

## Storage notes

- Every source table is a `ReplacingMergeTree`. Unmerged duplicates are common (up to 58% of recent rows in some marts), so transforms read with `FINAL` (#61, `tests/test_transform_final_reads.py`).
- Several production views exist in no source file. They predate SigmaRail and are unused: `broker_sector_exposure`, `xform_daily_kb_industry_sentiment`, `xform_kb_entity_aliases_from_tickers`. Check `system.tables` when auditing consumers.
