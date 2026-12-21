# 0117. MarketParquet's five-minute volume is corrected to Sharadar's daily volume by spreading the missing shares over the session's slots, written into price_5m's `volume`, with the vendor's volume kept in `volume_uncorrected`

- **Status:** Proposed
- **Date:** 2026-12-13
- **Context doc:** [data-sources.md, Five-minute bars](../architecture/data-sources.md#five-minute-bars), [INTRADAY_BARS.md](../INTRADAY_BARS.md) and [ADR 0116](https://github.com/SigmaRail/sigmarail/pull/1189) (proposed)
- **Need:** owner request, 2026-12-13, during the ADR 0116 review (#1188, #1192): "let's put together an ADR … about correcting the volume. And let's plan out how we would properly correct the volume discrepancies and document them in SigmaRail." The owner's design idea: "What if we don't treat it equally across the day? so that we're adjusting according to the percentage of daily volume that occurred in that last daily bar."
- **Cost:** two tables and three columns. `volume_shape_5m` holds a few hundred rows per version. `price_5m_volume_correction` holds one row per ticker and session before the ADR 0116 cutover, about 20 to 28 million rows for 2000 to 2015. `price_5m` gains `volume_uncorrected`, `volume_basis` and `volume_shape_version`. A Sharadar restatement of a session's daily volume rebuilds that ticker's piece; switching the current shape version rebuilds every MarketParquet session before the cutover and the tables built on them (rule 8). Build time is measured with ADR 0116 rule 9. Two read-only measurement queries are added under `docs/research/`.
- **Owner decision, 2026-12-13:** the corrected volume is written into `price_5m` by the same build that applies the split adjustment (ADR 0116 rule 5), not computed on read. The raw vendor bars stay unchanged in `ext_price_5m`, and every indicator and metric table reads only `price_5m`.
- **Owner decision, 2026-12-21:** "keep it in volume, make a separate field and put the original volume in it. Unadjusted volume, similar to unadjusted close." The estimate stays in `volume`, as decided on 2026-12-13; the review of 2026-12-20, which moved it to its own column, is reversed. The vendor's volume as delivered gets its own column (rule 2).

## Review, 2026-12-20, and its outcome

The review recommended closing this record. The owner kept it and decided where each value goes (header, 2026-12-21). What still stands from the review:

- **Principles 3 and 4 and ADR 0021.** The review held that an estimate must not take the fact's name. The owner's answer follows the daily tables' own precedent: there `close` is the derived, split-adjusted value and the fact as traded has its own column, `closeunadj`. Here `volume` is the derived value and the fact as delivered has its own column, and `volume_basis` on every row says which method produced `volume`.
- **The shape matters only for 2014 and 2015,** by this record's own Why.
- **The fit.** The overlap bars from 2016 were loaded on 2026-12-15 ([#1192](https://github.com/SigmaRail/sigmarail/issues/1192)); the fit and its holdout have not been run, so no shape exists.
- **Depends on ADR 0116,** whose pull request ([#1189](https://github.com/SigmaRail/sigmarail/pull/1189)) was closed unmerged on 2026-12-21 with its branch kept. `price_5m` does not exist yet, so this record cannot be accepted before 0116.
- **Field name, open for the owner.** In this repository "unadjusted" means "not split-adjusted" (`closeunadj`, the close as traded). The kept column is split-adjusted like `volume`; what it lacks is the correction. So it is named `volume_uncorrected`, not `volumeunadj`, which would read as the as-traded share count. No source field exists to reuse: the vendor's own name for it is `volume`.

## Decision

1. **Scope.** The correction applies to MarketParquet bars in `price_5m`, which under ADR 0116 rule 2 are the sessions before the cutover (2016-01-04). Alpaca's consolidated-feed bars are already consolidated volume and are never corrected. If the cutover moves, the scope moves with it.

2. **The estimate is written into `volume`; the vendor's volume is kept in `volume_uncorrected` (owner, 2026-12-13 and 2026-12-21).** One build of `price_5m` (ADR 0116 rules 3, 5 and 11) takes each bar as traded, applies the split ratio, and writes:
   - `volume`: the bar's traded volume × m (rule 4), ÷ `split_ratio`. For `mp_uncorrected` rows m = 1, so it equals `volume_uncorrected`; for consolidated-feed bars it is the vendor's volume.
   - `volume_uncorrected`: the bar's traded volume as the vendor delivered it, before the correction, ÷ the same `split_ratio`. It is never an estimate. Both columns share one split basis, so m = `volume` ÷ `volume_uncorrected` on any row.
   - `volume_basis`: `sip`, `mp_shape`, `mp_uniform` or `mp_uncorrected`.
   - `volume_shape_version`: the shape version that produced m, or NULL for `sip` rows.

   The correction is computed as traded, so a split changes `split_ratio` and nothing about m. The vendor's volume is kept in `price_5m`, not only in `ext_price_5m`, because reading it from the landing table would repeat the symbol mapping, MarketParquet's un-adjustment and the split ratio for every study of the intraday distribution (rule 9). It costs one column. `ext_price_5m` is never written by the build. `price_65m` carries the sums of both volumes, the basis and the shape version of its bars.

3. **Each session is corrected to Sharadar's daily volume.** The target for a ticker and session is Sharadar's consolidated volume as traded: `daily_prices.volume × close ÷ closeunadj`. The bars cover 04:00 to 20:00, so the target is compared with the session's bars over all hours. The missing volume is M = target − the sum of the session's MarketParquet bar volume.
   - M ≥ 0: M is spread by rule 4, and the corrected bars sum to the target exactly.
   - M < 0: the bars hold more than the daily total, which points to a basis or symbol error, not to excluded trades. The session stays `mp_uncorrected` (m = 1) and is listed in the correction report.
   - No daily row: the session stays `mp_uncorrected` ([ADR 0003](0003-three-valued-logic.md)).

4. **The missing volume is spread by slot, not evenly.** Each session is cut into slot classes using `ext_alpaca_market_calendar`'s open and close, so early closes are handled:

   | Class | Bars |
   |---|---|
   | `a_pre` | before the open |
   | `b_open` | the bar starting at the open |
   | `c_regular_NN` | regular bars by 30-minute block after the open, less the open and last bars |
   | `d_last` | the last regular bar |
   | `e_close` | the bar starting at the close, which holds the closing auction |
   | `f_post` | after the close bar |

   Class c receives M × s_c, where s is the fitted shape for the session's tier and era (rules 5 and 6). The shares are renormalized over the classes in which the session has bars, because a correction cannot create bars. Within a class, the bars share their part in proportion to their own volume, so a bar's multiplier is m = 1 + M × s_c ÷ V_c, where V_c is the class's MarketParquet volume. A zero-volume bar stays zero. **Uniform** allocation is the special case s_c = V_c ÷ total volume, which gives every bar m = target ÷ total.

5. **The shape is fitted where both vendors overlap.** For ticker-sessions with bars from both vendors whose last regular close is within 1% of the daily close, the share of the missing volume (SIP − MarketParquet) that falls in each class is measured by year and tier. That measurement is `docs/research/intraday-volume-shape.sql`.
   - **Tiers.** Three bands of the session's daily dollar volume (`volume × close`), with cut points stored in the shape version.
   - **Price bands.** Under $10, $10 to $100 and $100 up. These are measured, and become a tier dimension only if the holdout in rule 7 shows they reduce error.
   - **Overlap available.** Today, 2024-10-31 to 2026-11-27. After the #1192 backfill, 2016-01-04 to 2026-11-27.

6. **Eras.** The gap is not stable over time, so neither is the shape:

   | Sessions | MarketParquet all hours, % of Sharadar daily volume | Allocation |
   |---|---|---|
   | 2000–2013 | 96–99% | uniform |
   | 2014–2015 | falling from 2014 | shape fitted on 2016–2017, the oldest overlap years |

   Before 2014 the gap is small, and no overlap can show which slots it sits in. The tape's own definition of consolidated volume also changed around the end of 2013. Odd lots were added to the consolidated tape at about that time; this is the likely cause of the step, and the measurement has not confirmed it. A shape fitted on later years would therefore describe trades that did not count then. The era boundary is a stored parameter of the shape version, revisited when the year-by-year query (`docs/research/intraday-volume-by-year.sql`, #1189) is run over the backfilled years.

7. **A shape is used only if it beats uniform on years it was not fitted on.** `docs/research/intraday-volume-correction-holdout.sql` fits on some years and scores another against Alpaca's SIP bars. It reports, per tier and class and overall, the error sum |estimate − SIP| ÷ sum SIP for three methods: uncorrected, uniform and shape.
   - **Test years.** Fit on 2018–2026 and test on 2016 and 2017, the years nearest the era the shape will correct. Also test with each overlap year left out in turn.
   - **Gate.** A tier uses its shape only if, on every test year, its overall error is at least 10% (relative) below uniform's and its `e_close` error is lower. Otherwise that tier uses uniform.
   - **Floor.** Alpaca's own bars reach about 99% of Sharadar's daily volume, so about 1% error is the floor.
   - **Record.** Each version keeps the fit years, the test years and all three errors.

8. **Versioned and reproducible.**
   - `volume_shape_5m` holds (`shape_version`, tier, era, slot class, share) together with the fit years, tier cut points, era boundary, the git commit of the measurement queries, the holdout errors and the date fitted.
   - `price_5m_volume_correction` holds (ticker, `session_date`, `shape_version`, target, bars' volume, M, method, multiplier per class).
   - The current version is recorded in one row, and the build reads it. A new fit is a new version and never edits an old one.
   - **Rebuilds** use ADR 0116 rule 11's mechanism, the populate's lineage ([ADR 0068](0068-lineage-fingerprints.md)). `price_5m_volume_correction` is a per-ticker transform that the populate builds just before `price_5m`, from `ext_price_5m`, `daily_prices` (`volume`, `close`, `closeunadj`), `ext_alpaca_market_calendar` and the current shape version. `price_5m` reads its multipliers. So:
     - a Sharadar restatement of a session's daily volume stales that ticker's correction piece, then its `price_5m` piece, then `price_65m` and the tables built on them;
     - a split leaves the target (volume × close ÷ closeunadj) and the multipliers unchanged, so the correction pieces come out the same and stop there (ADR 0068 rule 6), while `price_5m` is rebuilt for the new `split_ratio` under ADR 0116 rule 11;
     - switching the current shape version stales every correction piece before the cutover and everything built from them. It is a deliberate owner step: `sigmarail-populate --plan` shows the stale-piece count first, and the rebuild runs over nights like any other.
   - Every stored row names the shape version it was built with, so a part-done switch shows in `GetSigmaRailReadiness` as sessions per version, and any row can be rebuilt from the raw bars, the daily row and the shape version.

9. **Which volume each use reads:**

   | Use | Volume |
   |---|---|
   | Anything that crosses the cutover: volume averages, relative volume over a window that spans 2016-01-04, comparisons with Alpaca-era or live SIP bars | `volume` |
   | Absolute thresholds: shares or dollar volume per bar or per session, liquidity floors, participation or POV in fill simulations | `volume` |
   | VWAP | `volume`, so its weights match the Alpaca era |
   | The intraday distribution itself before the cutover: share of the day in the close bar, volume profiles, U-shape studies | `volume_uncorrected`, because the corrected values are partly the fitted shape and would echo it back |
   | Daily volume, ADV, daily dollar volume | `daily_prices` only, never a sum of bars ([INTRADAY_BARS.md](../INTRADAY_BARS.md)) |

   Every result keeps `volume_basis` and `volume_shape_version`, so research can filter or split by them. Indicator and metric tables read `volume`.

10. **Reporting.** Volume stays out of ADR 0116's pass-or-fail reconciliation for MarketParquet sessions. The correction step reports three things for review: sessions with M < 0, sessions whose M ÷ target is above its tier's 99th percentile, and the share of sessions per year with each `volume_basis`. `GetSigmaRailReadiness` shows the current shape version.

11. **SigmaRail MCP** returns `volume`, `volume_uncorrected`, `volume_basis` and `volume_shape_version` for `price_5m` and `price_65m`, under ADR 0116 rule 10's caps, and lists `volume_shape_5m` read-only.

## Why

MarketParquet documents that its intraday bars leave out some trades. Its [OHLCV data page](https://marketparquet.com/ohlcv-data) says "The intraday bars count fewer trade types than the consolidated tape" and "Which conditions are left out is the source's bar-building rule, and it is not published." Its daily volume is the consolidated total: median 1.30 times the sum of the same session's minute bars (1.07 to 1.53, 2,108 stocks, measured 2026-10-28). The excluded trades are unknown, so the bars cannot be rebuilt. The only exact fact per session is the daily total. The correction therefore keeps that total exact and estimates only where in the day the missing shares belong.

Spreading by slot follows the owner's idea. The missing shares are unlikely to sit in proportion to the shares MarketParquet kept: odd lots, off-exchange prints and the auction each have their own time of day. The close bar in particular holds the auction (7,984,020 of AAPL's shares on 2024-01-03, per the same page). The overlap with Alpaca's consolidated bars measures that directly, so nothing is assumed about which conditions were dropped.

Under ADR 0116 the shape matters only for 2014 and 2015, and the gap is small before 2014. The review of 2026-12-20 questioned the correction's worth; the owner kept it (2026-12-21). Without it, every volume window and threshold that reaches back across 2016-01-04 mixes two measures. The same rules also hold if the cutover moves.

Alternatives:

- **Uniform scaling everywhere.** It is the simplest option, but it puts the missing shares wherever MarketParquet already has the most, which the closing-auction gap suggests is wrong. It stays as the baseline every shape must beat, and as the method before 2014.
- **Leaving volume uncorrected and documenting it.** Not chosen: ADR 0116 puts two measures of volume into one column of one table, and readers would have to know the cutover to use it.
- **A per-bar model** (regression or machine learning on symbol, time, price and volume). Not chosen: it is harder to reproduce and audit, and it adds little where only the session total is known.
- **One shape for all years.** Not chosen: the gap grew from 2014 (rule 6), so a recent shape would move too much volume into the wrong slots in older years.
- **The estimate in its own column, the vendor's value left in `volume`**, the review of 2026-12-20. Not chosen (owner, 2026-12-21): every reader of `volume` gets one measure across the cutover, and the fact keeps its own column, as `closeunadj` does beside `close`.
- **Computing the corrected volume on read**, this record's earlier draft, with `price_5m.volume` left as the vendor's and a derived `volume_consolidated`. Not chosen (owner, 2026-12-13): every indicator and metric table should read one converted pricing table, as the daily tables do.
- **Keeping the vendor's volume only in `ext_price_5m`.** Not chosen: each intraday-distribution study would repeat the build's mapping and adjustments to read it (rule 2), and a refit needs it either way.
- **Buying consolidated intraday history before 2016 from another vendor.** This would remove the estimate. It costs money and is left as an open question.

## Consequences

- **New schema** under `src/sigmarail/sql/extensions/intraday/`: `volume_shape_5m` and `price_5m_volume_correction`, each with an entities file, and the three `price_5m` columns of rule 2. The correction is a populate transform scheduled before `price_5m` (rule 8), so it waits on the same lineage bootstrap as ADR 0116 (#413). It needs `ext_alpaca_market_calendar` back to 2000 for slot classes and early closes; that load is in #1192.
- **Required tests:**
  - corrected bars sum exactly to the target;
  - a zero-volume bar stays zero;
  - bars within a class keep their proportions;
  - M < 0 and a missing daily row leave m = 1 and set the basis;
  - an early close puts the auction in the 13:00 bar's class;
  - a fixture split leaves the multipliers unchanged and rebuilds `price_5m` with both `volume` and `volume_uncorrected` divided by the same new `split_ratio`;
  - a restated daily volume rebuilds only that ticker's correction, `price_5m` and `price_65m` pieces;
  - switching the shape version stales every corrected piece before the cutover and none after it;
  - a rerun with unchanged inputs writes the same rows and fingerprints.
- **Docs:** `docs/architecture/data-sources.md` (Five-minute bars) and `INTRADAY_BARS.md` gain the two volume columns and rule 9's table.
- **Forbidden:** writing to `ext_price_5m` from the build; writing a corrected value into `volume_uncorrected`; summing bars for a daily volume; using `volume` to study the intraday distribution before the cutover; applying a shape version that failed rule 7's gate; switching the shape version outside a full rebuild of the affected pieces.
- **Order of work:** the shape is fitted on the overlap years from 2016. Those bars were loaded on 2026-12-15 (#1192). The fit and the holdout of rule 7 have not been run; until they are, only the uniform method exists.

## Open questions

- **Era boundary.** Whether 2014-01-01 is the right boundary, or whether the measurement shows a gradual change that needs more than two eras.
- **Tier cuts.** Fixed dollar cut points across 26 years or yearly percentiles. Dollar volume grew over the period, so fixed cut points put more old sessions in the low tier.
- **ETFs.** Whether ETFs need their own shape. Their auction and odd-lot behavior differs from stocks'.
- **Thinly traded tickers.** Tickers with few bars, where one class holds most of the session.
- **Another vendor.** Whether buying consolidated intraday history before 2016 is worth replacing the estimate.
