# 0110. Breadth stores the members' average daily change per universe and session

- **Status:** Accepted (2026-12-13, owner's yes on [#1119](https://github.com/SigmaRail/sigmarail/pull/1119), trimmed to the average change)
- **Date:** 2026-12-13
- **Context doc:** [contracts.md](../architecture/contracts.md), "Screener and catalog fields". Adds to [0023](0023-breadth-by-universe.md) rule 2's components; applies [0059](0059-technical-fact-tables.md) rule 2.
- **Need:** [#1107](https://github.com/SigmaRail/sigmarail/issues/1107): the members' average % change is a breadth input with no record, and a sum across tickers can't be a recipe. The owner accepted it on #1119 (2026-12-13) to build later.
- **Cost:** one column in `broad_market_breadth`, per universe × session (two universes, about 7,300 sessions each), from the pass over members that already computes the counts. Builds on #1104's `universe` key and counts.

## Decision

1. **`avg_pct_change`** is a stored component per universe × session: 100 × the mean of `closeadj(D) ÷ closeadj(prior) − 1` over the universe's members on D that have a known total-return close (`closeadj`) on D and on the prior session. These are the members `advancers`, `decliners` and `unchanged` count.
2. It is in percent (1.2 = +1.2%), equal weight, and unknown when no member qualifies. Nothing is filled.
3. **Percentiles are not stored under this record.** The 252-session percentiles of the breadth inputs that #1107 lists (advancers to decliners, up to down volume, new highs to new lows, up4 to down4, and the average change) wait for a later record with a named consumer.
4. **No composite.** 0023 rule 3 stands: no composite score, weights or states are stored.

## Why

`avg_pct_change` is computed across tickers, so 0059 rule 2 stores it with the other counts. Its basis follows `advancers` so the two agree on membership and on total return.

The percentiles were trimmed by the scope critic, with the owner's yes. Their later record should know this: history nodes, [0109](0109-window-percentile-rank.md)'s `pct_rank` included, do not rank a date-grain market series. They partition by ticker, so a market column read on a ticker's row is ranked over that ticker's own sessions. A ticker with a gap ranks a different window, and one with less than a year of history reads unknown. `market_context_daily` carries only `broad_market` breadth, with no `universe` key, and `mkt` (0033) has no history nodes. So a per-universe percentile would be stored, not a recipe.

## Consequences

- The breadth transform gains one column, registered in the Spec catalog with field text (served-text). A focused test checks it against a pandas reference on a synthetic universe, including a member joining mid-series and a day with no qualifying member.
- The column stays in `broad_market_breadth`. Projecting it onto a ticker's row or into `mkt` belongs to the record of the rule that reads it.
- The equal-weight mean leans toward small members' moves; field text says so.
