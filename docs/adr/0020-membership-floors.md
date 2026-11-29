# 0020. Membership price floors use closeunadj; compare size floors

- **Status:** Accepted (decided by the owner, 2026-11-29)
- **Date:** 2026-11-29
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.3

## Decision

1. A price floor that decides universe membership compares `closeunadj`, the official exchange close as traded (Sharadar SEP/SFP). It never compares `close` (adjusted for splits and stock dividends) or `closeadj` (also adjusted for cash dividends and spinoffs).
2. The screener carries three membership measures:
   - `closeunadj`: Sharadar SEP/SFP, via `daily_prices`.
   - `marketcap`: Sharadar DAILY, in USD millions; NULL where DAILY has no row.
   - `adv20_dollar`: the average of `close × volume` over the last 20 sessions. Split-adjusted price × split-adjusted volume equals traded price × traded shares. The name and formula already exist in `broad_market_constituents`.
3. Existing screens, presets, recipes and strategies that filter membership on `close` move to `closeunadj`.
4. Membership is then compared under the three measures to choose the preferred floor, which needs a separate decision.

## Why

Adjusted closes are rewritten backward after every corporate action, so a stored value is not a price anyone traded. Tested on six dates from 2000 to 2025, a $10 floor on `close` wrongly dropped up to 499 equities that traded above $10, including AAPL and AMZN in 2010. It also wrongly kept 447–571 that traded below $10, mostly reverse-split penny stocks. On `closeadj`, the wrong drops reach 1,064.

Size and liquidity matter more for membership than the share price. Market cap and dollar volume don't change with splits.

## Consequences

- Screens move from `close` to `closeunadj`, so their membership changes. #33's M2 criterion (current presets return identical rows) applies after this change, not to it.
- The screener schema gains `marketcap` and `adv20_dollar`, and its history is rebuilt.
