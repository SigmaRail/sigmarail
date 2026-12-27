# 0012. Position, order and account state

- **Status:** Accepted
- **Date:** 2026-11-28
- **Refined by:** [0150](0150-always-on-paper-container.md) (2026-12-27, #1543, the owner): on paper, SigmaRail's saved account is authoritative, since LEAN's own broker keeps none.
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), sections 4.5 and 4.6

## Decision

State services own all state that depends on the strategy's own actions. Rules read it through namespaces and never write it; it changes only through fills, corporate actions and slot effects. Prices are raw traded prices (ADR 0015).

| Namespace | Fields (version 1) |
|---|---|
| `pos` (open position, one aggregate per symbol) | `is_open`, `quantity`, `entry_price`, `entry_date`, `days_held` (sessions), `last_price`, `highest_price`, `lowest_price` (since entry, closes), `return`, `weight`, `initial_stop`, `stop`, `r` = (last − entry) / (entry − initial_stop), unknown without `initial_stop` |
| `sym` (per symbol, survives closes) | `cooldown_active`, `days_since_exit`, `exit_count` |
| `order` (per symbol) | `is_pending`, `pending_quantity`, `last_status` (`none`, `submitted`, `partial`, `filled`, `rejected`, `canceled`), `days_since_reject` |
| `acct` | `equity`, `cash`, `cash_pct`, `buying_power`, `invested_weight`, `positions_count`, `slots_free` (from ADR 0013's `max_positions`) |

- **No tranches in version 1.** A trim reduces `quantity`; staged exits are rules using `pos.r` and `once` with scope `position`.
- **Resets.** A full close clears `pos` and every `once` with scope `position`; `sym` keeps exit history.
- **Live.** State is persisted per deployment after each decision and fill. On restart, positions and open orders are reloaded from the broker, which is authoritative, and derived fields (`entry_date`, `initial_stop`, `highest_price`, cooldowns) are restored from the persisted state. A mismatch halts the deployment with a reconciliation error instead of guessing.

## Why

Today this state lives inside the swing risk model and the portfolio models, with different field sets per model (`position_bindings.py`, `pcm_bindings.py`), and live mode has no restart or broker reconciliation.

## Consequences

Backtest and live use the same service; backtest keeps it in memory. Fields are added only through a new record.
