# Reference strategy: daily momentum, expected results

**Status:** Accepted acceptance test for implementation step 6. Proves cross-sectional ranking, the allocation step, exits, slot reuse in one session and missing history.

## Document (summary)

| Slot | Configuration |
|---|---|
| Metric | `mom_12_1` = closeadj(t−21) ÷ closeadj(t−252) − 1; total-return basis; minimum history 252 sessions |
| Universe | screener, `closeunadj ≥ 10`, `dollar_volume_20d ≥ 20M`, `mom_12_1 > 0`; fields include `mom_rank` = cross-sectional rank of `mom_12_1` among query rows, 1 = highest; order `mom_12_1` desc, `ticker` asc; limit 100 |
| Alpha | `true` → insight up, 1 day |
| Portfolio rules | `p1`: not `pos.is_open` and not `order.is_pending` → `target_weight` 0.475. `p2`: `pos.is_open` and (not `row.in_universe` or `row.mom_rank > 3`) → `exit` |
| Allocation | order `mom_rank` asc; `max_positions` 2; `max_weight` 0.475; `max_exposure` 0.95; `cash_buffer` 0; `overflow` skip |
| Risk | explicit `none` |
| Execution | `true` → market on open; sells are submitted before buys |

Held symbols always get a row from the same query fields, with `row.in_universe` false when the filter or limit drops them ([ADR 0013](../../adr/0013-portfolio-allocation.md)).

## Fixture assumptions

Cash $100,000.00; no fees or slippage; whole shares, floor(weight × equity at the previous close ÷ previous raw close). Exits free their slot and weight for the same session's allocation. Ticker E has 200 sessions of history, so `mom_12_1` is unknown and E never qualifies; diagnostics count it daily.

| Data date | Ranks (`mom_rank`) | Raw closes |
|---|---|---|
| D0 | A 1, B 2, C 3, D 4 | A 100.00, B 50.00, C 40.00, D 20.00 |
| D1 | B 1, C 2, A 3, D 4 | A 102.00, B 51.00, C 41.00 |
| D2 | C 1, B 2, D 3, A 4 | A 103.00, B 52.00, C 42.00 |
| D3 | — | B 53.00, C 43.00 |

Opens: D1 A 101.00, B 50.50; D3 A 103.50, C 42.50.

## Expected results

| Session | Portfolio and allocation | Orders and fills | State after the close |
|---|---|---|---|
| D1 | `p1` matches A, B, C, D; allocation adds A and B (ranks 1, 2), skips C and D for `max_positions` | buy A 475 = floor(47,500 ÷ 100) @ 101.00 = $47,975.00; buy B 950 @ 50.50 = $47,975.00 | cash $4,050.00; equity $100,950.00 |
| D2 | A rank 3, so `p2` does not match; C and D skipped for `max_positions` | none | equity 475 × 103 + 950 × 52 + 4,050 = $102,375.00 |
| D3 | `p2` exits A (rank 4); slot freed; allocation adds C (rank 1), skips D | sell A 475 @ 103.50 = $49,162.50; buy C 1,157 = floor(0.475 × 102,375 ÷ 42) @ 42.50 = $49,172.50 | cash $4,040.00; equity 950 × 53 + 1,157 × 43 + 4,040 = $104,141.00 |

## Checks

- Each session's allocation trace states why each candidate was added or skipped.
- E appears in diagnostics as an unknown `mom_12_1`, never in results or orders.
- No order is submitted for a symbol with a pending order.
- Cash, position value and equity reconcile to $0.01 every session.
