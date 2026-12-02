# 0039. History functions are Universe query nodes over each ticker's sessions

- **Status:** Accepted (2026-12-01, #143); §4's rule on `raw` inputs refined by [0049](0049-raw-history-inputs.md)
- **Date:** 2026-12-01
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2 ("Market-data functions are SQL-side nodes"). Builds on 0002, 0003, 0004, 0014, 0015, 0018 and 0034. Audit #142, row 1.

## Decision

1. **Five nodes**, each with an `sql` backend only. They are allowed in the Universe query's `fields`, `where` and `order_by`, and in `defs` the query uses. Rules read their results as ordinary `row` fields, as with `rank` (0034).

   | Node | Fields | Result |
   |---|---|---|
   | `lag` | `of`, `sessions` | `of` as of `sessions` sessions before the data date |
   | `window` | `fn` (`mean`, `max`, `min`, `sum`, `std`), `of`, `sessions` | `fn` over the `sessions` sessions ending at the data date |
   | `count` | `when` (bool), `sessions` | how many of those sessions `when` was true |
   | `since` | `when`, `sessions` | sessions since `when` was last true (0 = today); unknown if not within `sessions` |
   | `value_at` | `when`, `of`, `sessions` | `of` on the latest session within `sessions` where `when` was true |

2. **Sessions** are the ticker's own trading sessions in the screener, counted back from the decision's data date (0015). `sessions` is an integer literal or a declared `param`, from 1 to 504, so warm-up is bounded. Nodes may nest; the total lookback is capped at 504.
3. **Unknown values** (0003): if a ticker has fewer sessions than the window needs, or any input inside the window is unknown, the result is unknown. Authors who want gaps skipped write `coalesce` inside `of`.
4. **Basis** (0015): `lag`, `window` and `value_at` keep the basis of `of`, and `count` and `since` are scale-free. A `raw` price can't be an input, because a split inside the window would change it (refined by [0049](0049-raw-history-inputs.md): only a raw result is rejected). Use the `split_adjusted` or `total_return` field instead.
5. **Recipes, not nodes:**
   - crossover: `x > y` and `lag(x, 1) ≤ lag(y, 1)`;
   - N days in a row: `count(c, N) = N`;
   - setup, then a trigger within 10 sessions: `since(setup, 10)` is known and `highadj > value_at(setup, highadj, 10)`.
6. **Lowering and capture:** SigmaRail core lowers each node to a ClickHouse window function over the ticker's series (0018). The run captures the results, not the history (0014).

## Why

Today every new window needs a warehouse transform: `high_5d`, `high_90d`, `sma200_lag_30d` and `sma20d_crossover_up` exist, but a 20-day high or a 3-day streak doesn't. Design section 4.2 already put these functions in SQL, where they stay screenable (0002). Python history buffers in the runtime were rejected: they can't screen, and they would add state the capture doesn't hold.

## Consequences

- Spec node classes, generated schemas, `GetSigmaRailStrategyAuthoring` and Studio editors gain the five nodes.
- Stored fields such as `high_5d` stay. A history expression that many strategies use is promoted to a stored metric (design section 4.3).
- Market-data setups that last several days need no per-symbol state. State-driven memory (audit row 13) stays out until a strategy needs it.
