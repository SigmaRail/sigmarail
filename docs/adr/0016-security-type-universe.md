# 0016. Classify instruments by security type and make equity universes explicit

- **Status:** Proposed
- **Date:** 2026-11-28
- **Context doc:** [strategy-expression-architecture.md §4.4 Queries](../architecture/strategy-expression-architecture.md#44-queries)
- **Issue:** [#37](https://github.com/SigmaRail/sigmarail/issues/37)

## Decision

1. The screener exposes a `security_type` field derived in SQL from Sharadar `category`:
   `common_stock`, `adr`, `etf`, `etn`, `cef`, `index`, `preferred`, `warrant`, `unit`, `other`, and `unknown` (blank category).
   The mapping is a versioned table in the warehouse, not code in a consumer.
2. Equity universes state their instrument scope in the document: a `security_type` filter in the Universe query's `where`.
   There is no hidden default filter in the compiler or query service.
3. Studio's new-universe template, the screen presets and the recipes start with `security_type IN ('common_stock', 'adr')`.
   Fund universes (for example the SPY reference strategy) select `etf` or `index` explicitly.
4. The linter warns when a Universe query filters or sorts on equity-only fields (`sector`, `industry`, `rs_rating`, fundamentals)
   without a `security_type` filter.
5. Sector summaries and charts group blank-sector rows by `security_type` ("Funds / ETFs", "Other instruments") and keep
   "Unknown / unclassified" only for `common_stock`/`adr` rows with no sector.

## Why

About half of the screener universe (6,413 of 12,739 names on 2026-10-28) is funds and other non-common instruments,
which have no SIC sector. They appear as "Unknown" and pass stock screens (238 of 956 Minervini Trend Template passes were ETFs).
Filtering on `sector IS NOT NULL` is not enough: 449 preferreds and baby bonds carry their issuer's sector.
An explicit filter keeps the document the single source of truth (§4.4) and keeps fund strategies such as SPY buy-and-hold valid
within version 1 scope ([0011](0011-version-1-scope.md)); a hidden default would change results without a document change.

## Consequences

- Existing saved screens are unchanged; the linter flags the ones that need a filter.
- `category` and `sector` come from a current-state backfill, so a `security_type` filter in a backtest uses today's
  classification for past dates. That look-ahead is accepted for version 1 and recorded in run inputs ([0014](0014-run-input-capture.md));
  point-in-time classification needs its own record.
- Tickers with a blank category (`unknown`) are investigated as a metadata join gap, not silently dropped.
