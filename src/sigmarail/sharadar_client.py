"""Direct sharadar.com REST client (not Nasdaq Data Link).

Canon: https://sharadar.com/llms.txt — base ``https://api.sharadar.com/v1.0``,
legacy table codes (SEP/SFP/SF1) still work on ``GET /data/{table}``.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import shutil
import time
import zipfile
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, TypeVar

import pandas as pd
import requests

from sigmarail.config import SharadarConfig, get_sharadar_config, normalize_sharadar_base_url


def read_vendor_csv(source: Any, **kwargs: Any) -> pd.DataFrame:
    """Read a vendor CSV keeping every cell's text: only an empty cell is missing.

    pandas reads ``NA``, ``NULL``, ``None``, ``nan`` and similar as missing by default, which
    turns real symbols such as ``NA`` (Nano Labs) into an empty ticker when the frame is written
    back out. Every reader of a vendor CSV uses this instead of ``pd.read_csv``; nothing read this
    way is written back to a vendor file (``write_vendor_csv`` writes the served text).
    """
    return pd.read_csv(source, keep_default_na=False, na_values=[""], **kwargs)

logger = logging.getLogger(__name__)

DEFAULT_PAGE_LIMIT = 10_000

#: A download never pages with ``skip`` (#915): the table API returns the rows of one date in no
#: fixed order, so consecutive skip pages repeat some rows and drop as many, and deep skips are
#: refused (HTTP 400). Each request must come back in one page; an answer of a full page is
#: thrown away and the request split into smaller pieces. This caps the requests one download
#: may make, so a vendor-wide restatement fails loudly (load it with ``--years``) instead of
#: running for hours.
MAX_REQUESTS_PER_DOWNLOAD = 2_000
#: The lower bound of a trade-date split the request did not bound itself. No Sharadar table
#: starts earlier, and an explicit bound keeps the vendor's one-year default ``from`` away.
SPLIT_DATE_FLOOR = date(1900, 1, 1)
#: Each table's trade-date column, for splitting a full piece by trade date. TICKERS has none,
#: so it goes straight to the ticker-range split. SF3, SF3A and SF3B name their quarter-end
#: ``date`` (probed 2026-12-11, #926).
TRADE_DATE_FIELD = {table: "date" for table in (
    "SEP", "SFP", "DAILY", "METRICS", "SF1", "SF2", "EVENTS", "ACTIONS", "SP500",
    "SF3", "SF3A", "SF3B")}
#: Each table's first stored trade date (production, 2026-12-11). A trade-date split picks its
#: split points from here instead of ``SPLIT_DATE_FLOOR`` (#926). It only places the cut: the
#: oldest piece still reaches down to the floor, so a row older than this is still fetched.
TABLE_FIRST_DATE = {
    "SEP": date(1997, 12, 31), "SFP": date(1997, 12, 31), "DAILY": date(1998, 12, 1),
    "METRICS": date(1997, 12, 31), "SF1": date(1990, 6, 6), "SF2": date(2008, 1, 2),
    "EVENTS": date(1993, 11, 8), "ACTIONS": date(1997, 12, 31), "SP500": date(1970, 4, 23),
    "SF3": date(2013, 6, 30), "SF3A": date(2013, 6, 30), "SF3B": date(2013, 6, 30),
}
#: The vendor's update stamp. Rows stamped on a day are mostly that day's trades and the few
#: days before it, so a stamped piece's first trade-date cut is this many days before the
#: stamp: the recent piece holds the busy days, the older one the few restatements (#926).
STAMP_FIELD = "lastupdated"
RECENT_TRADE_DAYS = 7
#: Tables with no ``ticker`` column. The API ignores a filter on a column it does not have
#: (probed 2026-12-11: ``ticker.lt`` on SF3B returns every row), so a ticker-range split of
#: one of these would only repeat the same full page; a full piece of one fails at once.
NO_TICKER_COLUMN = frozenset({"SF3B"})
#: Tables whose rows are one per investor and ticker. A piece the ticker split can't narrow,
#: such as one ticker whose holders fill a page, splits by ``investorid`` range: the API
#: filters ``investorid.gte``/``.lt`` (probed 2026-12-11; ``investorname`` it ignores).
INVESTOR_FIELD = {"SF3": "investorid"}
#: The characters the API compares text by, in its order: it skips any other character and
#: ignores case (probed 2026-12-11: ``ticker.lt=F-PB`` keeps FCX, ``ticker.gte=fcx`` keeps FCX).
VENDOR_SORT_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
#: The longest investorid split point: a range that still fills a page at this length fails.
MAX_TEXT_SPLIT_LENGTH = 12

#: Where the stored ticker list comes from, for ticker-range split points (#921).
TickerSource = Callable[[], Sequence[str]]

#: Transient vendor failures retried with bounded backoff (#542): server errors, rate limiting,
#: and connection or read failures. Any other status (a 4xx such as a bad key) fails at once.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RETRY_ATTEMPTS = 5
RETRY_BASE_SECONDS = 2.0
RETRY_MAX_SLEEP_SECONDS = 30.0
RETRY_BUDGET_SECONDS = 300.0
#: A 429's ``Retry-After`` is honoured up to this many seconds (#562), within the budget.
RETRY_AFTER_MAX_SECONDS = 120.0

_T = TypeVar("_T")

_API_KEY_IN_TEXT = re.compile(r"(api_key=)[^&\s\"']+")


def read_served_text(path: Path) -> str:
    """A downloaded vendor CSV's text exactly as it was written, line endings included."""
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _count_csv_rows(text: str) -> int:
    return sum(1 for record in csv.reader(io.StringIO(text, newline="")) if record)


def write_vendor_csv(output_path: Path, texts: Iterable[str]) -> int:
    """Write served vendor CSV texts as one file and return its row count.

    Every value is written as the vendor sent it: the first text's header, then each text's rows
    unchanged. Nothing is parsed and written back, so a value such as ``NA`` or ``N/A`` is stored
    as served. A text whose header differs from the first's fails the download.
    """
    header: Optional[str] = None
    rows = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as out:
        for text in texts:
            head, newline, body = text.partition("\n")
            if not head.strip():
                continue
            if header is None:
                header = head.rstrip("\r")
                out.write(head + (newline or "\n"))
            elif head.rstrip("\r") != header:
                raise SharadarDownloadError(
                    f"Sharadar download {output_path.name}: parts have different columns "
                    f"({header!r} and {head.rstrip(chr(13))!r})")
            if body.strip():
                if not body.endswith("\n"):
                    body += "\n"
                out.write(body)
                rows += _count_csv_rows(body)
    return rows


class _RedactApiKey(logging.Filter):
    """Masks ``api_key=...`` in a record: urllib3 logs each request URL, key included, at DEBUG
    (#562), and ``--log-level DEBUG`` sets the root logger, which it inherits, to DEBUG."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a malformed record is left to logging's own handling
            return True
        redacted = _API_KEY_IN_TEXT.sub(r"\1***", message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


_URLLIB3_LOGGER = logging.getLogger("urllib3.connectionpool")
if not any(isinstance(f, _RedactApiKey) for f in _URLLIB3_LOGGER.filters):
    _URLLIB3_LOGGER.addFilter(_RedactApiKey())

# Tests replace these to run without waiting.
_sleep = time.sleep
_clock = time.monotonic


class SharadarDownloadError(RuntimeError):
    """A vendor request that failed for good; the message never contains the API key."""


def _describe(table: str, params: Dict[str, Any]) -> str:
    shown = {k: v for k, v in params.items() if k != "api_key"}
    return f"{table} {shown}"


def _retry_after_seconds(response: Any) -> Optional[float]:
    """A 429's ``Retry-After``, in seconds (a number or an HTTP date), or None."""
    headers = getattr(response, "headers", None) or {}
    value = headers.get("Retry-After") if hasattr(headers, "get") else None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(value))
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    from datetime import datetime, timezone

    if when.tzinfo is None:  # "-0000" parses to a naive time; RFC 9110 dates are UTC
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _get(
    url: str,
    params: Dict[str, Any],
    *,
    timeout: float,
    what: str,
    parse: Optional[Callable[[requests.Response], _T]] = None,
    **kwargs: Any,
) -> Any:
    """``requests.get`` with bounded retries for transient failures.

    Retries a status in ``RETRY_STATUSES``, a connection, read or content-decoding failure, and
    (with ``parse``) a 200 whose body does not parse, sleeping ``RETRY_BASE_SECONDS * 2**n``
    (capped at ``RETRY_MAX_SLEEP_SECONDS``) between attempts. A 429's ``Retry-After`` raises
    that sleep, up to ``RETRY_AFTER_MAX_SECONDS``. At most ``RETRY_ATTEMPTS`` attempts, and no
    sleep that would pass ``RETRY_BUDGET_SECONDS`` since the first. The final failure raises
    ``SharadarDownloadError`` without the API key, which ``requests``' own error text would
    carry in the URL. Returns the response, or ``parse(response)`` when ``parse`` is given.
    """
    started = _clock()
    attempt = 0
    while True:
        attempt += 1
        retry_after: Optional[float] = None
        try:
            response = requests.get(url, params=params, timeout=timeout, **kwargs)
            status = response.status_code
            if status not in RETRY_STATUSES:
                if status >= 400:
                    raise SharadarDownloadError(f"Sharadar request {what} failed: HTTP {status} {response.reason}")
                if parse is None:
                    return response
                try:
                    return parse(response)
                except ValueError as exc:  # requests' JSONDecodeError is a ValueError
                    failure = f"HTTP {status} with an unreadable body ({type(exc).__name__})"
            else:
                failure = f"HTTP {status} {response.reason}"
                if status == 429:
                    retry_after = _retry_after_seconds(response)
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError,
                requests.exceptions.ContentDecodingError) as exc:
            failure = type(exc).__name__
        delay = min(RETRY_MAX_SLEEP_SECONDS, RETRY_BASE_SECONDS * 2 ** (attempt - 1))
        if retry_after is not None:
            delay = max(delay, min(retry_after, RETRY_AFTER_MAX_SECONDS))
        if attempt >= RETRY_ATTEMPTS or _clock() - started + delay > RETRY_BUDGET_SECONDS:
            logger.error("Sharadar request %s failed after %s attempt(s): %s", what, attempt, failure)
            raise SharadarDownloadError(
                f"Sharadar request {what} failed after {attempt} attempt(s): {failure}")
        logger.warning("Sharadar request %s: %s (attempt %s of %s); retrying in %.0fs",
                       what, failure, attempt, RETRY_ATTEMPTS, delay)
        _sleep(delay)


# Query filter values for dual TICKERS download (stocks + funds).
TICKERS_QUERY_TABLE = {
    "SEP": "stocks",
    "SFP": "funds",
}


def api_table_name(code: str) -> str:
    """Map internal loader codes to Sharadar /data/{table} path segments."""
    raw = (code or "").strip()
    if raw.upper().startswith("SHARADAR/"):
        raw = raw.split("/", 1)[1]
    return raw.upper()


def _page_rows(response: requests.Response) -> List[Dict[str, Any]]:
    """The page's rows, every value the text the vendor served.

    The vendor's CSV leaves a value with a comma in it unquoted (``ENEL FINANCE AMERICA, LLC``),
    so pages are read as JSON. Numbers are kept as their served text, not made floats, and a
    string such as ``NA`` stays that string; only a null has no text.
    """
    payload = json.loads(response.content.decode("utf-8"), parse_float=str, parse_int=str)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("JSON body is not an object with a data list")
    rows = payload["data"]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("JSON data holds a value that is not a row")
    return rows


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        raise ValueError(f"JSON cell is not a value: {value!r}")
    return value


def _rows_csv_text(rows: List[Dict[str, Any]], what: str) -> str:
    """The page as CSV text: the first row's columns as the header, each value as served,
    quoted where CSV needs it. A row with other columns fails the download."""
    columns = list(rows[0])
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        if list(row) != columns:
            raise SharadarDownloadError(f"Sharadar request {what}: rows have different columns "
                                        f"({columns!r} and {list(row)!r})")
        writer.writerow([_cell(row[c]) for c in columns])
    return out.getvalue()


def _today() -> date:
    return date.today()


_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(value: Any) -> date:
    """A ``YYYY-MM-DD`` (or ISO timestamp) bound as a date; ValueError for any other text.

    Python reads eight bare digits as a date too, so an investorid bound such as 20260615
    would be halved as one, leaving out the ids between the two halves' days (#1037).
    """
    text = str(value)
    if not _ISO_DAY.match(text):
        raise ValueError(f"not a date: {text!r}")
    return date.fromisoformat(text[:10])


def _range_fields(params: Dict[str, Any]) -> List[str]:
    """Fields filtered by ``.gte``/``.lte`` only, in the order the request names them."""
    fields: List[str] = []
    for key in params:
        field, _, op = key.rpartition(".")
        if op in ("gte", "lte") and field and field not in fields:
            fields.append(field)
    other_ops = {key.rpartition(".")[0] for key in params if key.rpartition(".")[2] in ("gt", "lt")}
    text_fields = {"ticker", *INVESTOR_FIELD.values()}
    return [f for f in fields if f not in other_ops and f not in params and f not in text_fields]


def _with_range(params: Dict[str, Any], field: str, lo: Optional[date], hi: Optional[date]) -> Dict[str, Any]:
    piece = {k: v for k, v in params.items() if k not in (f"{field}.gte", f"{field}.lte")}
    if lo is not None:
        piece[f"{field}.gte"] = lo.isoformat()
    if hi is not None:
        piece[f"{field}.lte"] = hi.isoformat()
    return piece


def _halve_range(params: Dict[str, Any], field: str,
                 first_date: Optional[date] = None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Two disjoint pieces covering ``field``'s date range, or None for a single day.

    An open side stays open, so a vendor clock ahead of this host's that stamps tomorrow loses
    nothing; the split point is taken between the bound given, or the floor, and today. Given
    the table's ``first_date``, a range reaching below it is cut between that date and the top
    instead (#926): the lower piece keeps its own bound, so nothing older is lost, and the cuts
    fall where the rows are rather than across the empty decades since 1900.
    """
    try:
        lo = _day(params[f"{field}.gte"]) if f"{field}.gte" in params else None
        hi = _day(params[f"{field}.lte"]) if f"{field}.lte" in params else None
    except ValueError:  # not a date range
        return None
    first = lo if lo is not None else SPLIT_DATE_FLOOR
    if hi is not None:
        last = hi
    else:  # split at today; today itself may still split from the open days after it
        today = _today()
        last = today if first < today else today + timedelta(days=1)
    if first >= last:
        return None
    start = first_date if first_date is not None and first < first_date < last else first
    mid = start + timedelta(days=(last - start).days // 2)
    return _with_range(params, field, lo, mid), _with_range(params, field, mid + timedelta(days=1), hi)


def _stamped_cut(params: Dict[str, Any], first_date: Optional[date]) -> Optional[date]:
    """The first trade-date cut of a piece stamped from day ``L``: ``L - RECENT_TRADE_DAYS``.

    None when the piece has no stamp lower bound, or the cut would fall at or before the
    table's first date (or the floor), where it would split nothing off.
    """
    try:
        stamped = _day(params[f"{STAMP_FIELD}.gte"]) if f"{STAMP_FIELD}.gte" in params else None
    except ValueError:
        return None
    if stamped is None:
        return None
    cut = stamped - timedelta(days=RECENT_TRADE_DAYS)
    return cut if cut > (first_date or SPLIT_DATE_FLOOR) else None


def _vendor_key(value: Any) -> str:
    """``value`` as the table API compares text: its letters and digits, upper-cased."""
    return "".join(c for c in str(value).upper() if c in VENDOR_SORT_CHARS)


def _split_ticker_range(params: Dict[str, Any], tickers: Sequence[str]) -> Optional[List[Dict[str, Any]]]:
    """Two ticker ranges, ``[lo, s)`` and ``[s, hi)``, split at a stored ticker ``s``.

    The ranges cover every ticker between their bounds, listed or not, so a symbol the stored
    list does not know yet (a new listing) is still fetched; the list only picks split points.
    Points are chosen in the API's order (``_vendor_key``), where ``F-PB`` sorts as ``FPB``:
    by character code no ticker lies inside ``[F, F-PB)``, but FA... to FP... do.
    """
    lo, hi = params.get("ticker.gte"), params.get("ticker.lt")
    lo_key = _vendor_key(lo) if lo is not None else None
    hi_key = _vendor_key(hi) if hi is not None else None
    inside = sorted({_vendor_key(t): t for t in tickers
                     if _vendor_key(t) and (lo_key is None or _vendor_key(t) > lo_key)
                     and (hi_key is None or _vendor_key(t) < hi_key)}.items())
    if not inside:
        return None
    point = inside[len(inside) // 2][1]
    return [{**params, "ticker.lt": point}, {**params, "ticker.gte": point}]


def _text_between(lo: str, hi: Optional[str]) -> Optional[str]:
    """A string the API sorts strictly between ``lo`` and ``hi`` (None: above every string).

    Both are read as base-36 fractions over ``VENDOR_SORT_CHARS`` and the midpoint taken at the
    longer one's width, or a character longer when they are adjacent at it; None when none fits
    in ``MAX_TEXT_SPLIT_LENGTH`` characters.
    """
    base = len(VENDOR_SORT_CHARS)
    lo, hi = _vendor_key(lo), (_vendor_key(hi) if hi is not None else None)

    def number(text: str, width: int) -> int:
        n = 0
        for c in text.ljust(width, VENDOR_SORT_CHARS[0]):
            n = n * base + VENDOR_SORT_CHARS.index(c)
        return n

    for width in range(max(len(lo), len(hi or ""), 1), MAX_TEXT_SPLIT_LENGTH + 1):
        low = number(lo, width)
        high = number(hi, width) if hi is not None else base ** width
        if high - low < 2:
            continue
        mid, chars = (low + high) // 2, []
        for _ in range(width):
            mid, d = divmod(mid, base)
            chars.append(VENDOR_SORT_CHARS[d])
        point = "".join(reversed(chars)).rstrip(VENDOR_SORT_CHARS[0])
        if point > lo and (hi is None or point < hi):
            return point
    return None


def _split_text_range(params: Dict[str, Any], field: str) -> Optional[List[Dict[str, Any]]]:
    """``[lo, m)`` and ``[m, hi)`` of a text ``field``, split at a point the API sorts between."""
    lo, hi = str(params.get(f"{field}.gte", "")), params.get(f"{field}.lt")
    point = _text_between(lo, None if hi is None else str(hi))
    if point is None:
        return None
    return [{**params, f"{field}.lt": point}, {**params, f"{field}.gte": point}]


def _split(table: str, params: Dict[str, Any],
           tickers: Optional[Callable[[], Sequence[str]]] = None) -> Optional[List[Dict[str, Any]]]:
    """Smaller pieces whose answers together are ``params``' answer, or None if it cannot split.

    In order: halve a date range the request already has (the nightly's ``lastupdated``, or
    ``date``); halve a comma-separated ticker list; split the table's trade date, which the
    request did not filter yet, first at a few days before its stamp and then from the table's
    first date (#926); then, given the stored ticker list, split into ticker ranges, unless the
    table has no ticker column; then, for SF3, split by investorid range.
    """
    trade_date = TRADE_DATE_FIELD.get(table)
    first_date = TABLE_FIRST_DATE.get(table)
    for field in _range_fields(params):
        halves = _halve_range(params, field, first_date if field == trade_date else None)
        if halves is not None:
            return list(halves)
    tickers_named = [t for t in str(params.get("ticker") or "").split(",") if t]
    if len(tickers_named) > 1:
        half = len(tickers_named) // 2
        return [{**params, "ticker": ",".join(tickers_named[:half])},
                {**params, "ticker": ",".join(tickers_named[half:])}]
    if trade_date and not any(k == trade_date or k.startswith(f"{trade_date}.") for k in params):
        cut = _stamped_cut(params, first_date)
        if cut is not None:
            return [_with_range(params, trade_date, SPLIT_DATE_FLOOR, cut - timedelta(days=1)),
                    _with_range(params, trade_date, cut, None)]
        halves = _halve_range(_with_range(params, trade_date, SPLIT_DATE_FLOOR, None), trade_date, first_date)
        if halves is not None:
            return list(halves)
    if tickers is not None and "ticker" not in params and table not in NO_TICKER_COLUMN:
        parts = _split_ticker_range(params, tickers())
        if parts is not None:
            return parts
    if table in INVESTOR_FIELD:
        return _split_text_range(params, INVESTOR_FIELD[table])
    return None


def _download_in_one_page_pieces(url: str, table: str, query: Dict[str, Any],
                                 split_tickers: Optional[TickerSource] = None) -> List[str]:
    """Fetch ``query``'s rows with requests that each come back in one page (#915).

    A full page may be cut short, so it is thrown away and the request split (``_split``); a
    full page that cannot be split, or more than ``MAX_REQUESTS_PER_DOWNLOAD`` requests, fails.
    The pieces are disjoint, so no row is fetched twice. Each piece is returned as CSV text
    holding the values the API served (``_rows_csv_text``).
    """
    limit = int(query["limit"])
    known: List[Sequence[str]] = []

    def stored_tickers() -> Sequence[str]:
        if not known:  # read once per download, and only when a piece needs it
            known.append(list(split_tickers() or []) if split_tickers else [])
        return known[0]

    texts: List[str] = []
    pending = [query]
    made = splits = rows_total = 0
    while pending:
        piece = pending.pop()
        what = _describe(table, piece)
        if made >= MAX_REQUESTS_PER_DOWNLOAD:
            raise SharadarDownloadError(
                f"Sharadar download {_describe(table, query)} needs more than {MAX_REQUESTS_PER_DOWNLOAD} "
                "one-page requests; load this range with --years instead")
        if made:
            time.sleep(0.05)
        made += 1
        rows = _get(url, piece, timeout=120, what=what, parse=_page_rows)
        if len(rows) < limit:
            if rows:
                texts.append(_rows_csv_text(rows, what))
                rows_total += len(rows)
            continue
        parts = _split(table, piece, stored_tickers if split_tickers else None)
        field = INVESTOR_FIELD.get(table)
        if parts is not None and field and f"{field}.lt" in parts[0] and f"{field}.lt" not in piece:
            if any(row.get(field) in (None, "") for row in rows):
                # A range filter keeps no null, so these rows would be in neither piece.
                logger.error("Sharadar request %s has rows with no %s; an %s split would drop them",
                             what, field, field)
                raise SharadarDownloadError(
                    f"Sharadar request {what} fills a page of {limit} rows, and some have no {field}, "
                    f"so a split by {field} would drop them; it is not paged with skip (#915)")
        if parts is None:
            logger.error("Sharadar request %s fills a page of %s rows and cannot be split further", what, limit)
            raise SharadarDownloadError(
                f"Sharadar request {what} fills a page of {limit} rows and cannot be split further; "
                "it is not paged with skip (#915)")
        splits += 1
        logger.debug("Sharadar request %s filled a page of %s rows; split in %s", what, limit, len(parts))
        pending.extend(reversed(parts))
    logger.info("Downloaded %s rows of %s in %s one-page request(s) (%s split(s))",
                rows_total, table, made, splits)
    return texts


def download_table_with_pagination(
    code: str,
    output_path: Path,
    api_key: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    base_url: Optional[str] = None,
    page_limit: int = DEFAULT_PAGE_LIMIT,
    split_tickers: Optional[TickerSource] = None,
) -> int:
    """
    Download a Sharadar table via REST JSON, each request in one page (#915), or bulk zip.

    When ``params`` contains ``years`` (5|10|full), follow the 302 zip redirect
    instead of paging (llms.txt: do not page a full table with limit/skip).

    ``split_tickers`` returns the stored ticker list; it picks the split points when a piece of
    one trade date still fills a page (#921).

    A failed download removes any file already at ``output_path`` (#562), so a CSV from an
    earlier run is not loaded or spliced as if it were this run's download.
    """
    try:
        return _download_table(code, output_path, api_key, params, base_url=base_url, page_limit=page_limit,
                               split_tickers=split_tickers)
    except Exception:
        output_path.unlink(missing_ok=True)
        raise


def _download_table(
    code: str,
    output_path: Path,
    api_key: str,
    params: Optional[Dict[str, Any]],
    *,
    base_url: Optional[str],
    page_limit: int,
    split_tickers: Optional[TickerSource] = None,
) -> int:
    if params is None:
        params = {}
    cfg_base = base_url
    if cfg_base is None:
        cfg_base = get_sharadar_config().base_url
    root = normalize_sharadar_base_url(cfg_base)
    table = api_table_name(code)
    url = f"{root}/data/{table}"

    years = params.get("years")
    if years is not None:
        return _download_bulk_zip(
            url=url,
            output_path=output_path,
            api_key=api_key,
            years=str(years),
            extra_params={k: v for k, v in params.items() if k != "years"},
        )

    query: Dict[str, Any] = dict(params)
    if "skip" in query or "offset" in query:
        raise ValueError(
            f"{table}: skip/offset paging is not allowed; the API's row order is not stable "
            "across pages (#915). Narrow the request instead.")
    query["api_key"] = api_key
    query["format"] = "json"  # the vendor's CSV leaves commas in values unquoted
    query["limit"] = int(query.get("limit") or page_limit)

    texts = _download_in_one_page_pieces(url, table, query, split_tickers)
    rows = write_vendor_csv(output_path, texts)
    if not rows:
        logger.warning("No data was downloaded for %s with the given parameters.", table)
        return 0
    logger.info("Successfully downloaded %s rows and saved to %s", rows, output_path)
    return rows


def _download_bulk_zip(
    *,
    url: str,
    output_path: Path,
    api_key: str,
    years: str,
    extra_params: Dict[str, Any],
) -> int:
    params = dict(extra_params)
    params["api_key"] = api_key
    params["years"] = years
    logger.info("Bulk download %s years=%s ...", url, years)
    response = _get(url, params, timeout=600, what=_describe(url.rsplit("/", 1)[-1], params),
                    allow_redirects=True)
    content_type = (response.headers.get("Content-Type") or "").lower()
    raw = response.content
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if "zip" in content_type or raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise RuntimeError(f"Bulk zip for {url} contained no CSV")
            with zf.open(names[0]) as fh, open(output_path, "wb") as out:
                shutil.copyfileobj(fh, out)  # the served file, byte for byte
    else:
        if raw.lstrip().startswith(b"{"):
            raise RuntimeError(
                f"Bulk years={years} did not return a zip (got JSON). "
                "Check subscription history entitlement."
            )
        output_path.write_bytes(raw)

    with open(output_path, encoding="utf-8", newline="") as fh:
        rows = max(0, sum(1 for record in csv.reader(fh) if record) - 1)
    logger.info("Bulk download saved %s rows to %s", rows, output_path)
    return rows


def resolve_sharadar_auth(cfg: Optional[SharadarConfig] = None) -> SharadarConfig:
    return cfg or get_sharadar_config()
