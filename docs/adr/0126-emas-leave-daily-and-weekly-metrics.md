# 0126. The stored EMAs leave daily_metrics and weekly_metrics, which read plain windows

- **Status:** Accepted (2026-12-16, #1272), by the owner's request below
- **Date:** 2026-12-16
- **Context doc:** [populate-lineage.md](../architecture/populate-lineage.md) sections 3–4. Builds rules 1 and 3 of the proposed [0124](0124-ema-state-tables.md) for the five stored EMAs and the `daily_metrics` and `weekly_metrics` rows of [0125](0125-metrics-column-groups.md) rule 1; uses [0068](0068-lineage-fingerprints.md) unchanged; keeps [0022](0022-structure-bands-and-extension.md) and [0057](0057-stored-ema50d.md) (exact recursion, the same values). Issues #1259, #1265.
- **Need:** owner, 2026-12-16: "finish the split in #1272: move the EMAs out of daily_metrics and weekly_metrics, and set both to plain windows … this a heavy handed approach, but this is a critical fix that needs to happen for us to get populate working again". After the 2026-12-16 price repair, `lookback: "all"` on both tables made every later piece of every downstream transform stale (400,000–550,000 pieces each), so the nightly populate could not finish.
- **Cost:** none added beyond #1272's two tables (`ema_daily`, `ema_weekly`): seven columns move out of two tables; one join each in `screener_price_tech_daily` and `weekly_metrics_derived`; one column-dropping schema run and one full build of the two EMA tables on staging.

## Decision

1. **The EMAs live only in their own tables.** `ema_daily` stores `ema21d` and `ema50d`; `ema_weekly` stores `ema12w`, `ema20w` and `ema26w`. Each is the same fold as before (α = 2/(N+1), the N-period SMA on the Nth row, NULL before it), extended from the ticker's stored previous row (`self_reach: 1`). `daily_metrics` drops `ema21d`, `ema50d`, `ema30d` and `ema130d`; `weekly_metrics` drops `ema12w`, `ema20w` and `ema26w`.
2. **Plain windows.** `daily_metrics` declares `lookback: 350` (the 350 sessions its rolling windows read before a chunk) and `weekly_metrics` declares `lookback: "406d"` (the 400 days it reads before the chunk's first Monday, plus that week). Neither reads its own stored values; each reads only its own `lastupdated` for the per-ticker freshness check.
3. **Readers join the EMA tables.** `screener_price_tech_daily` takes `ema21d` and `ema50d` from `ema_daily` on (ticker, date). `weekly_metrics_derived` takes `ema12w` and `ema26w` from `ema_weekly` on (ticker, week). The served columns, their Spec fields and their meanings do not change. `screener_price_tech_daily.ema30d` and `ema130d` stay, always unknown, as they are today.
4. **Removed fields.** `daily_metrics.ema30d` and `daily_metrics.ema130d` (always NULL, never built) leave the Spec with their columns, on the owner's request quoted above (0125 rule 4). The other removals in 0125 rule 4 still wait.
5. **Migration.** The schema load runs once with `--drop-extra-columns`, the two EMA tables are built from their first bar, and the readers rebuild. The build is accepted only when the rebuilt EMAs equal the values stored before the move, to 0068's fingerprint rounding.

## Why

An EMA's stored value changes for hundreds of sessions after any earlier bar changes: a difference shrinks only by (N−1)/(N+1) a session. Inside a wide table, that one fold made the whole table declare `lookback: "all"`, so one restated bar rebuilt every later piece of the table and of everything downstream of it. In a narrow table the same chain is cheap, and it ends once a rebuild stores the same values. Keeping the EMAs in place with `self_reach` was rejected: the chain would still rebuild about 920 sessions of the wide table for `ema50d`. A fixed warm-up window was rejected (0022).

## Consequences

- A restatement now rebuilds `daily_metrics` for 350 sessions after the changed bar and `weekly_metrics` for 406 days. The EMA tables carry the long chain on their own.
- `macd_signal` stays in `weekly_metrics_derived`, which keeps `lookback: "all"` for it and for its stage state; 0124 rule 1 moves it later. `screener_price_tech_daily` keeps `lookback: "all"` until 0125 rule 2.
- 0124's open choices stay open: the table names, and its closed-form versus `arrayFold` question (rule 2). #1272 builds the closed form from a stored anchor, and its tests require a seeded run to equal a full run to fingerprint rounding.
- A new stored EMA length is added to `ema_daily` or `ema_weekly`, never to `daily_metrics` or `weekly_metrics`.
