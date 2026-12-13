# 0110. Breadth stores the members' average daily change and a 252-session percentile of each breadth input

- **Status:** Proposed
- **Date:** 2026-12-12
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields". Adds to [0023](0023-breadth-by-universe.md) rule 2's components; uses [0022](0022-structure-bands-and-extension.md)'s percentile and [0059](0059-technical-fact-tables.md) rule 2. Builds on [0109](0109-window-percentile-rank.md).
- **Need:** [#1107](https://github.com/SigmaRail/sigmarail/issues/1107): the average % change and the yearly percentile of each breadth input have no record, and neither can be written as a recipe today. Not labelled `mvp-path`; the scope critic rules on it (0063, 0066 rule 4).
- **Cost:** six columns in `broad_market_breadth`, per universe × session (two universes, about 7,300 sessions each). One pass over the members already read for the counts, and one window pass per universe. Builds on #1104's `universe` key and counts.

## Decision

1. **`avg_pct_change`** is a stored component per universe × session: 100 × the mean of `closeadj(D) ÷ closeadj(prior) − 1` over the universe's members on D that have a known total-return close (`closeadj`) on D and on the prior session. These are the members `advancers`, `decliners` and `unchanged` count. It is in percent (1.2 = +1.2%), equal weight, and unknown when no member qualifies.
2. **Percentiles are stored**, five per universe × session, each over the universe's trailing 252 sessions, today included, by 0022's rule (share at or below today's value; 0109 rules 1–2):

   | Field | Ranks |
   |---|---|
   | `adv_dec_pct_252` | `advancers ÷ (advancers + decliners)` |
   | `up_down_volume_pct_252` | `up_volume ÷ (up_volume + down_volume)` |
   | `high_low_pct_252` | `new_highs_52w ÷ (new_highs_52w + new_lows_52w)` |
   | `up4_down4_pct_252` | `up4 ÷ (up4 + down4)` |
   | `avg_pct_change_pct_252` | `avg_pct_change` |

   Each share orders sessions exactly as the ratio x ÷ y does, so its rank is the ratio's rank. It is also known when y is 0, where the ratio isn't.
3. **Unknown.** A session whose input is unknown (both counts 0, or no qualifying member) is left out of later windows, not filled. The percentile is unknown when today's input is unknown or the universe has fewer than 252 sessions. The ranked values are the known ones in the window.
4. **No composite.** 0023 rule 3 stands: no composite score, weights or states are stored. The ratios themselves are recipes over the counts on the same row.

## Why

`avg_pct_change` is a sum across tickers, so 0059 rule 2 stores it with the other counts; its basis follows `advancers` so the two agree on membership.

0109 does not make the percentiles recipes. History nodes partition by ticker, so a market column read on a ticker's row is ranked over that ticker's sessions. A ticker with a missing session ranks a different window, and one with less than a year of history reads unknown. The Universe query would also compute the same value for 8,000 tickers. `market_context_daily` carries only the `broad_market` breadth, with no `universe` key, and the `mkt` namespace (0033) has no history nodes. So a per-universe market series is ranked where it is stored. Unknown days are skipped, not made unknown for a year as 0039 rule 3 would: a day with no new highs and no new lows has no share, but it isn't missing data.

## Consequences

- The breadth transform gains the six columns, registered in the Spec catalog with field text (served-text). A focused test checks each against a pandas reference on a synthetic universe with ties, a zero-count day and a member joining mid-series.
- Skipping unknown days is this record's rule for these stored percentiles only; `window(pct_rank)` keeps 0039 rule 3, and field text says which applies.
- The columns stay in `broad_market_breadth`; projecting them onto a ticker's row or into `mkt` is for the record of the rule that reads them.
- Weekly breadth (0023's consequence) gains nothing under this record.
- History nodes still apply to market columns only as columns on a ticker's row, over its sessions. Ranking a market series in `mkt` needs its own record.
