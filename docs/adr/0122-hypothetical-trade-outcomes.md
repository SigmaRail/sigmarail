# 0122. Hypothetical trade outcomes: first-hit times stored per stock-day, read by strategies only as tapes of trades already closed

- **Status:** Proposed
- **Date:** 2026-12-15
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md) §4.2 (namespaces), §4.3 (point-in-time metrics) and §4.8 (recipes). Applies [0060](0060-folds-and-confirmed-facts.md) rule 5 (facts are dated when they are known), [0096](0096-decide-and-trade-at-the-close.md) (the data date), [0120](0120-module-datasets-and-fred-daily-rates.md) rules 1 and 5 (module datasets, refusing `as_of_date` on data published after its date), [0114](0114-condition-counts-every-session.md) rule 3 (history nodes over a range) and [0014](0014-run-input-capture.md) (run inputs). Sits beside [0091](0091-account-risk-and-results-facts.md) (real closed trades: `acct.loss_streak`, `sym.last_trade_return`) and the draft [0118](0118-one-market-regime-from-stored-components.md) (#1200: market regime as a re-entry gate).
- **Need:** owner, research channel, 2026-12-15: "Maybe like with minervini's approach we shouldn't wire the regime into the strategy and instead use the screen and rules from the bottom up to filter and make choices about the individual investments"; "Couldn't we make some metric that is populated for all stocks that grades how a past hypothetical trade would have been stopped out based on a set of rules?"; "break the components of the trade, the entries, the exits down into individual metrics that are combined to show whether a trade would've been successful or failed, and store those individual components and bring them together in the query that way we don't have to store individual trades"; then "Write the design". Not a #33 milestone gap.
- **Cost:** phase 1, one module table `fwd_trade_paths_daily`: one row per ticker per session, about 63.6 million rows today (every ticker in `daily_prices` from 1997-12-31, delisted included; 39.4 million of them domestic common stock), 52 `Nullable(UInt8)` first-hit columns and 4 bookkeeping columns. Roughly 8 GB uncompressed; the compressed size is measured on one year before acceptance. A full build per ticker batch (0060 rule 4) and a nightly refresh of about one million rows (each ticker's last 60 sessions). Phase 2, only if phase 1's tests pass: a `trade_profile` object, a document `tapes` section and a `tape` namespace in the Spec, one SQL lowering, one run input and its tests.

## Decision

### 1. What is stored: first-hit times per stock-day

`fwd_trade_paths_daily` holds, for each ticker and session *t*, **how many of the ticker's sessions after *t* pass before a price level is first reached**, measured from the **next session's open** (the entry reference). Session 1 is *t*+1 itself, so a stop hit on the entry day reads 1. Nothing price-valued is stored: every column is a count of sessions, so a split, which rescales the whole adjusted series, changes no row.

| Group | Columns | Hit when, in session *t*+*j* | Levels |
|---|---|---|---|
| Down, percent | `down_pct_<k>` | low ≤ open(*t*+1) × (1 − *k*%) | *k* = 2 … 15, step 1 (14) |
| Down, ATR | `down_atr_<m>` | low ≤ open(*t*+1) − *m* × `atr_14`(*t*) | *m* = 0.5 … 4.0, step 0.25 (15) |
| Up, percent | `up_pct_<k>` | high ≥ open(*t*+1) × (1 + *k*%) | *k* = 5 … 40, step 5 (8) |
| Up, ATR | `up_atr_<m>` | high ≥ open(*t*+1) + *m* × `atr_14`(*t*) | *m* = 0.5 … 6.0, step 0.5 (12) |
| Close below | `close_below_sma10d`, `close_below_ema21d`, `close_below_sma50d` | close(*t*+*j*) < that average on *t*+*j* | 3 |

Bookkeeping columns: `date`, `ticker`, `session_no` (the ticker's own session ordinal, for self-joins), `observed` (sessions seen after *t*, capped at the horizon H = 60) and `path_end` (`horizon`: 60 sessions seen; `delisted`: the ticker's prices stop first; `open`: the latest load is reached first).

- A NULL first-hit means "not reached in the sessions observed". With `path_end = horizon` it is "not within 60 sessions"; with `open` it is not yet known.
- Inputs are the split-adjusted OHLC in `daily_prices` and `atr_14`, `sma10d`, `ema21d`, `sma50d` in `screener_price_tech_daily`. Dividends are not added, so a trade's R ignores them.
- Sessions are the ticker's own, as `lag` counts them (0039). A halted ticker's calendar gap is not a session.
- The level grids are the record's, not hidden defaults: a profile (rule 2) may use only a stored level, and Validate refuses any other value. Adding a level is a change to this record.

### 2. How a trade is composed: a profile, lowered to SQL

A **trade profile** is Spec data. Every value is required; nothing has a default.

| Part | Meaning |
|---|---|
| `entry` | the next session's open; `max_gap_pct`: skip the trade if that open is more than this above the signal session's close (the no-chasing rule) |
| `stop` | `pct` *k* or `atr` *m*, from the stored down ladders |
| `target` | optional; `pct` *k*, `atr` *m*, or `r` *x* (resolved to the up ladder of the stop's kind, so it must land on a stored level) |
| `trail` | optional; `after`: an up-ladder level that arms it; `exit`: the first close below one of the three stored averages, from the arming session on |
| `time_limit` | sessions, 1 … 60; exit at that session's close |
| `cost_bp` | round-trip cost in basis points |

One platform lowering turns a profile and a set of entries (ticker, signal date) into one row per trade: `skipped`, `exit_session`, `exit_kind` (`stop`, `target`, `trail`, `time`, `delisted`), `sessions_held`, `r_net`, `mfe_r` and `mae_r`. It reads the first-hit columns and joins `daily_prices` only at the entry and exit sessions.

- **Exit** is the earliest of the stop, target, trail and time exits. A stop and a target first hit in the same session count as the stop, unless that session opens at or above the target.
- **Fills:** a stop fills at min(stop, that session's open), a target at max(target, that session's open), the time and trail exits at the close.
- **Trail:** arming session *a* = the `after` level's first hit. The exit is *a*'s own close if it is below the average, otherwise *a* + the arming row's own `close_below_*` (the self-join on `session_no`).
- **Delisted:** a path that ends with `delisted` before any other exit leaves at the last close, with `exit_kind = delisted`.
- **R:** `r_net` = (exit × (1 − c/2) − entry × (1 + c/2)) ÷ (entry − stop), with c = `cost_bp` ÷ 10,000. `mfe_r` and `mae_r` are the furthest ladder levels reached before the exit, so they are accurate to the ladder's step.
- **Known date:** a trade's outcome is known at the close of `exit_session`. A stop hit intraday is known at that session's close, not earlier, because the data is daily.

### 3. The lookahead guard

Every column of rule 1 is future data by construction: on session *t* it describes sessions *t*+1 … *t*+60. A screen or rule that read one directly would filter on "stocks that went up 20%". The guard has four layers, and each is tested.

1. **Quarantined storage.** The table is a dataset of a new optional module, `outcomes` (0120 rule 1), with `as_of_semantics: forward_outcome` and every first-hit column classified `forward`.
   - The query API serves it for research and refuses `as_of_date` on it, as 0120 rule 5 does for rates.
   - No core dataset, screener column registry entry, `row`, `mkt` or `regime` field, Universe `from`, or metric may read a `forward` column. A test walks every strategy-readable catalog and fails on any `forward` column; it runs in CI, so a later record that opens module datasets to strategies cannot include this one by accident.
2. **One reader.** The only code that reads `fwd_trade_paths_daily` for a strategy is the tape lowering (rule 4). It takes the decision's **data date** as a required argument (0096: the session before the decision under `before_open`, the decision session under `at_close`) and keeps a trade only when its `exit_session` is on or before that date. Open trades are marked from `daily_prices` at the data date's close, never from first-hit columns.
3. **Truncation test.** For a synthetic fixture in CI, and for 20 sampled data dates on production before acceptance of phase 2: every tape field computed from the full database equals the same field computed from a copy cut at the data date. A second test replaces every price after the data date with noise and checks that nothing changes.
4. **No tape in Universe in the first build.** Tapes are read in Alpha, Portfolio and Risk only. The Universe query and screens, which lower to SQL over the whole market, never join the outcome module, so the market-wide SQL path has no route to a forward column at all.

### 4. How strategies read it: tapes declared in the document (phase 2)

A **tape** is the record of hypothetical trades that a declared setup would have produced, scored by a declared profile. A document declares its tapes. The platform declares none, and a document without one reads none.

| Part | Meaning |
|---|---|
| `setup` | a boolean expression over `row`, `mkt`, `param` and `def` only, so it lowers over history (0114 rule 3). Evaluated on the members of the strategy's own Universe query, every session. `true` gives "every member, every day" |
| `profile` | a trade profile (rule 2) |
| `window` | `closed_last_n` *n* (the last *n* trades closed by the data date), `closed_sessions` *n* (trades closed in the last *n* sessions) or `entered_sessions` *n* (trades entered in the last *n* sessions, open ones marked at the data date) |
| `scope` | `all`, `sector`, `industry` (point-in-time, 0047) or `symbol`: the stats are for the row's own group |

Each tape adds fields `tape.<name>_<stat>`, generated from the document as `grp`'s are (0045): `count`, `open_count`, `win_rate`, `avg_r`, `median_r`, `stop_rate`, `losses_in_row`, `wins_in_row`, `avg_mae_r` and `sessions_since_close`. Each is unknown when `count` is 0 (0003).

- **Where:** Alpha, Portfolio and Risk rules. Allocation limits (0095) may read `scope: all` tape fields, which have one value per decision.
- **Computed once per run, in ClickHouse.** A run's tapes are a run input (0014), computed over the run's range plus a warm-up of the window and 60 sessions, so the first decision reads a full tape. Live, the same statement runs after each night's populate. Backtest, paper and live share one definition (principle 6).
- **Why hypothetical and not the strategy's own fills:** a tape keeps updating while the strategy holds nothing, including while a regime gate keeps it out, so it can say when setups have started working again. Real trades stay 0091's `acct.loss_streak` and `sym.last_trade_return`, and 0091's rejection of a window over real trades is unchanged.

### 5. Consumers are recipes, and their numbers are pre-registered

The size ladder is a recipe of Portfolio rules and limits; no runtime behaviour reads a tape (principles 3 and 4). The catalog recipe is stateless: each decision reads the tape and picks a level.

| Level | When (example, not decided) | Risk per trade | `max_positions` |
|---|---|---|---|
| Pilot | `losses_in_row` ≥ 3 | 0.25× | 1 |
| Reduced | `avg_r` < 0 | 0.5× | 4 |
| Base | otherwise | 1× | 8 |
| Full | `avg_r` > 0.5 and `losses_in_row` = 0 | 1.25× | 12 |

- A ladder that moves one step at a time and holds its level until a later event needs a persisted level, as 0093's mark does. It is left out until the stateless recipe is shown to fall short.
- Alpha may also filter bottom-up, for example skipping a setup whose `industry` tape's `avg_r` is below 0.
- These thresholds came from the owner's description of Minervini's own practice (cut size after a run of stop-outs, scale up after wins). They are hypotheses. They are fixed in the pre-registration below before any test, and are not tuned on the backtest.

### 6. Phases

1. **Research dataset.** Build `fwd_trade_paths_daily`, the profile lowering as SQL in the module, and the guard's layer 1. Run the pre-registered tests below. No Spec or runtime change.
2. **Strategy surface.** Only if a phase 1 test passes: the Spec's `trade_profile`, `tapes` and `tape` namespace, the run input, layers 2–4 and the ladder recipe. Its Need is the phase 1 result.

## Pre-registration for phase 1

Fixed now, before the table exists.

- **Shared:** entry at the next open; skip if it opens more than 5% above the signal close; 10 bp round trip; delisted tickers kept, leaving at their last close; domestic common stock, unadjusted close ≥ $5, 20-day dollar volume ≥ $1M.
- **Trigger:** `minervini_tt_all_conditions_full` = 1 and the close is the highest of the last 20 sessions, on volume ≥ 1.5 × `avg_vol_50d`. It reads daily prices only, so it doesn't depend on `screener_vcp_pivot_daily`, which stops at 2026-10-21 (#1240).
- **Profile A, breakout:** stop `pct` 7, target `pct` 20 (about 2.9R), time 40.
- **Profile B, swing:** stop `atr` 1.5, trail armed at `atr` 1.5 (+1R), exit on a close below `sma10d`, time 10. The owner's sketch said the 10-day EMA; it is not a stored length (0060 rule 3), so B uses the stored 10-day simple average. Using the EMA needs a 0057 record first.
- **Tests,** 2003-01-02 to the latest full date, and 1999-06 to 2002-12 separately:
  1. Does a tape's `avg_r` at the data date predict the next 20 sessions' trades' `r_net`, at scopes `all`, `industry` and `symbol`, with windows `closed_sessions` 20 and `entered_sessions` 20? Reported as the rank correlation and the spread between top and bottom thirds, against a shuffled-date null.
  2. The breakout strategy at 1× risk against the same strategy with the rule 5 ladder, each alone and each with 0118's gate, reported by 0118's success test: return a year, maximum drawdown, Calmar, average exposure, and exposure on the 13 SPY pullbacks of 8% or more.
- **Pass:** test 1 at any scope beats the null at the 5% level in both periods; test 2's ladder improves Calmar over 1× in both periods without losing more than 1 point of return a year.

## Why

The owner's idea is that exposure should follow from how the strategy's own kind of trade is working, stock by stock and group by group, the way a discretionary trader cuts size after stop-outs. Storing trades would fix one set of exit rules into the data. Storing first-hit times keeps every profile a query: a new stop, target or time limit is a new profile on the same table, with nothing rebuilt.

Last night's market-wide breakout tape (regime review Part 10b) did not help as a re-entry gate on the SPY swing proxy: 9.3% / −25.5% / Calmar 0.37 with 0118's rule, against 9.9% / −23.9% / 0.41 for the rule alone, worse at every take-profit, and no early warning. That test was market-wide, used a 40-event window (about two sessions of breakouts, so it flipped about 40 times a year), and gated SPY rather than the stocks themselves. Per-screen, per-industry and per-stock use, and sizing instead of gating, are untested, which is why phase 1 is research only and its windows are in sessions.

Rejected:
- **Storing each hypothetical trade:** one table per profile and trigger, rebuilt whenever a rule changes; the owner asked for components.
- **Percent ladder only, ATR stops snapped to the nearest 1%:** the snap changes R and the stop-out set in a way no one sees. The two ATR ladders are 27 more small columns, and Validate refuses off-ladder values instead of rounding them.
- **Tapes over the strategy's own fills:** empty during warm-up and frozen while the strategy is out of the market, which is when it needs to know whether to return.
- **Letting screens read forward columns with a lag in the expression:** every screen author would have to get the lag right; one reader with a required data date gets it right once.
- **A default tape or ladder in the runtime:** breaks "facts, not defaults" (principle 3).
- **Windows of the last N trades for market-wide tapes:** at about 18 breakouts a session, "the last 10" is under one session (Part 10b). `closed_last_n` is kept for `symbol` scope, where events are sparse.

## Consequences

- **Known bias, stated in the field text:** a `closed_*` window at the data date holds the trades that closed by then, and stops close faster than targets, so it leans toward losers. `entered_sessions` marks open trades instead and has no such lean. Authors choose; the test reports both.
- **Overlap:** a `setup: true` tape enters every member every day, so its trades overlap heavily and its `count` overstates independent evidence.
- **Daily resolution:** intraday order within a session is unknown, hence the stop-first rule. `mfe_r` and `mae_r` are accurate to the ladder step.
- **Refresh:** each night recomputes rows whose `path_end` is `open` (about the last 60 sessions of each active ticker) and appends the new session. A Sharadar restatement of a ticker's prices recomputes that ticker (0060 rule 1). Splits change nothing.
- **Unchanged:** 0091's real-trade facts, 0118's regime gate (the two compose: the regime gates the market, tapes size and filter the stocks), Universe and screen SQL.
- **Open before acceptance:** the compressed size on one year of data; whether the module's dataset rows (63.6 million) should be limited to domestic common stock and ETFs.
