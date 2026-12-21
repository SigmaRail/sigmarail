# 0118. Market regime: a re-entry gate read from stored trend, breadth and volatility facts

- **Status:** Proposed
- **Date:** 2026-12-14
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) §4.8 (recipes, not hidden generators) and the slot table (line 321). Builds on [0033](0033-market-regime-and-drawdown-pause.md) (`mkt`) and [0095](0095-allocation-limits-read-market.md) (limits read `mkt`; accepted, not built, #773). Would deprecate 0033's weighted `regime` block for new documents. Evidence: the regime review, `regime-review/part1`..`part9` in the research project files, summarised in the appendix.
- **Need:** owner, research channel, 2026-12-13: "we need to design the canonical regime so that it can be usable in Sigma Rail, right now we have parts of it, scattered all over the place". Owner, 2026-12-14: "while I would really like to have a model that outperforms the spy on return, I would also accept a model that performs the same with significantly lower drawdown by getting us less exposure before stage 2 pullbacks. Minervini and other Swing traders use exit trategies and exit on profit rules to minimize their exposure before these events. Our goal is to have regimmodel alert us to them before so we can reduce our exposure during them simply be not returning to the market after take profit". Owner, same day: "We are looking for the correct regime model, not just tacking on more paragraphs to an existing ADR".
- **Cost:** two Float64 columns on `market_context_daily` (`spy_rv20d`, `spy_rv252d`, about 7,000 rows), computed in the existing populate from SPY closes; no new table. Trace fields for the gate's inputs per decision. A Check widening so limits and rules may read document `defs` built from `mkt` and `param`. One catalog recipe with its parity test.

## Review, 2026-12-20

The review recommends revising this record and keeping it: it is the one regime record worth keeping. Rules 1 to 5 stand. Rule 6 (moving saved documents and removing tables and columns) is taken out of this record, because it removes contract surfaces; it becomes a separate later record. Open owner question: may the migration and removals wait for their own record, after this one is accepted and built?

Every figure in this record was computed on `broad_market_breadth` as it stood on 2026-12-14. Accepted 0130 and 0135 rebuild that table, so **every figure here is to be rerun on the rebuilt table** and none is evidence for acceptance until then.

**Conditions of acceptance:**

1. The Evidence figures are rerun on the rebuilt `broad_market_breadth`, and the record is corrected where they move.
2. The real strategy backtest in Open items is run and reported under the success test. Its blocker, the backtest worker's memory fix ([#1234](https://github.com/SigmaRail/sigmarail/issues/1234)), is closed.
3. The scripts and outputs behind the figures are committed under `docs/research/`. Today they are in the research project files, outside the repository, so nobody else can rerun them.

The recipe also cannot run until 0095 is built (accepted, not built, #773).

## Purpose and success test

The regime is **drawdown control by gating re-entry**. A strategy exits by its own rules (take-profit, stop, trailing exit). The regime decides only whether the strategy may open or add to positions afterwards. It is not an early warning: the review found no tested signal that lowers exposure before stage 2 pullbacks start (Evidence 3).

A recipe passes when, after 10 bp per unit change in exposure and with cash earning a T-bill ETF, it either beats SPY's return or makes about the same return as the strategy it gates with a much lower maximum drawdown. Every test report gives, for 2003-01-02 to the latest full date and for 1999-06..2002-12 separately:

- return a year, maximum drawdown, Calmar, average exposure and switches a year, for the gated strategy, the same strategy ungated, and SPY;
- exposure on the day each of the 13 SPY pullbacks of 8% or more in 2003–2026 began (the Part 9 list), so a claim of "less exposure before pullbacks" is checked, not assumed.

## Decision

1. **Canonical facts are stored; decisions are not.** The regime's inputs are point-in-time facts in `market_context_daily`, read as `mkt` fields (0033), each with a unit and `live_source` (0098):
   - `spy_close`, `spy_sma200d` (exist);
   - `pct_above_sma200d`, the share of US common stocks above their 200-day average from `broad_market_breadth` (exists; the review's breadth series);
   - `spy_rv20d`, `spy_rv252d`, new: the standard deviation of SPY's daily log returns over 20 and 252 sessions, annualized (×√252). The ratio the gate reads doesn't change with annualizing.

   No score, tier, allocation or on/off column is a decision input. `composite_score_*`, `weekly_allocation_*`, `allocation_*`, `allocation_reason`, `clamp_risk_off`, `bear_*`, `is_bear_market_*` and `market_regime_signal` stay readable for display. This record removes none of them (rule 6).
2. **The decision is a recipe in each strategy's document.** The method catalog offers one recipe, "trend and breadth with a calm-volatility re-entry gate", inserted as plain `defs` the author can read and change:
   - `market_on` = `mkt.spy_close > mkt.spy_sma200d` and `mkt.pct_above_sma200d >= 0.50`
   - `vol_calm` = `mkt.spy_rv20d / mkt.spy_rv252d <= 1.20`
   - `entry_allowed` = `market_on` and `vol_calm`

   Read daily at the close, no hysteresis, no weights. 1.20 is the threshold the walk-forward test chose in 18 of 24 years (Evidence 2); 1.25 scored better in-sample and is not the default. The daily two-condition base is used, not Part 7's weekly four-vote set, because it has no fitted vote counts and gated the swing proxy better (9.9% / −23.8% against 9.0% / −29.6% at a 10% take-profit); the four-vote set did better as a SPY overlay and is a catalog candidate (rule 5).
3. **Where the recipe is read.**
   - **Portfolio construction (exposure):** `max_exposure` = `if(entry_allowed, param.max_exposure, 0)`. Under 0095 rule 5 a limit below current holdings doesn't trim them, so this blocks new buys and adds and leaves exits to the strategy. This is the use the success test measures.
   - **Risk (forced exit), optional and not the default:** an index or ETF allocation strategy that also wants to leave the market writes a Risk rule, `exit_fraction 1` when not `market_on`. A swing or breakout strategy does not: its exits stay its own.
   - **Alpha** may read `entry_allowed` in entry rules for a strategy that sets no limit.

   0033's `pause_entries` is not used for this: it runs per open position and counts calendar days, so it can't hold a market gate while nothing is held. Check adds to 0095 rule 1: a limit may read a `def` whose inputs are all in that rule's list. The list is literals, `param`, `mkt` and `regime`, and `scr` once accepted 0122's phase 2 is built (0122 section 6 extends 0095 rule 1 with `scr`, and its example already reads `def.positions_level` in a limit). So this record and 0122 make one widening, stated once: a `def` is allowed in a limit exactly when everything it reads is allowed there. This recipe's `defs` read only `mkt`, `param` and literals. Nothing in 0095 or 0122 is removed or redefined.
4. **Every decision records the gate.** The run's trace stores, per decision, `market_on`, `vol_calm`, `entry_allowed`, and each input with its value and whether its condition held (`spy_close`, `spy_sma200d`, `pct_above_sma200d`, the volatility ratio, the threshold). Backtest attribution, Studio's market lane and SigmaRail MCP read this record for a run, not a recomputation, which also removes attribution's same-week lookahead (#1048). For the market with no run, Studio and MCP evaluate the catalog recipe over the stored facts with the same lowering.
5. **No platform default regime.** A strategy with no recipe has no gate. The catalog entry carries its result under the success test and names the base and the asset it was tested on, because results differ with both (Evidence 4). The Part 7b recipe, refit each January, is listed as an option for ETF strategies that go fully in or out, not as the default (Evidence 7). Other recipes enter the catalog only by passing the same test: the weekly four-vote trend and breadth set (Evidence 1, V4), Faber's 10-month average, the 2-year yield once its feed lands (#1228).
6. **Migration and removal are not decided here** (moved out by the review of 2026-12-20). The first draft moved the saved documents that use 0033's `regime` block (at least nine, three with signed copies) to the recipe, then removed `regime_signals_canonical`'s `s_*` columns and per-ticker broadcast, the stored allocation and score columns listed in rule 1, and the three `regime_gate.py` copies. Each of those removes a contract surface, so each needs the owner's yes (0066) and belongs in a separate later record, written after this one is accepted and built. Until then saved documents keep their block and every stored column stays.

## Why

The review tested two stored composites, a four-pillar scorecard, a volatility dial, distribution days, `^VIX`, the 2-year yield and Minervini's allocation steps. Three findings set this design:

- **Two independent signals, not four.** Trend and breadth correlate 0.85 (0.96–0.99 in bear markets); when the volatility state is off, trend is off 91% of the time. The effective number of independent pillars is about 2.25: one price signal (trend, breadth and much of volatility) and rates (Part 8b). An equal-vote scorecard counts the price signal three times.
- **The gain comes from staying out, not from warning early.** Every gate was open on all 13 pullback highs of 2003–2026, and volatility was high in the 20 sessions before only 2 of them. Drawdown falls because the gate keeps a strategy from buying back in during declines and bear markets (2008, 2022). That is the owner's stated mechanism, "simply be not returning to the market after take profit", so the gate sits on entries, not exits.
- **Store facts, declare decisions.** Two stored composites gave strategies and Studio two definitions with no shared test, and both carried input defects (appendix). A recipe in the document keeps its thresholds visible (principles 1–3), the same definition from backtest to live (6) and its formulas in SQL (7).

## Evidence

**To be rerun on the rebuilt table.** Every figure below, and every figure quoted from it in the Decision, Why, Rejected options, Open items and the appendix, read `broad_market_breadth` before the 0130 and 0135 rebuild. Each stands as the first run's result until the rerun (condition 1).

Engine for every row: signal known at close t, exposure earns close t to t+1, 10 bp per unit change in exposure, cash earns BIL from 2007-05-30 and 0 before, SPY adjusted closes, `broad_market_breadth.pct_above_sma200d`. Window 2003-01-02..2026-12-10 unless stated. Figures are return a year / maximum drawdown / Calmar. Scripts and outputs: `regime-review/part9` in the research project files, not yet in the repository (condition 3).

1. **SPY in or out of the market (Part 9, check 3).** SPY 11.0% / −55.2% / 0.20. Trend and breadth daily (D) 6.9% / −21.5% / 0.32, 7.4 switches a year. D, out while volatility is high, 7.6% / −13.8% / 0.55. D with volatility blocking re-entry only 7.8% / −15.3% / 0.51. The same rule weekly 6.9% / −18.8% / 0.37. Part 7's weekly four-vote set (V4) 8.6% / −18.9% / 0.45; V4 with the volatility block 9.3% / −13.8% / 0.67; V4 was chosen on the full sample. The 9.8% often quoted for "trend and breadth" is Part 7b's walk-forward recipe, which changes its set each year (9.5% / −19.3% / 0.49 to 2026 on this engine; Evidence 7); the two-condition rule makes 6.9%. Nothing tested beats SPY's return.
2. **Threshold (checks 2 and 4).** Walk-forward (expanding from 1999-06, best Calmar on 1.10–1.50, applied to the next year) chose 1.20 in 18 of 24 years; out of sample, D with the block made 7.1% / −15.1% / 0.47 against fixed 1.25 at 0.55. In a 162-setting grid the block beat D's Calmar in 87–94% of settings, so "some volatility block helps" is a plateau, while 20/252 at 1.25 is a local peak. With breadth known one day later, D-with-block drawdown goes from −13.8% to −17.6%.
3. **Swing-trader proxy (check 7, rerun at 1.20).** Buy SPY at the close, exit at a take-profit or a 7% stop (assumed, not the breakout strategy's stop), re-enter only while the gate allows; the gate never forces an exit.

   | Take-profit | No gate | Gated by `entry_allowed` (1.20) |
   |---|---|---|
   | 8% | 9.9% / −52.8% / 0.19 | 9.0% / −22.9% / 0.39 |
   | 10% | 8.7% / −53.2% / 0.16 | 9.9% / −23.9% / 0.41 |
   | 15% | 9.8% / −51.3% / 0.19 | 8.4% / −22.9% / 0.37 |

   Drawdown halves at −1.4 to +1.2 points of return. 1.20, the yearly walk-forward choice and 1.25 give the same result to one decimal. Exposure at the 13 pullback highs is 11–12 of 13 gated and 11–13 ungated: the gate does not lower exposure before pullbacks.
4. **Other periods and assets (checks 2, 5 and 6).** 1999-06..2002-12: SPY −9.1% / −47.5%; D −6.6% / −28.2%; D with the block −5.4% / −25.0%; volatility alone −16.7% / −56.3%. The block raises Calmar in 3 of 4 subperiods and in 84–88% of 63-day block bootstrap draws against its base; against SPY, return is lower in 77–89% of draws and Calmar higher in 76–90%. On QQQ and IWM the block's effect depends on whose signals are read. Traded on SPY's trend, breadth and volatility, as this recipe is written, the re-entry block helped both: QQQ D 9.8% / −28.0% against 10.8% / −26.1% with it; IWM D 5.7% / −33.5% against 7.3% / −30.4% (Part 9b). With each ETF's own trend and volatility it hurt: QQQ 9.7% / −19.9% against 9.0% / −22.7%; IWM 5.4% / −28.2% against 3.7% / −32.9% (Part 9, check 6).
5. **Signals that fail as gates (Part 8d, 17 pullbacks 1999–2026).** `^VIX` above 20 turns on half a week after the top on median, with 1.2 false alarms a year; out while above 20 made 5.2% / −18.4% at 13.9 switches a year. Eight or more distribution days in 25 sessions: 2.3 false alarms a year, precision 0.18, out while on 8.1% / −44.7%. The 2-year yield above its average is on 53% of days and 63% of stage 2 days; out while on 7.7% / −53.7%.
6. **Audit (Part 9, check 1).** A separate code review found no lookahead in any input (36 truncation dates). Breadth survivorship is not verified (Open items).
7. **The Part 7b recipe (Part 9b, `results-recipe7b.md`).** Refit each January on the Minervini labels before that year (walk-forward extended to 2026; the 2026 refit kept 2023's set: close above its 200-day, 100-day and 40-week averages, breadth above 50%, 5-week median). As an in/out SPY overlay it made 9.5% / −19.3% / 0.49 with about one switch a year; the volatility block adds nothing (9.6% / −19.3%), because the recipe already holds a volatility component in 15 of 24 years. Against D its return is higher in 96% of paired bootstrap draws, but against D with the block its Calmar is higher in only 63%, and most of its lead is 2003–2007 (10.8% against 4.0%); in 2008–2012 it made 3.2% / −19.3% against 5.8% / −15.3%, and in 2026 to December 10 −1.4% against +3.2%. On SPY's signals it led on QQQ (12.2% / −23.9%) and IWM (8.9% / −31.8%). As a re-entry gate in the swing proxy it did no better than `entry_allowed`: 7.7% / −22.4%, 7.9% / −29.2% and 8.8% / −24.1% at 8%, 10% and 15% take-profits. 1999–2002 cannot be tested out of sample, because the first refit needs those years. Overfitting evidence from a separate code audit (no lookahead found): each refit picks 1 of 31,878 candidates (10,626 four-component sets × 3 smoothing lengths); the winner beats the runner-up by a median of about 0.001 on an objective near 0.9, and the rank 1–10 picks give 8.1–10.5% a year and −19.5% to −26.7% drawdown; the set changed in 11 of 22 year-to-year refits; about 15 settings on top (the 24-candidate pool, hysteresis, levels, smoothing grid, the 2019+ weighting, weekly reading) were chosen with the full 1999–2026 sample in view, which the walk-forward does not remove; and the labels come from charts published in 2026 that exist in two differing versions, so they may carry the maker's hindsight. `entry_allowed` fits nothing at decision time.

## Rejected options

- **Equal-vote four-pillar scorecard (trend, volatility, breadth, rates):** the first three are one signal (Why), so equal votes overweight price; rates flip sign across bear markets (−0.82 with trend in 2020, +0.58 in 2022).
- **Hidden Markov or Gaussian mixture regimes:** not tested in this review. Their states are labels fitted to the sample, refitting moves them, and the thresholds that make a state are not in the document, which principles 1–3 require. They return only by passing rule 5's test with a stated, document-held definition.
- **Minervini's 75 and 50 steps:** no tested component separates 100 from 75 except the 2-year yield before 1999; as a return rule the 75% step made 9.3% against 9.8% all-in or out (Part 7d), and the walk-forward with steps 8.6% (Part 7b). Volatility sizing also failed out of sample (Part 7b).
- **The Part 7b recipe as the default in/out layer:** more return as a SPY overlay, but no better as a re-entry gate, and it rests on a near-tie pick among about 32,000 candidates and about 15 full-sample settings (Evidence 7). It stays a catalog option for ETF strategies that go fully in or out.
- **`^VIX` level and distribution days as gates:** Evidence 5.
- **Volatility as an exit or an early warning:** it does not lead pullbacks (Evidence 3); as an exit alone it made 12.5% / −41.8% on 2003–2026 (Part 8d) but −16.7% / −56.3% on 1999–2002.
- **The 2-year yield in the default recipe:** optional until its daily feed lands (#1228) and a return test after costs shows it pays on the base it would join; on trend and breadth a full exit on the yield cost about two points a year (Part 7d).
- **One stored composite score, or extending 0033's weighted block:** keeps a definition outside the document and the non-negative-weight workaround; two such stores already disagree.
- **A new `market_components_daily` table and a folded `regimes` block (this ADR's earlier draft):** the validated recipe has no state to fold and its facts fit `market_context_daily`; both return as their own record if a recipe with hysteresis passes the test.

## Consequences

- **Data:** populate `spy_rv20d` and `spy_rv252d` in `market_context_daily`, with a lookahead test. Separate defects stay open whatever is decided: #1048 (attribution lookahead), #1201–#1205, #467 (`*_sma5` truncation), #1235.
- **Spec and runtime:** Check allows `defs` over `mkt` and `param` in limits and rules; the trace records rule 4's fields; generated documents and one example.
- **Studio and MCP:** the market lane and the regime tools read rule 4's record or the catalog recipe; the entry gate tool reports `entry_allowed` and its inputs.
- **Not changed:** each strategy's exits; saved documents and the stored score and allocation columns (rule 6).

## Open items

- **The real backtest (condition 2 of acceptance):** the breakout strategy gated by `entry_allowed`, 2003–2025 in 5-year windows, against no gate and SPY above 200 days alone. The backtest worker's memory fix (#1234) is closed, so nothing blocks the run. Evidence 3 used SPY with a fixed stop, not the strategy.
- **Breadth survivorship:** `broad_market_constituents` fails on every query, so whether breadth counts stocks that later delisted is unverified; delisted banks do have price rows (LEHMQ, WAMUQ, WB1 on 2007-06-29).
- **Threshold and cadence:** 1.20 (walk-forward) or 1.25 (in-sample peak); daily without hysteresis (7.4 switches a year) or weekly. The swing result doesn't depend on the choice; the SPY overlay does.
- **Weekly 2-of-3 reading:** the two-condition rule read weekly and treated as on when it was on in at least 2 of the last 3 weeks made 8.9% / −17.3% / 0.51 as a SPY overlay (2.1 switches a year) and the best swing-gate results so far (9.8% / −17.5% at a 10% take-profit with the volatility block). It is fragile: the 3-of-5-week version fell to −26.7% drawdown, and it is one pick out of three lengths tried. Needs an out-of-sample choice of length before it is considered.
- **Adjusted or official close:** the tests used SPY adjusted closes; `market_context_daily.spy_close` is the official close. Parity check before acceptance.
- **Breadth timing:** breadth at a close needs every stock's close; live decisions may need breadth lagged one session (Evidence 2).

## Appendix: evidence trail

Each part's scripts, data and results are in `regime-review/partN` in the research project files. They are committed under `docs/research/` before acceptance (condition 3). The figures below are the first run's and are rerun with the Evidence (condition 1).

- **Parts 1–2, the two stores.** Strategies read `regime_signals_canonical` (A); Studio's market view, the screener, the entry gate, readiness and the regime MCP tools read `market_regime_signals*` and `market_context_daily` (B). Defects found: attribution reads the same week's `market_regime_signals` row (label wrong in 224 of 1,509 weeks, #1048); breadth `*_sma5` truncated at populate-chunk starts (115 rows, #467); A's breadth stale from 2022-06-30 and a 1970-default join; `rv_z_252` short preload; `sma40w_slope_pct` NULL in 100 weeks; `^VIX` missing on 2026-11-27; B's "3-of-3" daily demote fires on the second day; a latent SQL injection in the market-context view.
- **Part 3, exposure-only on SPY 2008–2025 at 5 bp.** SPY above 200 days 7.9% (Sharpe 0.73); A as the swing strategies use it 5.9% (0.65); B weekly 6.5% (0.65); B daily 3.9% (0.56); Faber 9.1% (0.77). Neither store beats the 200-day rule after costs. Part 3b: volatility is a sizing input, not an on/off signal.
- **Parts 4–5.** Attribution lookahead, the B demote bug and conflicts for the owner: 0106 rule 4 keeps `is_bull_market` on screener rows from B's weekly allocation; whether B survives as a catalog recipe (it trails the 200-day rule by 1.4–4.1 points a year); whether a meaning-preserving migration keeps a Risk sign-off (0036).
- **Parts 6–7b, Minervini's SPY Allocation Model (NDR-built).** Labels read off the owner's charts: 85 changes 1982–2026, levels 100/75/50/0, about ±1 month. Best weekly set of four: SPY above its 200-day average, 50-day above 200-day, SPY above its 40-week average, breadth above 50%; exit at one vote or fewer, re-enter at three. 98.3% invested-or-cash agreement on scored days, all 10 testable cash periods within −12..+19 sessions, breadth in 49 of the top 50 sets; exact-level agreement 81.5%, so it does not explain the steps. Fitted on one half it ranks 339th and 159th on the other. Walk-forward 2003–2025 all-in or out on Part 3's engine: 9.8% (Sharpe 0.85, −19.5%); with steps 8.6% (0.80); Faber 9.4% (0.80, −25.7%).
- **Parts 7c–7d, 2-year yield (FRED DGS2).** At or below its 200-session average it explains the 100-to-75 steps before 1999 (balanced 0.88 against 0.66 for time-shifted rules) and lifts exact-level agreement to 88.2% from 83.2% after 1999, but as a return rule it cut return on trend and breadth (75% step 9.3% against 9.8%; full exit 7.7%) and helped the price band × volatility dial mainly through 2022 and 2026. SigmaRail stores no yields; #1228 adds the feed.
- **SPY price band × volatility dial (momentum ETF work, local scripts).** Gate on SPY ±2% around its 200-day average times a 20-day volatility dial (100/66/33/0%): walk-forward 8.9% / Sharpe 0.81 / −19% against the band alone 8.7% / 0.77 / −23%. Kept as evidence that volatility helps a weaker price base; replaced by Part 9's simpler re-entry block on one engine.
- **Part 8, pillars and pullbacks.** 8b: about 2.25 independent axes; breadth leads trend by 1–23 sessions at 5 of 6 major drops. 8d: volatility is high on 12.8% of stage 2 days, during which SPY returned −5.2% a year against +12.4% otherwise; Evidence 5. Its "volatility leads by about 4 weeks" counted turn-ons up to 63 sessions before a high and overstates the warning (Part 9).
- **Part 9, validation of the two-part model.** Evidence 1–4 and 6; the threshold-1.20 rerun of check 7 is `part9/out/check7b_swing_thr120.json`.
- **Part 9b, the Part 7b recipe through the same checks.** Evidence 7; `part9/results-recipe7b.md`, scripts in `part9/recipe7b/`, audit in `part9/audit7b/`.
- **Candidate inputs, unused until a recipe that reads them passes rule 5:** breadth by universe (0023, after #1202), `ust2y` and its 200-session average (#1228), the high-yield spread, `^VIX` ÷ VIX3M (VIX3M not stored), a momentum factor's return and volatility.
