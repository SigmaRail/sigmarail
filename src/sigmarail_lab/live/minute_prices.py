"""The live price source of a paper run: the latest one-minute bars, in one call (ADR 0150 rule 3, ADR 0156).

The caller asks once a minute, for every ticker held or with a waiting order. Each ask is one
request, and after a failure the next minute's ask is the retry. The one exception is a ticker
Alpaca refuses, which must not cost the others their price (:meth:`MinutePriceSource.ask`). The
module opens no stream, sends no order, and writes no log or file.

A price is only ever a bar's own. A ticker with no new bar is left out of the answer, never
filled in from an earlier one, and a failed request gives its tickers no bar and an ``error``.

It runs inside the strategy's LEAN container, which holds neither ``sigmarail`` nor its
dependencies, so it uses only the standard library and :mod:`sigmarail_lab.live.alpaca`.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sigmarail_lab.live.alpaca import Keys, _urlopen

#: Each source's name, as the run's settings give it, and the Alpaca feed it reads.
SOURCES = {"alpaca_iex": "iex"}
LATEST_BARS_URL = "https://data.alpaca.markets/v2/stocks/bars/latest"
MINUTE = timedelta(minutes=1)
#: The form of ticker Alpaca takes, as in ``sigmarail.intraday_bars``, which the container lacks.
_TICKER = re.compile(r"[A-Z][A-Z0-9]*(\.[A-Z0-9]+)?")
#: The HTTP statuses that can mean one of the tickers was refused. Keys (401, 403) and the
#: request limit (429) are not among them, so those never set off more requests.
TICKER_REFUSALS = (400, 422)
#: The most requests one ask makes, of the 200 a minute Alpaca allows.
MAX_REQUESTS = 40
#: How long after an ask starts it may start another request, and the longest timeout of one, in seconds.
ASK_LIMIT = timedelta(seconds=20)
REQUEST_TIMEOUT = 15.0
#: How long asks go without halving after halving got no request accepted, how many tickers each
#: of them tries alone instead, and the least time between two such tries.
HALVING_WAIT = timedelta(minutes=10)
PROBES = 3
PROBE_EVERY = timedelta(seconds=30)
_OUT_OF_TIME = f"Time ran out {ASK_LIMIT.seconds} seconds into asking Alpaca for minute prices"

#: Sends one request, with a timeout in seconds, and returns the answer's JSON.
Fetch = Callable[[urllib.request.Request, float], Any]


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
    """One ask's answer: the new bars by ticker, and in ``error`` what failed, if anything did.

    The tickers named in the other fields have no new price: ``unreadable``, whose bar came but
    couldn't be read; ``refused``, which can't be asked for; and ``unanswered``, whose request
    failed or was never made. The rest of the tickers were answered for, with or without a new bar.

    ``latest`` is each ticker's latest finished bar of the session in this answer, new or not: one
    that finished before this source started is there too. It is the ticker's last trade of the
    session so far, a price to value shares at and never a minute to fill an order on."""

    bars: Mapping[str, tuple[MinuteBar, ...]] = field(default_factory=dict)
    latest: Mapping[str, MinuteBar] = field(default_factory=dict)
    unreadable: tuple[str, ...] = ()
    refused: tuple[str, ...] = ()
    unanswered: tuple[str, ...] = ()
    error: str | None = None


class _NoBarList(Exception):
    """The answer came, but not in the form of a latest-bars answer."""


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


def _timed_out(exc: Exception) -> bool:
    return isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)


def _failure(exc: Exception) -> str:
    """Why an ask failed, in words that never quote ``exc``: a malformed key is quoted in the
    message of the standard library's own header error."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return f"Alpaca refused the request for minute prices (HTTP {exc.code})"
        if exc.code == 429:
            return "Alpaca's limit on requests was reached (HTTP 429)"
        return f"Alpaca answered the request for minute prices with HTTP {exc.code}"
    if _timed_out(exc):
        return "Alpaca didn't answer the request for minute prices in time"
    if isinstance(exc, _NoBarList):
        return "Alpaca's answer to the request for minute prices has no list of bars"
    if isinstance(exc, json.JSONDecodeError):
        return "Alpaca's answer to the request for minute prices couldn't be read"
    return f"The request to Alpaca for minute prices failed ({type(exc).__name__})"


def _halves(group: list[str]) -> list[list[str]]:
    half = len(group) // 2
    return [part for part in (group[:half], group[half:]) if part]


class _Refusals:
    """What the asks so far learned about refused requests, for the next ask to start from."""

    def __init__(self) -> None:
        self.suspects: set[str] = set()  # tickers refused by themselves while others were accepted
        self.wait_until: datetime | None = None  # no halving before then
        self.left: list[list[str]] = []  # the groups of an ask that was cut off
        self.probed: dict[str, datetime] = {}  # when each ticker was last tried alone in a wait

    def groups(self, tickers: list[str]) -> list[list[str]]:
        """The requests an ask starts with: what the last one left, the other tickers, each suspect."""
        left = [[ticker for ticker in group if ticker in tickers and ticker not in self.suspects] for group in self.left]
        placed = self.suspects.union(*left)
        others = [ticker for ticker in tickers if ticker not in placed]
        return [group for group in (*left, others, *([t] for t in tickers if t in self.suspects)) if group]

    def probes(self, tickers: list[str], at: datetime) -> list[list[str]]:
        """The tickers to try alone, least recently tried first; none so soon after the last tries."""
        if self.probed and at - max(self.probed.values()) < PROBE_EVERY:
            return []
        never = datetime.min.replace(tzinfo=timezone.utc)
        return [[ticker] for ticker in sorted(tickers, key=lambda t: self.probed.get(t, never))[:PROBES]]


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
        self._refusals = _Refusals()

    def ask(self, tickers: Iterable[str], *, session_open: datetime, session_close: datetime) -> MinutePrices:
        """Each ticker's new bars, oldest first: today at most one, its latest.

        New means finished when the request was made, inside the regular session given (its open
        and close, with time zones), and later than the last bar this source returned for that
        ticker.

        It is one request, unless Alpaca refuses a ticker: one refused ticker fails the whole
        request, so its tickers are asked again in halves until the refused one stands alone,
        in at most ``MAX_REQUESTS`` requests. Later asks keep that ticker out of the others'
        request and ask for it by itself, so it comes back if Alpaca accepts it again. An ask
        that is cut off leaves its remaining groups for the next one to start with.

        When Alpaca accepts none of an ask's requests, nothing shows that a ticker is the cause:
        no ticker is named, and for ``HALVING_WAIT`` an ask whose first request is refused tries
        ``PROBES`` tickers alone instead of halving. The first accepted request ends that wait,
        and the same ask then goes on to halve the rest.

        No request starts more than ``ASK_LIMIT`` after the ask did, and each one's timeout is at
        most the time left. That isn't a hard limit on the ask: a socket's timeout bounds each
        wait for data, so an answer that trickles in can take longer in all."""
        wanted = list(dict.fromkeys(tickers))
        malformed = [ticker for ticker in wanted if not _TICKER.fullmatch(ticker)]
        errors = [f"These aren't tickers Alpaca can be asked for: {', '.join(map(repr, malformed))}"] if malformed else []
        well_formed = [ticker for ticker in wanted if ticker not in malformed]

        started = self._now()
        deadline = started + ASK_LIMIT
        known = self._refusals
        waiting = known.wait_until is not None and started < known.wait_until
        groups = known.groups(well_formed)
        held: list[str] | None = None  # while tickers are tried alone, the group refused before them
        bars: dict[str, tuple[MinuteBar, ...]] = {}
        in_session_latest: dict[str, MinuteBar] = {}
        unreadable: set[str] = set()
        alone: dict[str, int] = {}  # each ticker refused by itself, and the HTTP status
        accepted = False
        refusal = stopped = None
        requests = 0
        while groups:
            asked = self._now()
            if asked >= deadline:
                stopped = _OUT_OF_TIME
                break
            if requests == MAX_REQUESTS:
                stopped = f"Alpaca kept refusing the request for minute prices, and asking stopped after {requests} requests"
                break
            group = groups[0]
            requests += 1
            try:
                latest = self._latest(group, min(REQUEST_TIMEOUT, (deadline - asked).total_seconds()))
            except Exception as exc:  # noqa: BLE001 - any failure is "no price this minute", never a stopped run
                if not (isinstance(exc, urllib.error.HTTPError) and exc.code in TICKER_REFUSALS):
                    stopped = _OUT_OF_TIME if _timed_out(exc) and self._now() >= deadline else _failure(exc)
                    break
                refusal = _failure(exc)
                del groups[0]
                if held is not None:
                    known.probed[group[0]] = started
                elif waiting and not accepted:
                    held = group
                    # A group of one was just tried alone, so any others are tried instead.
                    groups = known.probes(group if len(group) > 1 else [t for t in well_formed if t not in group], started)
                elif len(group) > 1:
                    groups += _halves(group)
                else:
                    alone[group[0]] = exc.code
                continue
            del groups[0]
            accepted = True
            known.wait_until = None
            known.suspects.difference_update(group)
            if held is not None:
                groups = _halves([ticker for ticker in held if ticker not in group])
                groups += [[t] for t in well_formed if t in known.suspects and t not in held]
                held = None
            for ticker in group:
                if ticker not in latest:
                    continue
                try:
                    bar = _bar(ticker, latest[ticker])
                except (KeyError, TypeError, ValueError):
                    unreadable.add(ticker)
                    continue
                in_session = session_open <= bar.start and bar.end <= session_close
                finished_since_start = self._started < bar.end <= asked
                if in_session and bar.end <= asked:
                    in_session_latest[ticker] = bar
                seen = self._seen.get(ticker)
                if in_session and finished_since_start and (seen is None or bar.start > seen):
                    self._seen[ticker] = bar.start
                    bars[ticker] = (bar,)

        if accepted:
            known.suspects.update(alone)
            errors += [f"Alpaca refused the request for {ticker} (HTTP {code})" for ticker, code in alone.items()]
            unanswered = {ticker for group in groups for ticker in group}
            answered = [ticker for ticker in well_formed if ticker not in unanswered and ticker not in alone]
            known.left = [*groups, answered] if groups else []
        else:
            if refusal and requests > 1 and not waiting:
                known.wait_until, known.left = started + HALVING_WAIT, []
            alone = {}
            stopped = stopped or refusal
            unanswered = set(well_formed)
        if stopped:
            errors.append(stopped)
        refused = {*malformed, *alone}

        def named(some: set[str]) -> tuple[str, ...]:
            return tuple(ticker for ticker in wanted if ticker in some)

        return MinutePrices(bars=bars, latest=in_session_latest, unreadable=named(unreadable), refused=named(refused),
                            unanswered=named(unanswered), error="; ".join(errors) or None)

    def _latest(self, tickers: list[str], timeout: float) -> dict[str, Any]:
        """One request: the raw bar of each ticker that has one."""
        query = urllib.parse.urlencode({"symbols": ",".join(tickers), "feed": SOURCES[self.name]})
        answer = self._fetch(urllib.request.Request(f"{LATEST_BARS_URL}?{query}", headers={
            "APCA-API-KEY-ID": self._keys.key_id, "APCA-API-SECRET-KEY": self._keys.secret_key}), timeout)
        bars = answer.get("bars", False) if isinstance(answer, dict) else False
        if bars is None:  # an answer with no bars; any other value that isn't an object is no answer
            return {}
        if not isinstance(bars, dict):
            raise _NoBarList
        return bars


__all__ = ["SOURCES", "MinuteBar", "MinutePriceSource", "MinutePrices"]
