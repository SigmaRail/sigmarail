"""The live price source of a paper run: the latest one-minute bars, in one call (ADR 0150 rule 3, ADR 0156).

The caller asks once a minute, for every ticker held or with a waiting order. Each ask is one
request, with no retry inside it: after a failure the next minute's ask is the retry. The module
opens no stream, sends no order, and writes no log or file.

A price is only ever a bar's own. A ticker with no new bar is left out of the answer, never
filled in from an earlier one, and a failed ask returns no bars and one ``error``.

It runs inside the strategy's LEAN container, which holds neither ``sigmarail`` nor its
dependencies, so it uses only the standard library and :mod:`sigmarail_lab.live.alpaca`.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sigmarail_lab.live.alpaca import Fetch, Keys, _urlopen

#: Each source's name, as the run's settings give it, and the Alpaca feed it reads.
SOURCES = {"alpaca_iex": "iex"}
LATEST_BARS_URL = "https://data.alpaca.markets/v2/stocks/bars/latest"
MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class MinuteBar:
    """One finished minute's bar, as traded (not adjusted). ``start`` is the minute's start, in UTC."""

    ticker: str
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def end(self) -> datetime:
        return self.start + MINUTE


@dataclass(frozen=True)
class MinutePrices:
    """One ask's answer: the new bars by ticker; or no bars and why, in ``error``.

    ``unreadable`` names tickers whose bar came but couldn't be read; they have no new price."""

    bars: Mapping[str, MinuteBar] = field(default_factory=dict)
    unreadable: tuple[str, ...] = ()
    error: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _bar(ticker: str, raw: Mapping[str, Any]) -> MinuteBar:
    start = datetime.fromisoformat(str(raw["t"]).replace("Z", "+00:00"))
    if start.tzinfo is None:
        raise ValueError("a bar's time has no time zone")
    prices = [float(raw[key]) for key in ("o", "h", "l", "c")]
    volume = float(raw["v"])
    if not all(math.isfinite(price) and price > 0 for price in prices) or not (math.isfinite(volume) and volume >= 0):
        raise ValueError("a bar's price or volume isn't a usable number")
    return MinuteBar(ticker, start.astimezone(timezone.utc), *prices, volume)


def _failure(exc: Exception) -> str:
    """Why an ask failed, in words that never quote ``exc``: a malformed key is quoted in the
    message of the standard library's own header error."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"Alpaca refused the request for minute prices (HTTP {exc.code})"
        if exc.code == 429:
            return "Alpaca's limit on requests was reached (HTTP 429)"
        return f"Alpaca answered the request for minute prices with HTTP {exc.code}"
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "Alpaca didn't answer the request for minute prices in time"
    if isinstance(exc, json.JSONDecodeError):
        return "Alpaca's answer to the request for minute prices couldn't be read"
    return f"The request to Alpaca for minute prices failed ({type(exc).__name__})"


class MinutePriceSource:
    """The named source, for one run. An unknown ``name`` is refused here, at the start.

    It gives the minutes that finish while it runs: a bar that ended before it was created is
    not a new price, so a restart doesn't trade on a minute it wasn't there for."""

    def __init__(self, name: str, keys: Keys, *, fetch: Fetch = _urlopen,
                 now: Callable[[], datetime] = _utc_now) -> None:
        if name not in SOURCES:
            raise ValueError(f"unknown minute price source {name!r}; the sources are: {', '.join(SOURCES)}")
        self.name = name
        self._keys = keys
        self._fetch = fetch
        self._now = now
        self._started = now()
        self._seen: dict[str, datetime] = {}

    def ask(self, tickers: Iterable[str], *, session_open: datetime, session_close: datetime) -> MinutePrices:
        """Each ticker's latest bar, in one call, where it is new.

        New means finished, inside the regular session given (its open and close, with time
        zones), and later than the last bar this source returned for that ticker."""
        wanted = list(dict.fromkeys(tickers))
        if not wanted:
            return MinutePrices()
        query = urllib.parse.urlencode({"symbols": ",".join(wanted), "feed": SOURCES[self.name]})
        try:
            answer = self._fetch(urllib.request.Request(f"{LATEST_BARS_URL}?{query}", headers={
                "APCA-API-KEY-ID": self._keys.key_id, "APCA-API-SECRET-KEY": self._keys.secret_key}))
        except Exception as exc:  # noqa: BLE001 - any failure is "no price this minute", never a stopped run
            return MinutePrices(error=_failure(exc))
        # ``"bars": null`` is an answer with no bars; an answer without the key isn't one.
        latest = (answer["bars"] or {}) if isinstance(answer, dict) and "bars" in answer else None
        if not isinstance(latest, dict):
            return MinutePrices(error="Alpaca's answer to the request for minute prices has no list of bars")

        now = self._now()
        bars: dict[str, MinuteBar] = {}
        unreadable: list[str] = []
        for ticker in wanted:
            if ticker not in latest:
                continue
            try:
                bar = _bar(ticker, latest[ticker])
            except (KeyError, TypeError, ValueError):
                unreadable.append(ticker)
                continue
            in_session = session_open <= bar.start and bar.end <= session_close
            finished_since_start = self._started < bar.end <= now
            seen = self._seen.get(ticker)
            if in_session and finished_since_start and (seen is None or bar.start > seen):
                self._seen[ticker] = bar.start
                bars[ticker] = bar
        return MinutePrices(bars=bars, unreadable=tuple(unreadable))


__all__ = ["SOURCES", "MinuteBar", "MinutePriceSource", "MinutePrices"]
