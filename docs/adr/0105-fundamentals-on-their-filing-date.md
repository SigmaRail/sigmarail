# 0105. Fundamentals count from the session after they were filed, in the version that was filed

- **Status:** Accepted (2026-12-11, #997), by the Lead (ADR 0065 rule 8), with the owner's yes on #983 for the filing-date change
- **Date:** 2026-12-11
- **Context doc:** [data-sources.md](../architecture/data-sources.md), SF1 and Point in time; [contracts.md](../architecture/contracts.md), Screener and catalog fields, and ClickHouse tables and transforms. Applies 0003, 0015 and 0096 (the data date), 0021 (source field names), 0068 rule 4 (declared lineage) and 0071 rule 5 (point in time, column by column). Issue #983.
- **Need:** the owner's request, 2026-12-11: "Fix fundamentals first", recorded by the Lead on [#983](https://github.com/SigmaRail/sigmarail/issues/983#issuecomment-7635476985). A quarter is used from the end of its calendar quarter, a median 44 days before it was filed (#983: AAPL's FY24 Q4 revenue shows from 2024-09-30, filed 2024-11-01). So every fundamentals column fails 0071 rule 5 and stays out of the version 3 `row` catalog (#482, M3). That request is also the yes ADR 0066 rule 5 asks for: this record redefines when existing fields count from.
- **Cost:**
  - No new source load.
  - Three new tables (rules 3 and 5). Two are small. `daily_fundamentals_restated` is about 64 million rows, and takes 90 of today's 156 delivered columns out of `daily_fundamentals`, so stored bytes stay near today's 4.8 GiB.
  - Six new fact columns (rule 4).
  - The as-reported tables grow from 1.52 million to about 1.60 million rows, one per filing.
  - A full rebuild of ten tables, four of them about 64 million rows each, with snapshots first (about 10.7 GiB while they are kept). Its populate time is not measured; build issue (a) reports it before the Lead runs it.
  - Nightly, one more daily table to refresh.
  - The second record (Consequences) will rebuild `screener_ratings` and `screener_ratings_daily` again.

## Terms

- **Filing date:** `sf1.date`, the source's `datekey`. For the as-reported dimensions it is the SEC filing date, checked against EDGAR on #983.
- **As-reported (AR) dimensions:** ARQ, ARY and ART. **Most-recent (MR) dimensions:** MRQ, MRY and MRT, whose `date` is the period end and whose values the vendor restates.
- **Period:** a row's `reportperiod`, the fiscal period end. `calendardate` is the calendar quarter it is normalized to.

## Decision

1. **One row per filing.** `arq`, `ary` and `art` hold one row for each SF1 row of their dimension, read with `FINAL`.
   - `date` becomes the filing date. Each row keeps `reportperiod` and `calendardate`, and every column the table has today, the unwritten legacy calc columns included.
   - The sort key is `(ticker, date, reportperiod)`, because one filing date can carry two periods (16 ARQ cases).
   - A later filing of the same period is a second row. It never overwrites the first.
   - ART rows are loaded as the vendor gives them. SigmaRail builds no trailing figure of its own.
   - A row whose filing date is before its `reportperiod` is a source error and is not loaded. The populate log counts them (11 ARQ, 12 ART and 3 ARY today).
2. **What a session knows.** On data date D (0015, 0096), a ticker's known filings in a dimension are the rows with a filing date before D. So a filing dated F first counts on the first session after F.
   - **The current period** is the latest `reportperiod` among the known filings. Its values are those of its latest known filing.
   - **An earlier period** used in a comparison likewise has the values of its own latest known filing.
   - So a refiling of the current period replaces its values from the session after it was filed. A refiling of an older period changes comparisons from then on, and never becomes the current period.
   - With no known filing, every field of that dimension is unknown (0003).
3. **The derived tables hold what was known.** `arq_derived`, `ary_derived` and `art_derived` hold one row per ticker and filing date: the state rule 2 gives once that date's filings are known.
   - The row names the filing in use (its filing date and `reportperiod`), counts the known filings of that period, and carries the growth fields.
   - `daily_fundamentals` reads that row with an ASOF join on `session date > row date`, and takes the base values from the filing the row names.
   - Growth compares periods by `calendardate`: the quarter four quarters earlier for year over year, one quarter earlier for quarter over quarter, and the year three years earlier for a three-year rate. Each side has the values known at that row (rule 2). When the earlier period has no known filing, the result is unknown. Today's lag over rows pairs the wrong quarters when one is missing. That is a defect, and unknown is the fact (0003), so the owner's request covers the change.
   - Every other field that steps across periods (the acceleration fields, `pmi_up_*`, `capex_vs_5y`) steps the same way: one value per period, by `calendardate`, never across two filings of one period.
   - Field names and formulas don't otherwise change.
   - These three transforms read only their own dimension's table. They stop reading TICKERS and `mrt_derived`, and `daily_fundamentals` stops reading TICKERS (rule 5).
4. **Each dimension serves its filing as facts.** `screener_fundamentals_daily` gains, for each of `arq`, `ary` and `art`:
   - `<dim>_datekey`: the filing date of the values in use (the source's name, 0021);
   - `<dim>_filings`: how many filings of the current period were known on the data date.

   The platform filters nothing on them. When a later filing carries another company's figures, as after a SPAC merger, the fields switch on the session after that filing. That is when the market saw them. An author who wants to keep such a ticker out writes a rule, for example `arq_filings == 1`. The field text (0082) for the growth fields says a comparison can span such a switch.
5. **Restated values move to their own table and stay out of the catalog.** `daily_fundamentals` keeps only what rules 1 to 4 make point in time. A new table, `daily_fundamentals_restated`, takes the rest with the values they have today:
   - every MR-dimension column (`mrq_*`, `mry_*`, `mrt_*`);
   - the eight AR industry and sector ranks and `art_cash_posture_disagree`. They rank a calendar quarter across companies that filed on different days, by today's sector labels, or read `mrt_derived`. Two new transforms, `ary_derived_restated` and `art_derived_restated`, compute them as today: per `calendardate`, from each ticker's latest filing of that quarter, with a ranked growth value compared as in rule 3;
   - `company_name`, `sector` and `industry`, which are today's TICKERS labels. The spine carries its own `sector` and `industry` (0047), and a spine name wins (0071 rule 3). This record reads no label, so the gap in that history (#996) changes nothing here; it is an input to the second record.

   `screener_fundamentals_daily` reads both tables and keeps every column it has today, so nothing is removed from Screens. The columns move between two stored tables and none is dropped. Under 0071 rule 5 the restated columns fail on their own, one by one. Their field text says "restated; shows values that were not known on this date". Besides the delivery view, only `screener_ratings` reads the restated table, for its four `mrt_*` inputs, until the second record settles them.
6. **The point-in-time list gains `arq`, `ary` and `art`** as transform entries (0071 rule 5), with rule 2's wording. They stop declaring `lookahead_sessions` `all`, because a row now depends only on its own source row. `sf1` itself is not listed, so anything that still reads the MR dimensions fails. The entry states one limit: the vendor can correct an as-reported row in place, and the earlier value can't be recovered.
7. **The rebuild.** The Lead runs it on staging as the only writer (0085), with no backtest running, in this order:
   1. Snapshot the ten existing tables in step 3 as `<table>_before_983`.
   2. Recreate `arq`, `ary`, `art` and their `_derived` tables, and create the three new ones. The changed views make every piece stale (0068 rule 5).
   3. Populate, full history: `arq`, `ary`, `art`; their `_derived` tables; the two `_derived_restated` tables; `daily_fundamentals`; `daily_fundamentals_restated`; `screener_fundamentals_daily`; `screener_ratings`; `screener_ratings_daily`.
   4. Check the done criteria (Consequences). Drop the snapshots in a later step, logged on #121.

   The `mrq`, `mry` and `mrt` tables and their `_derived` tables are not rebuilt. The sibling rewrites end the spans of the stored screens that read them (0051 rule 6, 0071 rule 2), and the next refresh rebuilds those.
8. **Earlier results that read these fields are not cited.** No stored run changes its evidence status (0036 rule 3). No version 3 run read these fields: the `row` catalog holds only the spine, and #985 keeps them out. Schema 2 runs and Screens results that used a fundamental or a fundamental rating before the rebuild read values ahead of their filings. A research cycle doesn't cite them as evidence, and they are not rerun.

## Why

A backtest that reads a quarter's numbers a month early buys on earnings nobody had. The filing date is already in the data, so the fix is a different key and no new load.

- **The session after, not the filing day.** A filing date doesn't say whether the filing came before the close. EDGAR accepts filings after 4:00 PM under the same date. Counting from the next session can be one session late under `before_open`. That is the safe side.
- **The current period, not the latest filing.** A plain "latest filing by date" would let an amended annual report from last year replace this year's quarter. About 27,600 ARQ periods have more than one filing, and 6,081 of those change revenue, net income or EPS (#983).
- **Facts, not a company-switch filter.** SF1 doesn't carry the filing's form. A platform guess at "this is a merger" would be a runtime default. The count of filings and the filing date are facts, and an author's rule can use them.
- **A second table, not removed columns.** MR values and calendar-quarter ranks can't be made point in time: the vendor keeps no history of a restatement (#995: GE's 2017 MRQ revenue is stored as 30.7B against 33.5B as reported), and a rank needs every peer's filing. Removing those 90 columns from Screens needs a wider yes than #983 has. Yet 0071 rule 5 counts every column a transform reads, so they can't stay in `daily_fundamentals` without failing every fundamentals column. Splitting the table lets each side get its own verdict.
- **Not here: point-in-time ranks.** A rank per session over the values known that day, by that day's labels (0047), is a possible later record. Nothing on the M3 path reads a rank.
- **Not here: what the ratings read.** Moving the ratings from `mrt_*` to `art_*` inputs changes three ratings' values. It belongs with the ratings' other inputs in the second record.

## Consequences

- **This record does not admit the fundamental ratings.** `screener_ratings` also reads inputs that 0071 rule 5 doesn't pass. A check run with this record's fixes applied finds them:
  - the four `mrt_*` columns (rule 5);
  - DAILY's valuation columns through `daily_valuation`;
  - the TICKERS label `sicindustry`;
  - `market_regime_signals`, which declares `lookahead_sessions` 5;
  - the TICKERS columns `ticker_classification_daily` reads.

  A second record settles them, with the audit's findings (#995) and #996. Until it is built, the point-in-time `screener_fundamentals_daily` columns join the catalog and the `screener_ratings` columns stay out, each with its failing input on #482. #983 stays open until both are built.
- **The column move waits for the owner.** Moving the 90 columns to `daily_fundamentals_restated` (rule 5) is reported to the owner, and its build step waits for the owner's word. The filing-date steps (rules 1 to 4) don't wait. Until the move is built, the fundamentals count from their filing date but still fail 0071 rule 5, because `daily_fundamentals` still reads restated inputs.
- **Done when:**
  - AAPL's FY24 Q4 ARQ row first shows on the session after 2024-11-01;
  - LCNB's 2026-09-30 quarter shows `arq_datekey` 2026-11-04 and `arq_filings` 1 from the session after 2026-11-04, then 2026-11-19 and 2 from the session after 2026-11-19;
  - a synthetic test covers a refiled current period, a refiled older period, two periods filed on one date, a missing comparison quarter, a filing before its period end, and no filing;
  - the lineage check passes every `daily_fundamentals` column and fails every restated one;
  - data-sources.md states rules 1, 2 and 5.
- **Build issues:** (a) data: the transforms, the three new tables, the fact columns, the tests, the migration file and a measured populate time; (b) Spec: the list entries, field text and units for the new and the restated fields, a lock refresh and regenerated documents; (c) the Lead's rebuild (rule 7); (d) built-in templates that read `mrt_*` or a rank keep working in Screens and stay refused for a strategy with `not_point_in_time`.
- The ext analyst tables already key ARQ actuals on SF1's filing date, counted from the end of the filing day (data-sources.md). They are unchanged here. That is one session earlier than rule 2, and the second record or the audit decides whether it moves.
