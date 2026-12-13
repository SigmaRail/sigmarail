# 0053. Long ranges aggregate every session in a calendar bucket; no single day stands for a bucket

- **Status:** Accepted (2026-12-02, #258), by the Lead (ADR 0048); the sector-range reader replaced by [0114](0114-condition-counts-every-session.md) ([0113](0113-one-v3-query-for-screener-and-universe.md) rule 7)
- **Date:** 2026-12-02
- **Context doc:** [strategy-expression-architecture.md §4.3 Metrics](../architecture/strategy-expression-architecture.md#43-metrics). Builds on 0003, 0051 and 0052. Issue #257.

## Decision

1. **Resolution.** A request names its bucket: `session`, `week`, `month`, `quarter` or `year`. When it names none, the endpoint picks the finest bucket with at most 260 points, today's `MAX_POINTS`. Buckets are calendar periods. Each point carries `bucket_start`, `bucket_end`, its last session and `sessions`, the number of sessions inside the requested range.
2. **Every session in the bucket counts.** Each component has one aggregation rule:

   | Component | Bucket value |
   |---|---|
   | `members` | mean over the bucket's sessions, plus `members_min` and `members_max` |
   | sector members | mean over sessions |
   | sector share | the sector's member-days ÷ all member-days in the bucket |
   | `entries`, `exits`, `ew_unpriced` | sum |
   | `ew_return` | product of `1 + ew_return` over sessions where it is known, minus 1; `ew_known_sessions` counts those sessions |
   | `rs_rating_p*` | quantiles of every member-day's `rs_rating`, read from membership joined to the screener |
   | `classification_pit_members` | member-days with the flag ÷ member-days, as a share |
   | on-demand means (0052 rule 5) | mean over member-days with a known value, with the known count |

   A session with no members adds no member-days and counts in `sessions`. Every value is stored per session, so a range's first session uses its stored `ew_return`, which already reads the prior session.
3. **Partial buckets.** The first and last buckets cover only the sessions inside the range, and their `sessions` say so. They are drawn as they are, not scaled.
4. **No point sampling.** No series reports one session's value as a bucket's value. `sample_sessions` and `max_points` in `universe_v3_results.py` are removed along with the per-session re-runs.
5. **Evaluation conventions.** These rules describe how Studio and the API summarise a screen. They aren't strategy behaviour, and rules don't read them (0052 rule 3). Charts label each one where it is shown, for example "share = sector member-days ÷ member-days" or "quantiles over all member-days".

## Why

A 29-year chart drawn from 60 sampled days is noise: each point is one day's snapshot, and lines join days months apart. Means over sessions keep counts comparable across buckets of different length. Weighting shares by member-days stops a quiet week from counting as much as a busy one. Quantiles over pooled member-days give the true distribution, which an average of daily quantiles does not. Calendar buckets line up with weekly and monthly price bars on the same axis.

## Consequences

- The Universe history endpoint takes a `bucket` and returns the fields above. Studio sends it and labels the resolution.
- `GetSigmaRailScreenSectorRange` and the v3 history read the stored rollup. Quantiles and on-demand means read membership.
- Two layout fixes are Studio work under #255 and outside this record: the "As of" date should show the screen date, and the membership pane should be clipped to a ticker's first bar.
