"""One stock's facts, filed periods and price bars, served by ``sigmarailStockSummary`` (ADR 0069).

The one service function behind the GraphQL field, so Studio and SigmaRail MCP get the same answer
(ADR 0029). The reading is SigmaRail core's ``sigmarail.stock_summary``, called once per request on
one client whose every query carries a memory, thread and time limit. An account that may not set
them is refused rather than served without. No database error is served: the cause is logged and the
caller gets an agreed message. Read-only.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import closing
from datetime import date
import logging
from typing import Any

from clickhouse_connect.driver.exceptions import ProgrammingError
from rest_framework.exceptions import ValidationError

from .core_data import _clickhouse_client

logger = logging.getLogger(__name__)

MAX_MEMORY_BYTES = 500_000_000
MAX_THREADS = 2
TIME_LIMIT_SECONDS = 10

LOOKUP_FAILED = (
    "Couldn't look up the sessions for this stock, so nothing was loaded. "
    "This doesn't mean the stock has no data. Try again."
)
NOT_SET_UP = (
    "Stock data can't be read because this server isn't set up for it. This doesn't mean the stock has no data. "
    "Trying again won't help: tell the person who runs the server."
)


class StockSummaryUnavailable(Exception):
    """Nothing could be read. Its message is served; its cause is only logged."""


def checked_ticker(ticker: str) -> str:
    """The ticker as the tables store it, or a refusal."""
    normalized = ticker.strip().upper()
    if not normalized or len(normalized) > 24:
        raise ValidationError("ticker must contain 1 to 24 characters.")
    if any(not (char.isalnum() or char in ".-_") for char in normalized):
        raise ValidationError("ticker contains unsupported characters.")
    return normalized


def checked_as_of_date(as_of_date: str | None) -> date | None:
    """The date asked for, ``None`` when it is left out or empty, or a refusal."""
    if not as_of_date:
        return None
    try:
        return date.fromisoformat(str(as_of_date))
    except ValueError as exc:
        raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc


def _open_client():
    try:
        return _clickhouse_client(
            time_limit=TIME_LIMIT_SECONDS,
            max_memory=MAX_MEMORY_BYTES,
            max_threads=MAX_THREADS,
            autogenerate_session_id=False,
        )
    except ProgrammingError as exc:
        # The driver's text names the setting.
        logger.error("Stock summary refused: the ClickHouse account may not set a query limit: %s", exc)
        raise StockSummaryUnavailable(NOT_SET_UP) from exc
    except RuntimeError as exc:
        logger.error("Stock summary refused: ClickHouse isn't configured: %s", exc)
        raise StockSummaryUnavailable(NOT_SET_UP) from exc
    except Exception as exc:
        logger.exception("Stock summary couldn't connect to ClickHouse")
        raise StockSummaryUnavailable(LOOKUP_FAILED) from exc


def stock_summary(
    ticker: str, as_of_date: str | None = None, *, parts: Iterable[str], sessions: int | None = None
) -> dict[str, Any]:
    """The reader's answer for the ``parts`` asked for (see ``sigmarail.stock_summary``).

    ``errors`` holds the exception of each part whose read failed, already logged; serve the part's
    own message, never the exception. ``sessions`` of ``None`` is the whole history.
    """
    from sigmarail import stock_summary as reader

    ticker = checked_ticker(ticker)
    day = checked_as_of_date(as_of_date)
    if sessions is not None and sessions < 1:
        raise ValidationError("sessions must be 1 or more.")

    with closing(_open_client()) as client:
        try:
            answer = reader.stock_summary(ticker, day, parts=parts, sessions=sessions, client=client)
        except Exception as exc:
            logger.exception("Stock summary date lookup failed for %s", ticker)
            raise StockSummaryUnavailable(LOOKUP_FAILED) from exc
    for part, error in answer["errors"].items():
        logger.error("Stock summary read failed for %s: %s", ticker, part, exc_info=error)
    return answer
