# 0122. Trade components: first-hit times stored per stock-day, read by strategies only as fixed-horizon component rates of a declared screen

- **Status:** Accepted (2026-12-16, #1243), by the owner
- **Date:** 2026-12-15
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) §4.2 (namespaces), §4.3 (point-in-time metrics) and §4.8 (recipes). Resumes [0055](0055-screen-metric-facts.md) (declared `screens` and the `scr` namespace, deferred by [0064](0064-defer-unneeded-scope.md)) and adds a component family to its rule 2; extends [0095](0095-allocation-limits-read-market.md) rule 1 with `scr`. Applies [0060](0060-folds-and-confirmed-facts.md) rule 5 (facts are dated when they are known), [0096](0096-decide-and-trade-at-the-close.md) (the data date), [0120](0120-module-datasets-and-fred-daily-rates.md) rules 1 and 5 (module datasets; refusing `as_of_date` on data known after its date), [0051](0051-stored-screen-membership.md) rule 4 (range lowering of a mask) and [0014](0014-run-input-capture.md) (run inputs). Sits beside [0091](0091-account-risk-and-results-facts.md) (the strategy's real closed trades), the draft [0118](0118-one-market-regime-from-stored-components.md) (#1200: market regime as a re-entry gate) and the draft 0123 (#1157: Alpha and Portfolio rule results over time, where these fields are drawn).
- **Need:** owner, research channel, 2026-12-15: "use the screen and rules from the bottom up to filter and make choices about the individual investments instead of having the regime make them"; "Couldn't we make some metric that is populated for all stocks that grades how a past hypothetical trade would have been stopped out based on a set of rules?"; "break the components of the trade, the entries, the exits down into individual metrics … store those individual components and bring them together in the query"; on the first draft, which scored closed trades: "We want to be measuring the component decisions that we would make that caused us to go into a trade or exit a trade, not the actual trade itself". On how strategies read them: "this folds cleanly into using them in those rules there to manage the backtest conditions", then, on reusing 0055's screens: "Yes, write it". Not a #33 milestone gap; this is the owner's need that resumes 0055 (0064 rule 1). Accepted by the owner on 2026-12-16 ("yes and yes"), with the table limited to domestic common stock and ETFs.
- **Cost:** phase 1, one module table `fwd_trade_paths_daily`: one row per ticker per session for domestic common stock and ETFs, about 49.4 million rows today (38.8 million common stock of any share class and 10.6 million ETF rows in `daily_prices` from 1997-12-31, delisted included, of 63.6 million for every ticker; counted 2026-12-16), 52 `Nullable(UInt8)` first-hit columns and 4 bookkeeping columns. Roughly 6 GB uncompressed; the compressed size is measured on one year before the full build (#1245). A full build per ticker batch (0060 rule 4) and a nightly refresh of about 0.8 million rows (each ticker's last 60 sessions). Phase 2, only if phase 1's tests pass: 0055 built (its `screens` block, `scr` namespace and capture, with `members`, `entries` and `exits` first, as 0064 lists), an `outcomes` block in the Spec, one SQL lowering for outcome components inside 0055's capture, `scr` in allocation limits, and their tests.

## Decision

### 1. What is stored: first-hit times per stock-day

`fwd_trade_paths_daily` holds, for each ticker and session *t*, **how many of the ticker's sessions after *t* pass before a price level is first reached**, measured from the **next session's open** (the entry reference). Session 1 is *t*+1 itself, so a level touched on the entry day reads 1. Nothing price-valued is stored: every column is a count of sessions, so a split, which rescales the whole adjusted series, changes no row.

| Group | Columns | Reached in session *t*+*j* when | Levels |
|---|---|---|---|
| Down, percent | `down_pct_<k>` | low ≤ open(*t*+1) × (1 − *k*%) | *k* = 2 … 15, step 1 (14) |
| Down, ATR | `down_atr_<m>` | low ≤ open(*t*+1) − *m* × `atr_14`(*t*) | *m* = 0.5 … 4.0, step 0.25 (15) |
| Up, percent | `up_pct_<k>` | high ≥ open(*t*+1) × (1 + *k*%) | *k* = 5 … 40, step 5 (8) |
| Up, ATR | `up_atr_<m>` | high ≥ open(*t*+1) + *m* × `atr_14`(*t*) | *m* = 0.5 … 6.0, step 0.5 (12) |
| Close below | `close_below_sma10d`, `close_below_ema21d`, `close_below_sma50d` | close(*t*+*j*) < that average on *t*+*j* | 3 |

Bookkeeping columns: `date`, `ticker`, `session_no` (the ticker's own session ordinal, for self-joins), `observed` (sessions seen after *t*, capped at the horizon H = 60) and `path_end` (`horizon`: 60 sessions seen; `delisted`: the ticker's prices stop first; `open`: the latest load is reached first).

- A NULL means "not reached in the sessions observed". With `path_end = horizon` it is "not within 60 sessions"; with `open` it is not yet known.
- Rows: tickers whose category is domestic common stock (any share class) or ETF, delisted included. ADRs, closed-end funds, ETNs, preferred stock, warrants and tickers with no category are not stored.
- Inputs are the split-adjusted OHLC in `daily_prices` and `atr_14`, `sma10d`, `ema21d`, `sma50d` in `screener_price_tech_daily`. Dividends are not added.
- Sessions are the ticker's own, as `lag` counts them (0039). A halted ticker's calendar gap is not a session.
- The level grids are this record's, not hidden defaults. A component (rule 2) may use only a stored level, and Validate refuses any other value. Adding a level is a change to this record.

### 2. What is measured: components, each a yes-or-no event with a fixed horizon

A **component** is one decision a trader makes about a signal, asked as a question with a fixed horizon *k*: "after the signal on *t*, did this happen within *k* sessions?" Its answer is known at the close of session *t*+*k*, for every signal alike, whatever a trade would have done afterwards. It is never a trade's result, so trades still open are never left out.

The Spec offers four component kinds. Every value is required and must be a stored level; *k* is 1 … 60.

| Kind | Question | Known at | Reads |
|---|---|---|---|
| `reaches_up` | did the high reach the level within *k* sessions? | *t*+*k* | `up_pct_*` or `up_atr_*` ≤ *k* |
| `reaches_down` | did the low reach the level within *k* sessions? | *t*+*k* | `down_pct_*` or `down_atr_*` ≤ *k* |
| `closes_below` | did a close fall below the average within *k* sessions? | *t*+*k* | `close_below_*` ≤ *k* |
| `fails_after_reach` | of the signals that reached an up level within *k*₁ sessions, did a close fall below the average within *k*₂ sessions of reaching it? | *t*+*k*₁+*k*₂ | the up column, then the arming session's own close and its row's `close_below_*` (a self-join on `session_no`) |

`fails_after_reach` counts only the signals that armed. Its rate's denominator is those signals, and it is reported with its own count.

A signal whose ticker stops trading before *t*+*k* is resolved at its last session, from what was observed, and counted in a separate `delisted` count so a reader can see how many there were.

**Pre-registered starter set** (a catalog recipe the author inserts and can read and change, not a platform default):

| Name | Component | *k* | Trader's decision it measures |
|---|---|---|---|
| `follow_through` | `reaches_up` `atr` 1.0 | 3 | did the breakout move? |
| `early_failure` | `reaches_down` `atr` 1.0 | 3 | did it undercut at once? |
| `stop_pressure` | `reaches_down` `pct` 7 | 10 | would a 7% stop have been hit? |
| `run` | `reaches_up` `pct` 10 | 20 | did it become a real move? |
| `exit_signal` | `fails_after_reach` `atr` 1.5 within 10, then `sma10d` within 5 | 15 | after +1R on a 1.5 ATR stop, did it lose the 10-day average soon? |

The owner's sketch named a close back below the pivot for early failure. The pivot table stops at 2026-10-21 (#1240) and a "close below a level" ladder is not stored, so `early_failure` uses the ATR undercut only. The sketch also named the 10-day EMA, which is not a stored length (0060 rule 3); `exit_signal` uses the stored 10-day simple average. Either needs a change to this record first.

### 3. How strategies read it: outcome components of a declared screen (phase 2)

The signals whose outcomes are counted are a **declared screen** (0055 rule 1): a mask with the Universe query's `from`, `where`, `order_by` and `limit`, using the document's `params` and `defs`. No new namespace or block for the signal set is added; 0055 already gives a document named populations that every slot's rules read per date.

A new optional top-level `outcomes` block says which components are measured on which screens:

```json
"screens": {
  "breakouts": {"from": "screener", "where": "<the Universe where> and row.breakout_signal"}
},
"outcomes": {
  "screens": ["breakouts"],
  "signals": "entries",
  "windows": [20, 250],
  "components": {
    "follow_through": {"kind": "reaches_up",   "unit": "atr", "level": 1.0, "k": 3},
    "early_failure":  {"kind": "reaches_down", "unit": "atr", "level": 1.0, "k": 3}
  }
}
```

- **`signals`** is required: `entries` (members on *t* that weren't members on the prior session, 0052 rule 1's `entries`) or `members` (every member on every session). `members` counts a long membership once per session, so its counts overstate independent evidence; field text says so.
- **`windows`** are session counts: a signal counts in a window when its component became known in the last *n* sessions up to the data date.
- **Fields.** For each listed screen, component and window, 0055 rule 2 gains three components, generated by the catalog as 0055 generates the others:
  - `scr.<screen>_<component>_rate_<n>`: the share of resolved signals answering yes;
  - `scr.<screen>_<component>_count_<n>`: the signals resolved in the window;
  - `scr.<screen>_signals_<n>`: signals in the last *n* sessions, resolved or not, known on the signal day.

  With the example: `scr.breakouts_follow_through_rate_20`, `scr.breakouts_follow_through_rate_250`, `scr.breakouts_early_failure_count_20`. A rate is unknown when its count is 0 (0003). Every field is a number with basis `none` (0015).
- **One value per date.** Like every `scr` field, these are the market-wide value for the screen, read on the decision's data date (0055 rule 3). Rates per sector or industry, read by the row's own group, are not in this record: they would be per-group facts, not per-date ones, and need their own record once phase 1 shows they predict better than the market-wide rate.
- **Where they are read.** Every slot's rules (0055 rule 2), and allocation limits (rule 6 below). Never in a query's `where`, a screen mask or `regime.weights` (rule 4, layer 4).
- **Computed once per run, in ClickHouse.** The outcome components are part of 0055 rule 5's capture: the screen's range statement over the run's dates plus a warm-up of the longest window and the longest component horizon, joined to `fwd_trade_paths_daily` by the one reader of rule 4. Live, the same statement runs after each night's populate. Backtest, paper and live share one definition (principle 6).
- **Why components and not trades:** every signal's answer arrives on the same day after it, so a rate has no lean toward fast outcomes. A trade's result arrives when the trade ends: stop-outs end fast and running winners don't, so near a top a closed-trade record reads too negative, and off a low it reads nothing until the new trades finish. A 3-session component reports within 3 sessions either way.
- **Why hypothetical signals and not the strategy's fills:** a screen keeps producing signals while the strategy holds nothing, including while a regime gate keeps it out, so the rates can say when setups have started working again. Real trades stay 0091's `acct.loss_streak` and `sym.last_trade_return`.

Example rules on [`trend-template-breakout.json`](../../packages/sigmarail-spec/examples/v3/trend-template-breakout.json):
- **Alpha `a1`:** `row.breakout_signal and scr.breakouts_follow_through_rate_20 >= 0.8 * scr.breakouts_follow_through_rate_250`, or keep every insight and scale its `confidence` by the ratio.
- **Portfolio `p1`:** the sizing formula's `param.risk_pct` multiplied by `def.size_level`, a def that steps through rule 5's levels.

### 4. The lookahead guard

Every column of rule 1 is future data by construction: on session *t* it describes sessions *t*+1 … *t*+60. A raw value is a leak even when it is small. A "sessions until −7%" of 30, read on *t*+5, says the stop did not hit for the next 25 sessions. So strategies never see a raw first-hit time, only component answers whose horizon has passed. The guard has four layers, and each is tested.

1. **Quarantined storage.** The table is a dataset of a new optional module, `outcomes` (0120 rule 1), with `as_of_semantics: forward_outcome` and every first-hit column classified `forward`.
   - The query API serves it for research and refuses `as_of_date` on it, as 0120 rule 5 does for rates.
   - No core dataset, screener column registry entry, `row`, `mkt` or `regime` field, query `from`, or metric may read a `forward` column. A test walks every strategy-readable catalog and fails on any `forward` column; it runs in CI, so a later record that opens module datasets to strategies cannot include this one by accident.
   - **Existing forward data.** `screener_forward_returns_daily` (transform 132: `fwd_ret_5d`, `fwd_ret_21d` and the equal-weight universe's) is a core dataset today, with `as_of_semantics: unspecified`, read by the pre-run alpha evaluation (`alpha_evaluation.py`, `factor_matrix.py`) and 0052 rule 5's on-demand aggregates. Checked on main (fb4f157): no strategy can read it, because a query's `from` is only `screener` and no screener column references it. The catalog test above would still fail on it, so phase 1 moves it into the `outcomes` module with its columns classified `forward`. Its readers are research readers and keep working through the module.
2. **One reader, one shape.** The only code that reads the table for a strategy is the outcome lowering inside 0055's capture. It takes the decision's **data date** as a required argument (0096: the session before the decision under `before_open`, the decision session under `at_close`). One function builds each component's predicate together with its filter: the comparison `first_hit ≤ k` is emitted only with "session *t*+*k* is on or before the data date" in the ticker's own sessions. The lowering's output holds booleans and counts only, never a first-hit value. A unit test checks both for every component kind.
3. **Truncation and noise tests.** For a synthetic fixture in CI, and for 20 sampled data dates on production before phase 2 is accepted: every outcome field computed from the full database equals the same field computed from a copy cut at the data date. A second test replaces every price after the data date with noise and checks that nothing changes.
4. **Only rules and limits read them.** A query's `where`, a screen mask (so no screen is defined by another screen's outcomes) and `regime.weights` never read an outcome component; Validate refuses the ref. The market-wide SQL path that lowers queries and masks therefore has no route to a forward column.

### 5. Consumers are recipes, and their numbers are pre-registered

No runtime behaviour reads an outcome component (principles 3 and 4). The catalog's sizing recipe is stateless: each decision reads the rates and picks a level in Portfolio, through the risk per trade in its sizing rule and the `max_positions` limit. It compares each 20-session rate with the same screen's 250-session rate, so the cut-offs are not tied to one era's base rate.

| Level | When (pre-registered hypothesis, not decided) | Risk per trade | `max_positions` |
|---|---|---|---|
| Pilot | `early_failure` rate ≥ 1.3 × its long-run rate | 0.25× | 1 |
| Reduced | `follow_through` rate ≤ 0.8 × its long-run rate | 0.5× | 4 |
| Base | otherwise | 1× | 8 |
| Full | `follow_through` rate ≥ 1.2 × and `early_failure` rate ≤ 0.8 × their long-run rates | 1.25× | 12 |

- The owner described Minervini's own practice: cut size after a run of stop-outs, scale back up after wins. These levels translate that into component rates. They are fixed before any test and not tuned on the backtest.
- A ladder that moves one step at a time and holds its level needs a persisted level, as 0093's mark does. It is left out until the stateless recipe is shown to fall short.
- Alpha may also filter, as rule 3's `a1` example does.

### 6. Changes to earlier records

Accepted records are not rewritten (ADR process rule 4). When this record is accepted, the index notes each change on the record it touches.

- **0055, resumed and extended.** This record is the owner's need that resumes 0055 (0064 rule 1). 0064's order holds: `members`, `entries` and `exits` are built first, then the outcome components. Rule 2's component list gains rule 3's three outcome components for screens listed in `outcomes`. Rule 3's "forward returns … can't be read" still holds: outcome components are not forward returns, because each is read only once its horizon has passed (rule 4, layer 2). Rule 5's capture gains the outcome lowering. Rule 7's diagnostics gain: an `outcomes.screens` entry naming an undeclared screen; a component whose level is not on the stored ladders; an outcome ref in a query, a mask or `regime.weights`.
- **0095, extended.** Rule 1's list gains `scr`: limits may read every `scr` field, because each has one value per date, as `mkt` does. Rules 2–5 apply unchanged; an unknown rate in a limit stops the run (rule 3), so an author writes `coalesce(…)` where the window may be empty. Example: `"max_positions": def.positions_level`.
- **0052 and 0064:** unchanged. 0052's rollup stays the store of `members`, `entries` and `exits`; outcome components are computed in the capture and not stored per screen.

### 7. Trade profiles are research combinations, not a strategy surface

The `outcomes` module also ships, for research only, a lowering that combines components into whole hypothetical trades: entry at the next open with a no-chasing gap limit, a stop and target from the ladders, an optional trailing exit, a time limit and a cost. It returns per trade the exit session and kind, `r_net` = (exit × (1 − c/2) − entry × (1 + c/2)) ÷ (entry − stop), and the furthest ladder levels reached for and against. A stop and target first reached in the same session count as the stop, unless that session opens at or above the target. Fills are min(stop, open) and max(target, open); time and trail exits fill at the close. Strategies cannot read it. It exists so phase 1 can test whether component rates predict trade results.

### 8. Phases

1. **Research dataset.** Build `fwd_trade_paths_daily`, the component and profile lowerings as SQL in the module, move `screener_forward_returns_daily` into the module, and guard layer 1. Run the pre-registered tests below. No Spec or runtime change.
2. **Strategy surface.** Only if a phase 1 test passes: 0055 (its first components, then rule 6's outcome components), the `outcomes` block, `scr` in limits, guard layers 2–4 and the sizing recipe. Its Need is the phase 1 result. 0123 draws the fields' effect on each rule.

Issues: phase 1 is [#1245](https://github.com/SigmaRail/sigmarail/issues/1245) (the table, the module and guard layer 1), [#1246](https://github.com/SigmaRail/sigmarail/issues/1246) (moving `screener_forward_returns_daily`) and [#1247](https://github.com/SigmaRail/sigmarail/issues/1247) (lowerings and the pre-registered tests); phase 2 is [#1248](https://github.com/SigmaRail/sigmarail/issues/1248) (0055 resumed), [#1249](https://github.com/SigmaRail/sigmarail/issues/1249) (outcome components in `scr`, guard layers 2–4, the sizing recipe) and [#1250](https://github.com/SigmaRail/sigmarail/issues/1250) (`scr` in allocation limits).

## Pre-registration for phase 1

Fixed now, before the table exists.

- **Universe and costs:** domestic common stock, unadjusted close ≥ $5, 20-day dollar volume ≥ $1M; delisted tickers kept; profiles use 10 bp round trip and skip an entry that opens more than 5% above the signal close.
- **Setup:** `minervini_tt_all_conditions_full` = 1 and the close is the highest of the last 20 sessions, on volume ≥ 1.5 × `avg_vol_50d`; signals are entries. It reads daily prices only, so it doesn't depend on `screener_vcp_pivot_daily`.
- **Components:** rule 2's starter set. **Windows:** 20 sessions, and 250 for the long-run rates. **Groups:** market-wide, and per sector and industry as research only (rule 3 keeps strategies on the market-wide rate).
- **Research profiles,** used only to score what the rates predict: A, breakout: stop `pct` 7, target `pct` 20, time 40. B, swing: stop `atr` 1.5, trail armed at `atr` 1.5 (+1R), exit on a close below `sma10d`, time 10.
- **Tests,** 2003-01-02 to the latest full date, and 1999-06 to 2002-12 separately:
  1. **Prediction:** does each component's 20-session rate at the data date predict the same component's answer, and profile A's and B's `r_net`, for signals in the next 20 sessions? Reported market-wide and per group as the rank correlation and the spread between the top and bottom thirds, against a shuffled-date null.
  2. **Lead time:** around each of the 13 SPY pullbacks of 8% or more in 2003–2026 (0118's list), the session on which `early_failure` first crossed its Pilot cut-off and `follow_through` its Reduced cut-off, against the session 0118's `entry_allowed` closed. Around each pullback's low, the same for the Full cut-off against the session `entry_allowed` reopened.
  3. **Strategy:** the breakout strategy at 1× risk against the same strategy with rule 5's recipe, each alone and each with 0118's gate, reported by 0118's success test: return a year, maximum drawdown, Calmar, average exposure, and exposure on the 13 pullbacks.
- **Pass:** test 1, any component beats the null at the 5% level in both periods market-wide (a per-group result alone justifies only the follow-up record of rule 3); test 3, the recipe improves Calmar over 1× in both periods without losing more than 1 point of return a year. Test 2 is reported, not scored.

## Why

The owner's idea is that exposure should follow from how the strategy's own kind of setup is working, the way a discretionary trader cuts size after stop-outs and scales up after wins. Storing first-hit times keeps every question a query: a new level or horizon is a new component on the same table, with nothing rebuilt.

The first draft of this record scored whole closed trades. The owner pointed out that this hides trades still working, and that the point was to measure the decisions, not the trades. Fixed-horizon components do that: each decision's answer is known a set number of sessions after the signal, so the rates are current within days near a top and off a low.

The second draft added its own `tapes` block and `tape` namespace for the signal set. 0055 already declares named populations per document and serves their daily components to every slot's rules, captured as a run input; a second mechanism for the same shape would split one idea in two. The owner chose to fold the rates into the rules through 0055.

Last night's market-wide breakout tape (regime review Part 10b) did not help as a re-entry gate on the SPY swing proxy: 9.3% / −25.5% / Calmar 0.37 with 0118's rule, against 9.9% / −23.9% / 0.41 for the rule alone, worse at every take-profit, with no early warning. That test was market-wide, used a 40-event window (about two sessions of breakouts, so it flipped about 40 times a year), scored one win-before-loss outcome, and gated SPY rather than the stocks. Separate components, session windows, per-group rates and sizing instead of gating are untested, which is why phase 1 is research only.

Rejected:
- **Storing each hypothetical trade:** one table per profile and setup, rebuilt whenever a rule changes; the owner asked for components.
- **Closed-trade results as the strategy surface (this record's first draft):** leans toward losers near a top and reads nothing off a low until trades end.
- **Closed trades plus open trades marked at the data date:** removes the lean but still scores a modeled trade, and each strategy's exits would have to be modeled to read it. Components need no model.
- **A `tapes` block and `tape` namespace (the second draft):** duplicates 0055's `screens` and `scr`.
- **Per-sector and per-industry rates in this record:** not per-date, so not `scr`; they wait for phase 1's evidence and their own record.
- **Percent ladder only, ATR levels snapped to the nearest 1%:** the snap changes which signals count, silently. The two ATR ladders are 27 more small columns, and Validate refuses off-ladder values instead of rounding them.
- **Rates over the strategy's own fills:** empty during warm-up and frozen while the strategy is out of the market, which is when it needs to know whether to return.
- **Letting screens read first-hit columns with a lag in the expression:** every author would have to get the lag right; one reader with a required data date gets it right once.
- **A default screen, component set or ladder in the runtime:** breaks "facts, not defaults" (principle 3).
- **Windows of the last N signals:** at about 18 breakouts a session in Part 10b, "the last 10" is under one session.

## Consequences

- **Overlap:** `signals: members` counts neighbouring sessions of one membership, so `count` overstates independent evidence. The field text says so.
- **Daily resolution:** a component asks whether a level was reached in a session, not when within it.
- **Refresh:** each night recomputes rows whose `path_end` is `open` (about the last 60 sessions of each active ticker) and appends the new session. A Sharadar restatement of a ticker's prices recomputes that ticker (0060 rule 1). Splits change nothing.
- **Unchanged:** 0091's real-trade facts, 0118's regime gate (the two compose: the regime gates the market, outcome components size and filter the stocks), Universe and screen SQL.
- **Drawn by 0123:** how an outcome condition changes the insights an Alpha rule makes and the targets Portfolio selects, per session.
- **Open:** the compressed size on one year of data, measured in #1245 before the full build.
