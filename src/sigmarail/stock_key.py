"""Tables whose rows are keyed by ``permaticker``, the vendor's number for a security (#1682).

A ``permaticker`` stays when the ticker changes, so a renamed stock's rows are replaced under the key
they had. ``ticker`` is an ordinary column in such a table and holds the current ticker on every row.

``admitted_tickers`` alone gives a ticker its ``permaticker``, one to one. ``ticker_identity`` does not:
a name there can have had several securities. Work is still planned by ticker, so the conditions here
turn tickers into securities, and rows are always found, replaced and deleted by security.
"""

from __future__ import annotations

from typing import Any, List, Mapping, Optional, Sequence

from .database import declared_key
from .fingerprints import quote_identifier, table_shape

STOCK_KEY = "permaticker"
#: How many tickers a refusal names.
NAMED = 5

_ADMITTED = f"{STOCK_KEY} IN (SELECT {STOCK_KEY} FROM admitted_tickers)"
#: A row under a ticker its security had before. The security is still admitted, under another one.
OLD_TICKER = (f"ticker != '' AND {_ADMITTED} "
              f"AND (toString(ticker), {STOCK_KEY}) NOT IN (SELECT toString(ticker), {STOCK_KEY} FROM admitted_tickers)")


class RepeatedRowError(RuntimeError):
    """Two source rows could have one key; the text names their tickers."""


class OtherKeyError(RuntimeError):
    """A stored table has another sort key than its schema file."""


def rows_of(table: str, key: Sequence[str], stocks: str, days: str) -> str:
    """The condition for all rows of some stocks on some days in ``table``.

    ``stocks`` limits ``ticker`` and ``days`` limits the date. In a table keyed by ``permaticker`` they
    are the rows of those tickers' securities, whichever ticker a row still has. A ticker that is not
    admitted has no security of its own: its rows count only if no other ticker has their security.
    """
    if STOCK_KEY not in key:
        return f"{stocks} AND {days}"
    return (f"{STOCK_KEY} IN (SELECT {STOCK_KEY} FROM admitted_tickers WHERE {stocks} UNION ALL "
            f"SELECT {STOCK_KEY} FROM {quote_identifier(table)} WHERE {stocks} AND {days} AND NOT {_ADMITTED}) "
            f"AND {days}")


def old_ticker_rows(table: str, days: str = "1") -> str:
    """The condition for the rows still under a former ticker. The securities are looked up first,
    without ``FINAL``: that can only find one too many, and the condition itself still applies."""
    return (f"{STOCK_KEY} IN (SELECT {STOCK_KEY} FROM {quote_identifier(table)} WHERE {OLD_TICKER} AND {days}) "
            f"AND {OLD_TICKER} AND {days}")


def refuse_repeated_rows(client: Any, table: str, key: Sequence[str],
                         settings: Optional[Mapping[str, Any]] = None) -> None:
    """Raise if ``admitted_tickers`` could give ``table`` a ``(permaticker, date)`` or ``(ticker, date)`` twice.

    That is a security with two admitted tickers, a ticker with two securities, or a ticker with none.
    Dates don't matter: a run replaces all rows of the securities it is given, so with only one of two
    tickers in a batch the other's rows would be marked deleted. Nothing is read for a table with
    another key.
    """
    if STOCK_KEY not in key:
        return
    rows: List[Any] = client.query(
        f"""
        SELECT toString(ticker), {STOCK_KEY} FROM (
            SELECT ticker, {STOCK_KEY}, count() OVER (PARTITION BY {STOCK_KEY}) AS tickers,
                   count() OVER (PARTITION BY ticker) AS numbers
            FROM admitted_tickers)
        WHERE tickers > 1 OR numbers > 1 OR {STOCK_KEY} = ''
        ORDER BY {STOCK_KEY}, ticker""",
        settings=dict(settings or {}),
    ).result_rows
    if not rows:
        return
    said = [f"{ticker} ({STOCK_KEY} {number or 'missing'})" for ticker, number in rows[:NAMED]]
    more = f"; and {len(rows) - NAMED} more" if len(rows) > NAMED else ""
    raise RepeatedRowError(
        f"{table} holds one row for each {STOCK_KEY} and date, and nothing was written, because these "
        f"admitted tickers have no {STOCK_KEY} or share one, or have two: {'; '.join(said)}{more}")


def refuse_other_key(client: Any, table: str) -> None:
    """Raise if the stored ``table`` has another sort key than its schema file declares.

    Loading the schema adds a column to an existing table but cannot change its key. Such a table would
    be filled and read by the key it was created with."""
    stored, declared = table_shape(client, table)[0], declared_key(table)
    if stored != declared:
        raise OtherKeyError(
            f"{table} is keyed by ({', '.join(stored)}) and its schema file by ({', '.join(declared)}): "
            "drop the table, load the schema and start a new fill")
