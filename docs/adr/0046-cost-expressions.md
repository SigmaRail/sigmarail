# 0046. A run's costs and fill limit are expressions over each fill

- **Status:** Accepted (2026-12-01, #172), by the Lead under the owner's standing rule
- **Date:** 2026-12-01
- **Context doc:** none. Refines [0007](0007-explicit-run-settings.md) (fees and slippage in the run spec), 0028 rule 4 (costs on fills) and rule 6 (`partial`, now in backtests too). Builds on 0003, 0004, 0014, 0015 and 0018. Issue #136.

## Decision

1. **Four terms in the run spec,** each an expression in the one grammar (0004). All are required, with no defaults (0007). They are evaluated per fill in this order:

   | Term | Reads `fill.` | Result |
   |---|---|---|
   | `max_fill_quantity` | `ordered_quantity` | the most shares this fill may take; `fill.ordered_quantity` means no limit |
   | `slippage_bps` | the above, plus `quantity` (filled), `price` (fill-model price, raw) and `notional` | adverse move of the price |
   | `commission` | the above, plus `fill_price` (after slippage) | dollars per order |
   | `fees` | the same as `commission` | dollars per fill, for example regulatory fees |

   Every term can also read `fill.side` (`buy`, `sell`), `opens` (raises the position), `order_type` and `session`. It can read `row`, the symbol's captured fields for the decision's data date (the capture includes what the costs read, 0014), and literals. `param`, state and other symbols are not available: costs belong to the run.
2. **Results:** each must be a known number ≥ 0, and `slippage_bps` ≤ 1,000. Otherwise the run fails, naming the term and the symbol, because a cost can't be guessed. Authors handle missing inputs with `coalesce` (0003). Basis rules apply (0015).
3. **`pow(base, exponent)`,** a new number node with Python and SQL backends (0018), allows impact models such as `a + b × pow(fill.ordered_quantity × fill.price ÷ row.adv20_dollar, 0.5)`. A negative base with a non-integer exponent gives unknown.
4. **The fill model applies them** (0028 rule 4). The unfilled rest expires, and `order.last_status` becomes `partial`. Re-ordering is the strategy's rule.
5. **Rates are stated, not built in.** For example, SEC fees: `if(fill.side = "sell", 0.0000278 × fill.notional, 0)`. The report echoes each expression and its totals. *(Amended 2026-12-24, accepted by the Lead (ADR 0065 rule 8).)* A sale the engine makes when a symbol delists is outside the fill model: no term is evaluated, it is charged 0, and totals count it as 0. Any other fill without recorded costs makes its terms unknown.
6. **Version 1 cost objects stay valid.** They mean:
   - `commission = max(commission_minimum, commission_per_share × fill.quantity)`;
   - `slippage_bps` as stated;
   - `fees = 0` and `max_fill_quantity = fill.ordered_quantity`.

## Why

On #114 the Execution analyst could state only one slippage constant, and nothing capped participation. Fixed platform formulas would choose the model for the author. Expressions keep the choice and still reproduce exactly. Rejected: a participation cap on the strategy side, which puts a simulation of the market into strategy semantics.

## Calibration from `ext_price_5m` (not decided here)

A study would fit coefficients that runs then write as literals. It needs:
- a symbol map from the archive to Sharadar (`-DELISTED` names);
- opening volume from Alpaca SIP bars from 2016, since the archive's 5-minute volume is incomplete after 2008;
- daily `open` against the first bars' VWAP by participation bucket;
- splits aligned, because the archive is split-adjusted as of download.
Running it is the owner's decision (#136).

## Consequences

- Spec: run cost schema version 2, the `fill` namespace for cost expressions only, and `pow`. Also the 0028 fill model, capture requirements, the report and the MCP submit schema.
- The brokerage named in the run spec but fixed by the backend (0007) is a separate implementation gap.
