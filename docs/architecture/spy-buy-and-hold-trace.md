# SPY buy-and-hold: five-slot trace of the current code

Companion to [strategy-expression-architecture.md](strategy-expression-architecture.md). Reviewed `sigmarail` at `7229471`, preserved on branch `archive/codex-five-slot-2026-11`, on 2026-11-28, read-only.

**Method:** code reading, plus in-memory parse, compile, admission and catalog-binding probes on Python 3.11. No LEAN backtest, API call or browser session. The saved strategy in the running app was not inspected: the SPY document here is the `spy_buy_and_hold_baseline` preset.

## Verdict

There are two disconnected systems.

| | Old format (preset) | New format (`slot_rules_version: 1`) |
|---|---|---|
| Parses | yes | yes |
| Run admission | **passes** | **always rejected**: no interpreter for any slot |
| Compiles | yes | `compile_pipeline` raises "not executable yet" |
| Behavior comes from | settings plus Python branches | authored rules |
| Studio | read-only (per UI code) | editable, cannot run |

The new format has models, a catalog that binds rules, action classes with `apply()`, and a rule loop (`ExecutableSlotRule.execute`). A search of `src/`, `studio/` and `packages/backend/` found nothing that runs the bound slot rules or implements the new action callbacks (`include_candidate`, `emit_insight`, `set_target`, `set_market_order`).

So no strategy that is editable in the new editor can currently be backtested.

## Slot by slot (old format, what actually runs)

### 1. Universe
**Authored:** `{"source": "manual", "symbols": ["SPY"]}`

**Compiled:** a query `ticker == SPY`, to which the compiler (`_bound_manual_store_spec`, `compiler.py:1470`) adds values nobody authored: selected fields `close, closeadj, atr_14_pct`, sort by `close desc`, and a 101-row limit.

This also conflicts with the decision that the query AST is the only way to define a universe. `manual` is a second authoring form.

### 2. Alpha
**Authored:** `always_long`, 1-day insight.

**Runs:** a Python branch in `SigmaRailScreenerAlphaModel.Update` that emits an Up insight for each member. The compiler writes `stop_loss_pct: 0.0` and `stop_cooldown_days: 0` to switch off constructor defaults of **8% and 10 days**. Any path that omits them gets the hidden stop back. A wrapper (`ast_universe_alpha.py`) also filters insights to universe members.

### 3. Portfolio (where "hold" lives)
**Authored:** equal weight, 1 position, 0.95.

**Runs:** weight = 0.95 / 1. The "hold" in buy-and-hold is **not authored**. `CreateTargets` keeps every invested holding and only sizes symbols not already held, so it never rebalances or tops up. `hold_policy` defaults to `retain_if_invested`; it is stored but was not seen consulted in the sizing code. The model also has defaults for `max_positions` (10), `max_weight` (0.095), `min_weight`, `target_atr_risk` and `allocation_policy`, and loads ATRs even for equal weight.

### 4. Risk
**Authored:** `mode: none`. **Compiled:** empty rule list. This is the cleanest slot. A wrapper model with no sub-models returns no targets. `signal_mode` is copied from Alpha into Risk, which is cross-slot coupling.

### 5. Execution
**Authored:** market order, `moo`. **Runs:** requires `moo`/`moc` explicitly (good).

**Likely defect (from code, not reproduced):** `_submit` catches submission errors and only logs them. `Execute` then records the target in `_submitted_targets` anyway, and skips an identical target later. The returned order ticket is not checked either. A failed or rejected order is therefore not retried while the target quantity is unchanged. An earlier SPY backtest reported two insufficient-buying-power rejections; it has not been shown that this code caused or compounded them.

It also has a hardcoded special case: the tag `tranche1_add` becomes a buy-stop at 97% of price.

### Outside the slots
- `store_backed_loop.py` is a custom daily loop that runs Alpha, Portfolio, Risk and Execution. It also filters insights.
- SPY is hardcoded as the schedule anchor and subscription in `algorithm.py`.
- If no run settings are supplied: 2022-01-01 to 2022-12-31, 100,000 cash, SPY benchmark (`evaluation_coalesce.py`).
- Run time before the open or close is hardcoded: 30 minutes for `moo`, 10 for `moc`.

## Authoring defects in the new format

1. **"Add screener query" creates an invalid document.** The button writes `order_by: []`; the Spec requires at least one sort. Confirmed by validating that exact query. The no-saved-query branch of the legacy migration writes the same empty list, and the web app tests use it. It may explain reports of a broken Universe slot; not reproduced in the browser.
2. **The SPY preset cannot be fully converted.** Its `manual` universe makes `migrateLegacyUniverseToCanonical` return nothing, so only a compiled-query fallback remains, which fills Universe alone. Even for a `screener` source, Portfolio converts only at exactly 100% weight and exposure; the preset uses 95%.
3. **The base model does not check actions.** `PipelineDocument` accepts unknown actions and Risk actions in Universe. Catalog binding rejects both, and several save and run services call it, so this is a layering risk, not a proven hole.

## The design decision that blocks everything

The obvious new-format rule, `when true -> set_target 0.95`, evaluated daily, reads as "rebalance to 95% every day". That is constant-weight, not buy-and-hold. The migration code writes exactly this shape (at 100%).

Proposed contract:

1. **A target is an instruction, issued only when a rule matches.** No matching rule means "leave the position and any working order alone". No implicit retain or liquidate.
2. **Hold is authored:**
   - Portfolio: `when not held and no order is pending -> set_target 0.95`
3. **Failed orders:** because the rule keeps matching until the position exists, a rejection is naturally re-evaluated. A pending-order field prevents duplicates. Execution must report ticket status and never mark a failed submission as done.

`hold.invested` already exists for Portfolio rules, and `hold.invested == 0` binds in the current catalog. It was not evaluated: comparing a true/false field with 0 conflicts with the plan's "no implicit bool-to-number coercion", so it needs a proper boolean test. No pending-order field exists in `pcm_bindings.py`; it would need to be added.

Proposed SPY document:

| Slot | Rule |
|---|---|
| Universe | query `ticker == SPY`, explicit sort and limit; `true -> include_candidate` |
| Alpha | `true -> emit_insight up, 1 day` |
| Portfolio | `not held and not pending -> set_target 0.95` |
| Risk | explicit `no_risk` |
| Execution | `true -> market_order moo` |

Each slot's interpreter then needs a written contract: when it runs, what data it sees, what a non-match means, how conflicting actions resolve, and how `once` state resets.

## Recommended build order

1. **Agree the contract** above, especially non-match semantics and pending orders.
2. **Write the expected SPY trace first:** day by day, insights, targets, orders and fills, including one rejected order. This becomes the acceptance test.
3. **Build one interpreter per slot** on the existing rule loop, behind the existing catalog. No fallbacks.
4. **Open admission only for the exact actions that have an interpreter and tests**, rather than turning the whole format on.
5. **Run SPY end to end** from an empty document in Studio, and reconcile fills and equity.
6. **Then** migrate old strategies and remove the old Python branches. Keep the old path unchanged until then.

Fix the empty `order_by` defect separately and early; it is small.

## Open questions
1. Does "no match" mean "leave it alone"? (Proposed in the architecture document, section 4.6.)
2. Should buy-and-hold re-enter if the position is closed by something outside the strategy? The proposed rule does. A `once` rule would not, but needs care so a rejected order does not use up its one chance.
3. Should `manual` universes be dropped from authoring in favor of a query, as decided earlier?
4. Alpha's 1-day insight is re-emitted daily. Should its expiry mean anything to Portfolio? Under this proposal it would not close a position.
