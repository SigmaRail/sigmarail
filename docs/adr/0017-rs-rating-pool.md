# 0017. Rank relative strength within an instrument pool

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md §4.3 Metrics](../architecture/strategy-expression-architecture.md#43-metrics)
- **Issue:** [#37](https://github.com/SigmaRail/sigmarail/issues/37)

## Decision

`rs_rating` version 2 ranks each instrument against its own pool on each date:

| Pool | Members |
|---|---|
| `stocks` | `security_type` in `common_stock`, `adr` ([0016](0016-security-type-universe.md)) |
| `funds` | `etf`, `etn`, `cef`, `index` |

Other security types get a NULL `rs_rating`. The pool is a stored column on `relative_strength_ranks`.
Version 1 (one shared percentile over stocks and funds) stays available for comparison until version 2 is validated.

## Why

Today `relative_strength_ranks` computes one percentile per date over every row in `relative_strength_base`, which
includes about 6,000 funds. A stock's rating therefore depends on how many funds trade that day, and IBD-style
thresholds such as "RS ≥ 70" do not mean what researchers expect. The `pool` column already exists and is documented
as informational for future fund-segmented RS.

## Consequences

- The RS transforms (`48`–`50` schema files) partition percentile windows by pool; history is recomputed.
- Metrics built on `rs_rating` (Minervini scores, sector RS summaries, `industry_group_rank`) change and are re-validated
  against version 1 over history before the switch, as §4.3 Promotion requires.
- Backtests cite the `rs_rating` version they used.
