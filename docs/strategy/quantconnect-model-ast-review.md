# QuantConnect model review against the SigmaRail Strategy AST

**Status:** implementation planning evidence, 2026-11-27
**Scope:** the 13 lessons listed in the QuantConnect Boot Camp catalog and the two supplied Research papers. Equities are the first implementation target; Forex and Futures lessons define later boundaries.

## How to read this review

The six scores are a snapshot of SigmaRail source contracts and tests, not a claim about investment performance. Each dimension is scored 0 (no usable representation), 1 (a representation exists but the complete supported authoring-to-LEAN path is missing or unverified), or 2 (the exact capability has a tested end-to-end path). An AST-shaped JSON payload alone earns at most 1. “State” includes history, persistent per-symbol state, cross-sectional calculations, and paired-asset state. “Effects” name what the five LEAN slots must do.

The Boot Camp announcement gives the lesson titles and explains that the lessons progressively cover indicators, universes, market behavior, and the Algorithm Framework. Its lesson pages redirect to the logged-in interactive lab; lesson-specific source code/details are not available in the public crawl used for this review. Therefore the lesson title is evidence for the archetype only; implementation details below are identified as the minimum implied by that archetype, not quoted as verified lesson code. The Research posts expose methodological detail, but both are marked draft/pending review. Their reported performance is recorded as the authors’ claim, not independently validated evidence.

## Current AST fit summary

| Model | Universe | Features | Signal | Allocation | Risk/lifecycle | Execution | Total /12 | Main gap |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1. Buy and Hold Equities | 1 | 1 | 1 | 1 | 1 | 1 | **6** | No explicit simple always-enter rule + equal-weight/full-exposure target path proven as an empty-to-backtest flow |
| 2. Buy and Hold Forex | 1 | 1 | 1 | 1 | 1 | 0 | **5** | FX market hours, quote currencies, pip sizing and brokerage semantics |
| 3. Buy and Hold with Trailing Stop | 1 | 1 | 1 | 1 | 1 | 1 | **6** | Trailing state and order/fill parity must be explicit and end-to-end tested |
| 4. Momentum-Based Tactical Allocation | 1 | 1 | 1 | 1 | 1 | 1 | **6** | Time-series momentum/history, rebalance and cash leg are not one generic composed path |
| 5. Opening Range Breakout | 1 | 1 | 1 | 1 | 1 | 0 | **5** | Intraday session window, consolidator/history, stop/target lifecycle, market-on-open boundary |
| 6. Liquid Universe Selection | 1 | 1 | 0 | 0 | 0 | 0 | **2** | Screen-only model is not a trading strategy; no signal or portfolio effects are implied |
| 7. Fading the Gap | 1 | 1 | 1 | 1 | 1 | 0 | **5** | Prior-close/open gap and intraday reversion timing; supported bars/session alignment absent |
| 8. 200-50 EMA Momentum Universe | 1 | 1 | 1 | 1 | 1 | 1 | **6** | EMA warm-up/history and point-in-time candidate set need aligned runtime semantics |
| 9. The Algorithm Framework | 1 | 1 | 1 | 1 | 1 | 1 | **6** | Framework slots exist, but consistent rule/action composition and empty-slot authoring do not |
| 10. Pairs Trading with SMA | 1 | 1 | 1 | 1 | 1 | 0 | **5** | Pair-keyed state, synchronized histories and atomic two-leg order effects |
| 11. Liquid Value Stocks | 1 | 1 | 1 | 1 | 1 | 1 | **6** | Point-in-time fundamentals, factor definitions and delisting/survivorship validation |
| 12. Tiingo Sentiment Analysis on Stocks | 0 | 0 | 1 | 1 | 1 | 1 | **4** | Vendor dataset/license, publication timestamps, stale/missing sentiment and survivorship |
| 13. Buy and Hold Futures | 1 | 1 | 1 | 1 | 1 | 0 | **5** | Continuous-contract mapping, rolls, multipliers, margin and expiry |
| Research: Statistical Outlier Momentum | 1 | 1 | 1 | 1 | 1 | 1 | **6** | Cross-sectional winsorized moments and daily equal-weight rebalance lack shared end-to-end lowering |
| Research: Regime-Switching Pairs | 1 | 1 | 1 | 1 | 1 | 0 | **5** | Trusted pair-formation and hidden-regime estimator blocks plus atomic pair execution |

These scores are deliberately conservative: repository tests for individual expressions, compiler behavior, and runtime actions do not prove a complete model can be authored from an empty Studio/MCP strategy, compiled, run with realistic LEAN data, and reconciled. That is why no row currently scores 2. Here `1` means a related contract or implementation exists, not that the named example is ready to use.

## Five-slot model cards

`U / A / P / R / X` below refer to Universe, Alpha, Portfolio Construction, Risk Management, and Execution. Each candidate tree is illustrative canonical structure, not currently accepted grammar unless explicitly noted.

### Boot Camp 1 — Buy and Hold Equities

- **Inputs/timing:** fixed equity symbol(s); daily bars; enter at the chosen first eligible market event and remain invested.
- **State:** whether already invested; last accepted target; cash/holdings.
- **Candidate:** `Universe: ticker IN [SPY]`; `Alpha: true`; `Portfolio: target_weight = 1 / count(selected)`; no Risk rule; `Execution: market_order(session=next_open)`.
- **Slot effects:** U fixes membership; A emits a long insight; P sizes and retains; R has no policy; X places an order according to the explicit session.
- **AST fit:** ordinary membership and target expressions are composable. Needs an explicit `EmitInsight`/enter effect and an equal-weight sizing expression that handles a single selected symbol. Operational universe bars and engine defaults must not create an entry by themselves.
- **Evidence:** Boot Camp title only; no source code available on its public lesson page.

### Boot Camp 2 — Buy and Hold Forex (boundary)

- **Inputs/timing:** FX pair quote/base currency and market hours; quote precision differs by pair.
- **State:** cash by currency, conversion exposure, open position.
- **Candidate:** same logical rule as equities with quote-aware sizing. U/A/P/R/X semantics can be shared only after instrument-specific quantity and buying-power contracts exist.
- **Gap:** FX sessions, pip/lot sizing, conversion rates, data normalization and brokerage execution. Do not claim equity nodes cover these semantics.
- **Evidence:** lesson title only; public interactive lesson does not expose implementation detail.

### Boot Camp 3 — Buy and Hold with a Trailing Stop

- **Inputs/timing:** daily or intraday price history; initialize high-water mark; trail stop by explicit amount/percentage; trigger exits on a later observation.
- **State:** per-position peak, stop level, fill/partial-fill state.
- **Candidate:** `A: true`; `R: when(close <= peak_since_entry * (1 - trail_pct)) -> exit(1.0)`; X executes that exit.
- **Gap:** high-water mark is stateful; gap-through behavior, stop update ordering, and LEAN fill semantics must be specified. Existing trailing-stop classes do not establish AST+UI+MCP parity for arbitrary conditions.
- **Evidence:** title only.

### Boot Camp 4 — Momentum-Based Tactical Allocation

- **Inputs/timing:** daily adjusted closes for a bounded list of assets; rolling lookback; scheduled rebalance; cash/defensive alternative.
- **State:** return windows, cross-asset ranks, current target weights.
- **Candidate:** `features: total_return(close, lookback)`; `P: rank descending, select top_n, equal_weight`; `R: optional exposure cap`; `X: rebalance at scheduled session`.
- **Gap:** history alignment, ranking and cash leg must be explicit and point-in-time. A general cross-sectional sort is not implemented by row-level expressions.
- **Evidence:** title only.

### Boot Camp 5 — Opening Range Breakout

- **Inputs/timing:** intraday bars bounded by exchange-local open and a configured range duration; entry after range closes.
- **State:** session opening high/low and whether range/entry already occurred.
- **Candidate:** `Alpha: crosses_above(close, opening_range_high)`; optional short-side mirror; `P: size_by_stop_distance`; `R: stop below range`; X sends orders after the range.
- **Gap:** intraday calendars, consolidators, session resets, high/low series, crossover previous/current semantics and order timing. Daily L7 columns cannot silently stand in for this.
- **Evidence:** title only.

### Boot Camp 6 — Liquid Universe Selection

- **Inputs/timing:** daily dollar volume and price; filter/rebalance cadence.
- **State:** candidate set and membership transitions.
- **Candidate:** `Universe: avg_dollar_volume >= threshold AND price >= minimum`; other four slots empty.
- **Gap:** screen is not itself an order-generating strategy. The UI must show that an empty Alpha/Portfolio produces no trades.
- **Evidence:** title only.

### Boot Camp 7 — Fading the Gap

- **Inputs/timing:** previous session close and current session open; entry window after open; intraday price; explicit gap formula.
- **State:** gap direction/size and session entry flag.
- **Candidate:** `gap = open_t / close_t-1 - 1`; predicate on gap threshold; fade direction; exit at close or target.
- **Gap:** prior-session bar alignment, exchange calendar, gap normalization, intraday exits, and order/fill parity.
- **Evidence:** title only.

### Boot Camp 8 — 200-50 EMA Momentum Universe

- **Inputs/timing:** daily price history; EMA(50), EMA(200), likely per-symbol filters and momentum; rebalance cadence.
- **State:** warm-up history and EMA values.
- **Candidate:** `Universe/Alpha: close > EMA(close, 200) AND EMA(close, 50) > EMA(close, 200)` plus an explicitly defined momentum rule.
- **Gap:** typed EMA nodes need warm-up, split/dividend normalization, bar-time alignment, missing data, and SQL/runtime parity decisions. No generic `FuncCall` string escape hatch.
- **Evidence:** title only.

### Boot Camp 9 — The Algorithm Framework

- **Inputs/timing:** data and event streams routed through five QC framework models.
- **State:** universe subscriptions, insight lifecycle, targets, risk state and orders.
- **Candidate:** a tutorial about slot boundaries rather than a single strategy AST. Map each data/result contract into the five slots and make empty behavior explicit.
- **Gap:** this is the integration acceptance model for rule effects, typed contexts, framework adapters and no-hidden-behavior semantics.
- **Evidence:** title only.

### Boot Camp 10 — Pairs Trading with SMA

- **Inputs/timing:** two synchronized equity histories, pair spread and SMA/threshold; signal evaluation cadence.
- **State:** pair identity, spread history, direction and both leg holdings/orders.
- **Candidate:** trusted `pair.spread_sma` feature block; expression predicates over z-score/spread; atomic `enter_pair`/`exit_pair` action with leg weights.
- **Gap:** pair context is not a scalar per-symbol row. Need synchronized data, hedge ratio policy, corporate actions, leg failure/partial fills and reconciliation.
- **Evidence:** title only.

### Boot Camp 11 — Liquid Value Stocks

- **Inputs/timing:** point-in-time fundamentals and prices; liquidity screen; rebalance schedule.
- **State:** factor values and ranks, current constituents.
- **Candidate:** `Universe: liquidity predicate`; `features: valuation ratios`; `Alpha: rank/select`; `P: equal/rank weighting`; `R: exposure/diversification`; X rebalance.
- **Gap:** availability/revision dates, missing/negative fundamentals, sector neutrality, delisted assets and historical point-in-time coverage.
- **Evidence:** title only.

### Boot Camp 12 — Tiingo Sentiment Analysis on Stocks

- **Inputs/timing:** vendor sentiment with event/publication timestamps, entity mapping and price data.
- **State:** last known sentiment per company; freshness and event de-duplication.
- **Candidate:** approved `sentiment_score` data source and freshness predicate; composable Alpha threshold; explicit portfolio target.
- **Gap:** data entitlement, point-in-time timestamps, company/symbol mapping, stale-data behavior and reproducible historical vendor snapshots.
- **Evidence:** title only.

### Boot Camp 13 — Buy and Hold Futures (boundary)

- **Inputs/timing:** futures chain and continuous/back-adjusted series; contract mapping and roll calendar.
- **State:** active contract, expiry, multiplier, margin and roll transaction.
- **Candidate:** logical buy-and-hold rule plus explicit futures contract/roll adapter. Equity quantity semantics do not apply.
- **Gap:** contract selection, rolls, expiry, margin, settlement, session and brokerage order semantics.
- **Evidence:** title only.

### Research — Statistical Outlier Selection for Momentum Stocks

- **Inputs/timing:** US equities; 9×21-session history in the post; 5th/95th percentile winsorization; daily rebalance. First screen average dollar volume, then apply momentum outlier threshold to liquid survivors.
- **Decision/state:** cross-sectional winsorized mean and standard deviation at each date; compare raw candidate values with `mu_w + 2*sigma_w`; selected set may vary in size; equal-weight positions and remove dropped names.
- **Candidate:** trusted bounded blocks `WinsorizedMean(scope=cross_section, p=5)` and `WinsorizedStdDev(...)`; expression `adv_rolling > mu_adv + 2*sd_adv AND momentum_9m > mu_mom + 2*sd_mom`; P equal weights; execution scheduled daily.
- **Required sources/adapters:** point-in-time equities and daily bars with adjusted returns and ADV; cross-section materialization; daily rebalance target adapter.
- **Reported performance:** post claims Sharpe 0.525 versus 0.363 SPY over Sep 2021–Sep 2026. The post is labeled draft/pending review; this review did not independently reproduce results.
- **Evidence:** [Research post](https://www.quantconnect.com/research/21382/statistical-outlier-selection-for-momentum-stocks/p1).

### Research — Regime-Switching Pairs Trading in the S&P 500

- **Inputs/timing:** monthly pair formation from SPY constituents; prior-year 252-session normalized prices; duplicate share-class elimination by index weight; daily pair spread model and orders at next open.
- **Decision/state:** select five lowest-SSD pairs; log-price spread; estimate two-regime Markov-switching Vasicek model and forecast; open when forecast shock exceeds two standard deviations; exit on expected reversion or a regime half-life; unused capital held in BIL.
- **Candidate:** trusted typed blocks `SelectPairsBySSD(window=252,count=5)` and `EstimateRegimeSwitchingVasicek(spread, regimes=2)` produce a typed pair context/forecast. Ordinary expressions compose entry/exit predicates. Portfolio emits linked long/short targets and BIL cash allocation. Pair action submits/reconciles both legs.
- **Required sources/adapters:** point-in-time ETF constituents, adjusted equity bars, BIL, pair-history alignment, multi-asset state, optimizer/model implementation, borrow and atomic-or-compensating LEAN order handling.
- **Reported performance:** post states 5.56% CAGR and beta 0.01 for Nov 2021–Nov 2026. It is draft/pending review and not independently validated. Its return claim is not evidence of AST fit.
- **Evidence:** [Research post](https://www.quantconnect.com/research/21678/regime-switching-pairs-trading-in-the-s-amp-p-500/p1).

## AST pattern decision

Use a **hybrid** contract:

1. **Primitive expressions** for deterministic composition: comparisons, `all`/`any`/`not`, typed arithmetic, explicit history references, null/missing checks, and values produced by registered feature blocks. They are easy to inspect and reuse in Studio/MCP.
2. **Registered typed blocks** only for bounded operations whose state or scope cannot be expressed as ordinary scalar math: rolling indicators with explicit alignment, cross-sectional winsorized statistics/ranks, pair formation, regime estimators, session-range state, and vendor feature ingestion. Each block has a stable ID, Pydantic data schema, host-injected implementation, version, scope, required context, warm-up, missing policy, supported backend list and test fixtures.
3. **Slot effects** remain separate typed nodes. Rules compose `when` expressions with effects such as Universe membership, Alpha insight, Portfolio target, Risk lifecycle action, or Execution order request. Pair actions are atomic/linked effects, not a magic boolean.

Do not add a generic callable/function-name node or store Python import paths in strategy JSON. Do not make expression ASTs universal across Universe SQL and LEAN runtime: share only semantically identical nodes. Record ClickHouse SQL, row evaluator and LEAN support independently.

## New capability estimate for the first equity tranche

| Category | Needed first | Note |
|---|---:|---|
| Expression units / typed feature blocks | 8–12 | history/rolling return, SMA/EMA, cross-sectional rank/moments/winsorization, explicit missing/freshness, pair/spread/forecast blocks. Implement only after alignment/parity contracts are accepted. |
| Composite blocks | 4–6 | outlier threshold, ORB session range, point-in-time value factor, pair formation, regime-switching estimator, multi-leg pair target. Keep each independently typed/versioned. |
| Slot action types | 6–10 | include membership add/remove, insight emit/expire, target/flatten, risk stop/trim/exit, scheduled order and linked pair order. Existing risk/PCM actions cover part of this set. |
| Data-source families | 4–6 | daily equity bars/fundamentals, cross-section snapshots, corporate action aware history, point-in-time constituents, vendor sentiment, intraday sessions. |
| Runtime adapters | 5+ | row/time-series/cross-section/pair contexts, LEAN indicator/session adapter, order/target and pair reconciliation. Exact count depends on the approved first tranche. |

These are planning ranges, not an implementation commitment to support every pattern in one grammar release.

## Reference sources

- [QuantConnect Boot Camp catalog](https://www.quantconnect.com/announcements/15528/get-started-with-quantconnect-s-boot-camp/p0) lists the 13 lessons reviewed here.
- [QuantConnect Learning Center](https://www.quantconnect.com/learning) describes Boot Camp lessons as interactive, step-by-step learning material.
- [Statistical Outlier Selection for Momentum Stocks](https://www.quantconnect.com/research/21382/statistical-outlier-selection-for-momentum-stocks/p1).
- [Regime-Switching Pairs Trading in the S&P 500](https://www.quantconnect.com/research/21678/regime-switching-pairs-trading-in-the-s-amp-p-500/p1).
