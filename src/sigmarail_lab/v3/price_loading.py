"""Load a backtest's daily prices in a few queries, before LEAN asks for each ticker's alone (#1669).

LEAN's ClickHouse data provider answers a ticker it hasn't loaded with queries for that ticker, so
a run that subscribes thousands waits on thousands. Its ``PreHydrate`` loads many tickers with the
same queries and keeps the same bars and factor files. A ticker with no bars is not kept, and LEAN
asks for it again by itself.

A query for prices that fails twice stops the run. LEAN would go on without them, and a stock just
ordered would keep its last price for good.

What the provider keeps, it keeps to the end, and a failed query for the splits and dividends leaves
it with bars that have none. It offers no way to let prices go or to learn of the failure, so both
are done on its private fields, and a field that is not there stops the run.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from datetime import date

#: Tickers a query: the provider holds a query's whole answer in memory while it builds the files.
TICKERS_PER_QUERY = 250
#: The wait before a failed query is sent a second time. LEAN has already waited out a busy server.
RETRY_SECONDS = 5.0


class PricesNotLoaded(RuntimeError):
    """LEAN could not read the prices of stocks the run is about to follow."""


def preload_prices(provider, tickers: Iterable[str], log: Callable[[str], None]) -> int:
    """Have ``provider`` load ``tickers`` and return how many had prices.

    A query that fails is logged and sent once more; a second failure stops the run.
    """
    if provider is None:
        return 0
    names, loaded = sorted(set(tickers)), 0
    for start in range(0, len(names), TICKERS_PER_QUERY):
        for last_try in (False, True):
            try:
                loaded += provider.PreHydrate(names[start:start + TICKERS_PER_QUERY])
                break
            except Exception as error:  # noqa: BLE001 - a .NET exception of any type
                log(f"SigmaRail v3: a query for prices failed after {loaded} tickers: {error}")
                if last_try:
                    raise PricesNotLoaded("ClickHouseDataProvider could not read the prices, so this "
                                          "backtest was stopped. Start it again.") from None
                time.sleep(RETRY_SECONDS)
    return loaded


class ActionsNotLoaded(RuntimeError):
    """LEAN has prices without their splits and dividends, so the run's results would be wrong."""


def _private(provider, name: str):
    from System.Reflection import BindingFlags

    field = provider.GetType().GetField(
        name, BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static)
    if field is None:
        raise RuntimeError(f"this engine's ClickHouse data provider has no {name}")
    return field.GetValue(provider)


def evict_prices(provider, tickers: Iterable[str]) -> None:
    """Let go of the bars and factor files ``provider`` holds for ``tickers``."""
    tickers = list(tickers)
    if provider is None or not tickers:
        return
    from System.Collections import IDictionary

    for name, key in (("_zipBytesCache", "equity/usa/daily/{}.zip"),
                      ("_factorFileCache", "equity/usa/factor_files/{}.csv")):
        cache = IDictionary(_private(provider, name))
        for ticker in tickers:
            cache.Remove(key.format(ticker.lower()))


def check_actions_loaded(provider) -> None:
    """Stop the run if a query for splits and dividends has failed: LEAN logs it and goes on."""
    if provider is not None and int(_private(provider, "_actionsUnavailableLogged")):
        raise ActionsNotLoaded("ClickHouseDataProvider could not read the splits and dividends, so this "
                               "backtest was stopped. Start it again.")


def lean_provider():
    """LEAN's ClickHouse data provider, or None when this engine runs without it."""
    from clr import AddReference

    AddReference("QuantConnect.Lean.Engine")
    from QuantConnect.Lean.Engine.DataFeeds import ClickHouseDataProvider

    return ClickHouseDataProvider.Current


def lean_listing_dates() -> Callable[[str], tuple[date, date] | None]:
    """The first and last dates LEAN reads a ticker's prices for, from its map files (one ticker, two
    dates); None for a ticker without a map file, which LEAN reads for every date."""
    from QuantConnect.Data.Auxiliary import AuxiliaryDataKey
    from QuantConnect.Interfaces import IMapFileProvider
    from QuantConnect.Util import Composer

    files = Composer.Instance.GetPart[IMapFileProvider]().Get(AuxiliaryDataKey.EquityUsa)

    def dates(ticker: str) -> tuple[date, date] | None:
        file = files.GetByPermtick(ticker)
        if file is None:
            return None
        first, last = file.FirstDate, file.DelistingDate
        return date(first.year, first.month, first.day), date(last.year, last.month, last.day)

    return dates


__all__ = ["TICKERS_PER_QUERY", "ActionsNotLoaded", "PricesNotLoaded", "check_actions_loaded",
           "evict_prices", "lean_listing_dates", "lean_provider", "preload_prices"]
