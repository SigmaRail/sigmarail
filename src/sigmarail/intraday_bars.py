"""Load five-minute bars into ``ext_price_5m`` from MarketParquet files and from Alpaca.

Rows are stored as each vendor delivered them. MarketParquet timestamps are New York
wall-clock times labelled UTC, so the loader converts them to true UTC and changes
nothing else. Alpaca bars are requested and stored under the symbol each security
traded under on the session date. Both loaders record each completed unit in ``ext_price_5m_load_log``
and skip logged units, so an interrupted run can be started again.
"""

from __future__ import annotations

import argparse
import os
import re
import time
from collections import defaultdict
from datetime import date, datetime, time as wall_time, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

import requests

from sigmarail import alpaca_bars
from sigmarail.alpaca_bars import NY, UTC, AlpacaImportError
from sigmarail.config import create_shared_parser, process_shared_args
from sigmarail.credentials import (
    CredentialStoreError,
    get_runtime_alpaca_credentials,
    get_studio_alpaca_credentials,
)
from sigmarail.database import get_client

PRICE_TABLE = "ext_price_5m"
LOG_TABLE = "ext_price_5m_load_log"
CALENDAR_TABLE = alpaca_bars.CALENDAR_TABLE
PRICE_COLUMNS = (
    "source", "symbol", "timestamp_utc", "session_date", "open", "high", "low", "close",
    "volume", "trade_count", "vwap", "feed", "adjustment", "adjusted_as_of", "ingested_at",
)
LOG_COLUMNS = ("source", "unit", "session_date", "bars", "detail")

MARKETPARQUET = "marketparquet"
ALPACA = "alpaca"
MARKETPARQUET_DATASETS = ("stock_5min", "etf_5min")
MARKETPARQUET_ROOT_ENV = "SIGMARAIL_MARKETPARQUET_ROOT"
_MARKETPARQUET_FILE = re.compile(r"^(stock_5min|etf_5min)_(\d{4}-\d{2}-\d{2})\.parquet$")
_MARKETPARQUET_STRUCTURE = (
    "timestamp DateTime64(6, \\'UTC\\'), symbol String, asset_type String, "
    "open Float64, high Float64, low Float64, close Float64, volume Float64"
)
DELISTED_SUFFIX = "-DELISTED"
_ALPACA_SYMBOL = re.compile(r"^[A-Z][A-Z0-9]*(\.[A-Z0-9]+)?$")
# Alpaca's free plan serves SIP history only when the request ends at least 15 minutes ago.
SIP_DELAY = timedelta(minutes=16)
EXTENDED_OPEN = wall_time(4, 0)
EXTENDED_CLOSE = wall_time(20, 0)
CORPORATE_ACTIONS_URL = f"{alpaca_bars.DATA_URL}/v1/corporate-actions"
# Exchanges whose listings trade on the consolidated tape. OTC symbols are left out.
ALPACA_EXCHANGES = frozenset({"NYSE", "NASDAQ", "ARCA", "AMEX", "BATS", "TXSE"})

Log = Callable[[str], None]


# --- MarketParquet -----------------------------------------------------------------


def marketparquet_files(
    root: Path, *, start_date: Optional[date] = None, end_date: Optional[date] = None,
) -> list[tuple[date, str, Path]]:
    """Return ``(session date, dataset, path)`` for each daily file, oldest first."""
    found: list[tuple[date, str, Path]] = []
    for dataset in MARKETPARQUET_DATASETS:
        directory = root / dataset
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            match = _MARKETPARQUET_FILE.match(path.name)
            if not match or match.group(1) != dataset or not path.is_file():
                continue
            day = date.fromisoformat(match.group(2))
            if (start_date and day < start_date) or (end_date and day > end_date):
                continue
            found.append((day, dataset, path))
    return sorted(found, key=lambda item: (item[0], item[1]))


def marketparquet_insert_sql(adjusted_as_of: date) -> str:
    """Build the INSERT that reads one MarketParquet file sent as the request body.

    The files label each bar with its New York wall-clock time as if it were UTC.
    Reading that text as a New York time gives the true instant, which ClickHouse
    stores in the UTC column.
    The file's ``asset_type`` is kept and is part of the table key, because the
    archive lists some symbols in both its stock and its ETF file on the same day.
    """
    return (
        f"INSERT INTO {PRICE_TABLE} "
        "(source, symbol, asset_type, timestamp_utc, session_date, open, high, low, close, volume, "
        "feed, adjustment, adjusted_as_of) "
        f"SELECT '{MARKETPARQUET}', symbol, asset_type, "
        "toDateTime(toString(toDateTime(timestamp, 'UTC')), 'America/New_York'), "
        "toDate(toDateTime(timestamp, 'UTC')), open, high, low, close, volume, "
        f"'{MARKETPARQUET}', 'split', toDate('{adjusted_as_of.isoformat()}') "
        f"FROM input('{_MARKETPARQUET_STRUCTURE}') WHERE symbol != '' FORMAT Parquet"
    )


def logged_units(client: Any, source: str) -> set[str]:
    result = client.query(
        f"SELECT unit FROM {LOG_TABLE} FINAL WHERE source = {{source:String}}",
        parameters={"source": source},
    )
    return {str(row[0]) for row in result.result_rows}


def _write_log(client: Any, source: str, unit: str, session_date: date, bars: int, detail: str) -> None:
    client.insert(LOG_TABLE, [(source, unit, session_date, bars, detail)], column_names=list(LOG_COLUMNS))


def _written_rows(summary: Any) -> int:
    """Read the written-row count ClickHouse reports for an INSERT."""
    value = getattr(summary, "written_rows", None)
    if value is None and hasattr(summary, "summary"):
        value = summary.summary.get("written_rows")
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def load_marketparquet(
    client: Any,
    root: Path,
    *,
    adjusted_as_of: date,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    write: bool = False,
    force: bool = False,
    log: Log = print,
) -> dict[str, int]:
    """Insert each daily file not yet in the load log. Without ``write``, only report."""
    files = marketparquet_files(root, start_date=start_date, end_date=end_date)
    done = set() if force or client is None else logged_units(client, MARKETPARQUET)
    pending = [item for item in files if item[2].name not in done]
    summary = {
        "files_found": len(files), "files_already_loaded": len(files) - len(pending),
        "files_loaded": 0, "bars_written": 0,
        "bytes_pending": sum(path.stat().st_size for _, _, path in pending),
    }
    if not write:
        return summary
    sql = marketparquet_insert_sql(adjusted_as_of)
    for index, (day, _dataset, path) in enumerate(pending, start=1):
        payload = path.read_bytes()
        result = client.command(sql, data=payload, settings={"wait_end_of_query": 1})
        bars = _written_rows(result)
        if bars <= 0:
            raise RuntimeError(f"ClickHouse reported no rows written for {path.name}")
        _write_log(client, MARKETPARQUET, path.name, day, bars, f"bytes={len(payload)}")
        summary["files_loaded"] += 1
        summary["bars_written"] += bars
        if index % 100 == 0 or index == len(pending):
            log(f"marketparquet files={index}/{len(pending)} last={path.name} bars_written={summary['bars_written']}")
    summary["bytes_pending"] = 0
    return summary


# --- Alpaca ------------------------------------------------------------------------


def extended_session_window(session_date: date) -> tuple[datetime, datetime]:
    """Return the 04:00 to 20:00 New York window of a session, in UTC."""
    start_local = datetime.combine(session_date, EXTENDED_OPEN, tzinfo=NY)
    end_local = datetime.combine(session_date, EXTENDED_CLOSE, tzinfo=NY)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def alpaca_symbols(symbols: Iterable[str]) -> list[str]:
    """Reduce vendor symbols to the distinct ones Alpaca can be asked for."""
    result: dict[str, None] = {}
    for raw in symbols:
        symbol = str(raw).strip().upper()
        if symbol.endswith(DELISTED_SUFFIX):
            symbol = symbol[: -len(DELISTED_SUFFIX)]
        if _ALPACA_SYMBOL.match(symbol):
            result[symbol] = None
    return sorted(result)


class SymbolHistory:
    """Reads a MarketParquet symbol as the symbol its security traded under on a date.

    MarketParquet files a security's whole history under one later symbol: a renamed
    company appears under its new symbol, and a delisted one under its last symbol with
    a ``-DELISTED`` suffix. Alpaca reads symbols as of the session date. Walking
    Alpaca's ticker renames backward from the MarketParquet symbol gives the symbol for
    the date. Only renames up to the last session the archive holds for that symbol
    are walked, so a ticker taken by another company after a delisting is not followed.
    """

    def __init__(self, renames: Iterable[tuple[date, str, str]], last_sessions: dict[str, date]) -> None:
        into: dict[str, list[tuple[date, str]]] = defaultdict(list)
        for effective, old_symbol, new_symbol in renames:
            into[new_symbol.upper()].append((effective, old_symbol.upper()))
        self._into = {symbol: sorted(steps, reverse=True) for symbol, steps in into.items()}
        self._last_sessions = last_sessions

    def symbol_on(self, vendor_symbol: str, session_date: date) -> str:
        current = vendor_symbol.strip().upper().removesuffix(DELISTED_SUFFIX)
        # A rename takes effect on its date, so the old symbol applies to earlier sessions.
        latest = self._last_sessions.get(vendor_symbol, date.max)
        while True:
            step = next(
                ((effective, old) for effective, old in self._into.get(current, ()) if session_date < effective <= latest),
                None,
            )
            if step is None:
                return current
            latest = step[0] - timedelta(days=1)
            current = step[1]


def fetch_symbol_renames(
    *, credentials: dict[str, str], start_date: date, end_date: date, session: Any = None,
) -> list[tuple[date, str, str]]:
    """Read Alpaca's ticker renames as (effective date, old symbol, new symbol)."""
    http = session or requests
    renames: list[tuple[date, str, str]] = []
    window_start = start_date
    while window_start <= end_date:
        window_end = min(end_date, date(window_start.year, 12, 31))
        params: dict[str, Any] = {
            "types": "name_change", "start": window_start.isoformat(), "end": window_end.isoformat(), "limit": 1000,
        }
        while True:
            try:
                response = http.get(CORPORATE_ACTIONS_URL, headers=alpaca_bars._headers(credentials), params=params, timeout=90)
            except requests.RequestException as exc:
                raise AlpacaImportError("Alpaca corporate-actions request failed") from exc
            if response.status_code in (401, 403):
                raise AlpacaImportError("Alpaca rejected the saved profile credentials for market data")
            if response.status_code >= 400:
                raise AlpacaImportError(f"Alpaca corporate-actions request failed (HTTP {response.status_code})")
            payload = response.json()
            for item in (payload.get("corporate_actions") or {}).get("name_changes") or []:
                old_symbol, new_symbol = item.get("old_symbol"), item.get("new_symbol")
                if old_symbol and new_symbol and old_symbol != new_symbol and item.get("process_date"):
                    renames.append((date.fromisoformat(item["process_date"]), old_symbol, new_symbol))
            if not payload.get("next_page_token"):
                break
            params["page_token"] = payload["next_page_token"]
        window_start = window_end + timedelta(days=1)
    return renames


def marketparquet_last_sessions(client: Any) -> dict[str, date]:
    """Last session the archive holds for each MarketParquet symbol."""
    result = client.query(
        f"SELECT symbol, max(session_date) FROM {PRICE_TABLE} WHERE source = {{source:String}} GROUP BY symbol",
        parameters={"source": MARKETPARQUET},
    )
    return {symbol: last for symbol, last in result.result_rows}


def session_symbols(
    client: Any, session_date: date, history: Callable[[], SymbolHistory],
) -> tuple[list[str], int]:
    """Alpaca request list for a session and how many stored symbols had a different symbol on the date.

    The archive sometimes keeps a name that another security held on the date, so a
    stored symbol is asked for both as stored and as the rename walk reads it. Requests
    are read as of the session date, so every bar Alpaca returns is the security that
    traded under that symbol that day; matching them to archive rows is left to a
    price comparison downstream. ``history`` is called only when the session has archive
    rows, so sessions after the archive ends read no renames.
    """
    result = client.query(
        f"SELECT DISTINCT source, symbol FROM {PRICE_TABLE} WHERE session_date = {{day:Date}}",
        parameters={"day": session_date},
    )
    requested: list[str] = []
    renamed = 0
    for source, symbol in result.result_rows:
        plain = symbol.strip().upper().removesuffix(DELISTED_SUFFIX)
        requested.append(plain)
        if source == MARKETPARQUET:
            walked = history().symbol_on(symbol, session_date)
            if walked != plain:
                requested.append(walked)
                renamed += 1
    return alpaca_symbols(requested), renamed


def stored_symbols(client: Any, session_date: date) -> list[str]:
    """Symbols any vendor recorded on a session: the point-in-time list for that date."""
    result = client.query(
        f"SELECT DISTINCT symbol FROM {PRICE_TABLE} WHERE session_date = {{day:Date}}",
        parameters={"day": session_date},
    )
    return alpaca_symbols(row[0] for row in result.result_rows)


def fetch_active_symbols(*, credentials: dict[str, str], environment: str, session: Any = None) -> list[str]:
    """Read Alpaca's currently listed US equities.

    For a past session, request these symbols with ``asof`` set to that date, so each
    symbol returns the security that traded under it then, or nothing.
    """
    http = session or requests
    base_url = alpaca_bars.PAPER_TRADING_URL if environment == "paper" else alpaca_bars.LIVE_TRADING_URL
    try:
        response = http.get(
            f"{base_url}/v2/assets",
            headers=alpaca_bars._headers(credentials),
            params={"status": "active", "asset_class": "us_equity"},
            timeout=90,
        )
    except requests.RequestException as exc:
        raise AlpacaImportError("Alpaca asset-list request failed") from exc
    if response.status_code in (401, 403):
        raise AlpacaImportError("Alpaca rejected the saved profile credentials for this environment")
    if response.status_code >= 400:
        raise AlpacaImportError(f"Alpaca asset-list request failed (HTTP {response.status_code})")
    payload = response.json()
    if not isinstance(payload, list):
        raise AlpacaImportError("Alpaca asset-list response was not a list")
    return alpaca_symbols(
        item.get("symbol", "") for item in payload
        if isinstance(item, dict) and item.get("exchange") in ALPACA_EXCHANGES
    )


def price_rows(rows: Sequence[tuple[Any, ...]], *, adjusted_as_of: Optional[date]) -> list[tuple[Any, ...]]:
    """Map rows from ``alpaca_bars.parse_bars`` to ``ext_price_5m`` columns."""
    return [
        (ALPACA, ticker, timestamp, session_date, open_, high, low, close, volume, trade_count, vwap,
         feed, adjustment, None if adjustment == "raw" else adjusted_as_of, ingested_at)
        for (ticker, timestamp, session_date, open_, high, low, close, volume, trade_count, vwap,
             feed, adjustment, ingested_at) in rows
    ]


def _fetch_batch(symbols: Sequence[str], **kwargs: Any) -> tuple[list[tuple[Any, ...]], int]:
    """Fetch one symbol batch. If Alpaca refuses the request, halve it to isolate the symbol."""
    try:
        return alpaca_bars.fetch_bars(symbols=symbols, symbol_batch_size=max(1, min(len(symbols), 500)), **kwargs)
    except AlpacaImportError as exc:
        refused = re.search(r"\(HTTP 4(\d\d)\)", str(exc))
        if not refused or refused.group(1) == "29":
            raise
        if len(symbols) == 1:
            return [], 1
    middle = len(symbols) // 2
    left_rows, left_calls = _fetch_batch(symbols[:middle], **kwargs)
    right_rows, right_calls = _fetch_batch(symbols[middle:], **kwargs)
    return left_rows + right_rows, left_calls + right_calls + 1


def alpaca_unit(session_date: date, feed: str, adjustment: str) -> str:
    return f"{session_date.isoformat()}:{feed}:{adjustment}"


def load_alpaca_session(
    client: Any,
    *,
    session_date: date,
    symbols: Sequence[str],
    credentials: dict[str, str],
    feed: str = "sip",
    adjustment: str = "raw",
    symbol_batch_size: int = 200,
    request_interval_seconds: float = 0.1,
    now: Optional[datetime] = None,
    session: Any = None,
) -> dict[str, Any]:
    """Fetch one session's 04:00 to 20:00 bars and insert them batch by batch.

    Symbols are read as of the session date, so each bar is stored under the symbol
    its security traded under that day.

    A session whose window has not fully passed the SIP delay is loaded as far as
    allowed and reported as incomplete, so the caller does not log it as done.
    """
    start_utc, end_utc = extended_session_window(session_date)
    allowed_end = (now or datetime.now(UTC)).astimezone(UTC) - SIP_DELAY
    complete = end_utc <= allowed_end
    if not complete:
        # Keep whole five-minute bars only.
        end_utc = allowed_end.replace(minute=allowed_end.minute - allowed_end.minute % 5, second=0, microsecond=0)
    bars = requests_made = 0
    if end_utc > start_utc:
        adjusted_as_of = (now or datetime.now(UTC)).astimezone(NY).date()
        for offset in range(0, len(symbols), symbol_batch_size):
            rows, calls = _fetch_batch(
                symbols[offset : offset + symbol_batch_size],
                start_utc=start_utc, end_utc=end_utc, credentials=credentials,
                feed=feed, adjustment=adjustment,
                request_interval_seconds=request_interval_seconds, session=session, asof=session_date,
            )
            requests_made += calls
            if rows:
                client.insert(PRICE_TABLE, price_rows(rows, adjusted_as_of=adjusted_as_of), column_names=list(PRICE_COLUMNS))
                bars += len(rows)
            if request_interval_seconds:
                time.sleep(request_interval_seconds)
    return {"bars": bars, "requests": requests_made, "symbols": len(symbols), "complete": complete}


def load_alpaca(
    client: Any,
    *,
    credentials: dict[str, str],
    environment: str,
    start_date: date,
    end_date: date,
    feed: str = "sip",
    adjustment: str = "raw",
    symbols: Optional[Sequence[str]] = None,
    newest_first: bool = True,
    max_sessions: Optional[int] = None,
    write: bool = False,
    force: bool = False,
    request_interval_seconds: float = 0.1,
    now: Optional[datetime] = None,
    session: Any = None,
    log: Log = print,
) -> dict[str, int]:
    """Load every unlogged session in a date range, one session at a time.

    Symbols for a session are the explicit list when one is given. Otherwise they are
    the symbols already stored for that date (MarketParquet's point-in-time list, plus
    the symbols Alpaca's ticker renames give for that date) together with Alpaca's
    current listings. Every request is read as of the session date, so each bar belongs
    to the security that traded under its symbol that day. Sessions loaded for an
    explicit list are not recorded in the load log.
    """
    sessions = alpaca_bars.fetch_market_calendar(
        start_date=start_date, end_date=end_date, credentials=credentials,
        environment=environment, session=session,
    )
    done = set() if force else logged_units(client, ALPACA)
    pending = [item for item in sessions if alpaca_unit(item[0], feed, adjustment) not in done]
    pending.sort(reverse=newest_first)
    if max_sessions is not None:
        pending = pending[:max_sessions]
    summary = {
        "sessions_found": len(sessions), "sessions_pending": len(pending),
        "sessions_loaded": 0, "sessions_incomplete": 0, "bars_written": 0, "requests": 0,
    }
    if not write or not pending:
        return summary
    alpaca_bars.insert_market_calendar(client, sessions)
    explicit = alpaca_symbols(symbols) if symbols else None
    loaded_history: list[SymbolHistory] = []

    def history() -> SymbolHistory:
        # Read once per run, and only when a session has archive rows to walk.
        if not loaded_history:
            today = (now or datetime.now(UTC)).astimezone(NY).date()
            renames = fetch_symbol_renames(
                credentials=credentials, start_date=min(item[0] for item in pending), end_date=today, session=session,
            )
            loaded_history.append(SymbolHistory(renames, marketparquet_last_sessions(client)))
            summary["renames"] = len(renames)
        return loaded_history[0]
    active: Optional[list[str]] = None
    for session_date, _market_open, _market_close in pending:
        renamed = 0
        if explicit:
            requested, symbol_source = explicit, "explicit"
        else:
            stored, renamed = session_symbols(client, session_date, history)
            # The archive leaves out about 10% of the symbols Alpaca lists, mostly thinly
            # traded ones, so the current listings are always added. Requests are read as
            # of the session date, so a listed symbol returns only what traded under it then.
            if active is None:
                active = fetch_active_symbols(credentials=credentials, environment=environment, session=session)
            requested = alpaca_symbols([*stored, *active])
            symbol_source = "stored+alpaca-active" if stored else "alpaca-active"
        if not requested:
            raise AlpacaImportError(f"No symbols are available for {session_date}")
        result = load_alpaca_session(
            client, session_date=session_date, symbols=requested, credentials=credentials,
            feed=feed, adjustment=adjustment, request_interval_seconds=request_interval_seconds,
            now=now, session=session,
        )
        summary["bars_written"] += result["bars"]
        summary["requests"] += result["requests"]
        # A session loaded for an explicit symbol list is partial, so it is never logged as done.
        if result["complete"] and not explicit:
            _write_log(
                client, ALPACA, alpaca_unit(session_date, feed, adjustment), session_date, result["bars"],
                f"symbols={result['symbols']} symbol_source={symbol_source} renamed={renamed} requests={result['requests']}",
            )
            summary["sessions_loaded"] += 1
        else:
            summary["sessions_incomplete"] += 1
        log(
            f"alpaca session={session_date} symbols={result['symbols']} source={symbol_source} renamed={renamed} "
            f"bars={result['bars']} requests={result['requests']} complete={'yes' if result['complete'] else 'no'}"
        )
    return summary


def load_calendar(
    client: Any,
    *,
    credentials: dict[str, str],
    environment: str,
    start_date: date,
    end_date: date,
    write: bool = False,
    session: Any = None,
) -> dict[str, Any]:
    """Load Alpaca's market calendar for a date range, without loading any bars.

    The bar loaders write calendar rows only for the sessions they load, so this fills the
    calendar for years without Alpaca bars. The table keeps the newest row per session date,
    so a range can be loaded again.
    """
    sessions = alpaca_bars.fetch_market_calendar(
        start_date=start_date, end_date=end_date, credentials=credentials,
        environment=environment, session=session,
    )
    if not sessions:
        raise AlpacaImportError("Alpaca returned no trading sessions for the requested dates")
    early_closes = sum(1 for _day, _open, close in sessions if close != "16:00")
    summary: dict[str, Any] = {
        "sessions_found": len(sessions), "first_session": sessions[0][0].isoformat(),
        "last_session": sessions[-1][0].isoformat(), "early_closes": early_closes,
        "calendar_rows_written": 0,
    }
    if write:
        if client is None:
            raise ValueError("a ClickHouse client is required when --write is set")
        summary["calendar_rows_written"] = alpaca_bars.insert_market_calendar(client, sessions)
    return summary


# --- Command line ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Load five-minute bars into SigmaRail's ext_price_5m table.")
    commands = parser.add_subparsers(dest="command", required=True)

    files = commands.add_parser(
        "marketparquet", parents=[create_shared_parser()],
        help="Load MarketParquet daily five-minute files",
    )
    files.add_argument("--root", help=f"Folder holding stock_5min/ and etf_5min/; default is ${MARKETPARQUET_ROOT_ENV}")
    files.add_argument("--adjusted-as-of", required=True, help="Date the files were downloaded (YYYY-MM-DD); their split adjustment is current as of that date")
    files.add_argument("--start-date", help="Inclusive first session date (YYYY-MM-DD)")
    files.add_argument("--end-date", help="Inclusive final session date (YYYY-MM-DD)")

    alpaca = commands.add_parser(
        "alpaca", parents=[create_shared_parser()],
        help="Load Alpaca five-minute bars, 04:00 to 20:00 New York time",
    )
    dates = alpaca.add_mutually_exclusive_group(required=True)
    dates.add_argument("--start-date", help="Inclusive first session date (YYYY-MM-DD); pass --end-date too")
    dates.add_argument("--recent-days", type=int, help="Load sessions in the last N calendar days")
    alpaca.add_argument("--end-date", help="Inclusive final session date (YYYY-MM-DD)")
    alpaca.add_argument("--environment", choices=("paper", "live"), default="paper", help="Environment of the Alpaca key; used for the calendar and asset list")
    alpaca.add_argument("--feed", choices=("sip", "iex"), default="sip")
    alpaca.add_argument("--adjustment", choices=("raw", "split", "dividend", "spin-off", "all"), default="raw")
    alpaca.add_argument("--studio-profile-id", help="UUID of a saved Studio Alpaca profile in the OS vault; default is the runtime secret file")
    alpaca.add_argument("--symbols", nargs="+", help="Explicit symbols; default is each session's stored symbols, else Alpaca's current listings")
    alpaca.add_argument("--oldest-first", action="store_true", help="Load the oldest pending session first; default is newest first")
    alpaca.add_argument("--max-sessions", type=int, help="Stop after this many sessions")
    alpaca.add_argument("--request-interval-seconds", type=float, default=0.1, help="Pause between requests. A request takes about 0.2 seconds and the free plan allows 200 a minute")
    alpaca.add_argument("--skip-if-unconfigured", action="store_true", help="Exit successfully when no Alpaca credentials are configured")

    for command in (files, alpaca):
        command.add_argument("--force", action="store_true", help="Load units again even if the load log has them")
        command.add_argument("--write", action="store_true", help="Insert into the selected ClickHouse database; default only reports what is pending")

    calendar = commands.add_parser(
        "calendar", parents=[create_shared_parser()],
        help="Load Alpaca's market calendar (session open and close, early closes included) without bars",
    )
    calendar.add_argument("--start-date", required=True, help="Inclusive first date (YYYY-MM-DD); Alpaca's calendar starts in 1970")
    calendar.add_argument("--end-date", required=True, help="Inclusive final date (YYYY-MM-DD)")
    calendar.add_argument("--environment", choices=("paper", "live"), default="paper", help="Environment of the Alpaca key")
    calendar.add_argument("--studio-profile-id", help="UUID of a saved Studio Alpaca profile in the OS vault; default is the runtime secret file")
    calendar.add_argument("--write", action="store_true", help="Insert into the selected ClickHouse database; default only reports what Alpaca returns")
    return parser


def _alpaca_credentials(args: argparse.Namespace) -> Optional[dict[str, str]]:
    if args.studio_profile_id:
        return get_studio_alpaca_credentials(args.studio_profile_id)
    return get_runtime_alpaca_credentials()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    process_shared_args(args)
    try:
        if args.command == "marketparquet":
            root_value = args.root or os.environ.get(MARKETPARQUET_ROOT_ENV, "")
            if not root_value:
                parser.error(f"pass --root or set {MARKETPARQUET_ROOT_ENV}")
            root = Path(root_value).expanduser()
            if not root.is_dir():
                parser.error(f"MarketParquet folder not found: {root}")
            client = get_client()
            try:
                result = load_marketparquet(
                    client, root, adjusted_as_of=date.fromisoformat(args.adjusted_as_of),
                    start_date=date.fromisoformat(args.start_date) if args.start_date else None,
                    end_date=date.fromisoformat(args.end_date) if args.end_date else None,
                    write=args.write, force=args.force,
                )
            finally:
                client.close()
        elif args.command == "calendar":
            credentials = _alpaca_credentials(args)
            if not credentials:
                raise CredentialStoreError("No Alpaca credentials are configured for this runtime")
            start_date, end_date = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
            if start_date > end_date:
                parser.error("--start-date must be on or before --end-date")
            client = get_client() if args.write else None
            try:
                result = load_calendar(
                    client, credentials=credentials, environment=args.environment,
                    start_date=start_date, end_date=end_date, write=args.write,
                )
            finally:
                if client is not None:
                    client.close()
        else:
            credentials = _alpaca_credentials(args)
            if not credentials:
                if args.skip_if_unconfigured:
                    print("Alpaca credentials are not configured; skipping.")
                    return 0
                raise CredentialStoreError("No Alpaca credentials are configured for this runtime")
            today = datetime.now(NY).date()
            if args.recent_days is not None:
                if args.recent_days <= 0:
                    parser.error("--recent-days must be positive")
                start_date, end_date = today - timedelta(days=args.recent_days), today
            else:
                if not args.end_date:
                    parser.error("pass --end-date with --start-date")
                start_date, end_date = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
                if start_date > end_date:
                    parser.error("--start-date must be on or before --end-date")
            client = get_client()
            try:
                result = load_alpaca(
                    client, credentials=credentials, environment=args.environment,
                    start_date=start_date, end_date=min(end_date, today), feed=args.feed, adjustment=args.adjustment,
                    symbols=args.symbols, newest_first=not args.oldest_first, max_sessions=args.max_sessions,
                    write=args.write, force=args.force, request_interval_seconds=args.request_interval_seconds,
                )
            finally:
                client.close()
    except (ValueError, CredentialStoreError, AlpacaImportError) as exc:
        parser.exit(2, f"error: {exc}\n")
    mode = "inserted" if args.write else "dry-run"
    print(f"command={args.command} mode={mode} database_write={'yes' if args.write else 'no'} {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
