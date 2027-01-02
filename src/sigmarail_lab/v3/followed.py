"""The stocks LEAN simulates in a backtest: those with an order, a position or a fill to count (#1669).

A Universe lists thousands of stocks over a run and orders a few. LEAN needs a stock's prices only to
fill its orders, value its shares and apply its splits and dividends, so a stock is subscribed when
its first order is about to be sent and dropped once it is flat with no order working. A later order
subscribes it again. The prices loaded last are kept for that, up to ``PRICES_KEPT`` stocks. The
rules read every other stock's bar and splits from the run's capture files (ADR 0159), which hold the
same rows.

LEAN is to see what it would have seen had it followed the stock all along:

* the security starts with the bar of the decision's data date, in the share terms LEAN would have
  it in at the decision, so an order is accepted, or fills at that close, as before;
* a stock outside its listing dates has no bar: LEAN reads no prices there, though a file can have some;
* a subscription made before the open starts after that session's bar, as LEAN runs the decision in
  the step of the session's close, whose bars are already gathered. That bar is asked of LEAN's history;
* LEAN repeats a stock's last bar, without volume, in a session it has none; but not before the
  subscription's own first bar, so until then the repeat is made here;
* a split or dividend of the session after the decision is applied, and a stock subscribed again
  counts in the account's value at once (``follow``);
* LEAN's totals of fees, profit and sales forget a security that is added again, so they are given
  to the new one.

This module imports nothing from LEAN.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date
from math import prod
from typing import Any

from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.price_loading import evict_prices

#: Stocks whose prices are kept loaded: about 115 KB each for 20 years, and a query for a stock that
#: was let go costs as much time as loading ten more with it.
PRICES_KEPT = 2000


class FollowedStocks:
    """Which stocks a backtest has subscribed, in ``algorithm._symbols``, and the others' prices."""

    def __init__(self, algorithm: Any, provider: Any, trade_bar: Callable[[Any, Bar, float], Any],
                 day_bars: Callable[[list[Any], date], dict[str, Any]],
                 listing_dates: Callable[[str], tuple[date, date] | None]):
        self._algorithm = algorithm
        self._provider = provider
        self._trade_bar = trade_bar
        #: LEAN's own bars of a session for some symbols, by ticker.
        self._day_bars = day_bars
        self._listing_dates = listing_dates
        self._listings: dict[str, tuple[date, date] | None] = {}
        #: The last decision's bar of each stock that isn't followed.
        self._bars: dict[str, Bar] = {}
        #: Their splits since the last decision, new shares per old.
        self._splits: dict[str, float] = {}
        #: Followed stocks whose subscription has had no bar yet, and the bar LEAN has for them.
        self._waiting: dict[str, Bar] = {}
        #: The stocks whose prices are loaded, the one used longest ago first.
        self._loaded: dict[str, None] = {}
        #: The totals of the securities that were dropped.
        self._totals: dict[str, tuple[Any, ...]] = {}

    # -- what the rules read --------------------------------------------------

    def _listed(self, ticker: str, session: date) -> bool:
        if ticker not in self._listings:
            self._listings[ticker] = self._listing_dates(ticker)
        dates = self._listings[ticker]
        return dates is None or dates[0] <= session <= dates[1]

    def read_splits(self, data_date: date, mode: str) -> None:
        """Take the splits of the stocks that aren't followed that LEAN would have applied by the
        decision: at the close those of the data date, before the open those of the session to come."""
        algorithm, capture = self._algorithm, self._algorithm._runtime.capture
        if mode == "before_open":
            ratios = dict(capture.splits_after(data_date))
        else:
            ratios = {ticker: prod(event["value"] for event in events if event["action"] == "split")
                      for ticker, events in capture.actions.get(data_date.isoformat(), {}).items()}
        for ticker, ratio in ratios.items():
            if ratio != 1 and ticker not in algorithm._symbols and self._listed(ticker, data_date):
                self._splits[ticker] = self._splits.get(ticker, 1.0) * ratio

    def splits(self) -> dict[str, float]:
        return dict(self._splits)

    def bars(self, data_date: date) -> dict[str, Bar]:
        """The data date's bars of the stocks its files hold that aren't followed. One without a bar
        that day repeats the last decision's, without volume, as LEAN does for a followed stock."""
        algorithm, capture = self._algorithm, self._algorithm._runtime.capture
        bars = {}
        for ticker in capture.tickers():
            if ticker in algorithm._symbols or not self._listed(ticker, data_date):
                continue
            bar = capture.bar(data_date, ticker)
            if bar is not None:
                bars[ticker] = Bar(data_date, *(float(v) for v in (bar.open, bar.high, bar.low, bar.close, bar.volume)))
            elif ticker in self._bars:
                bars[ticker] = replace(self._bars[ticker], session=data_date, volume=0.0)
        self._bars = bars
        return dict(bars)

    # -- following ------------------------------------------------------------

    def follow(self, tickers: Iterable[str], mode: str) -> None:
        """Subscribe the stocks about to be ordered. Called after the decision has read ``bars`` and
        ``splits``, which end with it."""
        algorithm = self._algorithm
        new = sorted(set(tickers) - set(algorithm._symbols))
        benchmark = algorithm._ticker_of(algorithm._anchor)
        self._load([ticker for ticker in new if ticker != benchmark])
        for ticker in new:
            bar = self._bars.pop(ticker, None)
            if ticker == benchmark:
                symbol = algorithm._anchor  # subscribed throughout, so LEAN has its bar
            else:
                # With extended hours, a subscription made at the close still has the day it is made
                # on, in which LEAN looks for the next session's split or dividend.
                symbol = algorithm._subscribe(ticker, extendedMarketHours=True)
                security = algorithm.Securities[symbol]
                # LEAN counts a security it had dropped in the account's value only from its next
                # step: count it from now, as the order can fill in this one.
                algorithm.Securities.Add(symbol, security)
                self._give_totals(ticker, security)
                if bar is not None:
                    ratio = self._splits.get(ticker, 1.0) if mode == "before_open" else 1.0
                    security.SetMarketPrice(self._trade_bar(symbol, bar, ratio))
                    self._waiting[ticker] = bar
            algorithm._symbols[ticker] = symbol
            if bar is not None:
                algorithm._last_bars[ticker] = bar
            algorithm._holdings.add(ticker)
        if new:
            algorithm._symbols = dict(sorted(algorithm._symbols.items()))
        self._splits = {}

    def _load(self, tickers: list[str]) -> None:
        """Have the prices of ``tickers`` loaded. If some aren't, the day's other stocks are loaded in
        the same queries, as the next orders are mostly for those, as far as there is room: they
        replace stocks the day doesn't have, the one used longest ago first, and never each other."""
        loaded = self._loaded
        new = [ticker for ticker in tickers if ticker not in loaded]
        needed = {*self._algorithm._symbols, *tickers}
        if new:
            day = sorted(ticker for ticker in self._bars if ticker not in needed)
            for ticker in day:
                if ticker in loaded:
                    loaded[ticker] = loaded.pop(ticker)
            have = sum(ticker in loaded for ticker in day) + len(needed)
            new = [*[ticker for ticker in day if ticker not in loaded][:max(0, PRICES_KEPT - have)], *new]
        for ticker in tickers:
            loaded.pop(ticker, None)
        loaded.update(dict.fromkeys([*(ticker for ticker in new if ticker not in tickers), *tickers]))
        spare = [ticker for ticker in loaded if ticker not in needed]
        gone = spare[:max(0, len(loaded) - PRICES_KEPT)]
        for ticker in gone:
            del loaded[ticker]
        evict_prices(self._provider, gone)
        if new:
            self._algorithm._preload_prices(new)

    def release(self, ordered: Iterable[str]) -> None:
        """Drop each followed stock that is flat, with no order working, none about to be sent and no
        fill the next decision has still to count."""
        algorithm = self._algorithm
        counted, _ = algorithm._runtime.tickers_followed()
        needed = (set(ordered) | counted | set(algorithm._holdings.held())
                  | {record["symbol"] for record in algorithm._order_log().open_records()}
                  | {fill.symbol for fill in algorithm._fills_since_decision}
                  | set(getattr(algorithm, "_closed_by_sale", ())))
        dropped = [ticker for ticker in algorithm._symbols if ticker not in needed]
        for ticker in dropped:
            symbol = algorithm._symbols.pop(ticker)
            algorithm._holdings.remove(ticker)
            getattr(algorithm, "_open_sales", {}).pop(ticker, None)
            self._waiting.pop(ticker, None)
            bar = algorithm._last_bars.pop(ticker, None)
            if bar is not None:
                self._bars[ticker] = bar
            if symbol == algorithm._anchor:
                continue
            held = algorithm.Securities[symbol].Holdings
            self._totals[ticker] = (held.TotalFees, held.TotalDividends, held.Profit - held.TotalDividends,
                                    held.TotalSaleVolume)
            algorithm.RemoveSecurity(symbol)

    def _give_totals(self, ticker: str, security: Any) -> None:
        fees, dividends, profit, sales = self._totals.pop(ticker, (0, 0, 0, 0))
        held = security.Holdings
        if held.TotalFees or held.TotalSaleVolume:
            return  # the same security: it kept them
        for total, give in ((fees, held.AddNewFee), (dividends, held.AddNewDividend),
                            (profit, held.AddNewProfit), (sales, held.AddNewSale)):
            if total:
                give(total)

    # -- a session without a bar, before the subscription's first ------------------

    def give_bars(self) -> None:
        """Once LEAN has given the securities a session's bars, and before it looks at their orders:
        give one to every stock still waiting for its own. LEAN checks an order, its cost included,
        with the security's last bar. The session is the benchmark's latest, which has a bar in each."""
        algorithm = self._algorithm
        if not self._waiting:
            return
        session = date.fromisoformat(algorithm._last_bar_of(algorithm.Securities[algorithm._anchor])[0])
        behind = {}
        for ticker, bar in list(self._waiting.items()):
            if session <= bar.session:
                continue
            latest = algorithm._last_bar_of(algorithm.Securities[algorithm._symbols[ticker]])
            if latest is not None and latest[0] > bar.session.isoformat():
                del self._waiting[ticker]  # its own bars have begun
            else:
                behind[ticker] = bar
        if not behind:
            return
        own = self._day_bars([algorithm._symbols[ticker] for ticker in behind], session)
        for ticker, bar in behind.items():
            symbol = algorithm._symbols[ticker]
            given = own.get(ticker)
            if given is None:
                bar = replace(bar, session=session, volume=0.0)
                given = self._trade_bar(symbol, bar, 1.0)
            else:
                bar = Bar(session, *(float(v) for v in (given.Open, given.High, given.Low, given.Close, given.Volume)))
            self._waiting[ticker] = bar
            algorithm.Securities[symbol].SetMarketPrice(given)

    def repeat_bars(self) -> None:
        """At a session's bars: the rules read the same bars for those stocks."""
        self.give_bars()
        self._algorithm._last_bars.update(self._waiting)


__all__ = ["FollowedStocks"]
