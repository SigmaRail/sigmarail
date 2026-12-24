# 0059. Technical facts are recipes unless they need storage, and stored facts go in tables by refresh class

- **Status:** Accepted (2026-12-04, #294); partly deferred by 0064; rule 4's source for stage counts amended by [0138](0138-weekly-market-stage.md)
- **Date:** 2026-12-04
- **Context doc:** [technical-facts.md](../architecture/technical-facts.md) (the fact catalogue); [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) section 4.3. Builds on [0021](0021-source-field-names.md), [0023](0023-breadth-by-universe.md), [0031](0031-ticker-scoped-refresh.md), [0032](0032-refresh-from-action-date.md), [0039](0039-history-functions.md), [0054](0054-slot-authoring-facts.md) rule 5. Issue #285.

## Context

The owner wants strategies and screens to use the chart facts growth traders rely on: volatility contraction, bases and buy points, flat-top pivots, open gaps, the RS line and highest-volume levels. We studied a third-party screener's public code to learn its definitions (#285) and wrote them up clean-room. About forty facts came out of it.

Each fact becomes a data contract. Screens filter on it, strategies read it, and backtests replay it day by day, so it must exist for every ticker and every past session as it was known then. Where a fact lives decides three things that are hard to change later:
- **Cost:** a table adds populate time, storage and a lock refresh. A recipe adds none.
- **Correctness on refresh:** a split restatement, a SPY restatement or a new session must refresh the right rows (0031, 0032).
- **Coupling:** a fact read from another mart moves whenever that mart's refresh does.

The first plan (#286–#293) gave each family its own table, read from `screener_price_tech_daily`. That would have stored facts we can already compute, and mixed cheap and costly refreshes. This record sets the rule once, so the per-fact issues apply it instead of each deciding again.

## Decision

1. **Recipe first.** A technical fact is a method-catalog recipe (0054 rule 5, #274), not a column, when it can be written with 0039's five history nodes over stored `split_adjusted` columns. That means within 504 sessions, without recursion and with the nodes' own functions. Recipes are screenable, because the nodes lower to SQL. A recipe that many strategies use is promoted under section 4.3, with a parity test against the recipe.
2. **A fact is stored only when a recipe can't express it.** That is when it:
   - carries state from session to session (a fold, a seeded average, an on/off state);
   - needs more than 504 sessions or the whole history (all-time extremes, events since listing);
   - reads another ticker's row (a benchmark);
   - reads completed weeks or months;
   - is computed across tickers;
   - or needs a function the nodes lack (a percent rank over more than 504 sessions).

   Very long recipes (dozens of terms) are checked against the SQL-lowering size limit before they are accepted as recipes; one that fails is promoted.
3. **Each stored table has one grain and one refresh class.** It never mixes classes:

   | Class | Refresh (0031, 0032) | Tables |
   |---|---|---|
   | window | recomputes each chunk from a bounded lookback in its sources | `tech_window_daily` |
   | benchmark | window, and declares `"benchmarks"`; every date refreshes when a benchmark is restated | `tech_relative_daily` |
   | fold | full history per ticker, seeded from its previous stored row (0060) | `tech_trend_state_daily`, `tech_levels_daily`, `tech_pivots_daily`, `tech_gaps_daily`, `tech_bases_daily` |
   | cross-section | date grain, keyed by universe (0023) | `broad_market_breadth` |

   One fold family per table, so each fold's memory, chunking and parity test stand alone.
4. **`tech_*` tables read base tables only:**
   - `daily_metrics` (split-adjusted OHLCV and stored averages);
   - `weekly_metrics`, and a new `monthly_metrics` calendar-month roll-up (order 6) that reads the same sources as `weekly_metrics` (`sep`, `sfp`, `daily_price_sequence`) with `split_adjusted` prices;
   - other `tech_*` tables of a lower order.

   They never read `screener_*` marts. Cross-section columns follow 0023's breadth transform and may read `daily_metrics_derived` (`stage_code`; amended by [0138](0138-weekly-market-stage.md): stage counts read `stage_analysis.stage_code`); this record adds `pct_above_sma5d` and the stage counts to 0023's component list. It also admits exchange universes (`nyse`, `nasdaq`, `nysemkt`, and `us_listed` for all three). Their membership is each ticker's exchange on that date in `ticker_classification_daily` (0047), which is the point-in-time membership 0023 rule 1 requires. Transform orders 140–149 are reserved for `tech_*`.
5. **Exposure.** Each `tech_*` table is registered in the Spec catalog and joined on `(ticker, date)`, like the other registered screener tables. Its columns are not copied into `screener_price_tech_daily`.
6. **Names and values.**
   - Facts are measurements: ratios, counts, ages, prices and dates. Thresholds an author would tune stay in author rules.
   - A detector or state machine (power trend, base count, gap zones) has fixed parameters that define it. They are named in the column comments and are part of this record's version, as 0022 fixes its ATR length; changing one needs a record. Authors who want other parameters write a recipe or propose a new fact.
   - **Lists.** A detector that keeps several levels at once (gap zones, pivots, monthly lines) stores the whole list, as parallel array columns capped as the definition caps it, with each level's start, end and state. It also stores scalar columns for the nearest level. Screens read the scalars. Arrays serve charts, the MCP and backtest capture; reading arrays in expressions needs its own record.
   - **Fidelity.** A stored detector follows its source definition exactly (lengths, order of checks, caps, merge rules). The only changes are the ones point-in-time correctness forces (0060 rule 5), and each is named in technical-facts.md.
   - A fixed length is part of the name (`rmv_15`). Existing names are reused (0021).
   - The price basis is `split_adjusted`.
7. **Market facts are per-ticker facts.** A fact computed on SPY or QQQ (cycle count, trend quadrant, signal checklist) is the same per-ticker fact read on the benchmark's row. There is no separate market table. Reading a benchmark's row from a strategy's `mkt` namespace needs its own record (0033's last consequence).

## Why

The reference algorithms we studied (#285) split cleanly. About half are a few lag and window terms over columns we already store; storing them would add tables, populate time and lock refreshes for nothing that 0039 can't already screen. The rest can't be recipes: they need folds, all of history, benchmarks or periods. Mixing refresh classes in one table forces the costliest refresh on every column. Reading marts creates mart-to-mart order dependencies, and reading base tables avoids them. One table per fold family bounds memory, which matters because the one fold written so far, `screener_vcp_pivot_daily`, is on hold for memory and reads a mart.

Rejected:
- **One `screener_*` table per family, read from `screener_price_tech_daily`** (the first plan in #286–#293): it stores recipes, couples facts to the mart's refresh, and mixes window and fold classes.
- **A separate market-level table:** it would duplicate per-ticker logic for two tickers.

## Consequences

- Issues #286–#293 are restated by the per-fact issues listed in technical-facts.md, and are closed when those are filed.
- The catalogue lists every fact with its class, table, columns and issue. A new fact is added there first.
- Registering a table touches the schema `.sql` and `.entities.yaml`, `FIELD_DOMAINS` in `build.py`, `universe_v1_column_registry.py` and `module-manifest.json`, all under `SOURCES`. Catalog registration is serialised: one builder per cycle (cycle skill), with a lock refresh each time.
