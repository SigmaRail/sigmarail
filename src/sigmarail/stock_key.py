"""Tables whose rows are keyed by ``permaticker``, the vendor's number for a security (#1682).

A ``permaticker`` stays when the ticker changes, so a renamed stock's rows are replaced under the key
they had. ``ticker`` is an ordinary column in such a table and holds the current ticker on every row.

``admitted_tickers`` alone gives a ticker its ``permaticker``, one to one. ``ticker_identity`` does not:
a name there can have had several securities. Work is still planned by ticker, so the conditions here
turn tickers into securities, and rows are always found, replaced and deleted by security.
"""

from __future__ import annotations

from typing import Any, List, Mapping, Optional, Sequence

from .fingerprints import quote_identifier

STOCK_KEY = "permaticker"
#: How many repeated rows a refusal names.
NAMED = 5

_ADMITTED = f"{STOCK_KEY} IN (SELECT {STOCK_KEY} FROM admitted_tickers)"
#: A row under a ticker its security had before. The security is still admitted, under another one.
OLD_TICKER = (f"ticker != '' AND {_ADMITTED} "
              f"AND (toString(ticker), {STOCK_KEY}) NOT IN (SELECT toString(ticker), {STOCK_KEY} FROM admitted_tickers)")

#: The admitted rows that share a ticker or a permaticker, or have none.
_SUSPECTS = f"""(
                SELECT toString(ticker) AS ticker, {STOCK_KEY} FROM (
                    SELECT ticker, {STOCK_KEY}, count() OVER (PARTITION BY {STOCK_KEY}) AS tickers,
                           count() OVER (PARTITION BY ticker) AS numbers
                    FROM admitted_tickers)
                WHERE tickers > 1 OR numbers > 1 OR {STOCK_KEY} = '')"""


class RepeatedRowError(RuntimeError):
    """Two source rows would have one key; the text names them."""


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
    """Raise if ``daily_metrics`` would give ``table`` a ``(permaticker, date)`` or ``(ticker, date)`` twice.

    One of the rows would overwrite the other. A ticker without a ``permaticker`` is refused too. Two
    tickers of one security with no date in common don't repeat a row. Nothing is read for a table
    with another key.
    """
    if STOCK_KEY not in key:
        return
    rows: List[Any] = client.query(
        f"""
        SELECT ticker, {STOCK_KEY}, count(), min(date), max(date)
        FROM (
            SELECT dm.ticker AS ticker, dm.date AS date, t.{STOCK_KEY} AS {STOCK_KEY},
                   count() OVER (PARTITION BY {STOCK_KEY}, date) AS of_key,
                   count() OVER (PARTITION BY ticker, date) AS of_ticker
            FROM (
                SELECT DISTINCT toString(ticker) AS ticker, date FROM daily_metrics
                WHERE ticker IN (SELECT ticker FROM {_SUSPECTS})
            ) AS dm
            INNER JOIN {_SUSPECTS} AS t ON t.ticker = dm.ticker
        )
        WHERE of_key > 1 OR of_ticker > 1 OR {STOCK_KEY} = ''
        GROUP BY ticker, {STOCK_KEY} ORDER BY {STOCK_KEY}, ticker""",
        settings=dict(settings or {}),
    ).result_rows
    if not rows:
        return
    said = [f"{ticker} ({STOCK_KEY} {number or 'missing'}): {days:,} dates from {first} to {last}"
            for ticker, number, days, first, last in rows[:NAMED]]
    more = f"; and {len(rows) - NAMED} more" if len(rows) > NAMED else ""
    raise RepeatedRowError(
        f"{table} holds one row for each {STOCK_KEY} and date, and nothing was written, because these "
        f"stocks have no {STOCK_KEY} or have the same rows twice: {'; '.join(said)}{more}")

