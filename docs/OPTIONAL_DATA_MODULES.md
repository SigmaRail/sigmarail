# Optional data modules

SigmaRail's default contract remains the Sharadar-derived core. External and
provider-backed domains are packaged as opt-in schema modules; selecting a
module adds its tables and views to the configured database without adding
columns to core tables.

| Module | Domain | Tables | External data packaged? |
| --- | --- | --- | --- |
| `analyst_estimates` | Analyst consensus, reported actuals, daily projection | `ext_analyst_estimates_analyst_consensus_asof`, `ext_analyst_estimates_analyst_actuals`, `ext_analyst_estimates_screener_estimates_daily` | No |
| `aaii` | Weekly investor sentiment survey | `ext_aaii_sentiment_survey` | No |
| `etf` | ETF classifications/holdings, index proxies | `ext_etf_etf_classifications`, `ext_etf_etf_holdings_snapshot`, `ext_etf_etf_sector_weights_snapshot`, `ext_etf_index_proxy_catalog` | No |
| `macro` | Daily macroeconomic series and regime labels; daily FRED rate series | `ext_macro_economic_daily`, `ext_macro_rates_daily` | No |

The module SQL describes storage contracts and views. It contains no provider
observations, credentials, downloaded files, or curated holdings rows. Core
tables remain unchanged. These schemas correspond to existing SigmaRail source
integrations: AAII's weekly sentiment survey, a public Dolt dataset of
Street earnings consensus and actuals, Yahoo Finance ETF holdings and sector
weights, and FRED CPI-U and real GDP series. Their ingestion paths are being
consolidated into this repository. The analyst dataset is documented as CC BY-SA
4.0 and is not a licensed Zacks or Nasdaq feed.
See the [SigmaRail README](../README.md#data-providers-and-storage) for the
source list and access notes. The module manifests and table contracts are in
`src/sigmarail/sql/extensions/`; regenerate contracts after SQL changes with:

```bash
python tools/generate_extension_contracts.py
python tools/generate_extension_contracts.py --check
```

Preview or apply an optional schema explicitly:

```bash
sigmarail-schema --module macro
sigmarail-schema --module macro --apply
sigmarail-schema --module aaii --module etf --apply
```

Populate remains core-only unless a module is selected. When selected, only
transform targets declared in the combined core and module contracts are
eligible for `--metrics all` or `--rebuild`:

```bash
sigmarail-populate --module analyst_estimates --metrics all
```

`--rebuild --metrics <tables>` builds each named table again from its view, into
a new table `<table>_rebuild` beside the old one; a view built by date range runs
a quarter at a time, oldest first. `--metrics` is required and `all` is refused.
The old table stays readable until the new one is complete. The run prints both
tables' key counts, swaps the new table in and records its pieces as built. The
old rows stay as `<table>_before_rebuild` until the next rebuild of that table.
Tables are rebuilt one after another in the order populate builds them. When one
fails, the run stops: the tables after it are not touched, and the tables before
it stay swapped in. Read the failure message for the failed table's state, since
a failure during or after the swap can clear its build state or leave the new
table in use. Stored screens are refreshed for every table swapped in. A new
table with no rows never replaces an old one that has some. If `<table>_rebuild`
already exists, the rebuild is refused, since it may hold the only copy of older
rows: check it and drop it first. Loaded data and point-in-time snapshot tables
are refused.

Provider ingestion is a separate operation from schema installation. This
SigmaRail release packages the schema contracts; loader consolidation is in progress.
The existing sources and their access terms still apply during the migration.
Nothing is downloaded or loaded by `sigmarail-schema` or `sigmarail-populate`
unless an explicit data load command is invoked.

The leveraged ETF surrogate catalog is intentionally excluded here: it maps
securities to trading instruments and belongs with a trading/strategy layer,
not the market-data schema.

Macro calculations based on latest revised public series are not point-in-time
safe for historical strategy evaluation. A future macro loader must either
preserve release/vintage dates or clearly label latest-vintage output as
exploratory, and should not silently present revised values as historical
availability.

### Daily FRED rate series

`ext_macro_rates_daily` holds one row per FRED series and date (`date`, `series_id`,
`value` in percent as FRED publishes it, `available_date`, `loaded_at`). The nightly
update loads it as its "FRED rates" step, after populate; a failure there is logged as
a warning and the update still exits 0. Series come from `SIGMARAIL_FRED_SERIES`
(comma-separated FRED IDs), and default to `DGS2`.

```bash
python -m sigmarail.features.macro rates --mode prod                 # dry run: fetch and count
python -m sigmarail.features.macro rates --mode prod --write         # load the configured series
python -m sigmarail.features.macro rates --mode prod --series DGS2 --write
```

The first load fetches the whole history. Later loads fetch from 10 days before the
latest stored date and write every fetched row again with a new `loaded_at`; the table is
a `ReplacingMergeTree(loaded_at)`, so after `FINAL` each series and date has one row, and a
missed night fills itself on the next run.

FRED lists a weekday on which the bond market published nothing (a holiday) without a
value. Those rows are not stored. `available_date` is the first weekday after `date` that
the series lists with a value, so a Friday value before a Monday holiday is available on
Tuesday. For the newest row the following weekday is not published yet; it gets the next
weekday, and the next run re-derives it.

The Federal Reserve has posted each value by 4:15 pm ET on its `available_date`, after the
close. A rule that decides on a session reads only rows whose `available_date` is before that
session, whether it acts at the close or before the open. The query API refuses `as_of_date`
on this dataset; read a date range on `date` and filter `available_date`.

`sigmarail.features.macro.load()` (the CPI and GDP table) rebuilds the whole daily history
on each run and swaps it in, so running it twice leaves one row per day.
