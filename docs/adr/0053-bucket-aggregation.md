# 0053. Long ranges aggregate every session in a calendar bucket; no single day stands for a bucket

- **Status:** Proposed
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.3 Metrics](../architecture/strategy-expression-architecture.md#43-metrics). Builds on 0051 and 0052. Issue #257.

## Decision

1. **Resolution.** A request names its bucket: `session`, `week`, `month`, `quarter` or `year`. The endpoint may pick the finest bucket that fits a point budget. Buckets are calendar periods. Each point carries `bucket_start`, `bucket_end`, its last session and `sessions`, the number of sessions inside the requested range.
2. **Every session in the bucket counts.** Each component has one aggregation rule:

   | Component | Bucket value |
   |---|---|
   | `members` | mean over the bucket's sessions, plus `members_min` and `members_max` |
   | sector share | the sector's member-days ÷ all member-days in the bucket |
   | sector members | mean over sessions, as for `members` |
   | `entries`, `exits`, `ew_unpriced` | sum |
   | `ew_return` | compounded: product of `1 + ew_return`, minus 1 |
   | `rs_rating_p*` | quantiles of all member-days' `rs_rating`, read from membership joined to the screener |
   | `fwd_ret_*_mean` | mean over member-days |
   | `classification_pit_members` | member-days with the flag ÷ member-days, as a share |

   A session with no members adds zero member-days and counts in `sessions`.
3. **Partial buckets.** The first and last buckets cover only the sessions inside the range, and their `sessions` say so. They are drawn as they are, not scaled.
4. **No point sampling.** No series reports one session's value as a bucket's value. `sample_sessions` and `max_points` in `universe_v3_results.py` are removed with the per-session re-runs.
5. **On-demand aggregates** (0052 rule 4) follow the same rules: sums and means over member-days, and quantiles over the pooled member-days.

## Why

A 29-year chart from 60 sampled days is noise: each point is one day's snapshot, and lines connect days months apart. Means over sessions keep counts comparable across buckets of different length. Weighting shares by member-days stops a quiet week from counting as much as a busy one. Quantiles from pooled member-days are the true distribution. An average of daily quantiles is not. Calendar buckets line up with price bars on the same axis.

## Consequences

- The Universe history endpoint takes a `bucket` and returns the fields above. Studio sends it and labels the resolution.
- `GetSigmaRailScreenSectorRange` and the v3 history read the stored rollup. Quantile buckets read membership.
- The "As of" date and clipping the membership pane to a ticker's first bar are Studio layout work (#255), outside this record.
