# 0057. The 50-day EMA is a stored metric, `ema50d`, not a history node

- **Status:** Proposed
- **Date:** 2026-12-03
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.3. Extends [0022](0022-structure-bands-and-extension.md)'s table; keeps [0039](0039-history-functions.md) rule 1 (five history nodes) unchanged. Issue #269 (MVP gap G4 on #267).

## Decision

1. **Add one stored metric.** It uses the same transform as 0022's EMAs:

   | Metric | Definition | Basis | Warm-up |
   |---|---|---|---|
   | `ema50d` | 50-session EMA of `close`; α = 2/51, seeded with the 50-session SMA of `close` on the ticker's 50th session | `split_adjusted` | 50 sessions |

2. **One EMA transform serves every stored EMA.** That means `ema21d`, `ema21d_high`, `ema21d_low` and `ema50d`. It is a recursive fold over the ticker's whole series, with its state carried across chunks (0022). Its length is a transform parameter. A new stored length still needs a record.
3. **No `ema` history node.** 0039's five nodes stay as they are, and `window` keeps `mean`, `max`, `min`, `sum` and `std`.

## Why

An EMA depends on every earlier session, back to its seed. A history node is bounded at 504 sessions (0039 rule 2), so it could only compute a truncated EMA. That is the fixed-window approximation 0022 forbids, and it would disagree with the stored `ema21d`. ClickHouse's `exponentialMovingAverage` decays by a half-life in time units and has no SMA seed, so it would not give 0022's formula either. A node would also recompute every ticker's full history on every query. 0039 already says a history expression that many strategies use is promoted to a stored metric. The 50-day line is a standard trailing level (R6 on #267), so this record promotes it.

Rejected:
- **An `ema` node with a length:** inexact under the 504-session bound, and costly on every query. It would also change accepted 0039 rule 1 for one consumer.
- **Keeping `sma50d` in place of the EMA:** that is a different rule. Authors who prefer the SMA keep using it.

## Consequences

- **Transforms:** the 0022 build (#77) and this metric share the recursive EMA transform. Whichever lands first builds it. `daily_metrics` gets a populated `ema50d` column, and `screener_price_tech_daily` and its `.entities.yaml` expose it. The NULL `ema30d` and `ema130d` columns are not part of this record.
- **Tests:** a parity test checks `ema50d` against a pandas reference (`ewm(alpha=2/51, adjust=False)` seeded with the SMA) on synthetic series. The series include a chunk boundary and a split restatement. The value is NULL before the 50th session (0003).
- **Refresh:** a restated ticker recomputes its whole series, which is ticker-scoped under 0031. Date-scoped refresh can't recompute a recursive metric from the action date alone.
- **Spec:** `fields.json` and `lineage.json` gain `ema50d` (basis `split_adjusted`) through `tools/build.py`. Changing the schema files refreshes `spec/sources.lock.json`, and the vendored LEAN subset is regenerated where it carries the field list.
- **Runtime:** no change. Rules read `row.ema50d` from the Universe query, and the run captures it as a query result (0014). A stop set from it is converted with `as_raw` (0043).
- **Production:** backfilling the column is a populate run, which needs the owner's approval.
