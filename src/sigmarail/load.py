"""
Command-line interface for loading data into ClickHouse.
"""

import json
import logging
import argparse
import os
import re
import zipfile
from datetime import datetime, timedelta, date
from functools import partial
from pathlib import Path
from typing import Optional, Callable, Dict, Any, List, Sequence, Set, Tuple
import pandas as pd

from sigmarail.database import load_single_csv
from sigmarail.database import get_client, optimize_tables
from sigmarail.config import (
    app_config,
    create_shared_parser,
    get_data_config,
    get_database_config,
    get_project_root,
    get_sharadar_config,
    process_shared_args,
)
from sigmarail.sharadar_client import (
    TICKERS_QUERY_TABLE,
    download_table_with_pagination,
    read_served_text,
    read_vendor_csv,
    write_vendor_csv,
)
from sigmarail.price_adjustment import (
    PRICE_TABLES,
    Report,
    check_joins,
    check_recent,
    finish_open_runs,
    load_prices,
    price_writer,
)

logger = logging.getLogger(__name__)

# ADR 0024, "Consequences": each daily load fetches the window of any newly
# renamed symbol and applies the day's renames. Renames dated within this many
# days are checked on each load, so a missed or failed night is caught up and a
# refused rename is reported again until it ages out.
RENAME_LOOKBACK_DAYS = 30
RENAME_TABLES = {"actions", "sep", "sfp"}
# ADR 0132: the same step for the stored fundamentals. The vendor serves about
# the last five years, so an older rename's new symbol has nothing to fetch.
FUNDAMENTALS_RENAME_TABLES = {"actions", "sf1", "daily", "metrics", "sf2", "sf3", "sf3a", "events"}
FUNDAMENTALS_SERVED_DAYS = 5 * 365


def _redact_sensitive_text(value: object) -> str:
    """Remove credentials embedded in provider request URLs before logging."""
    return re.sub(
        r"(?i)([?&]api_key=)[^&\s]+",
        r"\1[REDACTED]",
        str(value),
    )


def parse_ticker_list(values: Optional[Sequence[str]]) -> List[str]:
    """Normalize CLI/API ticker args (comma-separated and/or repeated)."""
    if not values:
        return []
    out: List[str] = []
    seen: set[str] = set()
    for raw in values:
        for part in str(raw).split(","):
            ticker = part.strip().upper()
            if ticker and ticker not in seen:
                seen.add(ticker)
                out.append(ticker)
    return out


def _ticker_slug(tickers: Sequence[str]) -> str:
    items = [t.strip().upper() for t in tickers if t and str(t).strip()]
    if not items:
        return "tickers"
    if len(items) == 1:
        return items[0]
    if len(items) <= 3:
        return "_".join(items)
    return "_".join(items[:3]) + f"_x{len(items)}"


def earliest_date_from_csv(csv_path: Path, date_field: Optional[str]) -> Optional[str]:
    """
    Return the earliest value of *date_field* in a downloaded CSV.

    Used in the download summary so populate start-date can be validated against
    what was actually fetched in this run.
    """
    if not date_field or not csv_path.is_file():
        return None
    try:
        if csv_path.stat().st_size == 0:
            return None
        series = read_vendor_csv(csv_path, usecols=[date_field], dtype=str)[date_field]
        if series.empty:
            return None
        return str(series.min())
    except (ValueError, KeyError, pd.errors.EmptyDataError) as exc:
        logger.debug("Could not read earliest date from %s: %s", csv_path, exc)
        return None


def _join_parts(output_path: Path, parts: Sequence[Path]) -> int:
    """Join per-request part files into ``output_path`` as served text, then remove the parts.

    The rows are appended unchanged under one header (``write_vendor_csv``), so no value is
    parsed and written back.
    """
    try:
        present = [p for p in parts if p.is_file() and p.stat().st_size > 0]
        return write_vendor_csv(output_path, (read_served_text(p) for p in present))
    finally:
        _remove(parts)


def _remove(parts: Sequence[Path]) -> None:
    for part in parts:
        part.unlink(missing_ok=True)


def format_download_earliest_date(
    earliest: Optional[str], *, has_date_field: bool
) -> str:
    if not has_date_field:
        return "n/a"
    return earliest if earliest else "-"


def _to_day(value: Any) -> date:
    """The calendar day of a watermark that ClickHouse returns as a date or a datetime."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def get_incremental_download_params(table_name: str) -> Dict[str, Any]:
    """
    Get API parameters for incremental download based on last database update.

    Args:
        table_name: The table name (e.g., 'SEP', 'SF1')

    Returns:
        Dictionary of API parameters for incremental download
    """
    try:
        client = get_client()
        if not client:
            logger.warning(f"Could not get database client for {table_name}, will download all data")
            return {}

        # Get the latest date field timestamp from our database
        date_field = DataLoader.SHARADAR_TABLES[table_name]['date_field']

        # Source tables without a date field cannot use an incremental watermark.
        if not date_field:
            logger.info(f"No date field configured for {table_name}, will download all data")
            return {}

        query = (
            f"SELECT max({date_field}) FROM "
            f"{get_database_config().database}.{table_name.lower()} FINAL"
        )
        if table_name.lower() in PRICE_TABLES and date_field == "lastupdated":
            # The vendor stamps a price row at midnight. Rows an older rescale wrote carry
            # the time it ran; the watermark is the vendor's, so those are not read.
            query += f" WHERE {date_field} = toStartOfDay({date_field})"
        result = client.query(query)
        latest_db_update = result.result_rows[0][0] if result.result_rows and result.result_rows[0][0] else None

        if not latest_db_update:
            logger.info(f"No existing data found for {table_name}, will download all data")
            return {}

        # Start on the watermark's own day, not the day after. Sharadar stamps lastupdated (and
        # dates) by day and keeps publishing rows for that day until evening, so a load that ran
        # earlier that day would otherwise skip the rest of the day's rows for good: a 13:52 load
        # on 2026-12-09 lost most of 12-09's prices. Every source table is a ReplacingMergeTree,
        # so the rows read again replace their copies.
        start_date = _to_day(latest_db_update).strftime('%Y-%m-%d')
        logger.info(f"Found existing data for {table_name} up to {latest_db_update}, downloading from {start_date}")

        # Use the configured date field for incremental download
        if date_field:
            return {f"{date_field}.gte": start_date}

        return {}

    except Exception as e:
        logger.warning(f"Error getting incremental parameters for {table_name}: {e}, will download all data")
        return {}


#: The downloaded files of each table, plain or gzipped, in the order they load. ``actions`` comes before the prices,
#: whose adjustments are checked against it (ADR 0131).
FILE_PATTERNS = {
    "SHARADAR_ACTIONS_*.csv*": "actions",
    "SHARADAR_DAILY_*.csv*": "daily",
    "SHARADAR_EVENTS_*.csv*": "events",
    "SHARADAR_METRICS_*.csv*": "metrics",
    "SHARADAR_SEP_*.csv*": "sep",
    "SHARADAR_SF1_*.csv*": "sf1",
    "SHARADAR_SF2_*.csv*": "sf2",
    "SHARADAR_SF3_*.csv*": "sf3",
    "SHARADAR_SF3A_*.csv*": "sf3a",
    "SHARADAR_SF3B_*.csv*": "sf3b",
    "SHARADAR_SFP_*.csv*": "sfp",
    "SHARADAR_SP500_*.csv*": "sp500",
    "SHARADAR_TICKERS_*.csv*": "tickers",
}


class DataLoader:
    """A class to handle data loading operations for ClickHouse."""

    SHARADAR_TABLES = {
        'SEP': {'date_field': 'lastupdated'},
        'SF1': {'date_field': 'lastupdated'},
        'ACTIONS': {'date_field': 'date'},
        'TICKERS': {'date_field': 'lastupdated'},
        'DAILY': {'date_field': 'date'},
        'SF3': {'date_field': 'date'},
        'SF3A': {'date_field': 'date'},
        'SF3B': {'date_field': 'date'},
        'EVENTS': {'date_field': 'date'},
        'METRICS': {'date_field': 'lastupdated'},
        'SF2': {'date_field': 'date'},
        # lastupdated (not trade date): Sharadar rewrites historical prices after splits
        # and remounts series under successor tickers (e.g. BNY→BNY1 on 2026-05-21).
        # incremental-by-date misses those restatements (see VUG 2026-04-20).
        'SFP': {'date_field': 'lastupdated'},
        'SP500': {'date_field': 'date'},
    }

    def __init__(self):
        """Initialize the DataLoader."""
        self.client = get_client()
        if not self.client:
            raise RuntimeError(f"Failed to initialize ClickHouse client for mode '{app_config.mode}'")

        # Get configuration from typed config
        project_root = Path(get_project_root())
        data_cfg = get_data_config()
        relative_data_dir = data_cfg.root or "data"
        self.data_dir = project_root / relative_data_dir
        # ADR 0131: what each sep/sfp file did to the older rows, and whether its steps are checked.
        self.price_reports: List[Tuple[str, Report]] = []
        self.check_prices = True
        sharadar = get_sharadar_config()
        self.api_key = sharadar.api_key
        self.base_url = sharadar.base_url

        # Create the database separately, then initialize its schema with sigmarail-schema.

    def download_data(
        self,
        table_name: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        incremental: bool = True,
        *,
        years: Optional[str] = None,
        tickers: Optional[Sequence[str]] = None,
    ) -> Tuple[Optional[Path], int, Optional[str]]:
        """
        Coordinates the download and processing of a Sharadar table.

        Args:
            table_name: The table name to download
            start_date: Optional start date for download
            end_date: Optional end date for download
            incremental: Whether to use incremental download based on existing database data
            years: If set (5|10|full), use Sharadar bulk zip instead of paging
            tickers: Optional ticker filter(s) passed to Sharadar ``ticker=`` (paginated only)

        Returns:
            Tuple of (output_path, record_count, earliest_date_in_batch)
        """
        if not self.api_key:
            raise ValueError("API key not found in config.yaml under sharadar.api_key.")

        ticker_list = parse_ticker_list(tickers)
        if ticker_list and years:
            logger.warning(
                "Ignoring years=%s when tickers=%s; Sharadar bulk zip is full-table only",
                years,
                ",".join(ticker_list),
            )
            years = None

        # Bulk zip path (5y subscription / full refresh)
        if years:
            date_field = self.SHARADAR_TABLES[table_name]['date_field']
            self.data_dir.mkdir(parents=True, exist_ok=True)
            output_path = self.data_dir / f"SHARADAR_{table_name}_years{years}.csv"
            if table_name == 'TICKERS':
                record_count = self._download_tickers_sep_and_sfp(
                    output_path, {"years": years}
                )
            else:
                record_count = download_table_with_pagination(
                    code=table_name,
                    output_path=output_path,
                    api_key=self.api_key,
                    params={"years": years},
                    base_url=self.base_url,
                )
            earliest = earliest_date_from_csv(output_path, date_field)
            return output_path, record_count, earliest

        # If no dates provided and incremental is enabled, try to get incremental parameters
        if incremental and not start_date and not end_date:
            incremental_params = get_incremental_download_params(table_name)
            if incremental_params:
                logger.info(f"Using incremental download for {table_name}")
                params = incremental_params
                # Use today as end date for incremental download
                end_date = datetime.now().date().strftime('%Y-%m-%d')
            else:
                # Empty local table: pull 5y bulk (subscription floor) rather than one day.
                logger.info(
                    "No incremental watermark for %s; bulk years=5",
                    table_name,
                )
                return self.download_data(
                    table_name,
                    incremental=False,
                    years="5",
                    tickers=tickers,
                )
        else:
            # Use provided dates, optional bulk years, or fallback to yesterday
            if not start_date and not end_date and not years:
                if ticker_list:
                    params = {}
                else:
                    # Full non-incremental without dates → 5y bulk (retail subscription floor)
                    logger.info("Non-incremental with no dates for %s; bulk years=5", table_name)
                    return self.download_data(
                        table_name,
                        incremental=False,
                        years="5",
                        tickers=tickers,
                    )
            elif not start_date and not end_date:
                if ticker_list:
                    params = {}
                else:
                    start_date = end_date = (datetime.now().date() - timedelta(days=1)).strftime('%Y-%m-%d')
                    params = {}
            else:
                if not start_date:
                    start_date = end_date
                elif not end_date:
                    end_date = start_date
                params = {}

        date_field = self.SHARADAR_TABLES[table_name]['date_field']
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Add date filtering parameters if not already set by incremental download
        if not params and date_field and start_date and end_date:
            params[f"{date_field}.gte"] = start_date
            params[f"{date_field}.lte"] = end_date

        output_path: Optional[Path] = None
        try:
            if ticker_list:
                output_path = self._scoped_ticker_output_path(
                    table_name, ticker_list, start_date, end_date
                )
                record_count = self._download_table_for_tickers(
                    table_name,
                    ticker_list,
                    output_path,
                    params,
                )
            else:
                # Define the final output path for the CSV
                if start_date == end_date:
                    output_path = self.data_dir / f"SHARADAR_{table_name}_{start_date}.csv"
                else:
                    output_path = (
                        self.data_dir
                        / f"SHARADAR_{table_name}_{start_date}_to_{end_date}.csv"
                    )
                # TICKERS: pull SEP + SFP only (price-table identity for mart routing).
                # Do not include SF1 — tickers ORDER BY (permaticker) would collide with SEP.
                if table_name == 'TICKERS':
                    record_count = self._download_tickers_sep_and_sfp(output_path, params)
                else:
                    record_count = download_table_with_pagination(
                        code=table_name,
                        output_path=output_path,
                        api_key=self.api_key,
                        params=params,
                        base_url=self.base_url,
                        split_tickers=self._stored_tickers,
                    )
            earliest = earliest_date_from_csv(output_path, date_field)
            return output_path, record_count, earliest
        except Exception as e:
            # A CSV an earlier run left under this name must not be loaded as this run's
            # download (#562); the scoped and TICKERS paths join parts into this file.
            if output_path is not None:
                output_path.unlink(missing_ok=True)
            logger.error(
                "Failed to download and process %s: %s",
                table_name,
                _redact_sensitive_text(e),
            )
            raise

    def _stored_tickers(self) -> List[str]:
        """Every stored ticker, read once, for the download's ticker-range split points (#921).

        Read-only. Only consulted when one trade date of a table still fills a page.
        """
        cached = getattr(self, "_stored_ticker_list", None)
        if cached is None:
            result = self.client.query(
                f"SELECT DISTINCT ticker FROM {get_database_config().database}.tickers"
            )
            cached = [str(row[0]) for row in result.result_rows or []]
            self._stored_ticker_list = cached
        return cached

    def _scoped_ticker_output_path(
        self,
        table_name: str,
        tickers: Sequence[str],
        start_date: Optional[str],
        end_date: Optional[str],
    ) -> Path:
        slug = _ticker_slug(tickers)
        if start_date and end_date:
            if start_date == end_date:
                name = f"SHARADAR_{table_name}_{slug}_{start_date}.csv"
            else:
                name = f"SHARADAR_{table_name}_{slug}_{start_date}_to_{end_date}.csv"
        else:
            name = f"SHARADAR_{table_name}_{slug}.csv"
        return self.data_dir / name

    def _download_table_for_tickers(
        self,
        table_name: str,
        tickers: Sequence[str],
        output_path: Path,
        base_params: Optional[Dict[str, Any]],
    ) -> int:
        """Download one or more tickers via Sharadar ``ticker=`` and write one CSV."""
        if table_name == 'TICKERS':
            return self._download_tickers_sep_and_sfp(output_path, base_params, tickers=tickers)

        parts: List[Path] = []
        total = 0
        try:
            for ticker in tickers:
                part_path = output_path.with_name(
                    f"{output_path.stem}.{ticker.lower()}{output_path.suffix}"
                )
                part_params = dict(base_params or {})
                part_params["ticker"] = ticker
                n = download_table_with_pagination(
                    code=table_name,
                    output_path=part_path,
                    api_key=self.api_key,
                    params=part_params,
                    base_url=self.base_url,
                )
                total += n
                parts.append(part_path)
        except BaseException:
            _remove(parts)
            raise
        _join_parts(output_path, parts)
        logger.info(
            "Scoped download %s tickers=%s rows=%s -> %s",
            table_name,
            ",".join(tickers),
            total,
            output_path,
        )
        return total

    def _download_tickers_sep_and_sfp(
        self,
        output_path: Path,
        base_params: Optional[Dict[str, Any]] = None,
        *,
        tickers: Optional[Sequence[str]] = None,
    ) -> int:
        """Download Sharadar TICKERS for stocks(SEP) + funds(SFP), joined into one CSV."""
        parts: List[Path] = []
        total = 0
        try:
            scoped = parse_ticker_list(tickers)
            for legacy_table, query_table in TICKERS_QUERY_TABLE.items():
                targets = scoped or [None]
                for ticker in targets:
                    suffix = f".{legacy_table.lower()}"
                    if ticker:
                        suffix += f".{ticker.lower()}"
                    part_path = output_path.with_name(f"{output_path.stem}{suffix}{output_path.suffix}")
                    part_params = dict(base_params or {})
                    part_params["table"] = query_table
                    if ticker:
                        part_params["ticker"] = ticker
                    n = download_table_with_pagination(
                        code="TICKERS",
                        output_path=part_path,
                        api_key=self.api_key,
                        params=part_params,
                        base_url=self.base_url,
                        split_tickers=self._stored_tickers,
                    )
                    total += n
                    parts.append(part_path)
        except BaseException:
            _remove(parts)
            raise
        _join_parts(output_path, parts)
        logger.info(
            "TICKERS stocks+funds (SEP+SFP) download complete: %s rows -> %s",
            total,
            output_path,
        )
        return total

    def load_csv_files(self, tables: Optional[List[str]] = None) -> bool:
        """
        Load CSV files into the database.

        Behavior:
        - If `tables` is None or empty, load all known SHARADAR tables found under the data directory.
        - If `tables` is provided, it acts as a filter of table names to load. The filter is
          case-insensitive (e.g., 'SF1' or 'sf1').

        Args:
            tables: Optional list of specific tables to load (case-insensitive). Examples:
                    ["sf1", "SEP", "daily"]. If omitted, all tables are considered.

        Returns:
            True if files were loaded successfully
        """
        try:
            # Import the new functions
            from sigmarail.database import adjust_clickhouse_settings_for_large_imports, reset_clickhouse_settings_after_import

            # Normalize requested table filters to lowercase for case-insensitive matching
            allowed_tables: Optional[set] = set(t.lower() for t in tables) if tables else None

            # Track overall progress
            total_files = 0
            loaded_files = 0
            failed_files = 0
            tables_with_many_partitions_detected = False

            # Tables that are likely to have many partitions due to date ranges
            tables_with_many_partitions = {
                'sep', 'sfp', 'metrics', 'daily', 'sf1', 'tickers'
            }

            # First pass: count total files and detect tables with many partitions
            for file_pattern, table_name_lower in FILE_PATTERNS.items():
                if allowed_tables and table_name_lower not in allowed_tables:
                    continue

                matching_files = sorted(list(self.data_dir.glob(file_pattern)))
                total_files += len(matching_files)

                # Check if this table type is likely to have many partitions
                if table_name_lower in tables_with_many_partitions:
                    tables_with_many_partitions_detected = True

            logger.info(f"Found {total_files} total files to load")
            if tables_with_many_partitions_detected:
                logger.info("Tables with many partitions detected - will adjust ClickHouse settings for optimal performance")
                adjust_clickhouse_settings_for_large_imports()

            # What a stopped load left is finished even when no price file came today.
            for table in sorted(PRICE_TABLES):
                if allowed_tables is None or table in allowed_tables:
                    try:
                        _keep(self, table, finish_open_runs(self.client, table, check=self.check_prices))
                    except Exception as e:
                        logger.error("The stopped load of %s could not be finished: %s", table, _redact_sensitive_text(e))
                        failed_files += 1

            # Load each file pattern
            for file_pattern, table_name_lower in FILE_PATTERNS.items():
                if allowed_tables and table_name_lower not in allowed_tables:
                    continue

                # Find and sort matching files to process them in chronological order
                matching_files = sorted(list(self.data_dir.glob(file_pattern)))
                if not matching_files:
                    logger.warning(f"No files found matching pattern {file_pattern}")
                    continue

                logger.info(f"Processing {len(matching_files)} file(s) for {table_name_lower}...")

                for file_path in matching_files:
                    # Check if the file is empty or only has a header
                    try:
                        # Handle both regular CSV and gzipped CSV files
                        if file_path.suffix == '.gz':
                            # For gzipped files, we can't easily peek without decompressing
                            # Just check if the file has content
                            if file_path.stat().st_size == 0:
                                logger.warning(f"  - Skipping empty gzipped file: {file_path.name}")
                                continue
                        else:
                            # For regular CSV files, read the first row to check for content
                            df_peek = read_vendor_csv(file_path, nrows=1)
                            if df_peek.empty:
                                logger.warning(f"  - Skipping empty file: {file_path.name}")
                                continue
                    except pd.errors.EmptyDataError:
                        logger.warning(f"  - Skipping empty file: {file_path.name}")
                        continue

                    rel_path = file_path.relative_to(self.data_dir)
                    file_size_mb = file_path.stat().st_size / (1024 * 1024)
                    logger.info(f"  - Loading {rel_path} ({file_size_mb:.1f}MB) into {table_name_lower}")

                    try:
                        logger.info(f"  - Starting database load for {rel_path}")
                        load_file = partial(load_price_file, self) if table_name_lower in PRICE_TABLES else load_single_csv
                        if not load_file(str(rel_path), table_name_lower):
                            logger.error(f"Failed to load {rel_path}")
                            failed_files += 1
                            # Continue with other files but track the failure
                        else:
                            loaded_files += 1
                            logger.info(f"✅ Successfully loaded {rel_path}")
                    except Exception as e:
                        logger.error(f"Exception during load of {rel_path}: {e}")
                        logger.exception(f"Full traceback for {rel_path}:")
                        failed_files += 1

            # Reset ClickHouse settings if we adjusted them
            if tables_with_many_partitions_detected:
                logger.info("Resetting ClickHouse settings to default values...")
                reset_clickhouse_settings_after_import()

            # Summary
            logger.info(f"📊 Load Summary: {loaded_files}/{total_files} files loaded successfully")
            if failed_files > 0:
                logger.warning(f"⚠️  {failed_files} files failed to load")
                return False

            return True

        except Exception as e:
            logger.error(f"Error loading CSV files: {e}")
            return False

    def backup_csv_files(self) -> bool:
        """Archive the downloaded CSV files in ``backup/`` and remove them.

        A backup never writes over a zip that exists (#915): a refill whose downloads failed
        once replaced that morning's ``SHARADAR_<day>.zip`` with an empty one. The day's first
        backup is ``SHARADAR_<day>.zip``; a later one that day is ``SHARADAR_<day>_<time>.zip``.
        Files with no rows are removed without writing a zip.

        Returns:
            bool: True if backup was successful, False otherwise
        """
        try:
            csv_files = sorted(Path(self.data_dir).glob('*.csv'))
            with_rows = [path for path in csv_files if _csv_has_rows(path)]
            if not with_rows:
                logger.warning("No downloaded rows to back up; no backup zip written")
            else:
                backup_root = Path(self.data_dir) / 'backup'
                backup_root.mkdir(parents=True, exist_ok=True)
                now = datetime.now()
                zip_path = _free_backup_path(backup_root, now)
                partial = zip_path.with_name(zip_path.name + '.partial')
                with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED) as zipf:
                    for csv_file in with_rows:
                        zipf.write(csv_file, csv_file.name)
                        logger.info(f"Backed up {csv_file.name}")
                if zip_path.exists():  # appeared while writing: never replace it
                    raise FileExistsError(f"{zip_path} appeared during the backup; kept {partial}")
                os.replace(partial, zip_path)
                logger.info(f"Created compressed backup at {zip_path}")

            for csv_file in csv_files:
                csv_file.unlink()
                logger.info(f"Removed original file: {csv_file.name}")
            return True

        except Exception as e:
            logger.error(f"Failed to create backup: {e}")
            return False


def _csv_has_rows(path: Path) -> bool:
    """Whether a downloaded CSV holds a row beyond its header."""
    with path.open('rb') as fh:
        return bool(fh.readline()) and bool(fh.readline().strip())


def _free_backup_path(backup_root: Path, now: datetime) -> Path:
    """``SHARADAR_<day>.zip``, or a name beside it when a backup of that day exists."""
    day = now.strftime('%Y%m%d')
    candidate = backup_root / f'SHARADAR_{day}.zip'
    if not candidate.exists():
        return candidate
    stamp = now.strftime('%H%M%S')
    candidate = backup_root / f'SHARADAR_{day}_{stamp}.zip'
    n = 2
    while candidate.exists():
        candidate = backup_root / f'SHARADAR_{day}_{stamp}_{n}.zip'
        n += 1
    return candidate


def recent_renames(renames: Sequence[Any], today: date, lookback_days: int = RENAME_LOOKBACK_DAYS) -> List[Any]:
    """The renames dated within ``lookback_days`` of ``today``."""
    cutoff = today - timedelta(days=lookback_days)
    return [r for r in renames if cutoff <= r.date <= today]


def logged_renames(client: Any, log_table: str = "price_rename_log") -> set:
    """(rename_date, old, new) of every rename in the move log; empty before the first apply."""
    if not client.query(f"EXISTS TABLE {log_table}").result_rows[0][0]:
        return set()
    return {
        (_as_date(d), str(old), str(new))
        for d, old, new in client.query(
            f"SELECT DISTINCT rename_date, old_ticker, new_ticker FROM {log_table}"
        ).result_rows
    }


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


class RenameStepError(RuntimeError):
    """The rename step failed. ``inserted`` says whether it had started loading rows."""

    def __init__(self, message: str, *, inserted: bool):
        super().__init__(message)
        self.inserted = inserted


def stored_first_dates(client: Any, tickers: Sequence[str]) -> Dict[str, date]:
    """Each symbol's earliest stored SEP or SFP date."""
    first: Dict[str, date] = {}
    for table in ("sep", "sfp"):
        for ticker, day in client.query(
            f"SELECT ticker, min(date) FROM {table} WHERE ticker IN {{t:Array(String)}} GROUP BY ticker",
            parameters={"t": list(tickers)},
        ).result_rows:
            day = _as_date(day)
            first[str(ticker)] = min(first.get(str(ticker), day), day)
    return first


def symbols_to_fetch(renames: Sequence[Any], logged: set, first_stored: Dict[str, date]) -> List[str]:
    """New symbols whose served window has not been fetched yet.

    The served window runs about five years back, so a new symbol with a
    stored row dated before its rename has had it fetched (by an earlier
    night's step, or by the backfill); so has any rename in the move log.
    """
    return sorted({
        r.new for r in renames
        if (r.date, r.old, r.new) not in logged
        and not (r.new in first_stored and first_stored[r.new] < r.date)
    })


# The symbols whose served window a rename step downloaded, with the day, until ``ticker_identity`` has them
# (ADR 0142 rule 2). It isn't a CSV, so the backup of the day's downloads leaves it in place.
WINDOWS_FETCHED = "renamed_windows_fetched.json"


def windows_fetched(loader: "DataLoader") -> Dict[str, str]:
    """The fetched windows ``ticker_identity`` doesn't have yet: symbol to ISO day."""
    path = loader.data_dir / WINDOWS_FETCHED
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_windows_fetched(loader: "DataLoader", fetched: Dict[str, str]) -> None:
    path = loader.data_dir / WINDOWS_FETCHED
    if not fetched:
        path.unlink(missing_ok=True)
        return
    # Replaced whole, so a crash leaves the old file or the new one.
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(fetched, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    partial.replace(path)


def _record_windows(loader: "DataLoader", path: Path, today: date) -> None:
    """Note the symbols a loaded file has rows for.

    It is called as each file loads: the next night skips a symbol whose rows are stored, even if this night's
    next download fails. The rows are stored by now, so a failure here is only logged.
    """
    try:
        symbols = {str(s) for s in read_vendor_csv(path, usecols=["ticker"], dtype=str)["ticker"].dropna()}
        if symbols:
            known = windows_fetched(loader)
            day = today.isoformat()
            _write_windows_fetched(loader, {**known, **{s: max(day, known.get(s, day)) for s in symbols}})
    except Exception as e:
        logger.error("The renamed symbols' fetched windows were not recorded: %s", _redact_sensitive_text(e))


def _fetch(loader: "DataLoader", table: str, tickers: Optional[Sequence[str]]) -> Tuple[Optional[Path], int]:
    """Download one table's full history for a rename step. A failure says which download it was."""
    try:
        path, count, _ = loader.download_data(table, incremental=False, tickers=tickers)
    except Exception as e:
        names = f" for {', '.join(tickers)}" if tickers else ""
        raise RuntimeError(f"the download of {table}{names} failed: {e}") from e
    return path, count


def ticker_identity_not_due(args: argparse.Namespace, failed: Sequence[str]) -> str:
    """Why this load doesn't build ``ticker_identity``, or nothing: only a full daily download whose every table arrived does.

    ``failed`` are the tables whose download failed.
    """
    if not args.download:
        return "nothing was downloaded"
    narrowed = [
        f"--{name.replace('_', '-')}" for name in ("tables", "tickers", "years", "start_date", "end_date") if getattr(args, name)
    ]
    if narrowed:
        return f"it isn't a full daily load: it has {' and '.join(narrowed)}"
    return f"the download of {' and '.join(failed)} failed" if failed else ""


def build_ticker_identity(loader: "DataLoader", today: Optional[date] = None) -> bool:
    """Bring ``ticker_identity`` up to date (ADR 0142 rule 2). A failure is reported and leaves the rows before it.

    The build runs in a process of its own with a time limit. No transform reads the table, so a failure doesn't
    fail the load. The recorded windows are cleared only once the new rows are in place; one whose name has no row
    there stays recorded.
    """
    from sigmarail.ticker_identity import build_in_own_process

    try:
        built = build_in_own_process(app_config.mode, today or date.today(), windows_fetched(loader))
        _write_windows_fetched(loader, built["not_kept"])
    except Exception as e:
        print(f"TICKER IDENTITY FAILED: {_redact_sensitive_text(e)}", flush=True)
        logger.error("ticker_identity was not brought up to date: %s", _redact_sensitive_text(e))
        return False
    print(
        f"TICKER IDENTITY: {built['rows']:,} rows for {built['securities']:,} securities; {built['carried_on']:,} with prices "
        f"after their last price in TICKERS; {built['windows_fetched']:,} with a fetched window",
        flush=True,
    )
    if built["not_kept"]:
        logger.warning(
            "No security held %s, whose window was fetched; kept for the next build", ", ".join(sorted(built["not_kept"]))
        )
    return True


def rows_moved(results: Sequence[Any]) -> Dict[str, int]:
    """How many rows the finished renames say they moved, by table."""
    from sigmarail.price_renames import APPLIED

    moved: Dict[Tuple[str, str, str], int] = {}
    for r in results:
        if r.status == APPLIED:
            for table, rows in (r.moved if isinstance(r.moved, dict) else {r.table: len(r.moved)}).items():
                # A name given twice to one symbol can move the same row twice.
                key = (table, r.rename.old, r.rename.new)
                moved[key] = max(rows, moved.get(key, 0))
    total: Dict[str, int] = {}
    for (table, _, _), rows in moved.items():
        total[table] = total.get(table, 0) + rows
    return total


def report_row_owners(
    loader: "DataLoader", renames: Dict[str, List[Any]], failed: str = "", today: Optional[date] = None,
) -> bool:
    """Say which known security owns each row this load wrote, and whether the load counts (ADR 0142 rule 9 step 2).

    ``renames`` are the rename steps' results, for ``prices`` and ``fundamentals``. A load in
    which one of them ``failed`` is reported and does not count. The step only reads. It runs in a
    process of its own with a time limit, and a failure is reported and doesn't fail the load.
    """
    from sigmarail.populate_runs import runs_path
    from sigmarail.price_renames import APPLIED
    from sigmarail.row_owners import report_load

    try:
        files: Dict[str, List[str]] = {}
        for pattern, table in FILE_PATTERNS.items():
            files.setdefault(table, []).extend(str(path) for path in sorted(loader.data_dir.glob(pattern)))
        finished = {
            group: sorted({(r.rename.old, r.rename.new, r.rename.date.isoformat()) for r in results if r.status == APPLIED})
            for group, results in renames.items()
        }
        folder = runs_path().parent / "identity"
        moved = rows_moved([r for results in renames.values() for r in results])
        print(report_load(folder, app_config.mode, today or date.today(), files, finished, moved, failed), flush=True)
    except Exception as e:
        print(f"NEW ROWS' OWNERS FAILED, so this load does not count: {_redact_sensitive_text(e)}", flush=True)
        logger.error("The owners of the load's rows were not worked out: %s", _redact_sensitive_text(e))
        return False
    return True


def _keep(loader: "DataLoader", table: str, report: Report) -> None:
    """Print what happened to the table's older rows, and keep it for the exit code."""
    if report.adjusted or report.problems:
        print(report.text(table), flush=True)
    loader.price_reports.append((table, report))


def load_price_file(loader: "DataLoader", path: str, table: str) -> bool:
    """Load one SEP or SFP file and put its tickers' older rows on the vendor's basis (ADR 0131)."""
    report = load_prices(loader.client, table, path, load_single_csv, check=loader.check_prices)
    _keep(loader, table, report)
    return report.loaded


def price_problems(loader: "DataLoader") -> Dict[str, Report]:
    """Check the last days' steps, and give each table's held tickers and open breaks, earlier loads' too."""
    found: Dict[str, Report] = {}
    for table in sorted({table for table, _ in loader.price_reports}):
        total = Report()
        for kept, report in loader.price_reports:
            if kept == table:
                total.add(report)
        now = check_recent(loader.client, table)
        # What this load found and has since closed, as a later file or a rename did, is no longer a problem.
        standing = set(now.problems)
        total.held = [x for x in total.held if x in standing]
        total.new_breaks = [x for x in total.new_breaks if x in standing]
        total.open_breaks = []
        total.add(now)
        if total.problems:
            found[table] = total
    return found


def apply_new_renames(
    loader: "DataLoader",
    *,
    apply: bool = False,
    today: Optional[date] = None,
    lookback_days: int = RENAME_LOOKBACK_DAYS,
) -> List[Any]:
    """Fetch each newly renamed symbol's served window, then check or apply the recent renames.

    ADR 0024 rule 3, "Fetch first": before a new rename is checked, the new
    symbol's full served window is downloaded (SEP and SFP, all dates) and
    loaded like any vendor download, so the checks compare the vendor's
    current rows. A symbol is fetched once (``symbols_to_fetch``). Without
    ``apply`` the renamer only reads and the report says what it would move;
    with it, rows are backed up, moved, logged and removed, and a logged
    rename whose old rows a crash left stored is finished. Refused renames
    are reported, not forced. A rename ACTIONS doesn't list is never moved
    here, only reported, however old it is, until a hand run that names it has
    moved it. Any failure raises RenameStepError, saying whether rows had
    started loading.
    """
    from sigmarail.price_renames import PriceRenamer, last_moved_dates, report

    inserted = False
    try:
        today = today or date.today()
        renamer = PriceRenamer(loader.client, apply=apply)
        known = renamer.distinct_renames()
        recent = recent_renames(known, today, lookback_days)
        logged = logged_renames(loader.client)
        renames = recent + [
            r for r in known if r.permaticker and r not in recent and (r.date, r.old, r.new) not in logged
        ]
        if not renames:
            print(rename_step_summary([], applied=apply, window=lookback_days), flush=True)
            return []
        to_fetch = symbols_to_fetch(
            recent, logged, stored_first_dates(loader.client, sorted({r.new for r in recent}))
        )
        if to_fetch:
            logger.info("Fetching the served window of %d renamed symbol(s): %s", len(to_fetch), ", ".join(to_fetch))
            fetched = 0
            for table in ("SEP", "SFP"):
                path, count = _fetch(loader, table, to_fetch)
                if not count or path is None:
                    continue
                fetched += count
                inserted = True
                if not load_price_file(loader, str(path.relative_to(loader.data_dir)), table.lower()):
                    raise RuntimeError(f"loading {path.name} into {table.lower()} failed")
                _record_windows(loader, path, today)
            if not fetched:
                logger.warning(
                    "The vendor served no SEP or SFP rows for renamed symbol(s) %s; their renames are checked "
                    "against stored rows only", ", ".join(to_fetch),
                )
        symbols = {r.old for r in renames} | {r.new for r in renames}
        if apply:
            inserted = True  # the renamer writes from here on
            with price_writer(loader.client):
                for table in sorted(PRICE_TABLES):  # a run left open would write its saved rows back over the moved ones
                    _keep(loader, table, finish_open_runs(loader.client, table, check=loader.check_prices))
                results = renamer.run(renames=renames, tickers=symbols)
        else:
            results = renamer.run(renames=renames, tickers=symbols)
        if apply and loader.check_prices:
            for table in sorted(PRICE_TABLES):
                _keep(loader, table, check_joins(loader.client, table, last_moved_dates(results, table)))
    except RenameStepError:
        raise
    except Exception as e:
        raise RenameStepError(_redact_sensitive_text(e), inserted=inserted) from e
    print(rename_step_summary(results, applied=apply, window=lookback_days), flush=True)
    print(report(results, applied=apply), flush=True)
    return results


def fundamentals_symbols_to_fetch(
    candidates: Sequence[Any],
    first_daily: Dict[str, date],
    today: date,
    lookback_days: int = RENAME_LOOKBACK_DAYS,
) -> List[str]:
    """Current symbols of renamed companies whose served fundamentals are not stored yet.

    ``candidates`` are the unlogged renames whose old symbol still holds rows.
    The vendor files a company under its current symbol only. One with a
    ``daily`` row dated before the rename has been fetched. One with no
    ``daily`` row at all is tried while its rename is recent, and then left:
    the vendor serves nothing for it.
    """
    served_from = today - timedelta(days=FUNDAMENTALS_SERVED_DAYS)
    recent_from = today - timedelta(days=lookback_days)
    found = set()
    for c in candidates:
        symbol, day = c.symbols[-1], c.rename.date
        first = first_daily.get(symbol)
        if served_from <= day <= today and (day >= recent_from if first is None else first >= day):
            found.add(symbol)
    return sorted(found)


def _load_download(
    loader: "DataLoader", table: str, *, tickers: Optional[Sequence[str]] = None, loading: Optional[List[str]] = None,
    loaded: Optional[Callable[[Path], None]] = None,
) -> int:
    """Download one source table and load the file. Returns its row count.

    ``loading`` collects the tables whose load began, so a caller that fails knows rows may be written.
    ``loaded`` is called with the file once it has loaded.
    """
    path, count = _fetch(loader, table.upper(), tickers)
    if not count or path is None:
        return 0
    if loading is not None:
        loading.append(table)
    if not load_single_csv(str(path.relative_to(loader.data_dir)), table):
        raise RuntimeError(f"loading {path.name} into {table} failed")
    if loaded is not None:
        loaded(path)
    return count


def fetch_renamed_fundamentals(
    loader: "DataLoader", renamer: Any, today: date, loading: Optional[List[str]] = None,
) -> None:
    """Download and load the served fundamentals of renamed companies that are not stored yet."""
    from sigmarail.fundamentals_renames import COVERED_TABLES

    to_fetch = fundamentals_symbols_to_fetch(renamer.unlogged(), renamer.first_daily(), today)
    if not to_fetch:
        return
    logger.info("Fetching the served fundamentals of %d renamed symbol(s): %s", len(to_fetch), ", ".join(to_fetch))
    fetched = sum(
        _load_download(
            loader, table.name, tickers=to_fetch, loading=loading, loaded=lambda path: _record_windows(loader, path, today),
        )
        for table in COVERED_TABLES
    )
    if not fetched:
        logger.warning("The vendor served no fundamentals for renamed symbol(s) %s; their renames are "
                       "checked against stored rows only", ", ".join(to_fetch))


def fetch_for_fundamentals_renames(loader: "DataLoader", today: Optional[date] = None) -> None:
    """The downloads a hand run of ``sigmarail-fundamentals-renames --apply`` starts with (ADR 0132, rule 2).

    ACTIONS and TICKERS say whose the stored rows are, so both must arrive. The
    daily load has downloaded them by the time it reaches its rename step.
    """
    from sigmarail.fundamentals_renames import FundamentalsRenamer

    for table in ("actions", "tickers"):
        if not _load_download(loader, table):
            raise RuntimeError(f"The vendor served no {table.upper()} rows, so no rename was applied")
    today = today or date.today()
    fetch_renamed_fundamentals(loader, FundamentalsRenamer(loader.client, today=today), today)


def apply_fundamentals_renames(
    loader: "DataLoader",
    *,
    apply: bool = False,
    today: Optional[date] = None,
) -> List[Any]:
    """Fetch renamed companies' served fundamentals, then check or apply the unlogged renames (ADR 0132).

    With ``apply`` rows move only once ``sigmarail-fundamentals-renames --apply``
    has completed by hand: until then the step fetches and reports but moves
    nothing, so the first move of the stored history is never made by a nightly
    load. A rename ACTIONS doesn't list is only reported, whenever its checks
    pass. The answer is the results of a step that moved rows, and empty for one
    that only checked. A failure raises RenameStepError, saying whether the step may have
    written rows.
    """
    from sigmarail.fundamentals_renames import FundamentalsRenamer, report

    writing: List[str] = []
    try:
        today = today or date.today()
        waiting = apply and not FundamentalsRenamer(loader.client).backfilled()
        apply = apply and not waiting
        renamer = FundamentalsRenamer(loader.client, apply=apply, today=today)
        fetch_renamed_fundamentals(loader, renamer, today, writing)
        if apply:
            writing.append("renames")  # the renamer writes from here on
        results = renamer.run()
    except Exception as e:
        raise RenameStepError(_redact_sensitive_text(e), inserted=bool(writing)) from e
    if waiting:
        print("Stored fundamentals were not moved: the first move is made by hand with "
              "sigmarail-fundamentals-renames --apply --approved FILE.", flush=True)
    print(report(results, applied=apply, limit=5), flush=True)
    return results if apply else []


def rename_step_failure_exits(error: RenameStepError, applied: bool) -> bool:
    """Whether a failed rename step stops the daily update before populate.

    A read-only step that had not started loading rows changed nothing, so
    populate still runs on the day's load. A step that had started loading
    rows, or that applies renames, stops it; its state is resumable.
    """
    return applied or error.inserted


def rename_step_summary(results: Sequence[Any], *, applied: bool, window: int = RENAME_LOOKBACK_DAYS) -> str:
    """One line for the nightly log: what the rename step did, or would do."""
    from sigmarail.price_renames import ALREADY_APPLIED, APPLIED, NEEDS_NAMING, NOTHING_TO_MOVE, REFUSED

    unnamed = [r for r in results if r.status == NEEDS_NAMING]
    counts = {status: sum(1 for r in results if r.status == status)
              for status in (APPLIED, REFUSED, NOTHING_TO_MOVE, ALREADY_APPLIED)}
    checks: Dict[str, int] = {}
    for r in results:
        if r.status == REFUSED:
            checks[r.check] = checks.get(r.check, 0) + 1
    moved = sum(len(r.moved) for r in results if r.status == APPLIED)
    removed = sum(len(r.removed) for r in results if r.status == APPLIED)
    mode = "applied" if applied else "read-only"
    verb = "applied" if applied else "would apply"
    refused = f"refused {counts[REFUSED]}"
    if checks:
        refused += " (" + ", ".join(f"{k} {v}" for k, v in sorted(checks.items())) + ")"
    return (
        f"RENAME STEP ({mode}, renames from the last {window} days): {len(results)} checked; "
        f"{verb} {counts[APPLIED]} (rows moved {moved}, old rows removed {removed}); {refused}; "
        f"nothing to move {counts[NOTHING_TO_MOVE]}; already applied {counts[ALREADY_APPLIED]}"
        + (f"; not in ACTIONS, so left for a hand run {len(unnamed)} (rows to move {sum(len(r.moved) for r in unnamed)}, "
           f"old rows to remove {sum(len(r.removed) for r in unnamed)})" if unnamed else "")
    )


def should_check_renames(
    args: argparse.Namespace, successful_downloads: bool, step_tables: Set[str] = RENAME_TABLES,
) -> bool:
    """Only a full, successful daily download checks renames.

    A scoped (``--tickers``) or bulk (``--years``) load, a load without
    any of the step's tables, or one whose downloads failed leaves renames for the
    next full load.
    """
    if args.no_renames or not args.download or not successful_downloads:
        return False
    if args.tickers or args.years:
        return False
    return not args.tables or bool(step_tables & {t.lower() for t in args.tables})


# Actions that imply historical price restatement / metrics recalculation.
RECALC_PRICE_ACTIONS = (
    'split',
    'spinoff',
    'spinoffdividend',
    'adrratiosplit',
)


def _print_event_summary(lookback_days: int = 7) -> None:
    """
    Print summary of high-impact events (splits, spinoffs, sp500 changes) from the last N days.
    These events drive metrics recalculation. Appears in daily update log.
    """
    try:
        client = get_client()
        if not client:
            return
        cutoff = (date.today() - timedelta(days=lookback_days)).strftime('%Y-%m-%d')
        # Splits and spinoffs from actions
        # Use f-string for cutoff (safe: we control the value from date.today())
        split_result = client.query(
            f"SELECT count() FROM actions FINAL WHERE action = 'split' AND date >= '{cutoff}'"
        )
        split_count = split_result.result_rows[0][0] if split_result.result_rows else 0
        spinoff_result = client.query(
            f"""SELECT count() FROM actions FINAL
                WHERE action IN ('spinoff','spunofffrom','spinoffdividend') AND date >= '{cutoff}'"""
        )
        spinoff_count = spinoff_result.result_rows[0][0] if spinoff_result.result_rows else 0
        sp500_added_result = client.query(
            f"SELECT count() FROM sp500 FINAL WHERE action = 'added' AND date >= '{cutoff}'"
        )
        sp500_added = sp500_added_result.result_rows[0][0] if sp500_added_result.result_rows else 0
        sp500_removed_result = client.query(
            f"SELECT count() FROM sp500 FINAL WHERE action = 'removed' AND date >= '{cutoff}'"
        )
        sp500_removed = sp500_removed_result.result_rows[0][0] if sp500_removed_result.result_rows else 0
        action_list = ", ".join(f"'{a}'" for a in RECALC_PRICE_ACTIONS)
        ticker_result = client.query(
            f"""SELECT DISTINCT ticker FROM actions FINAL
                WHERE action IN ({action_list}) AND date >= '{cutoff}'
                ORDER BY ticker
                LIMIT 50"""
        )
        tickers = [row[0] for row in (ticker_result.result_rows or [])]
        print("\n" + "=" * 80)
        print("EVENTS SUMMARY (recalculation-impacting, last {} days)".format(lookback_days))
        print("=" * 80)
        print(f"Splits: {split_count:,}  |  Spinoffs: {spinoff_count:,}  |  S&P500 added: {sp500_added:,}  |  S&P500 removed: {sp500_removed:,}")
        if tickers:
            print(f"Price-recalc tickers (split/spinoff/ADR, up to 50): {', '.join(tickers)}")
        print("=" * 80 + "\n")
    except Exception as e:
        logger.warning(f"Could not print event summary: {e}")


def main() -> int:
    """Command-line entry point for loading data into ClickHouse.

    Returns:
        int: Exit code (0 for success, 1 for failure)
    """
    # Set up argument parser
    parser = argparse.ArgumentParser(
        description='Load data into ClickHouse',
        parents=[create_shared_parser()]
    )
    # Add table and backup arguments
    parser.add_argument(
        '--tables',
        nargs='+',
        help=(
            'Optional filter: load only the listed tables (case-insensitive), '
            'e.g., actions daily sf1. If omitted, all supported tables are loaded.'
        )
    )
    parser.add_argument('--backup', action='store_true', help='Backup CSV files after loading (only available in prod mode)')
    # Add download options
    parser.add_argument('--download', action='store_true', help='Download data before loading')
    parser.add_argument('--no-incremental', action='store_true', help='Disable incremental download and download all data')
    parser.add_argument(
        '--years',
        choices=['5', '10', 'full'],
        help='Bulk zip history length (sharadar.com). Overrides date filters when set.',
    )
    parser.add_argument(
        '--no-heal',
        action='store_true',
        help=(
            'Skip the check for unexplained price steps after the load. The older sep/sfp rows are always '
            'put on the vendor\'s basis (ADR 0131)'
        ),
    )

    parser.add_argument(
        '--tickers',
        nargs='+',
        metavar='TICKER',
        help=(
            'Optional ticker filter passed to Sharadar ticker= (paginated download only). '
            'Comma-separated or repeated, e.g. --tickers IESC or --tickers IESC,SFBS'
        ),
    )
    parser.add_argument(
        '--no-renames',
        action='store_true',
        help=(
            'Skip the ACTIONS rename steps after the load (ADR 0024, ADR 0132). By default a full '
            f'--download load fetches the symbols renamed in the last {RENAME_LOOKBACK_DAYS} days and '
            'reports what their renames would move, then does the same for stored fundamentals.'
        ),
    )
    parser.add_argument(
        '--apply-renames',
        action='store_true',
        help=(
            'Apply those renames to stored SEP/SFP history: back up, move, log and remove rows. '
            'Stored fundamentals move too, once a hand run of sigmarail-fundamentals-renames --apply has completed. '
            'Without it the rename steps only read and report.'
        ),
    )
    parser.add_argument('--start-date', help='Start date for data download/population (YYYY-MM-DD)')
    parser.add_argument('--end-date', help='End date for data download/population (YYYY-MM-DD)')
    args = parser.parse_args()

    # Handle shared args
    process_shared_args(args)

    try:
        # Check if backup is requested in test mode
        if args.backup and app_config.mode == 'test':
            logger.error("Backup operation is not allowed in test mode")
            return 1

        # Note: Database initialization should be done separately using sigmarail-schema --initialize-database

        # Create data loader instance
        loader = DataLoader()
        loader.check_prices = not args.no_heal

        if args.tables:
            requested = {part.upper() for value in args.tables for part in value.split(',') if part.strip()}
            unknown = requested - set(loader.SHARADAR_TABLES)
            if unknown:
                logger.error("Unsupported SigmaRail source tables: %s", sorted(unknown))
                return 2
            args.tables = [
                part.strip().lower()
                for value in args.tables
                for part in value.split(',')
                if part.strip()
            ]

        # Determine date range for download/population
        start_date = args.start_date
        end_date = args.end_date

        # --- Auto-determine DOWNLOAD date range if --download is set and dates are missing ---
        if args.download and not start_date and not args.years:
            logger.info("Download start date not provided. Using incremental download based on existing database data...")
            # The incremental download logic is now handled in the download_data method
            # No need for the old auto-determination logic here

        # Download data if requested. Keep the result through CSV loading so a
        # partial provider failure cannot return success and let a scheduled
        # populate publish derived tables from stale inputs.
        successful_downloads = True
        failed_downloads: List[str] = []
        if args.download:
            # If no tables specified, use all SHARADAR tables
            tables_to_download = args.tables if args.tables else list(loader.SHARADAR_TABLES.keys())

            # Determine if we should use incremental download
            use_incremental = not args.no_incremental and not args.years
            if args.years:
                logger.info(
                    "Starting bulk years=%s download for tables: %s",
                    args.years,
                    ", ".join(tables_to_download),
                )
            elif use_incremental:
                logger.info(f"Starting incremental data download for tables: {', '.join(tables_to_download)}")
            else:
                logger.info(f"Starting full data download for tables: {', '.join(tables_to_download)} from {start_date} to {end_date}")

            download_summary: Dict[str, Dict[str, Any]] = {}  # records + earliest per table
            ticker_filter = parse_ticker_list(args.tickers)

            for table in tables_to_download:
                table_upper = table.upper()
                date_field = loader.SHARADAR_TABLES[table_upper]['date_field']
                try:
                    output_path, record_count, earliest_date = loader.download_data(
                        table_name=table_upper,
                        start_date=start_date,
                        end_date=end_date,
                        incremental=use_incremental,
                        years=args.years,
                        tickers=ticker_filter or None,
                    )
                    download_summary[table_upper] = {
                        "count": record_count,
                        "earliest": earliest_date,
                        "has_date_field": bool(date_field),
                    }
                except Exception as e:
                    logger.error(
                        "Failed to download %s: %s",
                        table,
                        _redact_sensitive_text(e),
                    )
                    download_summary[table_upper] = {
                        "count": 0,
                        "earliest": None,
                        "has_date_field": bool(date_field),
                    }
                    successful_downloads = False
                    failed_downloads.append(table_upper)

            # Print download summary
            print("\n" + "="*80)
            print("📊 DOWNLOAD SUMMARY")
            print("="*80)
            print(f"{'Table':<15} {'Records Downloaded':>20} {'Earliest Date':>15}")
            print("-"*80)
            total_records = 0
            for table, info in sorted(download_summary.items()):
                count = int(info["count"])
                earliest = format_download_earliest_date(
                    info.get("earliest"),
                    has_date_field=bool(info.get("has_date_field")),
                )
                print(f"{table:<15} {count:>20,} {earliest:>15}")
                total_records += count
            print("-"*80)
            print(f"{'TOTAL':<15} {total_records:>20,} {'':>15}")
            print("="*80 + "\n")

            if not successful_downloads:
                logger.warning("One or more downloads failed. Continuing with existing data...")
            else:
                logger.info("Data download completed.")

        # Load CSV files
        logger.info("Starting CSV file loading...")
        if not loader.load_csv_files(tables=args.tables):
            logger.error("Failed to load CSV files")
            return 1
        logger.info("CSV file loading completed.")

        renames: Dict[str, List[Any]] = {}
        failed_steps: List[str] = []  # the rename steps the load goes on without
        # ADR 0024: fetch newly renamed symbols and check (or, with
        # --apply-renames, apply) the recent renames, before backup so the
        # fetched files are archived with the rest.
        if should_check_renames(args, successful_downloads):
            verb = "Applying" if args.apply_renames else "Checking (read-only)"
            logger.info("%s recent ACTIONS renames against stored price history...", verb)
            try:
                found = apply_new_renames(loader, apply=args.apply_renames)
                renames["prices"] = found if args.apply_renames else []
                logger.info("Rename step completed.")
            except RenameStepError as e:
                print(f"RENAME STEP FAILED: {e}", flush=True)
                logger.error("RENAME STEP FAILED: %s", e)
                if rename_step_failure_exits(e, args.apply_renames):
                    return 1
                failed_steps.append(f"the price rename step failed: {e}")
                logger.warning("The read-only rename step changed nothing; continuing so populate runs.")

        # ADR 0132: the same for stored fundamentals. A failure before any row was
        # written changed nothing, so it does not stop populate.
        if should_check_renames(args, successful_downloads, FUNDAMENTALS_RENAME_TABLES):
            logger.info("Checking ACTIONS renames against stored fundamentals...")
            try:
                renames["fundamentals"] = apply_fundamentals_renames(loader, apply=args.apply_renames)
                logger.info("Fundamentals rename step completed.")
            except RenameStepError as e:
                print(f"FUNDAMENTALS RENAME STEP FAILED: {e}", flush=True)
                logger.error("FUNDAMENTALS RENAME STEP FAILED: %s", e)
                if e.inserted:
                    return 1
                failed_steps.append(f"the fundamentals rename step failed: {e}")
                logger.warning("The fundamentals rename step changed nothing; continuing so populate runs.")

        # ADR 0131: the older rows were rescaled as each sep/sfp file loaded. This looks for a step no event
        # explains. One ticker's problem is reported and does not stop the others' night: the exit code stays 0.
        price_check = price_summary = ""
        if loader.check_prices:
            try:
                problems = price_problems(loader)
                price_check = "\n".join(r.text(table) for table, r in problems.items())
                tickers = sorted({t for r in problems.values() for t in r.tickers})
                price_summary = f"{len(tickers)} ticker(s) need a person: {', '.join(tickers)}"
            except Exception as e:
                price_check = f"The check itself failed: {_redact_sensitive_text(e)}"
                price_summary = "the check itself failed: see the load's output"

        # ADR 0142 rule 2: which security held which ticker, from the lists and prices just loaded.
        not_due = ticker_identity_not_due(args, failed_downloads)
        if not_due:
            print(f"TICKER IDENTITY: not built, because {not_due}", flush=True)
            print(f"NEW ROWS' OWNERS: this load does not count, because {not_due}", flush=True)
        elif build_ticker_identity(loader):
            report_row_owners(loader, renames, "; ".join(failed_steps))
        else:
            print("NEW ROWS' OWNERS: this load does not count, because TICKER IDENTITY failed", flush=True)

        # Backup files if requested
        if args.backup:
            logger.info("Starting backup process...")
            if not loader.backup_csv_files():
                logger.error("Failed to backup CSV files")
                return 1
            logger.info("Backup process completed.")

        # Optimize ReplacingMergeTree tables to ensure deduplication
        logger.info("Starting table optimization (deduplication)...")
        if not optimize_tables():
            logger.warning("Table optimization encountered issues, but load process completed")
        logger.info("Table optimization queued - merges will continue in background.")

        # Event summary: high-impact events that drive recalculations (last 7 days)
        _print_event_summary(lookback_days=7)

        if not successful_downloads:
            logger.error(
                "SigmaRail load completed with one or more failed downloads; "
                "successful files were loaded, but downstream populate must not run."
            )
            return 1

        if price_check:
            message = (
                "PRICE CHECK: these tickers need a person. The load is complete and populate goes on; every load reports "
                "them until each is repaired (sigmarail-repair-price-steps) or accepted (sigmarail-price-runs --accept).\n"
                + price_check)
            print(message, flush=True)
            logger.error(message)
            # scripts/daily-update.sh repeats this line in the night's final summary.
            print(f"PRICE CHECK SUMMARY: {price_summary}", flush=True)

        logger.info("SigmaRail load process completed successfully!")
        return 0

    except Exception as e:
        logger.error(
            "An unexpected error occurred during the load process: %s",
            _redact_sensitive_text(e),
        )
        return 1

if __name__ == '__main__':
    exit(main())
