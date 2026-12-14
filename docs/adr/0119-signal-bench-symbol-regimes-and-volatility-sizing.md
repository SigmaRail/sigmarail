# 0119. A signal test bench, regimes per symbol, and volatility as a size

- **Status:** Proposed
- **Date:** 2026-12-14
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) §4.8 (recipes, not hidden generators). Builds on 0118 (Proposed, [PR #1200](https://github.com/SigmaRail/sigmarail/pull/1200)): `market_components_daily`, `regimes` with gates and ladders folded in SQL, catalog recipes. Uses [0039](0039-history-functions.md) (history over the Universe query), [0098](0098-live-decisions-at-the-close.md) (`live_source` and lags) and [0091](0091-account-risk-and-results-facts.md) (run facts).
- **Need:** owner request, research channel, 2026-12-14, after the saved "SPMO with market regime overlay" run (a32ad54a) held SPMO through a 26.8% fall (2026-06-22 to 2026-11-20) because its regime read only SPY: "if we are going to be in a stock or etf it should significantly impact the regime analysis", "Volatility is more important than price", "I want the correct infrastructure for doing this".
- **Cost:** not yet measured; estimates in Consequences. About 3 `daily_metrics` columns, about 6 `market_components_daily` columns, one stored bench result per recipe hash and inputs, and a symbol fold of up to about 2,000 symbols × 7,300 sessions.

## Decision

1. **One signal test bench.** One GraphQL operation and one SigmaRail MCP tool test a regime, exit or sizing recipe the same way every time and store the result, keyed by the recipe's content hash and the inputs. It reads exposure through the same lowering a backtest and a live run use (0118 rule 6), so it never holds a second definition of a signal.
   - **Inputs:** the recipe (a document's `regimes`, exit rules or sizing, or a catalog recipe), the instrument (SPY, SPMO, or a saved strategy's holdings), the cash leg at its own return (BIL or SHV, never 0%), fill timing and the run cost form, a window limited to dates where every input has point-in-time values, and optional named parameter ranges.
   - **Outputs:** summary (return a year, Sharpe, worst drop, volatility, time invested, switches a year, costs paid); the same for each half and for fixed stress periods (2008, 2011, 2015–16, Q4 2018, 2020, 2022, 2026); one row per exit (date out and back, distance under the 1-year high at the exit, the low after it, distance above that low at re-entry, saved or cost); a walk-forward when parameters are searched (refit each January on prior data, the choice each year, the out-of-sample result); baselines (hold, SPY above its 200-day average, Faber's 10-month average); a 63-day block bootstrap against each baseline; and the trial count from the bench's own log.
   - **Guards:** inputs only with their `live_source` lag (a field without one is refused); every trial logged and shown beside the result; halves and stress periods fixed, not chosen per test; for a recipe that goes on to a strategy, the bench's exposure must match a LEAN backtest of the same document within a stated tolerance or the result is marked unreliable. LEAN stays the final check before adoption.
2. **Regimes per symbol.** A 0118 `regimes` entry takes `scope: market` (0118 as written) or `scope: symbol`. A symbol regime uses the same `gate` and `ladder` kinds, separate enter and exit levels, dwell and confirmation, and the same SQL fold, once per symbol over that symbol's data. It may read the symbol's own fields and their history, the symbol against the market (for example SPMO ÷ SPY), and market fields and regimes; it does not read other symbols (a rule over a group of symbols stays with the Universe query and 0045's group limits). It is folded for every symbol the Universe query returns on every session, held or not, from the symbol's first price date or a stated warm-up. Fields: `sym.<name>_on | _level | _score | _days`. Nothing combines market and symbol regimes by default: the strategy writes the combination in Portfolio rules. The catalog offers two: **veto** (hold only when both are on) and **product dial** (weight = market level × symbol level). The decision record names each regime and level behind a sale.
3. **Volatility sizes, it doesn't switch.** Volatility enters as a size, weight = min(cap, target ÷ volatility), or as a ladder that steps exposure down, not as an on/off gate on its own.
   - **Stored per symbol:** annualized close-to-close volatility over 21 and 63 sessions and an exponentially weighted version (decay 0.94), as `daily_metrics` fields with `live_source`.
   - **Catalog recipe "volatility target":** target, estimator, cap and a rebalance band (`target_weight` re-applies at every decision, so without a band a daily volatility change trades daily).
   - **Catalog recipe "SPY price band × volatility dial"** (candidate under 0118 rule 5): exposure = gate × dial, the rest in a short T-bill ETF. Gate: on after SPY closes above 1.02 × its 200-day average, off after it closes below 0.98 ×. Dial on SPY's annualized 20-day volatility, one step at a time:

     | Level | Exposure | Step down above | Step back up below |
     |---|---|---|---|
     | 1 | 100% | 25.2% | — |
     | 2 | 66% | 33.6% | 18.2% |
     | 3 | 33% | 44.8% | 22.4% |
     | 4 | 0% | — | 30.8% |

   - **Optional 2-year yield factor** for that recipe, not in its default: 0 (cash) when the 2-year yield is more than 0.40 points above its 200-day average, read with a one-day lag. Available once 0118's yield component exists (#1228).
4. **Signals that may lead price become stored market components.** Candidates are added as `mkt` fields in 0118's `market_components_daily`, each with a unit, `live_source` and lag, stored with the date it was known: breadth by universe (fix #1202), `ust2y` and `ust2y_sma200` (#1228), `hy_oas` (FRED ICE BofA; history depth not yet checked), `vix_term` = VIX ÷ VIX3M (VIX3M not stored), momentum factor return and volatility (top minus bottom tenth on 12-month return, skipping the last month), and `spmo_spy_ratio` or a symbol regime. None is used by a strategy until the bench shows it beats the price-only baseline after costs.

## Why

The SPMO overlay (2016–2026, 12.3% a year, Sharpe 0.66, worst drop −26.7%, against 16.6% for holding SPMO) left SPMO on 2026-11-20, near its low, the day after SPY first closed below its 200-day average. SPMO's 21-day volatility had gone from 19% on 2026-05-01 to 36.5% at its 2026-06-22 peak. The limit is not one missing rule: every trend exit lags. With an SPMO trend veto, 13 of 15 exits from 2017 to 2026 cost money; the median exit came 8% under the high and the median re-entry 8% above the low. Finding signals that beat that needs a test that is repeatable and counts what was tried; today's answers came from throwaway scripts with daily closes, no costs and 0% cash that can't be compared with the regime review's engine.

Evidence so far (local scripts, not SigmaRail runs; listed for the bench to reproduce):

- **SPMO, 2017–2026** (no costs, 0% cash): hold 17.5% / 0.83 / −31%; SPY's 200-day as market regime 9.6% / 0.63 / −27%; plus an SPMO 100-day ±2% veto 12.3% / 0.86 / −16%; plus a 15% volatility target 10.1% / 0.86 / −14% (June–December 2026: −24%, −27%, −15%, −9%). A blended market and symbol score made 11.2% / 0.77, worse than the veto. Every price-only exit variant tried landed at 11–14% a year and Sharpe 0.80–0.88.
- **SPY, walk-forward 2003–2026** (refit each January on 1999 to the prior year end, best Sharpe after 5 bp per exposure change from 62 settings: 100/150/200-day averages, 0% or 2% band, 20- or 40-day volatility, dial thresholds scaled 0.8–1.4; decide at the close, earn the next day; cash SHV from 2007, 0% before):

  | Rule | Return a year | Sharpe | Worst drop | 2007–09 | 2020 | 2022 |
  |---|---|---|---|---|---|---|
  | Price band × volatility dial (picked 200-day ±2% × 20-day, scale 1.4, every year) | 8.9% | 0.81 | −19% | −6.9% | −14.9% | −15.9% |
  | Price band alone (200-day ±2% every year) | 8.7% | 0.77 | −23% | −8.2% | −22.0% | −16.4% |
  | Volatility dial alone | 7.6% | 0.76 | −14% | −5.5% | −8.3% | −8.9% |
  | Faber 10-month | 8.7% | 0.73 | −25% | −2.6% | −7.9% | −15.5% |
  | Hold SPY | 11.0% | 0.66 | −55% | −54.8% | −33.4% | −24.1% |

  The dial's edge is small: ahead of the price band on Sharpe in 89% of bootstrap draws, on return in 71%; Sharpe 0.92 in 2003–14 and 0.71 in 2015–26. It sat at 100% on 77% of days, in cash on 21%, and changed exposure about 2.2 times a year. A tighter dial picked with hindsight showed −12% worst drop; refit yearly it is −19%. `^VIX` gates and dials made 4.0–5.7% a year (Sharpe 0.39–0.59), behind the price band in 97% of draws.
- **2-year yield on top** (same walk-forward, buffer 0, 0.25 or 0.40 points, full exit or a step to 75%; 386 settings): 9.2% / 0.99 / −16%, picking the 0.40-point full exit every year. The gain is two years: 2022 (+0.9% against −15.2%) and 2026 (+8.9% against −4.2%); it held cash through 2017 (2.0% against 21.7%) and 2009 (3.1% against 17.6%). Without 2022 and 2026 it made 9.6% against 10.8%. Ahead on Sharpe in 87% of draws, on return in 45%. The step to 75% did not help. The 0.40-point buffer was fitted on this history (regime review part 7c), so this is optimistic.

| Alternative | Why not |
|---|---|
| Hand-write each holding's trend test in rules (today) | No state between decisions, no preview, no attribution; the same band logic copied into every strategy |
| Store a composite score per symbol | Freezes an unproven definition, the reason 0118 stores components |
| One blended market and symbol score | Tested worse than the veto |
| Volatility as an on/off gate | Failed in regime review part 3b; alone it trails the price band out of sample |
| Run every test as a full LEAN backtest | A walk-forward over a range is hundreds of runs; LEAN stays the final check |

## Consequences

- **Build order:** (1) the bench, done when it reproduces regime review part 7b's walk-forward from stored data, with a LEAN parity test on 0118's trend-and-breadth recipe; (2) stored volatility fields and the two volatility recipes, done when the bench and LEAN agree on SPMO and SPY with costs and BIL/SHV; (3) leading components one at a time, each kept only if the bench shows a gain after costs; (4) symbol regimes, after 0118's market fold, which they reuse.
- **Costs to measure before acceptance:** the symbol fold over the Universe (may need limiting to returned symbols for stock strategies); bench runs (seconds per recipe expected, minutes per LEAN parity run); storage as in the Cost line.
- **Depends on 0118.** If 0118 changes, rules 2 and 4 change with it. If 0118 is rejected, rules 2 and 4 need their own market table and fold.
- **Overlap with 0118, to resolve whichever record keeps it:**
  - The 2-year yield: 0118 (part 7d) already makes it an optional `mkt` component, not a default step, and names the ingest (#1228). Rule 3's yield factor adds only the result on top of the SPY dial (above) and should be one line in whichever record keeps the yield.
  - The SPY price band × volatility dial is a rule 5 catalog recipe in 0118's terms, beside its SPY-above-200-day and Faber recipes. 0118's Minervini section says volatility is "not a gate and, so far, not a useful sizing input" for the trend-and-breadth recipe; this record finds a loose dial a small gain on the plain SPY price band. Both can hold, but the catalog should say which base each was tested on.
  - 0118 requires each recipe's result against the SPY-above-200-day baseline after costs; rule 1's bench is the proposed way to produce it.
  - If the owner keeps one regime record, rules 2–4 can move into 0118 and this record keeps rule 1 (the bench) alone.
- **Open:** whether the bench is built ahead of symbol regimes; whether symbol regimes are a `scope` on `regimes` or a separate block; whether market and symbol regimes combine only in Portfolio rules; which leading components follow breadth and the yield; whether the bench also finds the worst 6-month windows itself; how far back FRED serves the ICE high-yield spread.
