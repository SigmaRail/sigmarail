# 0130. The McClellan series per universe: what is stored, how it warms up and folds, and how readers keep the broad market

- **Status:** Proposed
- **Date:** 2026-12-19
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields". Adds to [0023](0023-breadth-by-universe.md) rule 2 (as [0110](0110-breadth-average-change.md) did) and moves its McClellan components to their own table; builds on #1104's `universe` key and counts, built first in the same pull request. Applies [0059](0059-technical-fact-tables.md) rules 2–3, [0003](0003-three-valued-logic.md), [0022](0022-structure-bands-and-extension.md)'s z-score and [0126](0126-emas-leave-daily-and-weekly-metrics.md) rule 1's seeding.
- **Need:** the owner asked on [#1106](https://github.com/SigmaRail/sigmarail/issues/1106) (2026-12-19) to build the S&P 500 McClellan series now, stored and readable by strategy rules, with a z-score of the summation index beside `mco_z`.
- **Cost:** one column in `broad_market_breadth`; one table `breadth_mcclellan_daily` of six series, one row per universe × session (two universes, about 7,000 sessions each), re-folded from the stored counts in one pass of about 14,000 rows. Four regime transforms gain a universe filter. Populate: about 28 twelve-month count chunks (about 0.4 s and 450 MiB each, measured) and the fold over about 7,000 rows per universe; `broad_market_breadth` is dropped and rebuilt for its new key. The live rebuild waits on the stopped populate (#983) and goes through the Lead with a snapshot first.

## Decision

1. **Stored fields.** `broad_market_breadth` gains `net_advances`. 0023 rule 2's `mco`, `mcsi` and `mco_z` keep their definitions but move, with the new series, to their own table, `breadth_mcclellan_daily`, of the fold class keyed by (universe, date): 0059 rule 3, written after 0023, never mixes the cross-section and fold classes in one table.

| Field | Definition | Unit | Unknown until |
|---|---|---|---|
| `net_advances` | `advancers` − `decliners` | count | never (0 when no member moved) |
| `mco` | 0023: EMA19 − EMA39 of (advancers − decliners) ÷ (advancers + decliners), no scaling | ratio | the 39th session with a known ratio |
| `mco_net` | EMA19 − EMA39 of `net_advances` | count | the 39th counts row |
| `mcsi` | 0023: running sum of `mco` from its first value | ratio | `mco`'s first value |
| `mcsi_sma10` | mean of the last 10 `mcsi` values | ratio | 10 `mcsi` values |
| `mco_z`, `mcsi_z` | z-score of `mco` and of `mcsi` over the trailing 2,520 known values, current included, population mean and deviation (0022) | ratio (standard deviations) | 504 known values; unknown when the deviation is 0 |

2. **Seeding and chunks.** α = 2/(N+1); each EMA's first value is the mean of its first N known inputs (0126 rule 1). A trading session with no counts row is unknown and steps nothing. `mco_net` steps on every counts row, since `net_advances` is always known there. `mco`, and with it `mcsi`, `mcsi_sma10` and both z-scores, step only on sessions with a known ratio; a session with no advancer or decliner leaves them unknown and counts toward no warm-up. Nothing is filled. Each piece re-folds its universe from the first stored counts row (`lookback: "all"` over `broad_market_breadth`), so no state is carried and a chunked load equals a single load bit for bit, since both run the same fold from the same first row. This departs from 0060 rule 1's seed from the previous stored row on purpose: at about 14,000 rows a re-fold is cheaper than storing four EMA states.
3. **Readers keep the broad market.** With #1104, `broad_market_breadth` is keyed (universe, date). Every reader that joins it on date alone (`81`, `100`, `82`, `110`) filters `universe = 'broad_market'` inside its breadth subquery or join condition, never in a `WHERE` after a `LEFT JOIN`, which would drop the session's row. A missing row behaves as today; making it unknown is #1202's fix, not this record's. The filter itself changes no regime output. Two fixes in the same goal do, and only on these grounds:
   - **Membership periods.** `sp500_membership_periods` read a default date where an unmatched join had no match (the server does not return NULL there), so a period with no later add ended on 2149-06-06 and removed tickers stayed members. It is rebuilt: membership on a date is the latest list on or before it, with the adds and removals dated after that list applied; no period starts before the first list (1998-03-31). A period ends on its last member day; a current member's end is unknown (`member_end_date` nullable), not a far-future date, and the weekly reader counts that last day and reads an unknown end as still a member. Membership is per company: rows are keyed (`permaticker`, `member_start_date`), and `ticker` becomes the ticker the company's prices carry, since the vendor re-files a company's prices under its current ticker and gives a retired ticker to another security. Each list or event ticker on a date maps to a `permaticker` by the first of: a stock row with that ticker priced on that date; a stock row listing it among its related tickers, priced on that date, and, if several, the one whose name the list gives, else the one whose own ticker appears in the S&P 500 source, and if still not one, none; a stock row with that ticker whose prices begin after that date; otherwise unknown, which opens no period; the rebuild's check lists each such ticker and date. A company is a member while any of its tickers is. This changes the weekly S&P 500 breadth, and so `market_regime_signals` (order 80) and `market_context_daily`, for these reasons only.
   - **Chunk starts (#467).** The breadth view reads the four sessions before each chunk, so the 5-session averages of the share above the 20-, 50- and 200-day averages change on the first sessions of each 12-month chunk, and with them `81`, `82`, `100` and `110` on those sessions only.
4. **Out of scope:** the weekly table's key, `pct_above_ema10d` and `pct_above_ema21d`, window-count (`_n`) columns, stored sigma-band levels, and Nasdaq 100 until a membership history source exists (0023 rule 1).

## Why

The raw series is stored although 0023 says raw net advances aren't comparable across decades: that holds for `broad_market`, whose size changes, not for `sp500`, whose count stays near 500. The classic oscillator and the charts traders compare against use the raw count. `net_advances` would read the same as a recipe; it is stored at the owner's request as the fold's input, at one integer column.

Recipes over stored `mcsi` were weighed and rejected: `mco_net` is an EMA (state, 0059 rule 2); the 2,520-session z exceeds the 504-session limit; and history nodes partition by ticker, so a market series read on a ticker's row averages that ticker's sessions, and the regime's SQL can't run them (0110, Why). None would read the same in rules and regime.

`mcsi`'s level depends on its start date, but a different start shifts every value by the same amount, which a z-score does not see. Rules read `mcsi_z`, `mcsi`'s direction and `mcsi` against `mcsi_sma10`, never its level.

## Consequences

- Rules read market facts only through `mkt`, from `regime_signals_canonical` (0033 rule 1). Rules reading these series through `mkt` is out of this record and tracked in #1295; its stated direction is one universe chosen by the document, defaulting to `broad_market` (0023, Consequences), not new fields per universe. Until then they are catalog fields, visible in MCP schema discovery and core queries.
- Field text (0082, served-text) says that broad-market raw counts aren't comparable across decades, that `mcsi`'s level depends on its start, and that `mco` is not multiplied by 1,000.
- Tests: pandas parity on a synthetic universe whose membership changes (seeding, an unknown ratio, the 10-session mean, both z windows), and two chunkings equal to one load.
