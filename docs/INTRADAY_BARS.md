# Five-minute bars

SigmaRail keeps five-minute bars from two vendors in one table, `ext_price_5m`, outside the
Sharadar-owned core schema. Each row is stored as the vendor delivered it. The columns `source`,
`feed`, `adjustment` and `asset_type` say what a row is, and they are part of the key, so both
vendors' bars for the same symbol and time can sit side by side.

Sharadar's daily bar stays the authority for daily open, high, low, close and volume. What the
two vendors' bars mean, and how they differ, is in
[data-sources.md](architecture/data-sources.md#five-minute-bars).

## Tables

Preview the DDL, then apply it to the selected database:

```sh
sigmarail-intraday-schema --mode prod
sigmarail-intraday-schema --mode prod --apply
```

- `ext_price_5m`: the bars. `timestamp_utc` is the bar's start in UTC and `session_date` is its
  New York calendar date. Extended hours are kept (04:00 to 20:00 New York time).
- `ext_price_5m_load_log`: one row per completed unit of work, a file for MarketParquet or a
  session for Alpaca. Both loaders skip logged units, so an interrupted run can be started again.
- `ext_alpaca_market_calendar`: regular-session open and close per date, including early closes.
  The definition matches the [Alpaca extension](ALPACA_INTRADAY.md).

`ext_price_5m` is a `ReplacingMergeTree`: loading a bar again replaces the earlier row with the
same key. Read it with `FINAL` when exact counts matter.

The nightly update's optimize pass skips `ext_price_5m` and leaves it to ClickHouse's background
merges. Forcing a merge of each of its monthly partitions added about forty minutes to the update.

## MarketParquet archive

The archive is one Parquet file per trading day under `stock_5min/` and `etf_5min/`. The loader
sends each file to ClickHouse, which parses it. It changes one thing: the files label New York
wall-clock times as UTC, and the loader stores the true UTC instant. Prices and volume stay
split-adjusted, marked `adjustment = 'split'` with the download date in `adjusted_as_of`, because
the adjustment goes stale at the next split.

The archive lists 75 symbols in both its stock and its ETF file on the same day, between 2019
and 2026, and some of them are different securities. The file's `asset_type` (`Stock` or `ETF`)
is stored and is part of the key, so neither bar replaces the other. Alpaca supplies no asset
type, so its rows leave the column empty.

```sh
sigmarail-load-intraday marketparquet --mode prod --adjusted-as-of 2026-11-30
sigmarail-load-intraday marketparquet --mode prod --adjusted-as-of 2026-11-30 --write
```

Without `--write` the command only reports how many files are pending. `--root` names the folder;
in the data-updater container it defaults to the mounted archive (`SIGMARAIL_MARKETPARQUET_ROOT`).

## Alpaca

The Alpaca loader fetches each session's bars from 04:00 to 20:00 New York time, as traded
(`adjustment = 'raw'`), from the consolidated feed (`feed = 'sip'`). Alpaca's free plan serves
that feed for requests that end at least 15 minutes in the past, and its history starts in 2016.

```sh
sigmarail-load-intraday alpaca --mode prod --start-date 2016-01-04 --end-date 2026-11-27 --write
sigmarail-load-intraday alpaca --mode prod --recent-days 7 --write
```

- **Symbols.** Every request is read as of its session date (Alpaca's `asof`), so each bar is
  stored under the symbol its security traded under that day: Meta Platforms is `FB` before
  2022-06-09 and `META` after. For each session the loader asks for the symbols already stored
  for that date, which is MarketParquet's list with the `-DELISTED` suffix removed. MarketParquet
  files a security's history under a later symbol, so the loader also reads Alpaca's ticker
  renames and walks them back from each archive symbol to the date: `GEN` in 2016 is asked for as
  `SYMC` as well. For a delisted symbol only renames up to its last archive session are walked, so
  a ticker reused later by another company is not followed. Both names are requested, because
  the archive sometimes keeps a name that another security held on the date; every bar Alpaca
  returns is still the security that traded under that symbol that day. Matching Alpaca rows to
  archive rows needs a same-day price comparison, not the symbol alone. Renames Alpaca does not
  record, such as `TASR` to `AAXN` in 2017, are missed. The renames and each archive symbol's
  last session are read once per run, and only when a session has archive rows, so runs over
  sessions after the archive ends skip them. Alpaca's current listings on the consolidated tape
  are added to every session's list: the archive leaves out about 10% of the symbols Alpaca has,
  mostly thinly traded ones (11,501 to 12,089 stored against 13,232 listed in late November
  2026). Because requests are read as of the session date, a listed symbol returns only what
  traded under it that day, or nothing. Securities that are neither in the archive nor listed
  today are not requested, so load the archive before backfilling history. `--symbols` loads an
  explicit list, read as of each session date, without marking the session done.
- **Order and resuming.** Sessions load newest first, one at a time, and each completed session
  is logged. `--max-sessions` bounds a run.
- **Today's session.** A session whose window has not passed the 15-minute delay is loaded as far
  as allowed and left unlogged, so the next run completes it.
- **Pace.** A full session is about 620,000 bars in about 230 requests. The free plan allows 200
  requests a minute, so the history from 2016 takes about two days of continuous running.

## Market calendar

The bar loaders write `ext_alpaca_market_calendar` rows only for the sessions in their date range.
The `calendar` command loads the calendar alone, with no bars, for any range Alpaca serves
(1970 to 2029):

```sh
sigmarail-load-intraday calendar --mode prod --start-date 2000-01-01 --end-date 2018-12-31
sigmarail-load-intraday calendar --mode prod --start-date 2000-01-01 --end-date 2018-12-31 --write
```

Without `--write` it reports the sessions found, the first and last, and the early closes, and
opens no database connection. The table keeps the newest row per session date (read it with `FINAL`), so a range can be loaded again.

## Credentials and the data-updater

On a workstation, pass `--studio-profile-id`; the key pair is read from the OS credential vault
entry `sigmarail-studio/broker/<profile UUID>`, as the Alpaca extension does.

The Docker data-updater receives the key pair the way it receives its ClickHouse and Sharadar
credentials. `scripts/data-updater.sh` reads the profile from the Keychain when it starts the
container, and Compose grants it only as the file `/run/secrets/alpaca_credentials`. The profile
ID, which is not a secret, comes from `SIGMARAIL_ALPACA_PROFILE_ID` or from the one-line file
`~/Library/Application Support/sigmarail/alpaca-profile-id`. With no profile configured the
secret is `{}` and the Alpaca step is skipped.

The same script mounts the archive folder read-only at `/mnt/marketparquet`. The folder defaults
to `<workspace>/data/marketparquet`; set `SIGMARAIL_MARKETPARQUET_DIR` to use another.

When credentials are configured, the scheduled daily update loads the last seven days of Alpaca
sessions after the Sharadar load and the metric population. It runs even when the metric
population fails. A failure in that step is reported and does not fail the Sharadar update.

## What is not here

No query projection, metric or strategy input reads this table yet. The session vectors proposed
in pull request #91 would be built from it. Vendor symbols are not
mapped to Sharadar tickers; that mapping needs a same-day price and volume match, because the
vendors name delisted and renamed companies differently.
