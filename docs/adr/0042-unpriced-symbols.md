# 0042. Rules see whether a symbol has a price; the runtime only refuses orders it can't size

- **Status:** Accepted (2026-12-01, #154), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Refined by:** [0096](0096-decide-and-trade-at-the-close.md) (2026-12-09, #816): under `at_close`, for rule 1 (has a price) and rule 4 (one decision per data date), the data date is the decision session: a price is known on D, and there is still one decision per data date (0096 rule 3).
- **Context doc:** none. Adds state fields (0012) and refines 0015's timing for symbols without a bar. Builds on 0003, 0006, 0013, 0014 and 0033. Needed by PR #139 (issue #138).

## Decision

1. **Facts.** "Has a price" means the runtime has a completed bar for the symbol on the decision's data date, whatever the capture holds. If the data date has no bars at all, the data isn't loaded, and 0015 applies: the session is skipped and an alert raised. This record covers single symbols. New fields, computed fresh at each decision and readable in Portfolio and Risk (names coined here, since they have no source, 0021):

   | Field | Meaning |
   |---|---|
   | `sym.price_known` | the symbol has a price for the data date |
   | `sym.sessions_since_price` | sessions since its last price: 0 when known, unknown if it never had one in the run |
   | `acct.stale_positions`, `acct.stale_weight` | number and weight of holdings without a price |

   `pos.last_price` stays the last close the runtime knows, which may come from before the capture window. Account totals, including 0033's `peak_equity` and `drawdown`, value a holding without a price at that close, as LEAN does.
2. **Rules choose. The runtime doesn't.** Portfolio and Risk rules run for these symbols as for any other (0013). Defaults are 0006's:
   - Portfolio with no match: a candidate gets no target, and a holding is unchanged;
   - Risk with no match: no change.
   Recipes:
   - enter only with a price: add `sym.price_known` to the entry rule;
   - exit a holding stale for N sessions: `sym.sessions_since_price ≥ param.max_stale` → `exit`;
   - pause on stale valuation: `acct.stale_weight > param.max_stale_weight` → `pause_entries`.
3. **What the runtime forces, and records.**
   - Converting a weight to shares needs a price. So a `target_weight` change other than 0 is not placed for a symbol without one, and the decision record traces it as `unsized`.
   - `target_quantity` and exits, including a `target_weight` of 0, are sized in shares. They are placed and fill when the market next trades.
   - An author who wants to trade without a price uses `target_quantity`, sized from `pos.last_price` or anything else.
   - Allocation runs before orders, so a target the author's rules set keeps its place that session.
   - `highest_price` and `lowest_price` don't move without a close. `days_held` counts sessions.
4. **No new data date, no decision.** One decision per data date (0015). A repeat is skipped and recorded, and an earlier data date is an error.
5. **Reporting.** The report counts unsized orders and sessions without a price, as data-quality findings. They are gaps the pre-run coverage check (0003) missed, for example a capture row with no LEAN bar. The capture (0014) is unchanged.

## Why

The owner, rejecting a first draft that fixed what happens to a holding with no bar: the user should pick the rule, built from the expression language, and not be limited by the platform's choice. So the platform states facts. Rules decide whether to skip, hold, exit or pause. The runtime acts only where it physically must: it can't size an order without a price. #138's recycled SATS ticker shows that the gap is real. Today the run fails, and the harness on main skips the whole session for every symbol.

## Consequences

- Spec state fields and generated schemas. In the runtime: #139's candidate skip becomes the rules' choice; the harness's whole-session skip for one unpriced holding is removed, while a data date with no bars at all still skips (0015); `unsized` is traced and counted.
- Strategies that should never buy without a price add `sym.price_known` to their entry rules. Existing documents need a new version, and a new Risk sign-off, to do so.
