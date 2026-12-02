# 0046. A run's costs and fill limit are expressions over each fill

- **Status:** Proposed
- **Date:** 2026-12-01
- **Context doc:** none. Refines [0007](0007-explicit-run-settings.md) (fees and slippage in the run spec) and the cost note in 0028 rule 4. Builds on 0004, 0014 and 0015. Issue #136.

## Decision

1. **Four terms in the run spec, each an expression** in the one grammar (0004). All are required, with no defaults (0007).

   | Term | Result |
   |---|---|
   | `slippage_bps` | adverse move of the fill price, in basis points |
   | `commission` | dollars per order |
   | `fees` | dollars per fill, for example regulatory fees |
   | `max_fill_quantity` | the most shares this fill may take |

2. **What they can read:**
   - a new `fill` namespace: `side` (`buy`, `sell`), `opens` (it raises the position), `order_type`, `session`, `quantity`, `price` (raw, before slippage) and `notional`;
   - `row`: the symbol's captured fields for the decision's data date, such as `adv20_dollar`, `atr_14_pct`, `volume` and `closeunadj`. The capture includes every field the costs read (0014);
   - literals.
   `param`, state and other symbols are not available. Costs belong to the run, not the strategy.
3. **A `pow` number node** joins the grammar, with both backends, so impact models such as `a + b × pow(fill.notional ÷ row.adv20_dollar, 0.5)` can be written.
4. **The fill model applies them** (0028 rule 4):
   - the filled quantity is min(order quantity, `max_fill_quantity`), and the rest expires as `partial` (0028 rules 2 and 6). Writing `fill.quantity` means no limit;
   - the price moves against the order by `slippage_bps`;
   - `commission` and `fees` are charged.
   Whether to re-order the rest is the strategy's rule: `order.last_status = "partial"`.
5. **Rates are stated, not built in.** SEC and FINRA fee rates change, so the author writes them, for example `if(fill.side = "sell", 0.0000278 × fill.notional, 0)`. The report echoes each expression and its totals.
6. **Version 1 cost objects stay valid.** They mean `slippage_bps` and `commission` as before, `fees` 0, and no fill limit. The report says so.

## Why

The Execution analyst on #114 could state only one slippage constant. It couldn't vary with size against ADV, price, volatility, entry or exit, or order type, and nothing capped participation. Fixed platform formulas would choose the model for the author. Expressions keep the author's choice and still reproduce exactly. Rejected: a strategy-side participation cap, which puts a simulation of the market into strategy semantics (the analyst's own objection).

## Calibration from `ext_price_5m` (not decided here)

A study would fit the coefficients that runs then write as literals. It needs:
- a symbol map from the archive to Sharadar (MarketParquet uses `-DELISTED` names);
- the opening bar's volume. MarketParquet 5-minute volume is incomplete after 2008, so Alpaca SIP bars from 2016 are the source;
- daily `open` versus the first bars' VWAP by participation bucket;
- splits aligned, because the archive is split-adjusted as of download.
Whether to run it is the owner's decision (#136).

## Consequences

- Spec: run cost schema version 2, the `fill` namespace and `pow`. The SigmaRail fill model from 0028, capture requirements, the report, and the MCP submit tool's schema.
- The brokerage named in the run spec (0007) but fixed by the backend is an implementation gap, tracked separately.
