"""Load a backtest's daily prices in a few queries, before LEAN asks for each ticker's alone (#1669).

LEAN's ClickHouse data provider answers a ticker it hasn't loaded with queries for that ticker, so
a run that subscribes thousands waits on thousands. Its ``PreHydrate`` loads many tickers with the
same queries and keeps the same bars and factor files. A ticker with no bars is not kept, and LEAN
asks for it again by itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

#: Tickers a query: the provider holds a query's whole answer in memory while it builds the files.
TICKERS_PER_QUERY = 250


def preload_prices(provider, tickers: Iterable[str], log: Callable[[str], None]) -> int:
    """Have ``provider`` load ``tickers`` and return how many had prices.

    A query that fails is logged and ends the loading: LEAN then asks for the rest one by one.
    """
    if provider is None:
        return 0
    names, loaded = sorted(set(tickers)), 0
    for start in range(0, len(names), TICKERS_PER_QUERY):
        try:
            loaded += provider.PreHydrate(names[start:start + TICKERS_PER_QUERY])
        except Exception as error:  # noqa: BLE001 - a .NET exception of any type
            log(f"SigmaRail v3: loading prices together stopped after {loaded} tickers: {error}")
            break
    return loaded


def lean_provider():
    """LEAN's ClickHouse data provider, or None when this engine runs without it."""
    from clr import AddReference

    AddReference("QuantConnect.Lean.Engine")
    from QuantConnect.Lean.Engine.DataFeeds import ClickHouseDataProvider

    return ClickHouseDataProvider.Current


__all__ = ["TICKERS_PER_QUERY", "lean_provider", "preload_prices"]
