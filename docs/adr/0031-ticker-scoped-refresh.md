# 0031. Refresh derived tables by ticker for restatements and by date for new sessions

- **Status:** Accepted (2026-12-01, #106); refresh range and detection refined by [0032](0032-refresh-from-action-date.md); detection table and full-history refresh superseded by [0068](0068-lineage-fingerprints.md) (Proposed)
- **Date:** 2026-12-01
- **Context doc:** [data-sources.md, Prices](../architecture/data-sources.md#prices-sep-stocks-and-sfp-funds)

## Decision

The nightly populate tracks two kinds of change separately:

| Change | Detected by | Refreshed |
|---|---|---|
| New sessions | Dates in the source with no rows in the target | Every ticker, new dates only. Rolling windows read their lookback from source tables. |
| Restated history | Tickers whose source `lastupdated` is newer than the target's for that ticker | Those tickers only, over their full history, with no age cap |

- **Per-ticker transforms** (`daily_metrics`, `daily_metrics_derived`, `ownership_signals_daily`, the `screener_*_daily` marts and similar) take a ticker list and refresh only the restated tickers.
- **Cross-sectional transforms** (ranks, breadth, group strength) refresh by date, over the dates where a restated ticker's inputs changed.
- **Freshness inputs.** A target's freshness is compared with its own declared inputs, not with `daily_metrics` regardless of lineage.
- **Rebuild timestamps.** A rebuild that changes no values does not make downstream tables stale.

## Why

Sharadar rewrites a ticker's whole `close` history after a split and its `closeadj` history after a cash dividend. On each of the last five downloads, 35–95 tickers had their 2025 rows restamped. The date-level freshness check reads that as "every date is stale", so each night it:

- recomputes every ticker for two years (1h 49m on 2026-11-30; 2h 25m before failing on 2026-11-27);
- restamps `daily_metrics`, which then marks every downstream mart stale;
- caps the search at 730 days, so older restatements never arrive. On 2023-06-01, `daily_metrics.closeadj` for AMGN is 194.27 against Sharadar's 193.16, last written 2026-08-27.

Refreshing by ticker gives the correct result for every date, at a cost proportional to what changed.

## Consequences

- Per-ticker transform views gain a ticker-list parameter, and each transform declares whether it is per-ticker or cross-sectional.
- The 730-day caps in freshness checks and `AUTO_RECALC_MAX_LOOKBACK_DAYS` are removed. The first run after the change refreshes every ticker restated since its last write.
- Tests use synthetic sources: a restated ticker refreshes all its dates and no other ticker, and a new session refreshes every ticker for that date only.
- `--start-date` and `--force-refresh` keep their meaning for manual runs.
