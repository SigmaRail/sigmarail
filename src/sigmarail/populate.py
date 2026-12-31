"""
Command to populate ClickHouse metrics tables (daily_metrics, weekly_metrics, etc.)
"""
import argparse
import dataclasses
import logging
import math
import json
import os
import re
import time
import yaml
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import pandas as pd

if __name__ == '__main__' and __package__ is None:
    project_src = Path(__file__).resolve().parents[1]
    if str(project_src) not in sys.path:
        sys.path.insert(0, str(project_src))

from sigmarail.database import declared_create_table, get_client, load_schema

from sigmarail.config import (
    create_shared_parser,
    get_schema_contract,
    get_schema_modules,
    process_shared_args,
    app_config,
    get_data_config,
    get_database_config,
    get_project_root,
)
from sigmarail.build_id import BUILD_ID_COLUMN, build_id_text, new_build_id
from sigmarail.fingerprints import quote_string
from sigmarail.transform_sql import (
    TransformSpec,
    chunk_insert_sql,
    discover_legacy_transform_files,
    discover_transform_specs,
    parse_header_config,
    parse_transform,
    register_all_transform_views,
    register_transform_view,
    transform_catalog,
    view_name_for,
)
from sigmarail_spec.lang.screener import screener_source_tables

from sigmarail import ch_deletes
from sigmarail import fingerprints
from sigmarail import lineage
from sigmarail import populate_retry
from sigmarail import populate_runs
from sigmarail import sp500_unmapped
from sigmarail import ticker_gate
from sigmarail.refresh_scope import (
    PRICE_SOURCES,
    PendingPlan,
    RefreshPlan,
    carry_unfinished,
    finish_target,
    detect_restatements,
    find_target_stale,
    is_as_reported,
    is_session_dated,
    latest_target_date,
    target_stale_dates_query,
    date_scoped_targets,
    price_derived_targets,
    transform_benchmarks,
    transform_grain,
    transform_lookahead_sessions,
)

logger = logging.getLogger(__name__)

# Stored screens are masks over the spine (ADR 0051), its component tables (#1682) and every sibling table with a column in
# the catalog, however few of its columns are admitted (ADR 0071 rules 2 and 5).
SCREEN_SOURCES = screener_source_tables()


def _read_tickers(values: Optional[List[str]]) -> Optional[List[str]]:
    """Tickers from ``--tickers``: names separated by spaces or commas, or ``@FILE``."""
    if not values:
        return None
    names: List[str] = []
    for value in values:
        text = Path(value[1:]).read_text() if value.startswith("@") else value
        names += [t.strip().upper() for t in re.split(r"[\s,]+", text) if t.strip()]
    if not names:
        raise ValueError("--tickers named no ticker")
    return sorted(set(names))


class _RebuildStopped(Exception):
    """A --rebuild piece failed and was reported; the swap does not happen."""


def _rename_created_table(statement: str, table: str, new: str) -> str:
    """``statement``'s ``CREATE TABLE <table>``, creating ``new`` instead."""
    renamed, count = re.subn(
        r"(?i)(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)`?" + re.escape(table) + r"`?(?![\w.])",
        lambda m: m.group(1) + new, statement, count=1,
    )
    if not count:
        raise ValueError(f"no CREATE TABLE {table} in the schema statement")
    return renamed


def _repoint_self_reads(ddl: str, table: str, new: str) -> str:
    """A view's DDL with its reads of ``table`` (``FROM``/``JOIN``) pointed at ``new``."""
    return re.sub(
        r"(?i)\b(FROM|JOIN)(\s+)((?:`?\w+`?\.)?)`?" + re.escape(table) + r"`?(?![\w(.])",
        lambda m: m.group(1) + m.group(2) + m.group(3) + new, ddl,
    )


def _rebuild_pieces(first: date, last: date, months: int) -> List[Tuple[date, date]]:
    """``[first, last]`` in calendar pieces of ``months`` months, oldest first."""
    pieces = []
    start = date(first.year, (first.month - 1) // months * months + 1, 1)
    while start <= last:
        month = start.month - 1 + months
        stop = date(start.year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
        pieces.append((max(start, first), min(stop, last)))
        stop_next = stop + timedelta(days=1)
        start = stop_next
    return pieces


def _to_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _metric_sql_sort_key(path: Path) -> Tuple[int, str]:
    """Sort transform files by numeric prefix (98 before 100), then filename."""
    match = re.match(r'^(\d+)-', path.name)
    order = int(match.group(1)) if match else 999999
    return (order, path.name)


# Filename overrides are retained for legacy transforms without COMMENT config.
# View transforms declare on_hold in their COMMENT JSON.
DEPRECATED_POPULATE_SQL_FILES = frozenset({
})
ON_HOLD_POPULATE_SQL_FILES = frozenset({
})


def _split_metrics_args(metrics: Optional[List[str]]) -> Optional[List[str]]:
    """Expand CLI --metrics tokens; accept comma-separated lists in one arg."""
    if metrics is None:
        return None
    expanded: List[str] = []
    for token in metrics:
        for part in str(token).split(","):
            name = part.strip()
            if name:
                expanded.append(name)
    return expanded


def _rewrite_metric_sql_database_qualifier(sql_content: str) -> str:
    """Rewrite the SigmaRail database qualifier for isolated test databases."""
    if app_config.mode != "test":
        return sql_content
    db = get_database_config().database
    if not db or db == "sigmarail":
        return sql_content
    return sql_content.replace("sigmarail.", f"{db}.")


def _env_number(name: str, default: float) -> float:
    """A numeric environment setting; unset or empty is the default, and so is a malformed value."""
    try:
        value = float(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = float('nan')
    if not math.isfinite(value) or value < 0:
        logger.warning(f"{name}={os.environ.get(name)!r} is not a usable number; using {default}")
        return default
    return value


#: Chunk sizes in days after a memory failure, largest first: 12m, 6m, 3m, 1m, 2w, 1w, 3d, 1d.
CHUNK_SIZE_LADDER = (365, 180, 90, 30, 14, 7, 3, 1)


class DataPopulator:
    """A class to populate metrics tables in ClickHouse."""

    # Sharadar source tables are owned by sigmarail-load, not by transforms.
    BASE_DATA_TABLES = {
        'tickers', 'sep', 'sfp', 'metrics', 'daily', 'sf1', 'actions',
        'events', 'sf2', 'sf3', 'sf3a', 'sf3b', 'sp500',
    }

    # Snapshots that are written once and never rewritten (ADR 0047 rule 3): their
    # history can't be rebuilt from any source, so --rebuild never drops them.
    SNAPSHOT_TABLES = set(lineage.SNAPSHOT_TABLES)

    # Before the earliest SEP/SFP session (1997-12-31); a full-history
    # refresh starts here.
    FULL_HISTORY_START = '1997-01-01'
    # The chunk being run, as the work_* view parameters naming its rows in lineage_work
    # (ADR 0127); None for a transform that takes no ticker scope.
    _work: Optional[Dict[str, Any]] = None
    # A memory failure splits a chunk's tickers by hash into at most this many parts.
    MAX_HASH_PARTS = 64
    # Read transform definitions from source files instead of the catalog
    # (--plan, which must not register views).
    use_file_specs = False
    # Restated tickers refresh in batches of this many tickers, over date
    # chunks of this many days (ADR 0031: full history, few tickers). A chunk spans at most
    # 97 calendar months, under ClickHouse's default of 100 partitions per INSERT block for
    # the monthly-partitioned targets (toYYYYMM); 3650 days wrote ~121 and failed (#363).
    # A transform whose chunks cost more per month sets a shorter one with
    # "scoped_chunk_size" in its view COMMENT (#375).
    SCOPED_TICKER_BATCH = 250
    SCOPED_CHUNK_DAYS = 2920
    # An all-tickers range longer than this, for a per-ticker transform that takes a
    # ticker scope, runs the same way: ticker batches over long date chunks (#238).
    # Each statement reads its lookback (400 days for daily_metrics_derived) for every
    # ticker in scope, so date chunks of every ticker cost the same however short.
    BATCHED_RANGE_DAYS = 365
    # Calendar days around a range whose SEP/SFP tickers make up its batches.
    SOURCE_TICKER_MARGIN_DAYS = 31
    #: Statements run again after a memory failure in this run (the run record counts them).
    retries = 0
    #: One record per target of this run; populate_metrics makes a new list for each run.
    run_transforms: Sequence[Dict[str, Any]] = ()
    #: The transforms this run was given; populate_metrics sets them for each run.
    run_specs: Sequence[Any] = ()
    # Stale tickers whose keys are read and deleted together (ADR 0024).
    STALE_DELETE_BATCH = 50
    #: A dropped connection splits the chunk like a memory failure; set by --rebuild (#1309).
    _split_on_server_drop = False
    #: --rebuild builds a table as <table>_rebuild and keeps the old rows as <table>_before_rebuild.
    REBUILD_SUFFIX = '_rebuild'
    BEFORE_REBUILD_SUFFIX = '_before_rebuild'
    #: Months in one --rebuild piece, oldest first; a piece that fails on memory is split.
    REBUILD_PIECE_MONTHS = 3

    def __init__(self, modules: Optional[List[str]] = None):
        """Initialize the DataPopulator for the core or selected modules."""
        self.modules = sorted(set(modules or []))
        # The database may contain views from other SigmaRail modules or local
        # extensions. Only transforms admitted by the selected contracts run.
        self.allowed_transform_targets = {
            table["name"] for table in get_schema_contract(self.modules)
        } - self.BASE_DATA_TABLES
        self.client = get_client()
        if not self.client:
            raise RuntimeError(f"Failed to get ClickHouse client for mode '{app_config.mode}'")
        self._work = None
        self.use_file_specs = False
        # Written into every row this run inserts (ADR 0068 rule 10).
        self.build_id = new_build_id()
        logger.info("Populate build_id %s", self.build_id)
        #: Per transform: pieces, stale reasons, chunks, retries, seconds (populate-runs.jsonl).
        self.run_transforms: List[Dict[str, Any]] = []

        # Define chunk size mappings
        self.chunk_size_mappings = {
            '0m': None,    # Complete timeframe (no chunking)
            '1w': 7,       # 1 week
            '1m': 30,      # 1 month
            '3m': 90,      # 3 months
            '6m': 180,     # 6 months
            '12m': 365     # 12 months
        }

    def _server_is_darwin(self) -> bool:
        """Whether the ClickHouse *server* runs on macOS, where the conservative settings apply.

        populate runs in the Linux data-updater container against a macOS-hosted server, so
        the client's own platform says nothing about the server (#373). Ask the server once;
        SIGMARAIL_CLICKHOUSE_SERVER_OS (darwin/linux) overrides. An unanswered query falls back
        to the client's platform for that call only, and the next call asks again.
        """
        cached = getattr(self, '_server_darwin', None)
        if cached is not None:
            return cached
        override = os.environ.get('SIGMARAIL_CLICKHOUSE_SERVER_OS', '').strip().lower()
        if override in ('darwin', 'linux'):
            self._server_darwin = override == 'darwin'
            return self._server_darwin
        if override:
            logger.warning(
                f"SIGMARAIL_CLICKHOUSE_SERVER_OS={override!r} is not darwin or linux; asking the server"
            )
        try:
            rows = self.client.query(
                "SELECT value FROM system.build_options WHERE name = 'SYSTEM'"
            ).result_rows
            system = str(rows[0][0]).strip().lower() if rows else ''
        except Exception as e:
            system = ''
            reason = str(e)
        else:
            reason = f'unexpected answer {system!r}'
        if system in ('darwin', 'linux'):
            # Only a real answer is cached: a failed lookup (often right after a server
            # restart) is retried on the next call instead of fixing the settings for the run.
            self._server_darwin = system == 'darwin'
            return self._server_darwin
        fallback = sys.platform == 'darwin'
        logger.error(
            f"Could not read the ClickHouse server's OS ({reason}); "
            f"using the client's ({sys.platform}) for this call"
        )
        return fallback

    def _populate_query_settings(self, sql_or_spec=None) -> Dict:
        """Conservative per-query limits to avoid macOS-server SIGILL crashes under memory pressure.

        Override via env: SIGMARAIL_POPULATE_MAX_MEMORY_BYTES, SIGMARAIL_POPULATE_MAX_THREADS, etc.
        A transform can override selected limits through its view COMMENT config.
        """
        default_mem = '4000000000' if self._server_is_darwin() else '6000000000'
        default_threads = '4' if self._server_is_darwin() else '6'
        max_memory = int(os.environ.get('SIGMARAIL_POPULATE_MAX_MEMORY_BYTES', default_mem))
        max_memory_user = int(os.environ.get(
            'SIGMARAIL_POPULATE_MAX_MEMORY_USER_BYTES',
            str(min(int(max_memory * 1.1), 8_000_000_000)),
        ))
        max_threads = int(os.environ.get('SIGMARAIL_POPULATE_MAX_THREADS', default_threads))
        settings = {
            'max_memory_usage': max_memory,
            'max_memory_usage_for_user': max_memory_user,
            'max_bytes_before_external_group_by': 1_000_000_000,
            'max_bytes_before_external_sort': 1_000_000_000,
            'max_threads': max_threads,
            'max_block_size': 32768 if self._server_is_darwin() else 65536,
        }
        # macOS native 26.x SIGILL in LLVM JIT (clickhouse-*.ips: JITCompiler::compile via
        # compile_aggregate_expressions and/or compile_expressions). Same SQL/results.
        if self._server_is_darwin() and os.environ.get('SIGMARAIL_POPULATE_COMPILE_AGGREGATES', '0') != '1':
            settings['compile_aggregate_expressions'] = 0
            settings['compile_expressions'] = 0
            settings['compile_sort_description'] = 0
        if isinstance(sql_or_spec, TransformSpec):
            for setting_name in ('max_memory_usage', 'max_memory_usage_for_user'):
                memory_limit = sql_or_spec.config.get(setting_name)
                if memory_limit is not None:
                    memory_limit = int(memory_limit)
                    if memory_limit < 1:
                        raise ValueError(f'{setting_name} must be positive')
                    settings[setting_name] = memory_limit
            partition_limit = sql_or_spec.config.get('max_partitions_per_insert_block')
            if partition_limit is not None:
                partition_limit = int(partition_limit)
                if partition_limit < 1:
                    raise ValueError('max_partitions_per_insert_block must be positive')
                settings['max_partitions_per_insert_block'] = partition_limit
            final_partition_merge = sql_or_spec.config.get(
                'do_not_merge_across_partitions_select_final'
            )
            if final_partition_merge is not None:
                final_partition_merge = int(final_partition_merge)
                if final_partition_merge not in (0, 1):
                    raise ValueError(
                        'do_not_merge_across_partitions_select_final must be 0 or 1'
                    )
                settings['do_not_merge_across_partitions_select_final'] = (
                    final_partition_merge
                )
        return settings

    def _inter_chunk_sleep_seconds(self) -> float:
        default = '0' if self._server_is_darwin() else '3'
        return float(os.environ.get('SIGMARAIL_POPULATE_INTER_CHUNK_SLEEP_SEC', default))

    def _merge_wait_timeout_seconds(self) -> int:
        default = '300' if self._server_is_darwin() else '180'
        return int(os.environ.get('SIGMARAIL_POPULATE_MERGE_WAIT_SEC', default))

    def _refresh_client(self) -> None:
        """New HTTP session per chunk — avoids crashes seen reusing sessions on macOS."""
        fresh = get_client()
        if not fresh:
            raise RuntimeError('Failed to refresh ClickHouse client')
        try:
            self.client.close()
        except Exception:
            pass
        self.client = fresh

    def _transform_target_table(self, sql_or_spec) -> Optional[str]:
        if isinstance(sql_or_spec, TransformSpec):
            return sql_or_spec.target
        config = self._parse_transform_config(sql_or_spec)
        if config:
            return config.get('target')
        return None

    def _chunk_sql_params(
        self,
        sql_or_spec,
        chunk_start: str,
        chunk_end: str,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            'chunk_start_date': chunk_start,
            'chunk_end_date': chunk_end,
        }
        if isinstance(sql_or_spec, TransformSpec) and 'work_chunk' in sql_or_spec.param_names:
            # The view reads its tickers from lineage_work by these numbers (ADR 0127 rule 3).
            if self._work is None:
                raise ValueError(
                    f"{self._transform_label(sql_or_spec)} reads its tickers from lineage_work; "
                    "it runs only as a planned chunk"
                )
            params.update(self._work)
        return params

    def _chunk_dates_already_populated(
        self, target_table: str, chunk_start: str, chunk_end: str
    ) -> bool:
        """Skip chunks already filled (resume after a crash without --start-date).

        Used only for transforms outside the price pipeline; price-derived
        transforms run exactly the ranges the refresh plan names.
        """
        if os.environ.get('SIGMARAIL_POPULATE_FORCE_CHUNKS', '').strip().lower() in ('1', 'true', 'yes'):
            return False
        try:
            result = self.client.query(
                f"""
                SELECT
                    (SELECT count() FROM daily_price_sequence
                     WHERE date BETWEEN toDate('{chunk_start}') AND toDate('{chunk_end}')) AS expected_days,
                    (SELECT countDistinct(date) FROM {target_table}
                     WHERE date BETWEEN toDate('{chunk_start}') AND toDate('{chunk_end}')) AS populated_days
                """
            )
            if not result.result_rows:
                return False
            expected, populated = int(result.result_rows[0][0]), int(result.result_rows[0][1])
            return expected > 0 and populated >= expected
        except Exception as e:
            logger.debug(f"    Chunk resume check skipped: {e}")
        return False

    def _get_all_derived_tables(self) -> List[str]:
        """All derived tables written by transform SQL — parsed from transform targets.

        A hand-curated list drifts silently: new transforms never run in the test
        fixture populate (empty marts) and never drop under --rebuild. Parsing the
        target out of each transform keeps this complete by construction.
        """
        tables: set[str] = set()
        for spec in discover_transform_specs(modules=self.modules):
            if spec.target:
                tables.add(spec.target)
        for sql_file in discover_legacy_transform_files():
            for match in re.finditer(
                r'INSERT\s+INTO\s+(?:[A-Za-z_]\w*\.)?([A-Za-z_]\w*)',
                sql_file.read_text(),
            ):
                tables.add(match.group(1))
        # Never list base data tables even if a transform mentions them, nor
        # snapshots, which no rebuild can restore (ADR 0047).
        return sorted((tables - self.BASE_DATA_TABLES - self.SNAPSHOT_TABLES) & self.allowed_transform_targets)

    def _spec_matches_request(self, spec: TransformSpec, requested: str) -> bool:
        """Match --metrics by slug ('relative-strength') or target ('relative_strength')."""
        requested_normalized = requested.replace('-', '_')
        if spec.name.replace('-', '_') == requested_normalized:
            return True
        if spec.target and spec.target.replace('-', '_') == requested_normalized:
            return True
        if spec.view_name and spec.view_name == requested_normalized:
            return True
        return False

    def _spec_on_hold(self, spec: TransformSpec) -> bool:
        """Whether the transform is explicitly held in view config or legacy filenames."""
        if spec.config.get('on_hold'):
            return True
        if spec.path is not None:
            return spec.path.name in ON_HOLD_POPULATE_SQL_FILES
        return False

    def _spec_deprecated(self, spec: TransformSpec) -> bool:
        """Deprecated/on-hold per COMMENT config (view) or filename sets (legacy)."""
        if spec.deprecated or self._spec_on_hold(spec):
            return True
        if spec.path is not None:
            return spec.path.name in DEPRECATED_POPULATE_SQL_FILES
        return False

    def _get_transform_specs(self, requested_metrics: List[str] = None) -> List[TransformSpec]:
        """Populate's transform schedule — registered xform_* views from the DB.

        The database is the schedule: ordering (config.order), chunk_size,
        sources and deprecated flags come from the COMMENT JSON on registered
        views. File-derived specs are the fallback when the catalog is empty
        (e.g. unit tests without a client); legacy insert-shape files run when
        no registered view covers their target (dual-shape migration path).
        """
        specs = []
        if not self.use_file_specs:
            try:
                specs = transform_catalog(self.client)
            except Exception as e:
                logger.warning(f"Transform catalog read failed; falling back to files: {e}")

        if specs:
            file_by_view = {
                local.view_name: local.path
                for local in discover_transform_specs(modules=self.modules)
                if local.view_name and local.path
            }
            managed_specs: List[TransformSpec] = []
            for spec in specs:
                spec.path = file_by_view.get(spec.view_name)
                if (
                    spec.view_name
                    and spec.view_name.startswith('xform_heal_')
                    and spec.path is None
                ):
                    logger.warning(
                        "Ignoring orphaned healing transform view not defined in this source tree: %s",
                        spec.view_name,
                    )
                    continue
                managed_specs.append(spec)
            specs = managed_specs
        else:
            specs = discover_transform_specs(modules=self.modules)

        view_targets = {s.target for s in specs if s.target}
        for path in sorted(discover_legacy_transform_files(), key=_metric_sql_sort_key):
            try:
                legacy = parse_transform(path.read_text(), path=path)
            except Exception as e:
                logger.warning(f"Could not parse legacy transform {path.name}: {e}")
                continue
            if legacy.target in view_targets:
                continue
            specs.append(legacy)

        specs = [
            spec for spec in specs
            if spec.target in self.allowed_transform_targets
        ]

        specs.sort(key=lambda s: (s.order, s.name))
        logger.debug(f"Transform schedule: {[(s.order, s.name) for s in specs]}")

        if not requested_metrics or 'all' in requested_metrics:
            kept = []
            for spec in specs:
                if self._spec_deprecated(spec):
                    logger.info("Skipping deprecated/on-hold transform: %s", spec.name)
                    continue
                kept.append(spec)
            return kept

        selected = [
            spec for spec in specs
            if any(self._spec_matches_request(spec, r) for r in requested_metrics)
        ]
        held = [spec for spec in selected if self._spec_on_hold(spec)]
        for spec in held:
            logger.info(
                "Skipping on-hold transform, including explicit request: %s",
                spec.name,
            )
        return [spec for spec in selected if not self._spec_on_hold(spec)]

    def _scoped_chunk_days(self, sql_or_spec, chunk_size_days: int) -> int:
        """Days per date chunk when ticker batches run over long ranges.

        SCOPED_CHUNK_DAYS by default. A transform whose memory grows with the months in a
        chunk sets "scoped_chunk_size" (a chunk_size value such as "6m") in its view COMMENT:
        each monthly part costs every ticker in the batch at least one granule, so a long
        chunk can pass the memory cap however few tickers it holds (#375).
        """
        if isinstance(sql_or_spec, TransformSpec):
            config = sql_or_spec.config or {}
        else:
            config = self._parse_transform_config(sql_or_spec) or {}
        if 'scoped_chunk_size' in config:
            key = str(config['scoped_chunk_size']).strip().lower()
            days = self.chunk_size_mappings.get(key)
            if days is None:
                allowed = sorted(k for k, v in self.chunk_size_mappings.items() if v is not None)
                raise ValueError(
                    f"{self._transform_label(sql_or_spec)}: scoped_chunk_size must be one of {allowed}, got {key!r}"
                )
            return max(chunk_size_days, days)
        return max(chunk_size_days, self.SCOPED_CHUNK_DAYS)

    def _get_chunk_size_for_transform(self, sql_or_spec) -> Optional[int]:
        """Get chunk size (days) for a transform from its config chunk_size key."""
        # Test and tooling override: one chunk size for every chunked transform, for
        # example "12m" on small synthetic datasets. Transforms without a chunk size
        # take no date parameters and are never chunked. Unset in production.
        override = os.environ.get('SIGMARAIL_POPULATE_CHUNK_SIZE', '').strip().lower()
        if override and self.chunk_size_mappings.get(override) is None:
            allowed = sorted(k for k, v in self.chunk_size_mappings.items() if v is not None)
            raise ValueError(f"SIGMARAIL_POPULATE_CHUNK_SIZE must be one of {allowed}, got {override!r}")
        if isinstance(sql_or_spec, TransformSpec):
            config = sql_or_spec.config
            label = sql_or_spec.view_name or sql_or_spec.name
        else:
            config = self._parse_transform_config(sql_or_spec)
            label = sql_or_spec.name
        if config and 'chunk_size' in config:
            chunk_size_str = str(config['chunk_size']).strip().lower()
            result = self.chunk_size_mappings.get(chunk_size_str)
            if override and result is not None:
                result = self.chunk_size_mappings[override]
            logger.debug(f"Chunk size from config for {label}: {chunk_size_str} -> {result}")
            return result
        return None

    def _determine_processing_chunks(self, start_date: str, end_date: str, chunk_size_days: int) -> List[Tuple[str, str]]:
        """Determine the processing chunks for a given date range and chunk size."""
        if chunk_size_days is None:
            # No chunking - process entire range
            return [(start_date, end_date)]

        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d')

        chunks = []
        current_dt = start_dt

        while current_dt <= end_dt:
            chunk_end_dt = min(current_dt + timedelta(days=chunk_size_days - 1), end_dt)
            chunks.append((
                current_dt.strftime('%Y-%m-%d'),
                chunk_end_dt.strftime('%Y-%m-%d')
            ))
            current_dt = chunk_end_dt + timedelta(days=1)

        return chunks

    def _registration_failures_in_scope(
        self, reg_errors: List[tuple], requested_metrics: List[str]
    ) -> List[tuple]:
        """Failed view registrations that affect the requested schedule.

        A view missing from system.tables drops its transform from the
        catalog-built schedule entirely — `--metrics all` would leave the
        target stale while reporting success. Every unparseable file and any
        non-deprecated failure blocks `all`; explicit metrics only block on
        transforms they actually name (slug, target, or view name).
        Deprecated/on-hold transforms are skipped by the schedule anyway, so
        their registration failure does not block.
        """
        requested = requested_metrics or []
        run_all = not requested or 'all' in requested
        spec_by_view = {
            spec.view_name: spec
            for spec in discover_transform_specs(modules=self.modules)
            if spec.view_name
        }
        blocking: List[tuple] = []
        for name, err in reg_errors:
            spec = spec_by_view.get(name)
            if spec is not None and self._spec_deprecated(spec):
                continue
            if run_all:
                blocking.append((name, err))
                continue
            if spec is not None:
                if any(self._spec_matches_request(spec, r) for r in requested):
                    blocking.append((name, err))
            else:
                # Unparseable file — match on filename-derived names only.
                wanted = {Path(name).stem.replace('-', '_'), view_name_for(Path(name))}
                if any(r.replace('-', '_') in wanted for r in requested):
                    blocking.append((name, err))
        return blocking

    def _transform_label(self, sql_or_spec) -> str:
        if isinstance(sql_or_spec, TransformSpec):
            return sql_or_spec.view_name or sql_or_spec.name
        return sql_or_spec.name

    def _transform_run_sql(self, sql_or_spec, params: Dict[str, Any]) -> str:
        """Runnable SQL for a spec/chunk: a small INSERT through the view that writes the run's ``build_id``.

        A legacy ``INSERT INTO`` body cannot write ``build_id``, so its rows would fail the lineage
        audit on every run (ADR 0068 rule 10); it is refused. None remain in the source tree.
        """
        if isinstance(sql_or_spec, TransformSpec) and sql_or_spec.shape == 'view':
            build_id = self.__dict__.setdefault('build_id', new_build_id())
            if not self._check_build_id_column(sql_or_spec):
                build_id = None
            return chunk_insert_sql(sql_or_spec, params, build_id=build_id)
        raise RuntimeError(
            f"{self._transform_label(sql_or_spec)} is a legacy INSERT transform, which cannot write "
            f"{BUILD_ID_COLUMN}; define it as an xform_* view (ADR 0068 rule 10)"
        )

    def _check_build_id_column(self, spec: TransformSpec) -> bool:
        """Whether ``spec``'s target takes the run's ``build_id``; fail when a schema target can't.

        Every target defined in the schema files has the column (ADR 0068 rule 10), so a schema
        target without it is a missing migration and the run stops rather than write rows the
        audit would reject. Only a registered view whose target is defined in no schema file is
        written without the column, with a warning. A view inserted without a column list takes
        the id by position, so there the column must also be the target's last insertable one.
        Checked once per target and run.
        """
        checked = self.__dict__.setdefault('_build_id_checked', {})
        if spec.target in checked:
            return checked[spec.target]
        names = [
            row[0]
            for row in self.client.query(
                "SELECT name FROM system.columns WHERE database = currentDatabase() "
                "AND table = {table:String} AND default_kind NOT IN ('MATERIALIZED', 'ALIAS', 'EPHEMERAL') "
                "ORDER BY position",
                parameters={'table': spec.target},
            ).result_rows
        ]
        if BUILD_ID_COLUMN not in names:
            schema_targets = getattr(self, 'allowed_transform_targets', None)
            if schema_targets is None or spec.target in schema_targets:
                raise RuntimeError(
                    f"{spec.target} has no {BUILD_ID_COLUMN} column; apply the schema (sigmarail-schema --apply) first"
                )
            logger.warning(
                "%s is defined in no schema file and has no %s column; its rows are written without one",
                spec.target, BUILD_ID_COLUMN,
            )
            checked[spec.target] = False
            return False
        if not spec.columns and names[-1] != BUILD_ID_COLUMN:
            raise RuntimeError(
                f"{spec.target}: {spec.view_name} inserts by position, but {BUILD_ID_COLUMN} is not the "
                f"target's last column ({names[-1]} is)"
            )
        checked[spec.target] = True
        return True

    def _execute_transform_without_params(self, sql_or_spec) -> bool:
        """Execute a SQL transform that doesn't use parameters (like preprocessing files).

        It writes its whole target in one statement, so a memory failure cannot be split; it
        waits and runs again, after ``_undo_partial_insert`` has made a second insert safe.
        """
        label = self._transform_label(sql_or_spec)
        waits = populate_retry.RETRY_DELAYS
        for attempt in range(len(waits) + 1):
            try:
                logger.debug(f"    Executing SQL: {label} (no parameters)")
                params = self._chunk_sql_params(sql_or_spec, '', '')
                sql_content = self._transform_run_sql(sql_or_spec, params)
                self.client.command(sql_content, settings=self._populate_query_settings(sql_or_spec))
                logger.info(f"    Successfully executed: {label}")
                return True
            except Exception as e:
                logger.error(f"    Failed to execute {label}: {e}")
                table = self._table_name(sql_or_spec)
                if not self._is_memory_limit_error(e):
                    print(f"    ❌ {table} failed. ClickHouse said: {populate_retry.first_line(e)}", flush=True)
                    return False
                if attempt == len(waits):
                    populate_retry.say(
                        f"    ❌ {table} still failed on memory after {len(waits)} waits. "
                        f"ClickHouse said: {populate_retry.first_line(e)}"
                    )
                    return False
                populate_retry.say(
                    f"    ⚠️  {table} failed on memory. It is written in one statement, which runs again "
                    f"after a wait. ClickHouse said: {populate_retry.first_line(e)}"
                )
                if not self._undo_partial_insert(table, sql_or_spec):
                    return False
                populate_retry.say(
                    f"    ⏳ Waiting {waits[attempt]} seconds, then running the same statement again "
                    f"({attempt + 1} of {len(waits)})."
                )
                self.retries += 1
                time.sleep(waits[attempt])
        return False

    def _undo_partial_insert(self, table: str, sql_or_spec=None) -> bool:
        """Make a second insert into ``table`` hold each row once, or say why it cannot.

        A failed insert may have written some of its rows. A ReplacingMergeTree target replaces
        them by key when the insert runs again. Another target first loses the rows this run's
        build_id wrote (ADR 0068 rule 10); without that column the insert is not run again.
        Nor is it when another transform of this run writes ``table``: its rows carry the same
        build_id and would be removed too.
        """
        own = self._transform_label(sql_or_spec) if sql_or_spec is not None else None
        others = [spec for spec in self.run_specs
                  if self._transform_label(spec) != own and self._table_name(spec) == table]
        if others:
            populate_retry.say(
                f"    ❌ {table} is also written by {self._transform_label(others[0])} in this run, so "
                "this run's rows in it cannot be removed for one transform alone; the statement is not run again."
            )
            return False
        retrying = self._retrying_client()
        engine_rows = retrying.query(
            "SELECT engine FROM system.tables WHERE database = currentDatabase() AND name = {t:String}",
            parameters={'t': table},
        ).result_rows
        engine = str(engine_rows[0][0]) if engine_rows else ''
        if 'ReplacingMergeTree' in engine:
            populate_retry.say(f"    {table} replaces rows by key, so running the statement again writes each row once.")
            return True
        has_build_id = retrying.query(
            "SELECT count() FROM system.columns WHERE database = currentDatabase() "
            "AND table = {t:String} AND name = {c:String}",
            parameters={'t': table, 'c': BUILD_ID_COLUMN},
        ).result_rows[0][0]
        if not has_build_id:
            populate_retry.say(
                f"    ❌ {table} keeps every row it is given and cannot tell this run's rows apart, "
                "so the statement is not run again."
            )
            return False
        populate_retry.say(f"    🧹 Removing the rows this run wrote to {table} before running the statement again.")
        retrying.command(
            f"DELETE FROM {fingerprints.quote_identifier(table)} WHERE {BUILD_ID_COLUMN} = {int(self.build_id)}",
            settings={'lightweight_deletes_sync': 2},
        )
        return True

    def _is_connection_reset_error(self, error: Exception) -> bool:
        """Check if the error is a connection reset error that can be recovered from."""
        error_str = str(error).lower()
        return ('connection reset' in error_str or
                'connection aborted' in error_str or
                'connectionreseterror' in error_str)

    def _is_server_down_error(self, error: Exception) -> bool:
        """ClickHouse went away: refused while it restarts, or the query's connection dropped
        when the process aborted (crash/OOM/kill)."""
        error_str = str(error).lower()
        if 'db::exception' in error_str:
            return False  # the server answered: e.g. a remote() source refused, not this server
        return (
            'connection refused' in error_str
            or 'errno 61' in error_str
            or 'errno 111' in error_str
            or 'failed to establish a new connection' in error_str
            or 'remotedisconnected' in error_str
            or 'remote end closed connection' in error_str
            or 'incompleteread' in error_str
            or 'broken pipe' in error_str
            or 'failed to refresh clickhouse client' in error_str
        )

    def _wait_for_server(self) -> bool:
        """Wait for a restarted ClickHouse to answer, with a fresh client (#379).

        The watchdog restarts the server within seconds of an abort (#378). Waits up to
        SIGMARAIL_POPULATE_SERVER_WAIT_SEC (default 600) and returns whether it answered.
        """
        deadline = time.monotonic() + _env_number('SIGMARAIL_POPULATE_SERVER_WAIT_SEC', 600.0)
        while True:
            try:
                self._refresh_client()
                self.client.query('SELECT 1')
                return True
            except Exception as e:
                if time.monotonic() >= deadline:
                    logger.error(f"    ❌ ClickHouse did not come back: {e}")
                    return False
                time.sleep(5)

    def _count_retry(self) -> None:
        self.retries += 1

    def _retrying_client(self) -> populate_retry.RetryingClient:
        """The client, for statements that may run again after a memory failure (#1256)."""
        return populate_retry.RetryingClient(lambda: self.client, on_retry=self._count_retry)

    def _is_memory_limit_error(self, error: Exception) -> bool:
        """Out of memory: Code 241, or a change (Code 341) that failed for that reason."""
        return populate_retry.is_memory_error(error)

    def _table_name(self, sql_or_spec) -> str:
        """The table a transform writes, for a line a person reads; else the transform's name."""
        try:
            target = self._transform_target_table(sql_or_spec)
        except Exception:  # noqa: BLE001 - a name for a log line never fails the run
            target = None
        return target or self._transform_label(sql_or_spec)

    def _chunk_text(self, sql_or_spec, chunk_start: str, chunk_end: str) -> str:
        """``daily_metrics, 2020-05-15 to 2020-05-21 (7 days, 120 tickers)`` for cause lines."""
        days = (_to_date(chunk_end) - _to_date(chunk_start)).days + 1
        work = self._work
        if work is None:
            tickers = "all tickers"
        else:
            tickers = f"work round {work['work_round']} chunk {work['work_chunk']}"
            if work['work_parts'] > 1:
                tickers += f", ticker part {work['work_part'] + 1} of {work['work_parts']}"
        return (f"{self._table_name(sql_or_spec)}, {chunk_start} to {chunk_end} "
                f"({days} {'day' if days == 1 else 'days'}, {tickers})")

    def _release_memory(self) -> None:
        """Best-effort cache release between chunks (off by default on macOS — correlates with SIGILL)."""
        if self._server_is_darwin() and os.environ.get(
            'SIGMARAIL_POPULATE_ENABLE_MEMORY_COMMANDS', ''
        ).strip().lower() not in ('1', 'true', 'yes'):
            return
        if os.environ.get('SIGMARAIL_POPULATE_SKIP_MEMORY_COMMANDS', '').strip().lower() in ('1', 'true', 'yes'):
            return
        commands = [
            'SYSTEM DROP MARK CACHE',
            'SYSTEM DROP UNCOMPRESSED CACHE',
        ]
        if not self._server_is_darwin():
            commands.append('SYSTEM JEMALLOC PURGE')
        for command in commands:
            try:
                self.client.command(command)
            except Exception as e:
                logger.debug(f"    Memory cleanup skipped for {command}: {e}")
        logger.debug('    🧹 Memory cleanup pass finished')

    def _pause_between_chunks(self, merge_table: Optional[str] = None) -> None:
        """Let background merges drain before the next heavy INSERT SELECT."""
        sleep_sec = self._inter_chunk_sleep_seconds()
        if sleep_sec > 0:
            logger.info(f"    ⏳ Waiting {sleep_sec:g}s before next chunk...")
            time.sleep(sleep_sec)
        timeout = self._merge_wait_timeout_seconds()
        if timeout <= 0:
            return
        deadline = time.time() + timeout
        merge_filter = ""
        if merge_table:
            merge_filter = f" AND table = '{merge_table}'"
        while time.time() < deadline:
            try:
                result = self.client.query(
                    "SELECT count() FROM system.merges WHERE database = currentDatabase()"
                    + merge_filter
                )
                pending = int(result.result_rows[0][0]) if result.result_rows else 0
                if pending == 0:
                    return
                logger.info(f"    ⏳ {pending} merge(s) still running for {merge_table or 'database'}...")
                time.sleep(5)
            except Exception as e:
                logger.debug(f"    Merge wait stopped: {e}")
                return
        logger.warning(
            f"    ⚠️  Timed out after {timeout}s waiting for merges; continuing anyway"
        )

    def _get_smaller_chunk_size(self, current_chunk_size: int) -> Optional[int]:
        """Get the next smaller chunk size for error recovery."""
        chunk_hierarchy = CHUNK_SIZE_LADDER

        try:
            current_index = chunk_hierarchy.index(current_chunk_size)
            if current_index < len(chunk_hierarchy) - 1:
                return chunk_hierarchy[current_index + 1]
        except ValueError:
            # Current chunk size not in hierarchy, find the next smaller one
            for size in chunk_hierarchy:
                if size < current_chunk_size:
                    return size

        return None  # No smaller chunk size available (already at 1 day)

    def _execute_transform_for_chunk_with_recovery(
        self,
        sql_or_spec,
        chunk_start: str,
        chunk_end: str,
        original_chunk_size: int,
        merge_table: Optional[str] = None,
        _server_restarts: int = 0,
    ) -> bool:
        """Execute a SQL transform for a specific chunk with error recovery.

        Strategy: On memory error, immediately reduce chunk size rather than retrying.
        If the server goes away, wait for it and run the chunk again from the top (#379).
        """
        label = self._transform_label(sql_or_spec)
        params = self._chunk_sql_params(sql_or_spec, chunk_start, chunk_end)
        sql_content = self._transform_run_sql(sql_or_spec, params)
        # View shape renders params as view-invocation literals — no client-side
        # substitution. Legacy insert shape still uses server parameters.
        cmd_params = None if isinstance(sql_or_spec, TransformSpec) and sql_or_spec.shape == 'view' else params
        settings = self._populate_query_settings(sql_or_spec)

        try:
            if self._server_is_darwin():
                self._refresh_client()
            logger.debug(f"    Executing SQL: {label} for chunk {chunk_start} to {chunk_end}")
            self.client.command(sql_content, parameters=cmd_params, settings=settings)
            logger.info(f"    ✅ Successfully populated metric: {label} for chunk {chunk_start} to {chunk_end}.")
            self._pause_between_chunks(merge_table=merge_table)
            self._release_memory()
            return True

        except Exception as e:
            is_memory_error = self._is_memory_limit_error(e)
            is_connection_error = self._is_connection_reset_error(e)
            is_server_down = self._is_server_down_error(e)

            if is_server_down:
                # The server aborted or is restarting (#378). Wait for it, then run this chunk
                # again from the top: settings are rebuilt and a memory error on the rerun still
                # splits the chunk. Chunked targets replace rows by key (ReplacingMergeTree), so
                # running a chunk twice is safe; the one plain-MergeTree target,
                # broad_market_constituents, takes no chunk and never comes here (#379).
                retries = min(int(_env_number('SIGMARAIL_POPULATE_SERVER_RETRIES', 3)), 10)
                if _server_restarts >= retries:
                    logger.error(f"    ❌ ClickHouse went away {retries + 1} times on chunk {chunk_start} to {chunk_end}")
                    return False
                logger.warning(
                    f"    ⚠️  ClickHouse went away during chunk {chunk_start} to {chunk_end} ({e}); "
                    f"waiting for it (retry {_server_restarts + 1}/{retries})"
                )
                if not self._wait_for_server():
                    return False
                if not self._split_on_server_drop:
                    return self._execute_transform_for_chunk_with_recovery(
                        sql_or_spec, chunk_start, chunk_end, original_chunk_size,
                        merge_table=merge_table,
                        _server_restarts=_server_restarts + 1,
                    )
                # A rebuild's pieces are large: a dropped connection is most likely the server
                # running out of memory, so the piece is split like a memory failure (#1309).
                is_memory_error = True

            if is_memory_error:
                # Memory error: immediately reduce chunk size instead of retrying
                populate_retry.say(
                    f"    ⚠️  Chunk failed: {self._chunk_text(sql_or_spec, chunk_start, chunk_end)}. "
                    f"ClickHouse said: {populate_retry.first_line(e)}"
                )

                # Aggressively clean up memory before retrying
                logger.info(f"    🧹 Forcing aggressive memory cleanup...")
                self._release_memory()
                time.sleep(3)  # Allow cleanup to complete

                if self._work is not None and self._work['work_parts'] < self.MAX_HASH_PARTS \
                        and self._work_part_tickers() > 1:
                    self.retries += 1
                    return self._execute_transform_in_hash_parts(
                        sql_or_spec, chunk_start, chunk_end, original_chunk_size,
                        merge_table=merge_table,
                    )

                smaller_chunk_size = self._get_smaller_chunk_size(original_chunk_size)

                if smaller_chunk_size:
                    # Can reduce further - do it immediately
                    self.retries += 1
                    populate_retry.say(
                        f"    🔄 Retrying {self._table_name(sql_or_spec)} {chunk_start} to {chunk_end} "
                        f"in {smaller_chunk_size}-day chunks instead of {original_chunk_size}-day chunks."
                    )
                    return self._execute_transform_with_smaller_chunks(
                        sql_or_spec,
                        chunk_start,
                        chunk_end,
                        smaller_chunk_size,
                    )
                else:
                    # Already at 1-day chunks - can't reduce further, must retry with delays
                    populate_retry.say("    ⚠️  The chunk is already one day long, so it runs again after a wait.")
                    return self._retry_with_delays(sql_or_spec, chunk_start, chunk_end, sql_content, cmd_params, settings, e)

            elif is_connection_error:
                # Connection error: retry once after brief delay
                logger.warning(f"    ⚠️  Connection error for chunk {chunk_start} to {chunk_end}, retrying once...")
                time.sleep(5)
                try:
                    self.client.command(sql_content, parameters=cmd_params, settings=settings)
                    logger.info(f"    ✅ Successfully populated metric after retry: {label} for chunk {chunk_start} to {chunk_end}.")
                    return True
                except Exception as retry_error:
                    logger.error(f"    ❌ Connection failed after retry for chunk {chunk_start} to {chunk_end}: {retry_error}")
                    return False
            else:
                # Non-recoverable error
                logger.error(f"    ❌ Failed to execute {label} for chunk {chunk_start} to {chunk_end}: {e}")
                print(
                    f"    ❌ Chunk failed: {self._chunk_text(sql_or_spec, chunk_start, chunk_end)}. "
                    f"ClickHouse said: {populate_retry.first_line(e)}",
                    flush=True,
                )
                return False

    def _retry_with_delays(self, sql_or_spec, chunk_start: str, chunk_end: str, sql_content: str, params: dict, settings: dict, original_error: Exception) -> bool:
        """Retry with exponential backoff delays when at minimum chunk size (1 day).

        Only used when we can't reduce chunk size further and must wait for memory.
        """
        max_retries = len(populate_retry.RETRY_DELAYS)

        for attempt, delay in enumerate(populate_retry.RETRY_DELAYS):
            # Aggressively clean memory before each retry
            logger.info(f"    🧹 Aggressive memory cleanup before retry {attempt + 1}...")
            self._release_memory()

            populate_retry.say(
                f"    ⏳ Waiting {delay} seconds, then running the same statement again "
                f"({attempt + 1} of {max_retries})."
            )
            self.retries += 1
            time.sleep(delay)

            try:
                self.client.command(sql_content, parameters=params, settings=settings)
                logger.info(f"    ✅ Successfully populated metric after retry: {self._transform_label(sql_or_spec)} for chunk {chunk_start} to {chunk_end}.")
                return True
            except Exception as e:
                if self._is_memory_limit_error(e):
                    if attempt < max_retries - 1:
                        logger.warning(f"    ⚠️  Still memory error on 1-day chunk (attempt {attempt + 2}/{max_retries + 1})")
                    else:
                        populate_retry.say(
                            f"    ❌ {self._chunk_text(sql_or_spec, chunk_start, chunk_end)} still failed on "
                            f"memory after {max_retries} waits. ClickHouse said: {populate_retry.first_line(e)}"
                        )
                        return False
                else:
                    populate_retry.say(f"    ❌ The retry failed for another reason. ClickHouse said: "
                                       f"{populate_retry.first_line(e)}")
                    return False

        return False

    def _ticker_separable(self, sql_or_spec) -> bool:
        """A per-ticker transform that reads its tickers from lineage_work: its rows for a set
        of tickers are the same whether they are written together or in parts (ADR 0031 grains)."""
        return (
            isinstance(sql_or_spec, TransformSpec)
            and transform_grain(sql_or_spec.config) == 'ticker'
            and 'work_chunk' in sql_or_spec.param_names
        )

    def _work_where(self, work: Dict[str, Any]) -> str:
        return (
            f"build_id = {quote_string(work['work_build'])} AND target = {quote_string(work['work_target'])} "
            f"AND round = {int(work['work_round'])} AND chunk_no = {int(work['work_chunk'])} "
            f"AND cityHash64(ticker) % {int(work['work_parts'])} = {int(work['work_part'])}"
        )

    def _work_part_tickers(self) -> int:
        """Tickers in the running chunk's part."""
        return int(self.client.query(
            f"SELECT uniqExact(ticker) FROM lineage_work WHERE {self._work_where(self._work)}"
        ).result_rows[0][0])

    def _execute_transform_in_hash_parts(
        self,
        sql_or_spec,
        chunk_start: str,
        chunk_end: str,
        chunk_size: int,
        merge_table: Optional[str] = None,
    ) -> bool:
        """After a memory error, run the same dates for each half of the chunk's tickers (#238).

        The halves are hash parts (ADR 0127 rule 5): a part ``p`` of ``n`` splits into parts
        ``p`` and ``p + n`` of ``2n``, so no ticker list is sent. Memory falls with the ticker
        count; a date split would leave every ticker's lookback in each part. A part of one
        ticker that still fails falls back to date splitting.
        """
        outer = self._work
        parts, part = outer['work_parts'], outer['work_part']
        populate_retry.say(
            f"    🔄 Retrying {self._table_name(sql_or_spec)} {chunk_start} to {chunk_end} "
            f"in two halves of its tickers (parts {part + 1} and {part + parts + 1} of {2 * parts})."
        )
        self._parts_needed = max(getattr(self, '_parts_needed', 1), 2 * parts)
        try:
            for half in (part, part + parts):
                self._work = {**outer, 'work_parts': 2 * parts, 'work_part': half}
                if not self._execute_transform_for_chunk_with_recovery(
                    sql_or_spec, chunk_start, chunk_end, chunk_size, merge_table=merge_table,
                ):
                    return False
        finally:
            self._work = outer
        return True

    def _run_work_chunks(
        self,
        spec,
        label: str,
        chunks: Sequence[Tuple[str, str]],
        days: int,
        merge_table: Optional[str],
        *,
        tickers: Optional[Sequence[str]] = None,
        batch: Optional[int] = None,
        cause: str = 'plain',
    ) -> None:
        """Run date ``chunks`` of a transform outside the lineage driver (ADR 0127 rule 7).

        A transform that reads its tickers from lineage_work gets its pieces there first: one
        survey row per ticker (``tickers``, or every SEP/SFP ticker near the dates), then one
        planned row per ticker and date chunk, numbered by ``batch`` tickers per chunk. Each
        chunk then runs by its number. Any other transform runs the dates as they are.
        """
        if not chunks:
            return
        if not self._ticker_separable(spec):
            for chunk_start, chunk_end in chunks:
                logger.info("    Processing chunk: %s to %s", chunk_start, chunk_end)
                if not self._execute_transform_for_chunk_with_recovery(
                    spec, chunk_start, chunk_end, days, merge_table=merge_table,
                ):
                    raise Exception(f"Failed to execute {label} for chunk {chunk_start} to {chunk_end}")
            return
        build, target = build_id_text(self.build_id), spec.target
        survey = lineage.next_round(self.client, build, target)
        lo, hi = _to_date(chunks[0][0]), _to_date(chunks[-1][1])
        columns = ['build_id', 'target', 'round', 'chunk_no', 'ticker', 'period_start', 'period_end',
                   'cause', 'chunk_start', 'chunk_end']
        if tickers is not None:
            # Tickers a person typed or the refresh plan found: sent as data, not query text.
            self.client.insert('lineage_work', [
                [build, target, survey, 0, str(t), lo, hi, cause, lo, hi] for t in sorted(set(tickers))
            ], column_names=columns)
        else:
            margin = timedelta(days=self.SOURCE_TICKER_MARGIN_DAYS)
            self.client.command(
                f"INSERT INTO lineage_work ({', '.join(columns)}) "
                f"SELECT {quote_string(build)}, {quote_string(target)}, {survey}, 0, ticker, "
                f"toDate('{lo}'), toDate('{hi}'), {quote_string(cause)}, toDate('{lo}'), toDate('{hi}') "
                "FROM (SELECT DISTINCT ticker FROM ("
                f" SELECT ticker FROM sep WHERE date BETWEEN toDate('{lo - margin}') AND toDate('{hi + margin}')"
                f" UNION ALL SELECT ticker FROM sfp WHERE date BETWEEN toDate('{lo - margin}') AND toDate('{hi + margin}')))"
            )
        survey_where = lineage.work_where(build, target, survey)
        count = int(self.client.query(
            f"SELECT uniqExact(ticker) FROM lineage_work WHERE {survey_where}"
        ).result_rows[0][0])
        if not count:
            logger.info("  %s: no tickers to run", label)
            return
        per = batch or count
        batches = -(-count // per)
        planned = survey + 1
        for n, (chunk_start, chunk_end) in enumerate(chunks):
            self.client.command(
                f"INSERT INTO lineage_work ({', '.join(columns)}) "
                f"SELECT {quote_string(build)}, {quote_string(target)}, {planned}, "
                f"{n * batches + 1} + intDiv(row_number() OVER (ORDER BY ticker) - 1, {per}), ticker, "
                f"toDate('{chunk_start}'), toDate('{chunk_end}'), {quote_string(cause)}, "
                f"toDate('{chunk_start}'), toDate('{chunk_end}') "
                f"FROM (SELECT DISTINCT ticker FROM lineage_work WHERE {survey_where})"
            )
        logger.info("  %s: %s ticker(s) in %s batch(es) over %s date chunk(s)", label, count, batches, len(chunks))
        for no in range(1, len(chunks) * batches + 1):
            chunk_start, chunk_end = chunks[(no - 1) // batches]
            work = lineage.Work(build, target, planned, no)
            logger.info("    Chunk %s: %s to %s", no, chunk_start, chunk_end)
            self._work = work.params()
            try:
                ok = self._execute_transform_for_chunk_with_recovery(
                    spec, chunk_start, chunk_end, days, merge_table=merge_table,
                )
            finally:
                self._work = None
            if not ok:
                raise Exception(f"Failed to execute {label} for chunk {chunk_start} to {chunk_end}")
            lineage.mark_done(self.client, work.where())

    def _run_all_tickers(
        self,
        spec,
        label: str,
        start: str,
        end: str,
        chunk_size_days: int,
        merge_table: Optional[str],
    ) -> bool:
        """Run ``[start, end]`` for every ticker in ticker batches over long chunks, if it pays.

        Returns False (nothing run) unless the transform is ticker separable and the range
        is longer than BATCHED_RANGE_DAYS; the caller then runs its date chunks.
        """
        if not self._ticker_separable(spec):
            return False
        if (_to_date(end) - _to_date(start)).days < self.BATCHED_RANGE_DAYS:
            return False
        days = self._scoped_chunk_days(spec, chunk_size_days)
        self._run_work_chunks(
            spec, label, self._determine_processing_chunks(start, end, days), days, merge_table,
            batch=self.SCOPED_TICKER_BATCH,
        )
        return True

    def _execute_transform_with_smaller_chunks(
        self,
        sql_or_spec,
        chunk_start: str,
        chunk_end: str,
        smaller_chunk_size: int,
    ) -> bool:
        """Execute a transform by breaking it into smaller chunks."""
        try:
            # Calculate smaller chunks
            smaller_chunks = self._determine_processing_chunks(chunk_start, chunk_end, smaller_chunk_size)
            logger.info(f"    Breaking chunk {chunk_start} to {chunk_end} into {len(smaller_chunks)} smaller chunks of {smaller_chunk_size} days")

            for small_chunk_start, small_chunk_end in smaller_chunks:
                logger.info(f"      Processing smaller chunk: {small_chunk_start} to {small_chunk_end}")
                if not self._execute_transform_for_chunk_with_recovery(
                    sql_or_spec,
                    small_chunk_start,
                    small_chunk_end,
                    smaller_chunk_size,
                    merge_table=self._transform_target_table(sql_or_spec),
                ):
                    return False

            logger.info(f"    Successfully completed chunk {chunk_start} to {chunk_end} using smaller chunks")
            return True
        except Exception as e:
            logger.error(f"    Failed to execute {self._transform_label(sql_or_spec)} with smaller chunks for {chunk_start} to {chunk_end}: {e}")
            return False

    def _parse_transform_config(self, sql_or_spec) -> Optional[Dict]:
        """Transform config for a file or spec.

        View specs carry it in COMMENT JSON; legacy insert files carry it in the
        ``@transform-config`` comment block. Accepts a Path (unit tests patch
        this method) or a TransformSpec (returns its config verbatim).
        """
        if isinstance(sql_or_spec, TransformSpec):
            return sql_or_spec.config or None
        try:
            sql_content = sql_or_spec.read_text()
            try:
                parsed = parse_transform(sql_content, path=sql_or_spec)
                if parsed.config:
                    return parsed.config
            except ValueError:
                # Shared schema files may contain multiple managed views; callers
                # that need a specific transform should pass its TransformSpec.
                pass
            config = parse_header_config(sql_content)
            logger.debug(f"Parsed transform config from {sql_or_spec.name}: {config}")
            return config
        except Exception as e:
            logger.warning(f"Could not parse transform config from {sql_or_spec.name}: {e}")
            return None


    def _get_freshness_start_date_for_source(
        self,
        source_table: str,
        target_table: str,
        sf1_dimension: Optional[str] = None,
        source_timestamp_col: str = 'lastupdated',
        target_timestamp_col: str = 'lastupdated'
    ) -> Optional[str]:
        """Get freshness start date for a specific source/target pair.

        Finds the earliest date where source and target have different timestamp values.

        Args:
            source_table: Source table name (e.g., 'sep', 'sf1', 'daily_metrics')
            target_table: Target table name (e.g., 'daily_metrics', 'arq')
            sf1_dimension: Optional dimension for sf1 table (e.g., 'ARQ', 'MRQ')
            source_timestamp_col: Timestamp column name for source table (default: 'lastupdated', 'none' to skip)
            target_timestamp_col: Timestamp column name for target table (default: 'lastupdated', 'none' to skip)

        Returns:
            Earliest date that needs updating, or None if unavailable or up-to-date.
        """
        # Skip freshness check if timestamp columns are 'none'
        if str(target_timestamp_col).strip().lower() == 'none' or str(source_timestamp_col).strip().lower() == 'none':
            logger.debug(f"Skipping freshness check for {source_table} -> {target_table} (no timestamp columns)")
            return None

        # Static / dimension tables have no daily (date, lastupdated) grain. The ticker gate's
        # other two tables are read only to decide which rows exist (ADR 0135 rule 1): an action's
        # date is not a session the target owes a row for, and neither the mapping nor the gate has one.
        non_temporal = frozenset({'tickers', 'security_type_map', 'actions', 'admitted_tickers'})
        if source_table in non_temporal or target_table in non_temporal:
            logger.debug(f"Skipping freshness check for {source_table} -> {target_table} (non-temporal table)")
            return None

        try:
            # Determine if table supports FINAL (ReplacingMergeTree) or not (MergeTree)
            # For now, try FINAL and catch errors
            final_clause = "FINAL"

            # Build source query based on table type
            if source_table in ['sep', 'sfp']:
                # Handle sep/sfp (can be checked individually or together)
                source_query = f"""
                    SELECT date, {source_timestamp_col} FROM {source_table} {final_clause}
                    WHERE {source_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                """
            elif source_table == 'sf1':
                # An as-reported target is dated by the filing date, as its transform
                # loads it (ADR 0105 rule 1); a restated one by calendardate.
                dimension_filter = f"AND dimension = '{sf1_dimension}'" if sf1_dimension else ""
                if is_as_reported(sf1_dimension):
                    sf1_date, dimension_filter = 'date', dimension_filter + " AND date >= reportperiod"
                else:
                    sf1_date = 'calendardate'
                source_query = f"""
                    SELECT {sf1_date} as date, {source_timestamp_col} FROM sf1 {final_clause}
                    WHERE {source_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                    {dimension_filter}
                """
            else:
                # Tables whose event date is not named `date` can provide an
                # explicit source_date_column in their transform metadata.
                source_date_col = 'date'
                source_query = f"""
                    SELECT {source_date_col} AS date, {source_timestamp_col} FROM {source_table} {final_clause}
                    WHERE {source_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                """

            # Build target query
            target_query = f"""
                SELECT date, max({target_timestamp_col}) as target_last_updated
                FROM {target_table} {final_clause}
                WHERE {target_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                GROUP BY date
            """

            # Simplified freshness check: find earliest date where source and target differ
            # This is more efficient than FULL OUTER JOIN - we just need the min date
            query = f"""
                WITH
                source_freshness AS (
                    SELECT
                        date,
                        max({source_timestamp_col}) as source_last_updated
                    FROM ({source_query}) s
                    GROUP BY date
                ),
                target_freshness AS (
                    {target_query}
                )
                SELECT toString(min(COALESCE(s.date, t.date)))
                FROM source_freshness s
                FULL OUTER JOIN target_freshness t ON s.date = t.date
                WHERE t.target_last_updated IS NULL  -- Missing date in target
                   OR s.source_last_updated > t.target_last_updated  -- Source is newer
            """

            result = self.client.query(query)
            if result.result_rows and result.result_rows[0][0]:
                date_str = result.result_rows[0][0]
                # ClickHouse returns '1970-01-01' (minimum Date) when min() is called on empty set
                # This means nothing needs updating, so return None
                if date_str == '1970-01-01':
                    return None
                return date_str
            return None
        except Exception as e:
            # If error is about FINAL not supported, retry without FINAL
            if 'ILLEGAL_FINAL' in str(e) or 'does not support FINAL' in str(e):
                try:
                    # Retry without FINAL
                    query_no_final = query.replace(' FINAL', '').replace(f' {final_clause}', '')
                    result = self.client.query(query_no_final)
                    if result.result_rows and result.result_rows[0][0]:
                        date_str = result.result_rows[0][0]
                        if date_str == '1970-01-01':
                            return None
                        return date_str
                    return None
                except Exception as e2:
                    logger.warning(f"Could not determine freshness start date for {source_table} -> {target_table} (even without FINAL): {e2}")
                    return None
            logger.warning(f"Could not determine freshness start date for {source_table} -> {target_table}: {e}")
            return None

    def _get_freshness_start_date_for_transform(self, sql_or_spec) -> Optional[str]:
        """Get freshness start date for a specific transform based on its config.

        Parses transform config and checks freshness for all source tables.
        Returns the earliest date across all sources that needs updating.
        """
        config = self._parse_transform_config(sql_or_spec)
        if not config:
            # No config found - fall back to default behavior
            return None

        sources = config.get('sources', [])
        target = config.get('target')
        sf1_dimension = config.get('sf1_dimension')
        source_timestamp_col = config.get('source_timestamp_column', 'lastupdated')
        target_timestamp_col = config.get('target_timestamp_column', 'lastupdated')

        if not sources or not target:
            logger.warning(f"Invalid transform config in {self._transform_label(sql_or_spec)}: missing sources or target")
            return None

        earliest_date = None

        # Handle sep/sfp together (they're often used together)
        if 'sep' in sources and 'sfp' in sources:
            if str(target_timestamp_col).strip().lower() == 'none':
                logger.debug(
                    f"Skipping sep/sfp freshness for {self._transform_label(sql_or_spec)} "
                    f"(target {target} has no timestamp column)"
                )
                sources = [s for s in sources if s not in ['sep', 'sfp']]
                if not sources:
                    return None
            else:
                # Check sep/sfp together with UNION ALL (matches SQL pattern)
                try:
                    query = f"""
                        WITH
                        source_date_freshness AS (
                            SELECT
                                date,
                                max({source_timestamp_col}) as source_last_updated
                            FROM (
                                SELECT date, {source_timestamp_col} FROM sep FINAL
                                WHERE {source_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                                UNION ALL
                                SELECT date, {source_timestamp_col} FROM sfp FINAL
                                WHERE {source_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                            ) s
                            GROUP BY date
                        ),
                        target_date_freshness AS (
                            SELECT
                                date,
                                max({target_timestamp_col}) as target_last_updated
                            FROM {target} FINAL
                            WHERE {target_timestamp_col} >= toDateTime('1970-01-01 00:00:00')
                            GROUP BY date
                        ),
                        dates_needing_update AS (
                            SELECT
                                COALESCE(s.date, t.date) as date
                            FROM source_date_freshness s
                            FULL OUTER JOIN target_date_freshness t ON s.date = t.date
                            WHERE t.target_last_updated IS NULL
                               OR s.source_last_updated > t.target_last_updated
                        )
                        SELECT toString(min(date))
                        FROM dates_needing_update
                    """
                    result = self.client.query(query)
                    if result.result_rows and result.result_rows[0][0]:
                        date_str = result.result_rows[0][0]
                        if date_str != '1970-01-01':
                            earliest_date = date_str
                except Exception as e:
                    logger.warning(f"Could not check sep/sfp freshness together: {e}")
                    earliest_date = None

                sources = [s for s in sources if s not in ['sep', 'sfp']]
                if not sources:
                    return earliest_date

        # Check remaining sources
        for source in sources:
            # For multi-source, use the same timestamp column for all sources
            # (most sources use 'lastupdated', but we allow override per source if needed)
            source_date = self._get_freshness_start_date_for_source(
                source, target,
                sf1_dimension if source == 'sf1' else None,
                source_timestamp_col,
                target_timestamp_col
            )
            if source_date and source_date != '1970-01-01':
                if earliest_date:
                    earliest_date = min(earliest_date, source_date)
                else:
                    earliest_date = source_date

        # Filter out 1970-01-01 (means nothing needs updating)
        if earliest_date == '1970-01-01':
            return None

        return earliest_date

    def _latest_target_start(self, target: Optional[str]) -> str:
        """Start at the target's latest stored date, so it is completed and extended.

        An empty or unreadable target starts from the beginning of history.
        """
        if target:
            try:
                latest = latest_target_date(self.client, target)
                if latest:
                    return latest.strftime('%Y-%m-%d')
            except Exception as e:
                logger.warning("Could not read latest date of %s: %s", target, e)
        return self.FULL_HISTORY_START

    def _resolve_transform_start_date(
        self,
        sql_or_spec,
        explicit_start: Optional[str],
        force_refresh: bool,
    ) -> str:
        if explicit_start:
            return explicit_start
        if force_refresh:
            return self.FULL_HISTORY_START
        transform_start = self._get_freshness_start_date_for_transform(sql_or_spec)
        latest_start = self._latest_target_start(self._transform_target_table(sql_or_spec))
        return min(transform_start, latest_start) if transform_start else latest_start

    def _price_derived_targets(self) -> set:
        """Targets that read SEP/SFP directly or through another target."""
        try:
            specs = self._get_transform_specs(['all'])
        except Exception as e:
            logger.warning("Could not read transform schedule for lineage: %s", e)
            specs = []
        return price_derived_targets(
            {s.target: (s.config or {}).get('sources', []) for s in specs if s.target}
        )

    def _pending_plan_path(self) -> Path:
        """Where a run keeps its unfinished refresh plans, one file per database (#404).

        ``SIGMARAIL_REFRESH_STATE_DIR`` overrides the data directory.
        """
        root = os.environ.get("SIGMARAIL_REFRESH_STATE_DIR")
        if not root:
            root = Path(get_project_root()) / (get_data_config().root or "data")
        database = self.client.query("SELECT currentDatabase()").result_rows[0][0]
        return Path(root) / f"refresh-plan-unfinished-{database}.json"

    def _read_pending_plans(self) -> List[PendingPlan]:
        """Plans of earlier runs with targets not yet refreshed; none when there is no file.

        An unreadable file fails the run: dropping it would lose restated tickers.
        """
        path = self._pending_plan_path()
        if not path.exists():
            return []
        data = json.loads(path.read_text())
        return [PendingPlan.from_json(entry) for entry in data.get("unfinished", [])]

    def _write_pending_plans(self, pending: List[PendingPlan]) -> None:
        """Record the unfinished plans, or remove the file when none is left."""
        path = self._pending_plan_path()
        if not pending:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"unfinished": [e.to_json() for e in pending]}, indent=1))
        tmp.replace(path)

    def _date_scoped_targets(self) -> Optional[set]:
        """Targets a restatement changes for every ticker from the action date (ADR 0032 rule 5).

        None when the schedule cannot be read: every transform then counts as date-scoped.
        """
        try:
            specs = self._get_transform_specs(['all'])
        except Exception as e:
            logger.warning("Could not read transform schedule for lineage: %s", e)
            return None
        return date_scoped_targets({s.target: (s.config or {}) for s in specs if s.target})

    def _reads_date_scoped(self, spec) -> bool:
        """Whether a planned transform reads a date-scoped output, so every ticker moves from the action date.

        Unknown lineage (``_date_scoped`` unset or unreadable) counts as yes:
        rewriting more than needed is slow but never wrong.
        """
        scoped = getattr(self, '_date_scoped', None)
        return scoped is None or spec.target in scoped

    def fingerprint_sources(
        self, today: Optional[date] = None, *, write_gate: bool = False,
    ) -> List[fingerprints.SourceStats]:
        """Fingerprint every loaded source the transforms read (ADR 0068 rule 8, #409).

        The first step of every populate run, and all of ``--fingerprint-sources``. It reads
        the sources' rows, so it sees a change whoever made it: the load, the splice, renames
        or a repair. A missing ``build_state`` and any error stop the run before a transform
        runs: transforms must not run on sources whose state is unknown. ``--plan`` does not
        call it.

        A run that executes transforms passes ``write_gate=True``: after the source fingerprints
        it writes the stored ticker gate, then records the gate's shell days from the rows just
        stored (ADR 0135 rule 12). A failed write raises, so the run stops before any transform
        and records no piece; the source fingerprints already written stay. Without it
        (``--fingerprint-sources``) the gate is not written and the shell days are read from
        the stored gate as it stands.
        """
        if not fingerprints.table_exists(self.client, "build_state"):
            raise RuntimeError(
                "build_state does not exist: load the schema before populating (ADR 0068 rule 8)"
            )
        specs = self._get_transform_specs(None)
        # Periods are cut as the lineage driver cuts them, so that the first run of a year does not
        # merge last year's month pieces before the rollover (ADR 0068 rule 11).
        # Its statements read sources and replace build_state rows (rule 2), so each one can
        # wait out a memory failure and run again.
        today = today or lineage.effective_today(self.client, date.today())
        settings = self._populate_query_settings()

        def log(line: str) -> None:
            logger.info(line)
            print(line, flush=True)

        results = fingerprints.fingerprint_sources(
            self._retrying_client(), specs, today, settings=settings, log=log, shell_days=not write_gate,
        )
        if write_gate:
            if fingerprints.reads_shell_days(specs):
                ticker_gate.write_gate(self.client)
                log("🔏 Ticker gate: stored rows written from the definition")
            results.extend(
                fingerprints.record_shell_days(self._retrying_client(), specs, today, settings=settings, log=log)
            )
        return results

    def populate_metrics(
        self,
        start_date: str = None,
        end_date: str = None,
        metrics_to_process: List[str] = None,
        force_refresh: bool = False,
        plan_only: bool = False,
        tickers: Optional[List[str]] = None,
        lineage: Optional[bool] = None,
        recent: bool = False,
        history: bool = False,
    ) -> bool:
        """Populate metrics tables.

        ``recent`` and ``history`` are the nightly update's two lineage runs: see
        :meth:`_populate_lineage`. Without lineage, ``recent`` is an ordinary run.

        ``lineage`` (default: ``SIGMARAIL_POPULATE_LINEAGE=1``) runs the lineage driver of ADR 0068
        instead of the refresh plan: see :meth:`_populate_lineage`.

        ``tickers`` limits a manual run (``--start-date`` or
        ``--force-refresh``) to those tickers: each transform must be
        per-ticker and take a ticker scope. It writes only their rows, so a
        repair of a few tickers needs little disk (#238).

        With ``--start-date`` or ``--force-refresh`` every requested transform
        runs that range for every ticker. Otherwise price-derived transforms
        follow the refresh plan (ADR 0031, refined by 0032) and the others
        follow their source freshness. ``plan_only`` logs the ranges and writes
        nothing.
        """
        self.run_transforms = []
        try:
            from datetime import date
            if not end_date:
                end_date = date.today().strftime('%Y-%m-%d')

            # Schema loading installs xform_* definitions. The live ClickHouse
            # catalog, including each view's COMMENT metadata, is the populate
            # schedule; do not rebuild that schedule from source files here.
            sql_files = self._get_transform_specs(metrics_to_process)
            self.run_specs = list(sql_files)
            explicit_start = start_date
            manual = bool(explicit_start or force_refresh)
            self._work = None
            self._manual_scope = sorted(set(tickers)) if tickers else None
            if self._manual_scope:
                if not manual:
                    raise ValueError("--tickers needs --force-refresh or --start-date (a manual run)")
                unscoped = [
                    self._transform_label(spec) for spec in sql_files
                    if transform_grain(spec.config) != 'ticker'
                    or 'work_chunk' not in getattr(spec, 'param_names', ())
                    or self._get_chunk_size_for_transform(spec) is None
                ]
                if unscoped:
                    raise ValueError(
                        "--tickers runs only chunked per-ticker transforms that take a ticker scope; "
                        f"not: {', '.join(unscoped)}"
                    )
                print(f"🎯 Tickers: {len(self._manual_scope)} (scoped manual run)", flush=True)

            if force_refresh and not explicit_start:
                logger.info("Force refresh enabled with no explicit start date; defaulting to %s", self.FULL_HISTORY_START)
            elif explicit_start:
                logger.info(f"Using explicitly provided start_date {explicit_start} for all transforms")

            print(f"📅 End date: {end_date}", flush=True)
            if explicit_start:
                print(f"📅 Start date (all transforms): {explicit_start}", flush=True)
            if force_refresh:
                print("🔄 Force refresh: enabled", flush=True)
            if not sql_files:
                logger.warning("No SQL files found to process")
                print("⚠️ No SQL files found to process", flush=True)
                return True

            if self._lineage_enabled(lineage):
                return self._populate_lineage(
                    sql_files, explicit_start, end_date, plan_only=plan_only, manual=manual,
                    recent=recent, history=history,
                )

            if not plan_only:
                self.fingerprint_sources(write_gate=True)

            price_derived = set() if manual else self._price_derived_targets()
            self._date_scoped = None if manual else self._date_scoped_targets()
            plan: Optional[RefreshPlan] = None
            pending: List[PendingPlan] = []
            planned = [spec.target for spec in sql_files if spec.target in price_derived]
            if planned:
                # Also finds SEP/SFP rows missing from daily_prices, which
                # value comparison cannot see (a partly written insert).
                plan = detect_restatements(self.client, settings=self._populate_query_settings())
                # A run that stopped before all its targets were refreshed
                # left its plan; its tickers are added for those targets (#404).
                pending = self._read_pending_plans()
                summary = carry_unfinished(plan, pending).summary()
                logger.info("Refresh plan: %s", summary)
                print(f"🧭 Refresh plan: {summary}", flush=True)
                if pending:
                    line = "; ".join(
                        f"{len(e.plan.restated)} ticker(s) for {len(e.targets)} target(s): "
                        + ", ".join(sorted(e.targets)) for e in pending
                    )
                    logger.info("Unfinished refresh carried from an earlier run: %s", line)
                    print(f"🧭 Unfinished refresh carried from an earlier run: {line}", flush=True)
                if not plan_only and plan.restated:
                    pending = pending + [PendingPlan(plan, set(planned))]
                    self._write_pending_plans(pending)

            logger.info(f"Found {len(sql_files)} transforms to process")
            print(f"📁 Found {len(sql_files)} transforms to process", flush=True)

            for spec in sql_files:
                # The refresh plan does not count pieces, stale reasons or chunks: they stay unknown.
                record = {"target": spec.target, "pieces": None, "stale": None, "chunks": None,
                          "retries": 0, "seconds": 0.0, "failed": True}
                self.run_transforms.append(record)
                started, retries_before = time.monotonic(), self.retries
                try:
                    if spec.target in price_derived:
                        target_plan = carry_unfinished(plan, pending, spec.target) if plan is not None else None
                        self._run_planned_transform(spec, target_plan, price_derived, end_date, plan_only)
                        if not plan_only and pending:
                            pending = finish_target(pending, spec.target)
                            self._write_pending_plans(pending)
                    else:
                        self._run_freshness_transform(spec, explicit_start, force_refresh, end_date, plan_only)
                    record["failed"] = False
                finally:
                    record["seconds"] = round(time.monotonic() - started, 1)
                    record["retries"] = self.retries - retries_before

            if plan_only:
                return True
            self._warn_on_empty_targets(sql_files)
            self._report_unmapped_sp500(spec.target for spec in sql_files)
            if any(spec.target == 'screener_price_tech_daily' for spec in sql_files):
                self._verify_screener_price_tech_coverage(
                    end_date, tickers=getattr(self, '_manual_scope', None)
                )
            self._check_ticker_gate(limited=bool(explicit_start or self._manual_scope))
            self._refresh_screens()

            logger.info("Metrics population process finished.")
            return True

        except Exception as e:
            logger.error(f"Error during metrics population: {e}")
            raise

    @staticmethod
    def _lineage_enabled(requested: Optional[bool]) -> bool:
        """The lineage driver runs when asked for, or when ``SIGMARAIL_POPULATE_LINEAGE=1``.

        Off by default until the Operator bootstraps ``build_state`` (#413): with no state rows
        every piece is ``new``, so the first lineage run is a full rebuild.
        """
        if requested is not None:
            return bool(requested)
        return os.environ.get("SIGMARAIL_POPULATE_LINEAGE", "").strip() == "1"

    def _view_bodies(self) -> Dict[str, str]:
        """Each view's ``SELECT`` as its source file writes it: what the code fingerprint hashes.

        The stored view is ClickHouse's reformatting of it, which can change with the server's
        version; every run registers the views from these files first.
        """
        return {
            spec.view_name: spec.body
            for spec in discover_transform_specs(modules=self.modules)
            if spec.view_name
        }

    def _register_scheduled_views(self, specs: List[TransformSpec]) -> None:
        """Register each scheduled view from its source file, replacing the stored one.

        The schema load creates only missing views, and the code fingerprint hashes the file:
        the view that runs must be the one the file defines (ADR 0068 rule 5).
        """
        scheduled = {spec.view_name for spec in specs if spec.view_name}
        for spec in discover_transform_specs(modules=self.modules):
            if spec.view_name in scheduled and spec.shape == 'view':
                register_transform_view(self.client, spec)

    def _lineage_lock_path(self) -> Path:
        plan = self._pending_plan_path()
        return plan.with_name(plan.name.replace("refresh-plan-unfinished-", "populate-").replace(".json", ".lock"))

    def _populate_lineage(
        self,
        specs: List[TransformSpec],
        start_date: Optional[str],
        end_date: str,
        *,
        plan_only: bool,
        manual: bool,
        recent: bool = False,
        history: bool = False,
    ) -> bool:
        """Populate by recorded lineage (ADR 0068 rules 5-9 and 11; #412).

        Under the populate lock: fingerprint the sources, delete the state of tables no longer in
        the schedule, then rebuild each transform's stale pieces in schedule order. A manual run
        (``--force-refresh``, ``--start-date``, ``--tickers``) rebuilds the pieces its range and
        tickers overlap instead, and records their state, so the transforms below are stale for
        the next run. A run of the whole schedule then merges an aged-out year's month pieces
        when nothing is stale. ``plan_only`` prints the stale counts by cause and writes nothing.

        ``recent`` rebuilds only the stale pieces from :func:`lineage.recent_start` on. ``history``
        is an ordinary run that counts what is stale before it starts, and what it has rebuilt as it
        goes, with what earlier unapproved history runs rebuilt since the last one that completed.
        It stops with :class:`HistoryNeedsApproval` before it would pass the limit, unless the owner
        approved it; the pieces it finished stay, and the rest stay stale. A held rebuild stays held
        on later runs until one of the whole schedule completes: with the owner's approval, or
        because nothing is stale. A history run records its start, and a hold, in
        populate-runs.jsonl under the lock, so the next run reads them.
        """
        started = populate_runs.now_text()
        if not fingerprints.table_exists(self.client, "build_state"):
            raise RuntimeError("build_state does not exist: load the schema before populating (ADR 0068)")
        today = getattr(self, "_lineage_today", None) or date.today()
        all_specs = self._get_transform_specs(None)
        bodies = self._view_bodies()

        def log(line: str) -> None:
            logger.info(line)
            print(line, flush=True)

        if plan_only:
            effective = lineage.effective_today(self.client, today)
            lineage.Driver(self, specs, all_specs, effective, today, bodies=bodies, log=log).plan()
            return True
        whole = {s.target for s in specs} >= {s.target for s in all_specs}

        def record_history(outcome: str, code: Optional[int] = None, error: Optional[str] = None) -> bool:
            ended = None if code is None else populate_runs.now_text()
            return populate_runs.append(lambda: _run_record(
                self, outcome, code, started=started, ended=ended, error=error, uses_lineage=True, manual=False,
                history=True, whole=whole))

        held: Optional[HistoryNeedsApproval] = None
        limited = recent  # to some dates or tickers
        recorded = True
        with lineage.populate_lock(self._lineage_lock_path()):
            effective = lineage.effective_today(self.client, today)
            self.fingerprint_sources(today=effective, write_gate=True)
            keep = {spec.target for spec in all_specs if spec.target}
            keep |= {plan.table for plan in fingerprints.source_plans(all_specs)}
            # The state of a table on hold still describes its rows, for when it comes off hold (#1682).
            keep |= {s.target for s in discover_transform_specs(modules=self.modules) if s.target and self._spec_on_hold(s)}
            lineage.drop_unscheduled_state(self._retrying_client(), keep, log)
            self._register_scheduled_views(all_specs)
            driver = lineage.Driver(self, specs, all_specs, effective, today, bodies=bodies, log=log)
            try:
                if manual:
                    start = _to_date(start_date or self.FULL_HISTORY_START)
                    scope = getattr(self, "_manual_scope", None)
                    limited = bool(start_date or scope)
                    driver.run(manual=(start, _to_date(end_date), scope))
                elif recent:
                    since = lineage.recent_start(self.client, driver.nodes, log, self._populate_query_settings())
                    log(f"🧭 Recent run: stale pieces from {since} on; older ones wait for the history run")
                    driver.run(since=since)
                else:
                    limit = _HistoryLimit(log, self._retrying_client()) if history else None
                    if limit:
                        limit.check_start(driver.plan())
                        if not record_history("started") and not limit.reason:
                            raise RuntimeError(
                                "The history rebuild was not started: its start could not be recorded in "
                                f"{populate_runs.FILE_NAME}, so later runs could not count what it rebuilds.")
                    driver.run(admit=limit.admit if limit else None)
                    if whole:
                        driver.rollover()
            except HistoryNeedsApproval as stop:
                held = stop
            finally:
                self.run_transforms = [_transform_record(result) for result in driver.results]
            if held:
                recorded = record_history("held", EXIT_HISTORY_HELD, str(held))
        if held:
            if driver.results:
                self._refresh_screens()  # they follow the pieces this run finished
            if not recorded:
                raise RuntimeError(f"{held} The hold could not be recorded in {populate_runs.FILE_NAME}, so this "
                                   "run ends as failed.")
            raise held
        self._warn_on_empty_targets(specs)
        self._report_unmapped_sp500(spec.target for spec in specs)
        if any(spec.target == 'screener_price_tech_daily' for spec in specs):
            self._verify_screener_price_tech_coverage(end_date, tickers=getattr(self, '_manual_scope', None))
        self._check_ticker_gate(limited=limited, restamped=driver.restamped)
        self._refresh_screens()
        logger.info("Metrics population process finished (lineage).")
        return True

    # -- --rebuild: build beside, then swap (#1309) --

    def rebuild_and_swap(self, tables: Sequence[str], *, schema=None) -> int:
        """Build each table in ``tables`` again beside the old one, then swap it in (#1309).

        In schedule order, each table is created empty from the schema as ``<table>_rebuild`` and
        filled from its view (a ranged view a quarter at a time, oldest first); a view that reads
        its own table reads the new one. The old table is not touched until the new one is
        complete; then its build state is cleared, the two are exchanged, the old rows stay as
        ``<table>_before_rebuild`` until the next rebuild of that table, and the rebuilt pieces
        are recorded in ``build_state`` (ADR 0068 rule 7). A table that fails stops the run: the
        tables after it are not touched, and the tables before it stay swapped in; a failure
        during or after the swap can clear the failed table's build state or leave its new table
        in use. Stored screens are refreshed for every table swapped in. Everything runs under
        the populate lock, the schema load (``schema``) included. Returns the exit code.
        """
        wanted = list(dict.fromkeys(tables))
        for refused, one, several in (
            (self.BASE_DATA_TABLES, "is loaded data, not built from a view",
             "are loaded data, not built from views"),
            (self.SNAPSHOT_TABLES, "is a point-in-time snapshot, written once and never rebuilt",
             "are point-in-time snapshots, written once and never rebuilt"),
        ):
            hit = sorted(set(wanted) & set(refused))
            if hit:
                print(f"❌ Not rebuilt: {', '.join(hit)} {one if len(hit) == 1 else several}.", flush=True)
                return 1
        today = getattr(self, "_lineage_today", None) or date.today()

        def log(line: str) -> None:
            logger.info(line)
            print(line, flush=True)

        swapped: list[str] = []
        try:
            with lineage.populate_lock(self._lineage_lock_path()):
                if schema is not None and not schema():
                    log("❌ The schema did not load, so nothing was rebuilt.")
                    return 1
                if not fingerprints.table_exists(self.client, "build_state"):
                    raise RuntimeError("build_state does not exist: load the schema before populating (ADR 0068)")
                all_specs = self._get_transform_specs(None)
                by_target: Dict[str, List[TransformSpec]] = {}
                for spec in all_specs:
                    if spec.target in wanted:
                        by_target.setdefault(spec.target, []).append(spec)
                for table in wanted:
                    count = len(by_target.get(table, []))
                    if count != 1:
                        why = "no view writes it" if not count else f"{count} views write it"
                        log(f"❌ Not rebuilt: {table}, because {why}.")
                        return 1
                bodies = self._view_bodies()
                effective = lineage.effective_today(self.client, today)
                self.fingerprint_sources(today=effective, write_gate=True)
                self._register_scheduled_views(all_specs)
                self._split_on_server_drop = True
                try:
                    for spec in all_specs:  # schedule order
                        if spec.target in by_target and not self._rebuild_table(
                            spec, all_specs, bodies, effective, today, log, swapped,
                        ):
                            if swapped:
                                log(f"ℹ️ Swapped in before the failure, and kept: {', '.join(swapped)}.")
                            return 1
                finally:
                    self._split_on_server_drop = False
            return 0
        finally:
            if swapped:
                self._report_unmapped_sp500(swapped)
                self._refresh_screens()

    @staticmethod
    def _table_uuid(client, table: str) -> str | None:
        """The table's UUID, which follows it through a rename or an exchange; None when absent."""
        rows = client.query(
            "SELECT toString(uuid) FROM system.tables WHERE database = currentDatabase() "
            f"AND name = {quote_string(table)}"
        ).result_rows
        return rows[0][0] if rows else None

    def _key_count(self, client, table: str, keys: Sequence[str]) -> int:
        """The table's distinct keys, one partition at a time under the populate limits.

        Rows are replaced only within a partition, so the partitions' counts add up to the
        table's rows after replacement."""
        q = fingerprints.quote_identifier
        counted = f"uniqExact({', '.join(q(k) for k in keys)})" if keys else "count()"
        partitions = client.query(
            "SELECT DISTINCT partition_id FROM system.parts WHERE database = currentDatabase() "
            f"AND table = {quote_string(table)} AND active ORDER BY partition_id"
        ).result_rows
        return sum(
            client.query(f"SELECT {counted} FROM {q(table)} WHERE _partition_id = {quote_string(pid)}",
                         settings=self._populate_query_settings()).result_rows[0][0]
            for (pid,) in partitions
        )

    def _rebuild_table(self, spec: TransformSpec, all_specs, bodies, effective: date, today: date, log,
                       swapped: list[str]) -> bool:
        """One table of :meth:`rebuild_and_swap`; whether it was swapped in and recorded.

        The table goes on ``swapped`` once it is in use, recorded or not. Which table holds which
        rows is read from their UUIDs, never assumed from a statement's outcome, so a table that
        may hold the only copy of some rows is never dropped."""
        table = spec.target
        new = f"{table}{self.REBUILD_SUFFIX}"
        before = f"{table}{self.BEFORE_REBUILD_SUFFIX}"
        view = f"rebuild_{spec.view_name}"  # not xform_*: kept out of the schedule
        q = fingerprints.quote_identifier
        client = self._retrying_client()
        declared = declared_create_table(table, self.modules)
        source = next((s for s in discover_transform_specs(modules=self.modules)
                       if s.view_name == spec.view_name and s.create_ddl), None)
        if declared is None or source is None:
            log(f"❌ Not rebuilt: {table}, because no schema file defines "
                f"{'it' if declared is None else spec.view_name}.")
            return False
        old_uuid = self._table_uuid(client, table)
        if old_uuid is None:
            log(f"❌ Not rebuilt: {table}, because it does not exist yet; a populate builds it.")
            return False
        if self._table_uuid(client, new) is not None:
            log(f"❌ Not rebuilt: {table}, because {new} already exists and may hold the only copy of "
                f"rows from an earlier rebuild. Check what it holds, and drop it when it is not needed.")
            return False
        client.command(f"DROP VIEW IF EXISTS {q(view)}")
        new_uuid = None
        try:
            # 1. The new table, as the schema declares it: columns the live table has and the
            # schema no longer declares are left behind (#1066).
            client.command(_rename_created_table(declared, table, new))
            new_uuid = self._table_uuid(client, new)
            register_transform_view(
                self.client, dataclasses.replace(source, create_ddl=_repoint_self_reads(source.create_ddl, table, new)),
                name=view,
            )
            # 2. The pieces to build: every piece the sources give, as a manual run plans them.
            driver = lineage.Driver(self, [spec], all_specs, effective, today, bodies=bodies, log=log)
            node = driver.nodes[0]
            survey = lineage.next_round(driver.client, driver.build_text, table)
            everything = "period_end >= toDate('1900-01-01')"
            driver._survey(node, lineage.manual_pieces_sql(node, driver._inputs(node), everything), survey)
            where = lineage.work_where(driver.build_text, table, survey)
            first, last, pieces = client.query(
                f"SELECT min(period_start), max(period_end), count() FROM lineage_work FINAL WHERE {where}"
            ).result_rows[0]
            if not pieces:
                log(f"❌ Not rebuilt: {table}, because its sources give it no rows.")
                raise _RebuildStopped()
            log(f"🔨 {table}: building {pieces:,} pieces from {first} to {last} into {new}")
            work = None
            if 'work_chunk' in spec.param_names:
                # One chunk of every ticker; a piece that fails on memory splits it by hash.
                planned = survey + 1
                client.command(
                    f"INSERT INTO lineage_work ({lineage.WORK_COLUMNS}) SELECT build_id, target, {planned}, 1, "
                    f"ticker, period_start, period_end, cause, toDate('{first}'), "
                    f"toDate('{last}') FROM lineage_work FINAL WHERE {where}"
                )
                work = lineage.Work(driver.build_text, table, planned, 1).params()
            # 3. The rows, oldest first, so a view that reads its own table finds the rows before.
            run = dataclasses.replace(spec, target=new, view_name=view)
            self._work = work
            self._parts_needed = 1
            try:
                if node.ranged:
                    for lo, hi in _rebuild_pieces(first, last, self.REBUILD_PIECE_MONTHS):
                        log(f"🔨 {table}: {lo} to {hi}")
                        # A piece starts at the ticker parts the one before needed: later pieces
                        # hold more history, so starting again at one part only fails again.
                        parts = self._parts_needed if work else 1
                        for part in range(parts):
                            if work:
                                self._work = {**work, 'work_parts': parts, 'work_part': part}
                            if not self._execute_transform_for_chunk_with_recovery(
                                run, lo.isoformat(), hi.isoformat(), (hi - lo).days + 1, merge_table=new,
                            ):
                                raise _RebuildStopped()
                elif not self._execute_transform_without_params(run):
                    raise _RebuildStopped()
            finally:
                self._work = None
            # 4. Key counts; a new table with no rows never replaces one that has some.
            old_keys = self._key_count(client, table, node.keys)
            new_keys = self._key_count(client, new, node.keys)
            log(f"🔢 {table}: {old_keys:,} keys in the old table, {new_keys:,} in the new one")
            if old_keys and not new_keys:
                log(f"❌ Not swapped: {table}, because the new table has no rows and the old one has "
                    f"{old_keys:,} keys.")
                raise _RebuildStopped()
            hook = getattr(self, "_lineage_hook", None)
            if hook:
                hook("rebuild_swap", node, None)
            self._note_screener_rewrite(table, first.isoformat())
            # 5. The swap.
            done = self._swap_in(client, table, old_uuid, new_uuid, log)
            if done is None:
                new_uuid = None  # drop nothing
            if not done:
                return False
            swapped.append(table)
            self._keep_old_rows(client, table, log)
        except _RebuildStopped:
            log(f"❌ {table}: the rebuild stopped; the table and its build state are unchanged.")
            return False
        except Exception as exc:
            if table in swapped:
                raise
            logger.exception("Rebuild of %s failed", table)
            log(f"❌ {table}: the rebuild failed and no rows were lost. If {new} still exists, "
                f"check it before rebuilding again. "
                f"ClickHouse said: {populate_retry.first_line(exc)}")
            return False
        finally:
            self._drop_rebuild_leftovers(client, view, new, new_uuid)
        # 6. The state of the rebuilt pieces, from the rows as stored (ADR 0068 rule 7).
        recorder = lineage.Driver(self, [spec], all_specs, effective, today, bodies=bodies, log=log,
                                  record_only=True)
        try:
            recorder.run(manual=(first, last, None))
        except Exception as exc:
            logger.exception("Recording the rebuild of %s failed", table)
            log(f"❌ {table}: swapped in, but its build state was not recorded, so the next populate "
                f"would build all of it again. Running the rebuild again replaces {before}, "
                f"so copy any rows you need from it first. "
                f"ClickHouse said: {populate_retry.first_line(exc)}")
            return False
        log(f"✅ {table}: rebuilt and recorded")
        return True

    def _swap_in(self, client, table: str, old_uuid: str, new_uuid: str, log,
                 again: str = "Run the rebuild again.") -> bool | None:
        """Exchange ``table`` with its ``_rebuild`` table: True once the new rows are in use, False
        when the old ones still are, None when the UUIDs show neither.

        The old state goes first: old state must never describe new rows."""
        q = fingerprints.quote_identifier
        new = f"{table}{self.REBUILD_SUFFIX}"
        client.command(f"DELETE FROM build_state WHERE `table` = {quote_string(table)}")
        error = None
        try:
            client.command(f"EXCHANGE TABLES {q(table)} AND {q(new)}")
        except Exception as exc:  # it may have applied all the same: the UUIDs say
            logger.exception("EXCHANGE TABLES for %s raised", table)
            error = exc
        said = f" ClickHouse said: {populate_retry.first_line(error)}" if error else ""
        now = (self._table_uuid(client, table), self._table_uuid(client, new))
        if now == (old_uuid, new_uuid):
            log(f"❌ {table}: the swap failed, so the old table is still in use, but its build state "
                f"was already cleared and the next populate would build all of it again. {again}{said}")
            return False
        if now != (new_uuid, old_uuid):
            log(f"❌ {table}: the swap may not have finished, so {table} and {new} are both kept and "
                f"the build state is cleared. Check which one holds the new rows before rebuilding "
                f"again.{said}")
            return None
        return True

    def _keep_old_rows(self, client, table: str, log) -> None:
        """After the swap, ``<table>_rebuild`` holds the old rows: name it ``<table>_before_rebuild``."""
        q = fingerprints.quote_identifier
        new, before = f"{table}{self.REBUILD_SUFFIX}", f"{table}{self.BEFORE_REBUILD_SUFFIX}"
        try:
            client.command(f"DROP TABLE IF EXISTS {q(before)}")
            client.command(f"RENAME TABLE {q(new)} TO {q(before)}")
            log(f"🔁 {table}: swapped in; the old rows are in {before}")
        except Exception as exc:
            logger.exception("Keeping the old rows of %s", table)
            log(f"⚠️ {table}: swapped in, but the old rows stay in {new}, not {before}. "
                f"ClickHouse said: {populate_retry.first_line(exc)}")

    def _drop_rebuild_leftovers(self, client, view: str, new: str, new_uuid: str | None) -> None:
        """Drop the rebuild's view, and ``new`` only while it is still the table this rebuild
        created: after an exchange it holds the old rows, which may be their only copy."""
        q = fingerprints.quote_identifier
        client.command(f"DROP VIEW IF EXISTS {q(view)}")
        try:
            if new_uuid is not None and self._table_uuid(client, new) == new_uuid:
                client.command(f"DROP TABLE IF EXISTS {q(new)}")
        except Exception:
            logger.exception("Could not check or drop %s; it is kept", new)

    def _run_freshness_transform(
        self,
        spec,
        explicit_start: Optional[str],
        force_refresh: bool,
        end_date: str,
        plan_only: bool = False,
    ) -> None:
        """Run a transform from its source freshness, or the manual range.

        A manual run (``--start-date`` or ``--force-refresh``) builds no
        refresh plan, but a session-dated target still replaces rather than
        upserts (ADR 0024): its keys that SEP/SFP no longer has are found
        before it runs and removed after it, as in a planned run (#238).
        """
        label = self._transform_label(spec)
        file_start = self._resolve_transform_start_date(spec, explicit_start, force_refresh)
        logger.info(f"Processing transform: {label} ({file_start} to {end_date})")
        print(f"🔄 Processing: {label} ({file_start} → {end_date})", flush=True)
        if plan_only:
            return

        merge_table = self._transform_target_table(spec)
        self._note_screener_rewrite(merge_table, file_start)
        self._log_filed_before_period(spec, file_start, end_date)
        stale = self._stale_in_target(merge_table) if is_session_dated(merge_table) else {}
        stale = self._within_scope(merge_table, stale)
        chunk_size_days = self._get_chunk_size_for_transform(spec)
        if chunk_size_days is None:
            logger.info(f"  Processing {label} for complete timeframe")
            if not self._execute_transform_without_params(spec):
                raise Exception(f"Failed to execute {label}")
            self._remove_stale_keys(merge_table, stale)
            print(f"✅ Completed: {label}", flush=True)
            return

        scope = getattr(self, "_manual_scope", None)
        if scope:
            # A ticker-scoped repair: few tickers, so long date chunks.
            scoped_days = self._scoped_chunk_days(spec, chunk_size_days)
            self._run_work_chunks(
                spec, label, self._determine_processing_chunks(file_start, end_date, scoped_days),
                scoped_days, merge_table, tickers=scope, batch=self.SCOPED_TICKER_BATCH, cause='manual',
            )
            self._remove_stale_keys(merge_table, stale)
            print(f"✅ Completed: {label}", flush=True)
            return

        # A forced refresh rewrites every chunk, so long ranges can run in ticker batches.
        if force_refresh and self._run_all_tickers(
            spec, label, file_start, end_date, chunk_size_days, merge_table,
        ):
            self._remove_stale_keys(merge_table, stale)
            print(f"✅ Completed: {label}", flush=True)
            return

        chunks = self._determine_processing_chunks(file_start, end_date, chunk_size_days)
        logger.info(f"  Processing {label} in {len(chunks)} chunks of {chunk_size_days} days")
        todo = []
        for chunk_start, chunk_end in chunks:
            if (
                not force_refresh
                and merge_table
                and self._chunk_dates_already_populated(merge_table, chunk_start, chunk_end)
            ):
                logger.info(
                    f"    ⏭️  Skipping chunk {chunk_start} to {chunk_end} "
                    f"({merge_table} already has trading days in range)"
                )
                continue
            todo.append((chunk_start, chunk_end))
        self._run_work_chunks(spec, label, todo, chunk_size_days, merge_table,
                              cause='manual' if force_refresh else 'plain')
        self._remove_stale_keys(merge_table, stale)
        print(f"✅ Completed: {label}", flush=True)

    def _planned_date_start(
        self,
        spec,
        plan: Optional[RefreshPlan],
        price_derived: set,
    ) -> str:
        """Earliest date this transform refreshes for every ticker.

        The minimum of: the target's latest stored date (new sessions), the
        plan's action date less any forward window, and the freshness of
        sources outside the price pipeline.

        The action date applies to date-grain transforms and to per-ticker
        transforms that read a date-scoped output (ADR 0032 rules 3 and 5).
        Any other per-ticker transform depends only on each ticker's own
        prices: its restated tickers are refreshed over their history
        (``_run_planned_transform``) and every other ticker needs only its new
        sessions (#402).
        """
        config = spec.config or {}
        starts = [self._latest_target_start(spec.target)]
        if transform_grain(config) == 'ticker' and not self._reads_date_scoped(spec):
            plan = None
        if plan is not None and plan.action_date:
            lookahead = transform_lookahead_sessions(config)
            # Calendar days covering the forward window, with holiday margin.
            margin = timedelta(days=(lookahead * 7) // 5 + 10) if lookahead else timedelta(0)
            starts.append((plan.action_date - margin).strftime('%Y-%m-%d'))
            restated_benchmarks = plan.restated_benchmarks(transform_benchmarks(config))
            if restated_benchmarks and transform_grain(config) == 'date':
                # Stored benchmark levels (e.g. spy_close) change on every date.
                starts.append(min(plan.restated[b].first_diff for b in restated_benchmarks).strftime('%Y-%m-%d'))
        for source in config.get('sources', []):
            if source in price_derived or source in PRICE_SOURCES or source == 'tickers':
                continue
            fresh = self._get_freshness_start_date_for_source(
                source,
                spec.target,
                config.get('sf1_dimension') if source == 'sf1' else None,
                config.get('source_timestamp_column', 'lastupdated'),
                config.get('target_timestamp_column', 'lastupdated'),
            )
            if fresh:
                starts.append(fresh)
        return min(starts)

    def _run_planned_transform(
        self,
        spec,
        plan: Optional[RefreshPlan],
        price_derived: set,
        end_date: str,
        plan_only: bool = False,
    ) -> None:
        """Run a price-derived transform over the ranges the refresh plan names."""
        label = self._transform_label(spec)
        config = spec.config or {}
        grain = transform_grain(config)
        if grain is None:
            raise ValueError(
                f"{label} reads SEP/SFP prices but declares no grain; "
                "add \"grain\": \"ticker\" or \"date\" to its view COMMENT and re-register views"
            )
        chunk_size_days = self._get_chunk_size_for_transform(spec)
        merge_table = self._transform_target_table(spec)
        # ADR 0024: replace, not upsert. Each target finds its own rows whose
        # (ticker, date) SEP/SFP no longer has, so a run that stopped part way
        # leaves nothing behind for the next one to miss. The refresh window
        # widens to cover them, and they are removed after the refresh, so a
        # stop in between leaves them for the next run to find again. Only
        # targets declared session-dated are checked (refresh_scope.
        # SESSION_DATED_TARGETS): a calendar-dated target's rows would look stale.
        stale = {} if plan_only or not is_session_dated(merge_table) else self._stale_in_target(merge_table)
        if chunk_size_days is None:
            # Unchunked transforms rewrite every date of their target on each
            # run (a plain INSERT of the whole view); stale keys are removed
            # after it, as for chunked ones.
            logger.info(f"Processing transform: {label} (complete timeframe)")
            print(f"🔄 Processing: {label} (complete timeframe)", flush=True)
            if plan_only:
                return
            if not self._execute_transform_without_params(spec):
                raise Exception(f"Failed to execute {label}")
            self._remove_stale_keys(merge_table, stale)
            print(f"✅ Completed: {label}", flush=True)
            return

        date_start = self._planned_date_start(spec, plan, price_derived)
        ticker_scope: List[str] = []
        history_start: Optional[str] = None
        if grain == 'ticker' and plan is not None and plan.restated:
            if plan.restated_benchmarks(transform_benchmarks(config)):
                # Every row reads the benchmark: refresh every ticker.
                date_start = min(date_start, plan.history_start.strftime('%Y-%m-%d'))
            else:
                ticker_scope = plan.tickers
                history_start = plan.history_start.strftime('%Y-%m-%d')
        if stale:
            first_stale = min(first for first, _ in stale.values()).strftime('%Y-%m-%d')
            if grain == 'ticker':
                # The stale tickers' remaining rows are rewritten from source.
                ticker_scope = sorted(set(ticker_scope) | set(stale))
                history_start = min(history_start or first_stale, first_stale)
            else:
                # Removing a ticker's rows changes cross-sectional outputs
                # (ranks, breadth) on those dates for every ticker.
                date_start = min(date_start, first_stale)

        if ticker_scope and history_start < date_start:
            msg = (
                f"{label}: {len(ticker_scope)} restated ticker(s) {history_start} → {end_date}; "
                f"all tickers {date_start} → {end_date}"
            )
        else:
            msg = f"{label}: all tickers {date_start} → {end_date}"
            ticker_scope = []
        logger.info(f"Processing transform: {msg}")
        print(f"🔄 Processing: {msg}", flush=True)
        if plan_only:
            return
        self._note_screener_rewrite(merge_table, history_start if ticker_scope else date_start)
        self._log_filed_before_period(spec, history_start if ticker_scope else date_start, end_date)

        if ticker_scope:
            # The restated tickers run to end_date, as the unscoped run does,
            # though every ticker is rewritten from date_start below. Stopping
            # them the day before date_start leaves a boundary inside a
            # calendar period: weekly_metrics reads its sources only up to
            # the Monday of chunk_end, so the last full week before a Monday
            # date_start was written from that Monday alone (#402).
            scoped_chunk_days = self._scoped_chunk_days(spec, chunk_size_days)
            self._run_work_chunks(
                spec, label,
                self._determine_processing_chunks(history_start, end_date, scoped_chunk_days),
                scoped_chunk_days, merge_table, tickers=ticker_scope, batch=self.SCOPED_TICKER_BATCH,
                cause='restated',
            )

        if not self._run_all_tickers(spec, label, date_start, end_date, chunk_size_days, merge_table):
            self._run_work_chunks(
                spec, label, self._determine_processing_chunks(date_start, end_date, chunk_size_days),
                chunk_size_days, merge_table,
            )
        self._remove_stale_keys(merge_table, stale)
        print(f"✅ Completed: {label}", flush=True)

    def _log_filed_before_period(self, spec, start: Optional[str], end: Optional[str]) -> None:
        """Count the as-reported rows a transform leaves out: filed before their period end.

        Such a row is a source error (ADR 0105 rule 1): its values could not have been
        known on its filing date. The transform does not load it; the log says how many.
        """
        dimension = (getattr(spec, 'config', None) or {}).get('sf1_dimension')
        if not is_as_reported(dimension) or not start or not end:
            return
        try:
            count = self.client.query(
                "SELECT count() FROM sf1 FINAL WHERE dimension = {dimension:String} "
                "AND date BETWEEN toDate({start:String}) AND toDate({end:String}) AND date < reportperiod",
                parameters={'dimension': dimension, 'start': str(start), 'end': str(end)},
            ).result_rows[0][0]
        except Exception as error:  # the count is a report, never a reason to stop the load
            logger.warning("Could not count %s rows filed before their period end: %s", dimension, error)
            return
        if count:
            logger.warning(
                "%s: %d SF1 %s row(s) filed before their period end between %s and %s are not loaded",
                self._transform_label(spec), count, dimension, start, end,
            )

    def _note_screener_rewrite(self, target: Optional[str], start: Optional[str]) -> None:
        """Before the screener or a sibling table rewrites rows from ``start``, stored screens stop trusting them.

        The date is written to the screen registry at once (each mask's valid span ends the
        session before it), not kept in memory, so a populate that fails after the rewrite and
        before :meth:`_refresh_screens` still leaves the next refresh to rebuild from it
        (ADR 0051 rule 6). A sibling table's rewrite counts for the masks that read it
        (ADR 0071 rule 2). A failure here stops the run before the table is written.
        """
        if target not in SCREEN_SOURCES or not start:
            return
        store = self._screen_store()
        if store is not None:
            store.invalidate_from(_to_date(start), target)

    def _screen_store(self):
        """The stored-screen tables, or None until all of them exist (before their first deploy)."""
        from sigmarail import screen_store as ss

        tables = (ss.REGISTRY, ss.REFS, ss.MEMBERSHIP, ss.METRICS, ss.SECTORS)
        found = self.client.query(
            "SELECT count() FROM system.tables WHERE database = currentDatabase() AND name IN {names:Array(String)}",
            parameters={"names": list(tables)},
        ).result_rows[0][0]
        if int(found) < len(tables):
            return None
        return ss.ScreenStore(self.client, settings=self._populate_query_settings())

    def _refresh_screens(self) -> None:
        """Stored screens follow the screener (ADR 0051 rule 6, ADR 0052 rule 6).

        After the transforms, every registered mask is rebuilt from the end of its valid span
        (which :meth:`_note_screener_rewrite` shrank), new sessions are appended, queued masks
        are backfilled and expired ones dropped. A failing mask is reported and the others still
        run; stored screens never fail the nightly.

        A ``--tickers`` run rewrites part of the screener, so a rebuild after it would be
        repeated after the next scoped run (#388). It leaves the refresh to the next unscoped
        populate or ``python -m sigmarail.screen_store refresh``; the rewrite it made is
        already in the registry (:meth:`_note_screener_rewrite`), so nothing is lost.
        """
        if getattr(self, "_manual_scope", None):
            print("🧮 Stored screens: deferred (scoped run; the next unscoped refresh rebuilds them)", flush=True)
            return
        try:
            store = self._screen_store()
            if store is None:
                return
            outcome = store.refresh()
        except Exception as exc:
            logger.exception("Stored screens: refresh failed")
            print(f"❌ STORED SCREENS FAILED: {type(exc).__name__}: {exc}", flush=True)
            return
        counts: Dict[str, int] = {}
        for what in outcome.values():
            kind = what.split(" ", 1)[0].rstrip(":")
            counts[kind] = counts.get(kind, 0) + 1
        summary = ", ".join(f"{n} {kind}" for kind, n in sorted(counts.items())) or "none registered"
        print(f"🧮 Stored screens: {summary}", flush=True)
        for h, what in sorted(outcome.items()):
            if what.startswith("failed"):
                print(f"❌ STORED SCREEN FAILED {h[:12]}: {what}", flush=True)

    def _within_scope(self, target: Optional[str], stale: Dict[str, Tuple[date, int]]) -> Dict[str, Tuple[date, int]]:
        """In a ``--tickers`` run, only the named tickers' stale keys are removed.

        A stale ticker outside the list keeps its rows; it is logged so the
        next full run (or a repair that names it) removes them.
        """
        scope = getattr(self, "_manual_scope", None)
        if not scope or not stale:
            return stale
        named = set(scope)
        skipped = sorted(t for t in stale if t not in named)
        if skipped:
            line = (
                f"STALE ROWS KEPT in {target}: {len(skipped)} ticker(s) outside --tickers, "
                f"{sum(stale[t][1] for t in skipped)} row(s): " + ", ".join(skipped[:20])
                + (f", … (+{len(skipped) - 20} more)" if len(skipped) > 20 else "")
            )
            logger.warning(line)
            print(f"⚠️ {line}", flush=True)
        return {t: v for t, v in stale.items() if t in named}

    def _stale_in_target(self, target: Optional[str]) -> Dict[str, Tuple[date, int]]:
        """Tickers with rows in ``target`` that SEP/SFP no longer has: ticker -> (first date, rows).

        Targets without ``ticker`` and ``date`` columns have none.
        """
        if not target:
            return {}
        columns = {
            str(r[0]) for r in self.client.query(
                "SELECT name FROM system.columns WHERE database = currentDatabase() AND table = {t:String}",
                parameters={"t": target},
            ).result_rows
        }
        if not {"ticker", "date"} <= columns:
            return {}
        return find_target_stale(self.client, target, settings=self._populate_query_settings())

    def _remove_stale_keys(self, target: Optional[str], stale: Dict[str, Tuple[date, int]]) -> None:
        """Delete exactly the stale (ticker, date) keys from ``target`` and report them.

        Runs after the target's refresh. Each ticker's stale dates become
        ranges that never span one of its dates SEP/SFP still has, sent as
        parameters, and each DELETE is submitted and polled
        (``ch_deletes.delete_and_wait``). The nightly log gets one
        ``STALE ROWS REMOVED`` line per target: rows, tickers, and each
        ticker's first stale date and row count.
        """
        if not target or not stale:
            return
        query = lambda sql, params: self.client.query(  # noqa: E731
            sql, parameters=params, settings=self._populate_query_settings()
        ).result_rows
        names = sorted(stale)
        removed = 0
        for b in range(0, len(names), self.STALE_DELETE_BATCH):
            batch = names[b:b + self.STALE_DELETE_BATCH]
            doomed: Dict[str, List[date]] = defaultdict(list)
            keep: Dict[str, List[date]] = defaultdict(list)
            for ticker, day, is_stale in query(target_stale_dates_query(target), {"tickers": batch}):
                (doomed if is_stale else keep)[str(ticker)].append(_to_date(day))
            items = [(t, ch_deletes.date_ranges(doomed[t], keep[t])) for t in batch if doomed[t]]
            for statement in ch_deletes.range_statements(items):
                where, params = ch_deletes.where_ranges(statement)
                ch_deletes.delete_and_wait(
                    self.client, query, target, where, params,
                    rerun_hint="then rerun populate; the stale rows are found again",
                )
            removed += sum(len(doomed[t]) for t in batch)
        preview = ", ".join(
            f"{t} {stale[t][1]} from {stale[t][0]}" for t in names[:20]
        ) + (f", … (+{len(names) - 20} more)" if len(names) > 20 else "")
        line = (
            f"STALE ROWS REMOVED from {target}: {removed} row(s) of {len(names)} ticker(s) "
            f"that SEP/SFP no longer has: {preview}"
        )
        logger.warning(line)
        print(f"🧹 {line}", flush=True)

    def _verify_screener_price_tech_coverage(
        self, end_date: str, tickers: Optional[List[str]] = None
    ) -> None:
        """Fail if the latest processed price-spine date is missing or partial.

        The screener price/tech projection is a left-join enrichment of
        ``daily_metrics`` and must retain its full ticker/date key set. Date-only
        chunk checks cannot catch a partially inserted latest session.

        A ``--tickers`` run passes its tickers: it can only answer for those, so the
        ticker counts cover that scope, and the table's latest date stays a
        whole-table check (#382).
        """
        scope = "AND has({tickers:Array(String)}, ticker)" if tickers else ""
        parameters: Dict[str, Any] = {"end_date": end_date}
        if tickers:
            parameters["tickers"] = list(tickers)
        result = self.client.query(
            f"""
            WITH (
                SELECT max(date)
                FROM daily_price_sequence FINAL
                WHERE date <= {{end_date:Date}}
            ) AS expected_date
            SELECT
                toString(expected_date) AS source_latest_date,
                (SELECT toString(max(date))
                 FROM screener_price_tech_daily FINAL
                 WHERE date <= {{end_date:Date}}) AS target_date,
                (SELECT countDistinct(ticker)
                 FROM daily_metrics FINAL
                 WHERE date = expected_date {scope}) AS expected_tickers,
                (SELECT countDistinct(ticker)
                 FROM screener_price_tech_daily FINAL
                 WHERE date = expected_date {scope}) AS actual_tickers,
                (SELECT count()
                 FROM (SELECT DISTINCT ticker FROM daily_metrics FINAL WHERE date = expected_date {scope}) AS s
                 LEFT ANTI JOIN
                      (SELECT DISTINCT ticker FROM screener_price_tech_daily FINAL WHERE date = expected_date {scope}) AS t
                 USING (ticker)) AS missing_tickers,
                (SELECT count()
                 FROM (SELECT DISTINCT ticker FROM screener_price_tech_daily FINAL WHERE date = expected_date {scope}) AS t
                 LEFT ANTI JOIN
                      (SELECT DISTINCT ticker FROM daily_metrics FINAL WHERE date = expected_date {scope}) AS s
                 USING (ticker)) AS extra_tickers
            """,
            parameters=parameters,
        )
        if not result.result_rows:
            raise RuntimeError("Could not verify screener_price_tech_daily coverage")

        expected_date, target_date, expected, actual, missing, extra = result.result_rows[0]
        expected_date = str(expected_date)[:10]
        target_date = str(target_date)[:10] if target_date is not None else ""
        if expected_date == "1970-01-01":
            raise RuntimeError(
                f"No daily_price_sequence session exists on or before {end_date}"
            )
        if (
            target_date != expected_date
            or int(expected) != int(actual)
            or int(missing) > 0
            or int(extra) > 0
        ):
            raise RuntimeError(
                "screener_price_tech_daily is stale or incomplete for the latest source session "
                f"{expected_date}: target_date={target_date or 'none'}, "
                f"expected_tickers={int(expected)}, actual_tickers={int(actual)}, "
                f"missing_tickers={int(missing)}, extra_tickers={int(extra)}"
            )

    def _check_ticker_gate(self, *, limited: bool = False, restamped=None) -> None:
        """Report the ticker gate and fail the run when a derived table holds what it excludes.

        ADR 0135 rules 4, 5 and 8: the report lists tickers with no ticker-list entry, categories
        the mapping does not name and every shell window; the guard counts held-out tickers and
        rows in a shell window in every derived table, and any count above zero fails the run.
        A table on hold is not checked: no populate writes it, so its rows cannot be put right by
        another run. The log names each one.

        ``limited`` is a run limited to some dates or tickers (``--recent``, ``--start-date``,
        ``--tickers``). Such a run can't remove every excluded row, so it fails only for those it
        wrote itself and reports the rest. Otherwise one newly held-out ticker would fail every
        ``--recent``, and the history run that removes its rows would never start.

        Every run treats :attr:`SNAPSHOT_TABLES` that way: no run removes their rows, so an old
        one would fail each full and history run after it had rebuilt everything. ``restamped`` is
        the lineage driver's, where a ``build_id`` doesn't show who wrote a row.
        """
        specs = [spec for spec in discover_transform_specs(modules=self.modules) if spec.target]
        targets = {spec.target for spec in specs if not self._spec_on_hold(spec)}
        for table in sorted({spec.target for spec in specs} - targets):
            line = f"{table} is on hold, so the ticker gate check leaves it out."
            logger.info(line)
            print(line, flush=True)
        run = ticker_gate.GateRun(self.build_id, limited, frozenset(self.SNAPSHOT_TABLES), restamped or {})
        message = ticker_gate.report_and_guard(self.client, targets, write=False, run=run)  # written at the start
        if message:
            raise RuntimeError(message)

    def _warn_on_empty_targets(self, sql_files: List[Path]) -> None:
        """Warn when a processed transform's target table has zero rows.

        A transform can log "Successfully populated" while writing nothing — the 2026-09-26
        fixture incident (37 derived tables empty because `tickers.table` held SEP/SFP) is the
        canonical case. This is a cheap post-hoc guard, not a per-chunk check: it only fires when
        a table is entirely empty after a full run.
        """
        seen: set = set()
        for sql_file in sql_files:
            target = self._transform_target_table(sql_file)
            if not target or target in seen:
                continue
            seen.add(target)
            try:
                n = int(self.client.query(f"SELECT count() FROM {target} FINAL").result_rows[0][0])
            except Exception:
                continue  # table may not exist (no-param transforms), or transient — not this guard's job
            if n == 0:
                logger.warning(f"Target table {target} has 0 rows after population — check the transform inputs.")
                print(f"⚠️  WARNING: {target} has 0 rows after population", flush=True)

    def _report_unmapped_sp500(self, targets) -> None:
        """After the S&P 500 membership periods are written, name the tickers that map to no company."""
        if sp500_unmapped.TARGET in targets:
            sp500_unmapped.report(self.client, self._view_bodies()[sp500_unmapped.VIEW],
                                  settings=self._populate_query_settings())

    def rebuild_tables(self, tables_to_rebuild: List[str]) -> bool:
        """Rebuild specified tables by dropping and recreating them."""
        try:
            if not tables_to_rebuild:
                logger.warning("No tables specified for rebuild")
                return True

            # Safety check against base tables
            base_tables_to_rebuild = set(tables_to_rebuild) & self.BASE_DATA_TABLES
            if base_tables_to_rebuild:
                logger.error(f"Cannot rebuild base data tables: {base_tables_to_rebuild}")
                return False
            snapshots = set(tables_to_rebuild) & self.SNAPSHOT_TABLES
            if snapshots:
                logger.error(f"Cannot rebuild snapshot tables, which are written once (ADR 0047): {snapshots}")
                return False

            logger.info(f"Rebuilding tables: {tables_to_rebuild}")

            for table in tables_to_rebuild:
                logger.info(f"Dropping table: {table}")
                self.client.command(f"DROP TABLE IF EXISTS {table}")

            logger.info("Tables dropped successfully")
            return True

        except Exception as e:
            logger.error(f"Error during table rebuild: {e}")
            return False

def _run_audit(populator: 'DataPopulator', *, apply: bool) -> int:
    """``--audit``: audit every transform target of the selected modules (ADR 0068 rule 10)."""
    from sigmarail.lineage_audit import audit

    targets = sorted({
        spec.target
        for spec in discover_transform_specs(modules=populator.modules)
        if spec.target and not populator._spec_deprecated(spec)
    })
    started = time.monotonic()
    report = audit(populator.client, targets, apply=apply)
    elapsed = time.monotonic() - started
    checked = sum(report.checked.values())
    print(
        f"Lineage audit: {checked} pieces in {len(report.checked)} targets checked, "
        f"{len(report.findings)} failed, {len(report.skipped)} targets skipped, "
        f"{len(report.errors)} not audited, {elapsed:.0f}s",
        flush=True,
    )
    for finding in report.findings:
        print(f"  ✗ {finding}", flush=True)
    for table, error in sorted(report.errors.items()):
        print(f"  ! {table}: not audited: {error}", flush=True)
    if report.errors:
        return 1
    if report.findings:
        if apply:
            print(f"Deleted {report.deleted} state rows; the next populate rebuilds those pieces.", flush=True)
        return 3
    return 0


def _transform_record(result: lineage.NodeResult) -> Dict[str, Any]:
    """One transform's entry in the run record (populate-runs.jsonl)."""
    return {
        "target": result.target, "pieces": result.pieces, "stale": dict(result.counts),
        "chunks": result.chunks, "retries": result.retries, "seconds": round(result.seconds, 1),
        "failed": result.failed,
    }


#: Exit code when another populate holds the lock: the run is skipped, not failed.
EXIT_LOCK_HELD = 75


#: Exit code when a history run is over the limit without the owner's approval: held, not failed.
EXIT_HISTORY_HELD = 76

#: The most pieces history runs rebuild without the owner's approval between two that complete,
#: counted before a run starts and again as it goes: a rebuilt piece stales its readers, and one
#: that every ticker reads (a benchmark's) can stale most of history, so the count before the run
#: bounds nothing.
#: At the 14,000 pieces an hour measured on staging, 100,000 is about 7 hours: the run ends before
#: the next night's update, which a longer one would block by holding the populate lock.
HISTORY_PIECE_LIMIT = 100_000


class HistoryNeedsApproval(lineage.RunHeld):
    """The history run is over its limit without the owner's approval. It did not start, or it
    stopped before the work that would pass the limit; what it rebuilt until then is complete."""


def _owner_reason() -> str:
    return os.environ.get("SIGMARAIL_OWNER_APPROVED_REBUILD", "").strip()


class _HistoryLimit:
    """Keeps history runs within ``SIGMARAIL_HISTORY_PIECE_LIMIT`` unless the owner approved this one.

    The limit covers this run and what earlier runs without approval rebuilt since the last history
    run that completed: a run that fails or is killed each night would otherwise rebuild up to the
    limit each time. While an earlier run's hold stands, or the run records cannot say, this run may
    rebuild nothing."""

    HOW_TO_APPROVE = ("Once the owner agrees, set SIGMARAIL_OWNER_APPROVED_REBUILD to that reason and start "
                      "the history run again.")

    def __init__(self, log, client) -> None:
        self.log = log
        self.limit = int(_env_number("SIGMARAIL_HISTORY_PIECE_LIMIT", HISTORY_PIECE_LIMIT))
        self.reason = _owner_reason()
        self._said = False
        self.hold = ""  # why this run may rebuild nothing without the owner's reason
        self.earlier = 0
        if not self.reason:
            try:
                since = populate_runs.history_since_complete(app_config.mode)
            except (OSError, ValueError) as error:
                self.hold = (f"{populate_runs.FILE_NAME}, which records whether an earlier run was held, "
                             f"cannot be used ({error})")
            else:
                if since.held:
                    self.hold = "an earlier history run was held, and no approved one has completed since"
                self.earlier = lineage.done_count(client, since.unapproved)
        self._and_earlier = (f", and history runs without approval have rebuilt or deleted {self.earlier:,} since "
                             "the last complete one") if self.earlier else ""

    def check_start(self, planned: List[lineage.NodeResult]) -> None:
        """Before the run: what is stale now."""
        counts: Dict[str, int] = {}
        for result in planned:
            for cause, n in result.counts.items():
                counts[cause] = counts.get(cause, 0) + n
        stale = sum(counts.values())
        self.log(f"🧭 History run: {lineage.summarise(counts)}{self._and_earlier} (limit {self.limit:,} pieces)")
        self._need_approval_over(
            0, stale, f"The history rebuild was not started: {stale:,} pieces are stale{self._and_earlier}, over the "
                      f"limit of {self.limit:,}. It needs the owner's approval, with the reason. {self.HOW_TO_APPROVE}")

    def admit(self, target: str, done: int, about: int) -> None:
        """During the run (``Driver.run``'s ``admit``): ``done`` pieces so far and ``about`` next."""
        self._need_approval_over(
            done, about,
            f"The history rebuild stopped at {target}: it has rebuilt or deleted {done:,} pieces{self._and_earlier}, "
            f"and the {about:,} pieces now stale there would take it over the limit of {self.limit:,}. What it "
            "rebuilt is complete; the rest stays stale and held. Going on needs the owner's approval, with the "
            f"reason. {self.HOW_TO_APPROVE}")

    def _need_approval_over(self, done: int, about: int, held: str) -> None:
        if not about:
            return
        if self.hold:
            raise HistoryNeedsApproval(
                f"The history rebuild is held: {self.hold}. {about:,} pieces are stale. It needs the owner's "
                f"approval, with the reason. {self.HOW_TO_APPROVE}")
        if self.earlier + done + about <= self.limit:
            return
        if not self.reason:
            raise HistoryNeedsApproval(held)
        if not self._said:
            self.log(f"Rebuild approved by the owner: {self.reason}")
            self._said = True


def _lock_held_line(held: lineage.PopulateLockHeld) -> str:
    if held.since is None:
        return "Skipped: another populate holds the lock."
    since = datetime.fromtimestamp(held.since, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return f"Skipped: another populate holds the lock, running since {since}."


def main():
    """The populate command. A run that writes appends its line to populate-runs.jsonl; a held
    history run already has its own, written under the populate lock."""
    run: Dict[str, Any] = {"populator": None, "args": None, "writes": False, "error": None,
                           "started": populate_runs.now_text()}
    try:
        code = _main(run)
    except lineage.PopulateLockHeld as held:
        print(_lock_held_line(held), flush=True)
        run["error"] = str(held)
        code = EXIT_LOCK_HELD
    except HistoryNeedsApproval as held:
        print(held, flush=True)
        return EXIT_HISTORY_HELD
    if run["writes"]:
        _append_run_record(run, code)
    return code


def _run_record(populator, outcome: str, code: Optional[int], *, started: str, ended: Optional[str],
                error: Optional[str], uses_lineage: bool, manual: bool, history: bool, whole: bool) -> Dict[str, Any]:
    """One line of populate-runs.jsonl."""
    return {
        "build_id": populator.build_id,
        "started": started,
        "ended": ended,
        "outcome": outcome,
        "exit_code": code,
        "error": error,
        "lineage": uses_lineage,
        "manual": manual,
        "mode": app_config.mode,
        "history": history,
        "approved": bool(history and _owner_reason()),
        "whole_schedule": whole,
        "transforms": list(populator.run_transforms),
    }


def _append_run_record(run: Dict[str, Any], code: int) -> None:
    """One line for this run; a line that cannot be built or written leaves the exit code as it is."""
    def record() -> Dict[str, Any]:
        populator, args = run["populator"], run["args"]
        return _run_record(
            populator, {0: "completed", EXIT_LOCK_HELD: "lock_held"}.get(code, "failed"), code,
            started=run["started"], ended=populate_runs.now_text(), error=run["error"],
            uses_lineage=populator._lineage_enabled(True if args.lineage else None),
            manual=bool(args.start_date or args.force_refresh or args.rebuild), history=bool(args.history),
            whole=not args.metrics or "all" in args.metrics)

    populate_runs.append(record)


def _main(run: Dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(
        description='Populate ClickHouse metrics tables (daily_metrics, mrt, etc.)',
        parents=[create_shared_parser()]
    )
    parser.add_argument('--start-date', default=None, help='Start date for metrics calculation (YYYY-MM-DD, default: auto-detected based on updates)')
    parser.add_argument('--end-date', default=None, help='End date for metrics calculation (YYYY-MM-DD, default: auto-detected based on updates)')
    parser.add_argument('--metrics', nargs='*', help='Metric tables to process (space- or comma-separated, e.g. daily-metrics or daily-metrics,weekly-metrics). If flag is present without arguments, processes all metrics.')
    parser.add_argument(
        '--module', action='append', choices=sorted(get_schema_modules()), default=[],
        help='Opt in to an external-data module; repeat for multiple modules. Core remains enabled.',
    )
    parser.add_argument('--rebuild', action='store_true', help=(
        'Build each table named in --metrics (required) again from its view, beside the old one, '
        'then swap it in. '
        'The old rows stay as <table>_before_rebuild until the next rebuild of that table.'
    ))
    parser.add_argument('--force-refresh', action='store_true', help='(Optional) Ignore upstream freshness checks and process exactly the requested date range.')
    parser.add_argument('--register-views', action='store_true', help='Register all xform_* transform views and exit (no population).')
    parser.add_argument(
        '--plan',
        action='store_true',
        help='Log the refresh plan and the range each transform would run, then exit without writing.',
    )
    parser.add_argument(
        '--fingerprint-sources',
        action='store_true',
        help='Fingerprint every loaded source a transform reads into build_state (ADR 0068 rule 8), then exit.',
    )
    parser.add_argument(
        '--lineage',
        action='store_true',
        help=(
            'Rebuild the stale pieces recorded in build_state (ADR 0068) instead of following the refresh '
            'plan. Also on with SIGMARAIL_POPULATE_LINEAGE=1. With --plan: print stale counts by cause.'
        ),
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        '--recent',
        action='store_true',
        help=(
            'With lineage: rebuild only the stale pieces of the latest dates, from the first recent session '
            'some table has not completed. Older stale pieces stay queued for --history.'
        ),
    )
    which.add_argument(
        '--history',
        action='store_true',
        help=(
            'With lineage: rebuild the stale pieces and those the rebuild makes stale, up to '
            f'SIGMARAIL_HISTORY_PIECE_LIMIT ({HISTORY_PIECE_LIMIT:,} by default), counting what history runs '
            'without the reason rebuilt since the last complete one. Beyond that it needs the '
            "owner's reason in SIGMARAIL_OWNER_APPROVED_REBUILD. Without it, the run does not start, or stops "
            'before it would pass the limit, and exits 76. The rebuild is then held on every later run '
            'until one of all metrics completes, with the reason or because nothing is stale.'
        ),
    )
    parser.add_argument(
        '--tickers',
        nargs='+',
        metavar='TICKER',
        help=(
            'With --force-refresh or --start-date: run only these tickers (space- or comma-separated, '
            'or @FILE with one or more tickers per line). Only chunked per-ticker transforms that take a '
            'ticker scope can run this way.'
        ),
    )
    parser.add_argument(
        '--audit',
        action='store_true',
        help=(
            'Weekly lineage audit (ADR 0068 rule 10): recompute each built piece\'s fingerprint and check '
            'its rows carry the build_id in build_state; delete the state row of each piece that fails, '
            'so the next run rebuilds it, and exit 3. Writes nothing else.'
        ),
    )
    parser.add_argument(
        '--audit-dry-run',
        action='store_true',
        help='With --audit: report failing pieces without deleting their state rows.',
    )
    args = parser.parse_args()

    # Handle shared args
    process_shared_args(args)

    # --tickers is read before anything is dropped or written, so a bad
    # @FILE fails first. It is a repair of a few tickers: --rebuild would
    # drop whole tables and refill only those tickers (#246 review).
    if args.fingerprint_sources and (
        args.metrics is not None or args.rebuild or args.plan or args.tickers
        or args.register_views or args.force_refresh or args.start_date
    ):
        print(
            "❌ --fingerprint-sources runs alone, without --metrics, --rebuild, --plan, --tickers, "
            "--register-views, --force-refresh or --start-date",
            flush=True,
        )
        return 2
    if (args.recent or args.history) and (
        args.metrics is None or args.rebuild or args.plan or args.tickers or args.register_views
        or args.force_refresh or args.start_date or args.end_date or args.audit or args.audit_dry_run
        or args.fingerprint_sources
    ):
        print(
            "❌ --recent and --history each need --metrics and choose their own dates and pieces: they cannot be "
            "combined with --start-date, --end-date, --force-refresh, --tickers, --rebuild, --plan, --audit, "
            "--register-views or --fingerprint-sources",
            flush=True,
        )
        return 2
    if args.tickers and args.rebuild:
        print("❌ --tickers repairs a few tickers and cannot be combined with --rebuild", flush=True)
        return 2
    try:
        scoped_tickers = _read_tickers(args.tickers)
    except (OSError, ValueError) as exc:
        print(f"❌ --tickers: {exc}", flush=True)
        return 2

    try:
        def _normalize_metric_name(name: str) -> str:
            return name.replace('-', '_') if name else name

        # Create data populator instance
        populator = DataPopulator(modules=args.module)
        run["populator"], run["args"] = populator, args
        args.metrics = _split_metrics_args(args.metrics)
        if args.metrics is not None:
            args.metrics = [_normalize_metric_name(name) for name in args.metrics]
            allowed = set(populator._get_all_derived_tables())
            unknown = {name for name in args.metrics if name != 'all' and name not in allowed}
            if unknown:
                logger.error("Unknown SigmaRail core transform target(s): %s", sorted(unknown))
                print(
                    "❌ Unsupported transform target(s): " + ", ".join(sorted(unknown)),
                    flush=True,
                )
                return 2

        # Register transform views only — schema inspection / ad-hoc debugging.
        if args.register_views:
            registered, reg_errors = register_all_transform_views(
                populator.client, modules=populator.modules
            )
            print(f"Registered {len(registered)} transform view(s)", flush=True)
            for name, err in reg_errors:
                print(f"  ⚠️ {name}: {err}", flush=True)
            return 1 if reg_errors else 0

        if args.audit or args.audit_dry_run:
            return _run_audit(populator, apply=not args.audit_dry_run)

        if args.fingerprint_sources:
            if os.getenv("SIGMARAIL_SKIP_SCHEMA") != "1" and not load_schema(modules=args.module):
                print("❌ Schema loading failed", flush=True)
                return 1
            populator.fingerprint_sources()
            print("✅ Source fingerprints written", flush=True)
            return 0

        # Exit if --metrics is not specified at all and no other operations
        if args.metrics is None and not args.rebuild:
            logger.info("No --metrics specified, skipping metrics population.")
            return 0

        if args.plan and args.rebuild:
            print("❌ --plan writes nothing and cannot be combined with --rebuild", flush=True)
            return 2
        if args.history and not populator._lineage_enabled(True if args.lineage else None):
            print("The history run has nothing to do: without lineage the first populate covers every date.",
                  flush=True)
            return 0
        tables = list(dict.fromkeys(args.metrics or []))
        if args.rebuild and (not tables or 'all' in tables):
            print("❌ --rebuild needs the tables to rebuild in --metrics, for example: "
                  "--rebuild --metrics ema_daily", flush=True)
            return 2
        # From here a run populates (or rebuilds) and gets its line in populate-runs.jsonl.
        run["writes"] = not args.plan
        # --plan reads transform definitions from source files and never
        # changes the database, so the schema is not loaded.
        skip_schema = os.getenv("SIGMARAIL_SKIP_SCHEMA") == "1" or bool(args.plan)
        populator.use_file_specs = bool(args.plan)

        if args.rebuild:
            # Build each named table beside the old one and swap it in (#1309). The schema loads
            # under the populate lock, with the named tables' drift left to the swap (#1066).
            schema = None if skip_schema else (lambda: load_schema(modules=args.module, rebuilding=tables))
            return populator.rebuild_and_swap(tables, schema=schema)

        # Load schema files only when needed (metrics processing)
        if args.metrics is not None:
            if skip_schema:
                logger.info("Skipping schema load due to SIGMARAIL_SKIP_SCHEMA=1")
            else:
                if not load_schema(modules=args.module):
                    logger.error("Failed to load schema files")
                    print("❌ Schema loading failed", flush=True)
                    return 1
                logger.info("Schema files loaded successfully")
                print("✅ Schema loaded successfully", flush=True)

        # Determine which metrics to run. This runs if --metrics was specified at all.
        logger.debug(f"args.metrics = {args.metrics}")
        if args.metrics is not None:
            metrics_to_run = [_normalize_metric_name(metric) for metric in args.metrics] if args.metrics else ['all']
            logger.info(f"Running metric processing for: {metrics_to_run}")
            print(f"📊 Starting metrics population: {metrics_to_run}", flush=True)

            metrics_processed_range = populator.populate_metrics(
                start_date=args.start_date,
                end_date=args.end_date,
                metrics_to_process=metrics_to_run,
                force_refresh=args.force_refresh,
                plan_only=bool(args.plan),
                tickers=scoped_tickers,
                lineage=True if args.lineage else None,
                recent=args.recent,
                history=args.history,
            )

            if not metrics_processed_range:
                logger.error("Metrics population failed")
                print("❌ Metrics population failed", flush=True)
                run["error"] = "Metrics population failed"
                return 1

            logger.info(f"Metrics population process reported completion for range {args.start_date} to {args.end_date}.")
            print("✅ Metrics population completed successfully", flush=True)

        logger.info("SigmaRail populate process finished.")
        print("✅ SigmaRail populate process finished successfully", flush=True)
        return 0

    except (lineage.PopulateLockHeld, HistoryNeedsApproval):
        raise
    except Exception as e:
        logger.error(f"An unexpected error occurred during the populate process: {e}")
        print(f"❌ SigmaRail populate process failed: {e}", flush=True)
        run["error"] = str(e)
        return 1

if __name__ == "__main__":
    exit(main())
