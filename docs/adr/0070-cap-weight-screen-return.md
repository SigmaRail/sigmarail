# 0070. Each stored screen also has a cap-weight return, beside its equal-weight return

- **Status:** Proposed
- **Date:** 2026-12-07
- **Context doc:** [contracts.md](../architecture/contracts.md), ClickHouse tables; [data-sources.md, DAILY](../architecture/data-sources.md#daily-valuation). Adds components to [0052](0052-screen-metrics-rollup.md) rule 1, as its Consequences require. Builds on 0003, 0042, 0051 and 0053. Issue #427.
- **Need:** owner request 2026-12-07, recorded on #427: a screen's basket is shown as both an equal-weight and a cap-weight index, drawn together on Screens and on a strategy's Universe tab. Its reader is #428. On the M3 path because the MVP strategy's Universe is a stored screen (#267), and M3 monitors it in Studio (#33).
- **Cost:** two columns on `screen_metrics_daily`, filled by the scan that already computes `ew_return`; one backfill of the registered masks through the Operator (#121). No new table, transform or Spec field.

## Decision

1. **Components.** `screen_metrics_daily` gains, from 0052 rule 1's scan of the same rows:

   | Component | Definition |
   |---|---|
   | `cw_return` | Σ wᵢ · (`closeadj`(D) ÷ `closeadj`(prior) − 1) over the prior session's members with a known `closeadj` on both sessions and a known `marketcap` on the prior session; wᵢ is the member's prior-session `marketcap` over the sum of those members' `marketcap`. Unknown if no member qualifies (0003) |
   | `cw_uncapped` | the prior session's members that the sum leaves out, for a missing price or `marketcap` (counted, as 0042) |

2. **Basis.** `marketcap` is the screener row's value as Sharadar DAILY reports it: nominal USD millions, basic shares × price × `sharefactor`. No float adjustment, share-class merging or per-name ceiling. A ceiling or other weighting is a portfolio choice, made in author rules (principle 3). Funds, warrants, units and preferreds have no `marketcap`, so they always count in `cw_uncapped`, and an all-fund screen's `cw_return` is unknown on every session.
3. **Labels.** Wherever it is shown, the UI says "cap-weight by prior-session market cap, held from the prior session; frictionless", as 0052 rule 3. The basket chart (#428) shows `cw_uncapped` with the line, as it shows `ew_unpriced`.
4. **Index level.** The cap-weight index is the running product of `1 + cw_return` (0052 rule 4), rebased at the first session in the range where it is known. An unknown session leaves the line unknown there; it is not taken as zero.
5. **Refresh.** As 0052 rule 6. `marketcap` lags SEP by about two sessions, so the newest sessions may have `cw_return` unknown and `cw_uncapped` high; when the screener rewrites those rows with `marketcap`, 0051 rule 6 rebuilds the rollup from that date. The first backfill writes production and goes through the Operator (#121).
6. **Rules.** Nothing reads these in rules. [0055](0055-screen-metric-facts.md) stays deferred (0064); whether its `scr` facts include the `cw_` components is decided when it resumes.

## Why

An equal-weight basket answers "does the selection work on the average name"; a cap-weight one answers "does it work where the money is". The gap between them shows whether a screen's edge comes from small names. Both come from the same rows in one pass, so storing the second costs two columns, and the chart stays one range read (0052). Computing it live for each chart was rejected: it is the per-session scan 0052 stored to avoid, and #428 forbids a live whole-market fallback. A concentration column (largest weight) was left out: no reader asks for it. Pure source `marketcap` keeps the index a fact; any capped or float-adjusted weighting is the author's choice.

## Consequences

- Before 1998-12-01 `marketcap` is NULL, so `cw_return` is unknown and its line starts later than `ew_return`'s. In 2025, 0.5% of common-stock member rows and 4.4% of ADR rows of the registered screens lacked `marketcap` (production read, 2026-12-07).
- Share classes are not merged: each member row is weighted by its own `marketcap` as the source reports it.
- Further weightings or columns (for example float or capped) each need their own record.
