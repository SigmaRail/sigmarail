# 0106. The fundamental ratings read only point-in-time inputs

- **Status:** Accepted (2026-12-11, #1013), by the Lead (ADR 0065 rule 8), with the owner's yes for rule 4 ([#983](https://github.com/SigmaRail/sigmarail/issues/983#issuecomment-7636092548))
- **Date:** 2026-12-11
- **Context doc:** [data-sources.md](../architecture/data-sources.md), Point in time and DAILY; [contracts.md](../architecture/contracts.md), Screener and catalog fields, and ClickHouse tables and transforms. Follows [0105](0105-fundamentals-on-their-filing-date.md), which left the ratings' other inputs to this record. Applies 0003, 0047 (labels as of the data date) and 0071 rule 5. Issues #983, #995 and #996.
- **Need:** the owner's request, 2026-12-11: "Fix fundamentals first" ([#983](https://github.com/SigmaRail/sigmarail/issues/983#issuecomment-7635476985)). The MVP strategy itself reads no rating. The built-in trend-template screen reads `high_growth_momentum_rating`, `overall_score` and `classification`, and its conversion to a version 3 query is refused with `not_point_in_time` at that filter (#482, M3). After 0105, every `screener_ratings` column still fails 0071 rule 5 on four inputs outside the as-reported fundamentals. The same request is the yes ADR 0066 rule 5 asks for where a rating's value changes because its input becomes point in time. One removal is beyond it and has the owner's own yes (Consequences).
- **Cost:**
  - No new table and no new source load.
  - Four new columns in `daily_fundamentals`, not delivered to Screens or the catalog.
  - `screener_ratings` loses one column, `is_bull_market`; `screener_ratings_daily` keeps it.
  - A full rebuild of `screener_ratings` and `screener_ratings_daily` (64 million rows each). Built with 0105, it is the rebuild 0105 already plans, and `daily_fundamentals` is populated once. Built after, `daily_fundamentals` is populated again.
  - Populate time is not measured; build issue (a) reports it. Nightly, two more as-of joins in transform 82.

## Decision

`screener_ratings` (transform 82) feeds every rating column, so one input that is not point in time keeps all 24 columns out. Each input is settled as follows.

1. **Margins and returns come from the as-reported trailing year.** `screener_ratings` reads `art_roe`, `art_currentratio`, `art_grossmargin` and `art_netmargin` in place of the four `mrt_*` columns. `daily_fundamentals` gains those four columns under 0105's rules, from SF1's ART rows, as `mrt` carries them today. They don't wait for 0105's column move. `health_rating`, `profitability_rating` and `high_growth_momentum_rating` change value where ART and MRT differ, and `fundamental_composite`, `overall_score` and `classification` with them.
2. **DAILY's `pe`, `pb` and `ps` count from the session after their row.** They join the point-in-time list with this wording: the price side is the row's close, and the fundamentals side steps on the filing date itself, which can be after that close.
   - Measured on 2025's ARQ filings: of 437 where `ps` clearly steps, 420 step on the filing date's own row. The other 17 were not classified, and build issue (a) checks that none steps before the filing date.
   - So `screener_ratings` reads those three columns from DAILY's row of the session before the data date. `valuation_rating` for session D uses D−1's values, and `fundamental_composite`, `overall_score` and `classification` move with it.
   - It reads `daily` directly and stops reading `daily_valuation`, whose transform also reads four DAILY columns this record doesn't list.
   - "The session before" is the ticker's latest DAILY row dated before the data date and at most seven days back. With none, the three values are unknown (0003), and the rating treats them as it treats an unknown today. Transform 82 declares that lookback (0068 rule 4), which widens the refresh window of all its sources by seven days.
   - The earlier row is normally loaded before session D is built. If DAILY is late, D is built from an older row or as unknown, and DAILY's arrival makes the piece stale and rebuilds it (0068 rule 5).
   - The check already takes a transform listed column by column, counted only at the first step (#985). **It gains one more thing:** a list entry may name the transforms it holds for. Such an entry is written with its readers, for example `daily.pe` for `screener_ratings`, in the list and in data-sources.md. A column is reached from the transform whose declared `reads` names it. These three entries hold only for `screener_ratings`. Reached from any other transform, `daily_valuation` included, they fail as an unlisted column does, and a fixture tests that.
   - `daily_valuation` is unchanged and not in the catalog.
   - DAILY's `marketcap`, which the spine reads for the same session, is not decided here. #995 called it clean; this measurement says its fundamentals side may step the same way. That goes back to #995.
3. **The industry label is read as of the data date.** `screener_ratings` joins `industry_group_strength` on `sicindustry` from `ticker_classification_daily`, the latest snapshot on or before the session (0047 rule 2). It stops reading TICKERS' label.
   - `ticker_classification_daily` joins the point-in-time list as a transform entry. This refines 0071 rule 5's sentence that TICKERS labels are covered by 0047 and not by the list: 0047 stays the rule, and the entry lets the check see it. A snapshot is written once per session from that night's TICKERS and never rewritten (0047 rule 3). Its stated limit: rows written before 0047 was deployed are seeds, and `classification_pit` is false on them (0047 rule 4). That is most of history today, so `is_leading_industry` is mostly seed-based until the snapshots build up.
   - **What a past session reads** (note added 2026-12-11, measured on staging). No genuine snapshot exists before late 2026. On 2015-06-30, 3,306 of 6,042 tickers read the 1970-01-01 seed row and 2,736 read a row dated 2000 that was written on 2026-12-02; all carry `observed_on` 1970-01-01, and 20 labels differ from today's. So for a past session `is_leading_industry` uses, in effect, today's industry labels, with `classification_pit` false. It is not unknown: 0047 rule 4 makes that a fact for the author, not a platform choice. The field text for `is_leading_industry` and `industry_group_rank` says so, and names `classification_pit` as the guard.
   - A missed snapshot (#996) makes a label older. A genuine snapshot can't look ahead, because the read is "on or before". A seed row can: it carries a later label on an earlier date, and `classification_pit` is the author's guard. The entry text says so. So #996 doesn't block this record. It does lose history for good, and stays a defect to fix.
   - `is_leading_industry` changes in history where a ticker's label has changed.
4. **The market flag leaves `screener_ratings`.** `is_bull_market` is one value per session, read from `market_regime_signals_daily`. Its lineage reaches `market_regime_signals` (`lookahead_sessions` 5) and broad-market membership filtered on today's TICKERS labels (#995 finding 5).
   - `screener_ratings_daily` computes `is_bull_market` itself, from the same source and with the same formula. Its values don't change.
   - `screener_ratings` no longer reads the market or stores the column.
   - Under 0071 rule 5 `is_bull_market` then fails alone, and stays out of the catalog until the market lineage is settled with #995 finding 5. A version 3 author reads the market through `mkt` (0033).
5. **Result.** With 0105 built, 23 of the 24 `screener_ratings` columns pass the lineage check and join the `row` catalog (0071 rule 1). No formula, bucket or weight of any rating changes.

## Why

A rating is only as point in time as its worst input. 0105 fixes the growth inputs. These four are what is left.

- **ART, not a lagged MRT.** MRT values are restated in place with no history (#995: GE). ART carries the same four columns as filed.
- **One session back, not our own ratio.** Computing `pe` from the spine's price and 0105's filings would be a second definition of the vendor's ratio. Reading the earlier row keeps the vendor's value and costs one session of price movement, which rarely moves a rating across a bucket edge.
- **The earlier row, not a looser list entry.** Listing the columns as known at their row's close would be false for a filing made after the close. 0105 took the next session for the same reason.
- **Move the flag, not list the market.** Listing `market_regime_signals_daily` would call today's membership labels point in time. Dropping the flag from Screens would be a removal nobody asked for. Moving the join to the delivery transform keeps the value and lets the other 23 columns pass.
- **Not here:** the market lineage (#995 finding 5, with 6); the ext analyst actuals, which count from the end of the filing day; point-in-time ranks (0105).

## Consequences

- **Rule 4 has the owner's yes.** `screener_ratings` is a registered core dataset (`sigmarail.core.screener_ratings`), and rule 4 removes `is_bull_market` from it. The column stays served on `screener_ratings_daily`. Owner, 2026-12-11: "yes to both" ([#983](https://github.com/SigmaRail/sigmarail/issues/983#issuecomment-7636092548)), the second being this removal.
- **Rules 1 and 2 are covered by the owner's request.** They replace inputs that were not known on the day, which is the defect. Seven served rating fields change value, and the Lead reports them to the owner. Rule 3 is already decided by 0047 rule 1.
- **Depends on 0105's column move** (0105 rule 5, which has the owner's yes). Until the restated columns leave `daily_fundamentals`, every rating still fails on that table's restated inputs.
- **Done when:**
  - the lineage check passes 23 `screener_ratings` columns, `high_growth_momentum_rating` among them, and fails `is_bull_market` on the market lineage;
  - the built-in trend-template screen converts to a version 3 query (`usable_in_strategy`);
  - a synthetic test shows `valuation_rating` for D unchanged by a filing dated D, and changed on D+1;
  - a synthetic test shows `is_leading_industry` follows a label change from the session of its snapshot, not before;
  - `is_bull_market` on `screener_ratings_daily` equals its values before the rebuild;
  - data-sources.md states rules 2 and 3 in its Point in time table.
- **Build issues:** (a) data: transforms 82 and 122, the four `daily_fundamentals` columns, the tests, the migration file, a lock refresh with regenerated documents, and a measured populate time; (b) Spec: the list entries, rule 2's named readers in the lineage walk, field text for the changed ratings, a lock refresh and regenerated documents; (c) the Lead's rebuild, with 0105's when both are ready.
- Earlier results that read a rating are covered by 0105 rule 8.
- #983 closes when 0105 and this record are both built.
