"""Direct sharadar.com REST client (not Nasdaq Data Link).

Canon: https://sharadar.com/llms.txt — base ``https://api.sharadar.com/v1.0``,
legacy table codes (SEP/SFP/SF1) still work on ``GET /data/{table}``.
"""

from __future__ import annotations

import io
import logging
import re
import time
import zipfile
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypeVar

import pandas as pd
import requests

from sigmarail.config import SharadarConfig, get_sharadar_config, normalize_sharadar_base_url

logger = logging.getLogger(__name__)

DEFAULT_PAGE_LIMIT = 10_000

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


def _json_object(response: requests.Response) -> Dict[str, Any]:
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("JSON body is not an object")
    return payload


def download_table_with_pagination(
    code: str,
    output_path: Path,
    api_key: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    base_url: Optional[str] = None,
    page_limit: int = DEFAULT_PAGE_LIMIT,
) -> int:
    """
    Download a Sharadar table via REST JSON + skip/limit pagination, or bulk zip.

    When ``params`` contains ``years`` (5|10|full), follow the 302 zip redirect
    instead of paging (llms.txt: do not page a full table with limit/skip).

    A failed download removes any file already at ``output_path`` (#562), so a CSV from an
    earlier run is not loaded or spliced as if it were this run's download.
    """
    try:
        return _download_table(code, output_path, api_key, params, base_url=base_url, page_limit=page_limit)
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
    query["api_key"] = api_key
    query["format"] = query.get("format") or "json"
    query["limit"] = int(query.get("limit") or page_limit)

    all_frames: List[pd.DataFrame] = []
    skip = int(query.pop("skip", 0) or 0)
    page_num = 1

    while True:
        page_params = dict(query)
        page_params["skip"] = skip
        logger.info("Fetching page %s for %s (skip=%s)...", page_num, table, skip)
        payload = _get(url, page_params, timeout=120, what=_describe(table, page_params),
                       parse=_json_object)
        rows = payload.get("data") or []
        if not rows:
            logger.info("No more data for %s. Download complete.", table)
            break
        all_frames.append(pd.DataFrame(rows))
        if len(rows) < int(page_params["limit"]):
            logger.info("Last page reached for %s.", table)
            break
        skip += len(rows)
        page_num += 1
        time.sleep(0.05)

    if not all_frames:
        logger.warning("No data was downloaded for %s with the given parameters.", table)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame().to_csv(output_path, index=False)
        return 0

    df = pd.concat(all_frames, ignore_index=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    logger.info("Successfully downloaded %s rows and saved to %s", len(df), output_path)
    return len(df)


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
            with zf.open(names[0]) as fh:
                df = pd.read_csv(fh)
    else:
        text = response.text
        if text.lstrip().startswith("{"):
            raise RuntimeError(
                f"Bulk years={years} did not return a zip (got JSON). "
                "Check subscription history entitlement."
            )
        df = pd.read_csv(io.StringIO(text))

    df.to_csv(output_path, index=False)
    logger.info("Bulk download saved %s rows to %s", len(df), output_path)
    return len(df)


def resolve_sharadar_auth(cfg: Optional[SharadarConfig] = None) -> SharadarConfig:
    return cfg or get_sharadar_config()
