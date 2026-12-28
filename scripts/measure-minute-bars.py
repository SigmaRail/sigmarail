#!/usr/bin/env python3
"""How soon a finished minute's bar appears at Alpaca (#1577, ADR 0150 order-of-work step 1).

Asks for the latest one-minute bars once a second through one regular session, with the paper
run's own price source, and prints the seconds from each minute's end until its bar was first
returned: median, 95th and 99th percentiles, and the longest. Read-only: it sends no order and
writes no file. It asks about 60 times a minute of the 200 the free plan allows.

    caffeinate -i .venv/bin/python scripts/measure-minute-bars.py

Start it before the open, or during the session for the rest of it. Ctrl-C prints what it has.
The key is the data updater's: the Studio Alpaca profile named by SIGMARAIL_ALPACA_PROFILE_ID or
by the updater's profile file, read from the Keychain. This Mac's clock times the bars. The
report gives how far that clock was from Alpaca's, and doesn't correct the seconds for it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sigmarail.alpaca_bars import (
    NY,
    AlpacaImportError,
    fetch_market_calendar,
    market_calendar_rows,
)
from sigmarail.credentials import CredentialStoreError, get_studio_alpaca_credentials
from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.minute_prices import MinutePrices, MinutePriceSource

PROFILE_FILE = Path.home() / "Library/Application Support/sigmarail/alpaca-profile-id"
TICKERS = ("SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "TSLA", "AMD", "JPM", "XOM")
#: Seconds between asks, and how long after the close to wait for the last minute's bar.
#: Just over a second, so the asks fall at every part of the server's second (``ClockOffset``).
INTERVAL = 1.01
AFTER_CLOSE = timedelta(minutes=2)
#: A bar is timed only if the answer before it came within this many seconds. After a longer
#: gap (failed asks, a sleeping Mac) the bar may have been there for some time.
LONGEST_GAP = 5.0
#: Between asks for a ticker that was refused, so it adds few requests to the one each second.
REFUSED_EVERY = timedelta(minutes=1)
REPORT_EVERY = timedelta(minutes=30)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def percentile(values: Sequence[float], percent: int) -> float:
    """The smallest value that at least ``percent`` percent of the values don't exceed."""
    return sorted(values)[-(-len(values) * percent // 100) - 1]


class ClockOffset:
    """How far this Mac's clock is ahead of Alpaca's, from the ``Date`` of each answer.

    ``Date`` is in whole seconds, so one answer places the offset only within a second or so.
    A block of answers, spread over the server's second, narrows it to about one request's time.
    The range reported covers every full block, so it also shows a clock that moved."""

    BLOCK = 120

    def __init__(self) -> None:
        self._blocks: list[tuple[float, float]] = []
        self._block: list[tuple[float, float]] = []

    def add(self, sent: datetime, received: datetime, date: str | None) -> None:
        """One answer: this Mac's time before the request and once the headers came."""
        try:
            server = parsedate_to_datetime(date or "")
            # The server's time was in [Date, Date + 1 s) at some moment between the two.
            bounds = (sent - server).total_seconds() - 1, (received - server).total_seconds()
        except (TypeError, ValueError):
            return
        self._block.append(bounds)
        if len(self._block) == self.BLOCK:
            self._blocks.append(self._narrow(self._block))
            self._block = []

    @staticmethod
    def _narrow(bounds: list[tuple[float, float]]) -> tuple[float, float]:
        """What all the bounds allow; when the clock moved between them, the span it moved over."""
        low, high = sorted((max(low for low, _ in bounds), min(high for _, high in bounds)))
        return low, high

    def report(self) -> str:
        blocks = self._blocks or ([self._narrow(self._block)] if self._block else [])
        if not blocks:
            return "this Mac's clock against Alpaca's: unknown, so the seconds may be wrong by any difference"
        low, high = min(low for low, _ in blocks), max(high for _, high in blocks)
        middle, precision = (low + high) / 2, (high - low) / 2
        return (f"this Mac's clock against Alpaca's: {middle:+.2f} seconds, give or take {precision:.2f} "
                "(+ is ahead, which makes the seconds too long by that much; they are not corrected)")


def dated_fetch(offset: ClockOffset, now: Callable[[], datetime] = _utc_now) -> Callable[[urllib.request.Request, float], Any]:
    """The price source's fetch, which also gives each answer's ``Date`` to ``offset``."""
    def fetch(request: urllib.request.Request, timeout: float) -> Any:
        sent = now()
        with urllib.request.urlopen(request, timeout=timeout) as response:
            received = now()
            body = response.read()
        offset.add(sent, received, response.headers.get("Date"))
        return json.loads(body) if body else None
    return fetch


class Measurement:
    """The seconds each bar took, and what couldn't be timed."""

    def __init__(self) -> None:
        self.offset = ClockOffset()
        self.seconds: list[float] = []
        self.untimed = 0
        self.unreadable = 0
        self.errors: dict[str, int] = {}
        self.refused: dict[str, datetime] = {}  # each ticker refused now, and since when
        self._refused_for: dict[str, timedelta] = {}  # its refusals that ended
        self._last_answer: dict[str, datetime] = {}
        self._last_ask: datetime | None = None

    def add(self, tickers: Sequence[str], prices: MinutePrices, at: datetime) -> None:
        """One ask's answer for ``tickers``, received ``at``."""
        if prices.error:
            self.errors[prices.error] = self.errors.get(prices.error, 0) + 1
        self.unreadable += len(prices.unreadable)
        self._last_ask = at
        for ticker in prices.refused:
            self.refused.setdefault(ticker, at)
        for ticker in set(tickers) - {*prices.refused, *prices.unanswered}:
            if ticker in self.refused:
                ended = at - self.refused.pop(ticker)
                self._refused_for[ticker] = self._refused_for.get(ticker, timedelta()) + ended
            last = self._last_answer.get(ticker)
            self._last_answer[ticker] = at
            if ticker not in prices.bars:
                continue
            for bar in prices.bars[ticker]:
                if last is not None and (at - last).total_seconds() <= LONGEST_GAP:
                    self.seconds.append((at - bar.end).total_seconds())
                else:
                    self.untimed += 1

    def _refusals(self) -> list[str]:
        lines = []
        for ticker in sorted({*self.refused, *self._refused_for}):
            total = self._refused_for.get(ticker, timedelta())
            if ticker in self.refused:
                total += self._last_ask - self.refused[ticker]
            state = "still refused" if ticker in self.refused else "accepted again"
            lines.append(f"refused: {ticker} for {total.total_seconds() / 60:.1f} minutes, {state}")
        return lines

    def report(self) -> str:
        if self.seconds:
            timing = (f"seconds from a minute's end until its bar appeared: median {percentile(self.seconds, 50):.1f}, "
                      f"95th percentile {percentile(self.seconds, 95):.1f}, "
                      f"99th percentile {percentile(self.seconds, 99):.1f}, longest {max(self.seconds):.1f}")
        else:
            timing = "no bar was timed"
        counts = (f"bars timed: {len(self.seconds)}; not timed, after a gap in the answers: {self.untimed}; "
                  f"unreadable: {self.unreadable}; asks with an error: {sum(self.errors.values())}")
        return "\n".join([timing, self.offset.report(), counts, *self._refusals(), *(f"  {count} x {error}" for error, count in sorted(self.errors.items()))])


def measure(source: MinutePriceSource, tickers: Sequence[str], session_open: datetime, session_close: datetime, *,
            measurement: Measurement, now: Callable[[], datetime] = _utc_now,
            sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print) -> None:
    """Ask every second from the open until two minutes after the close, adding to ``measurement``.

    A refused ticker is asked for once a minute until it is accepted again."""
    next_refused = now()
    while (wait := (session_open - now()).total_seconds()) > 0:
        sleep(min(wait, 60.0))
    next_report = now() + REPORT_EVERY
    while (asked := now()) < session_close + AFTER_CLOSE:
        if asked >= next_refused:
            asking, next_refused = tickers, asked + REFUSED_EVERY
        else:
            asking = [ticker for ticker in tickers if ticker not in measurement.refused]
        prices = source.ask(asking, session_open=session_open, session_close=session_close)
        answered = now()
        if prices.error and prices.error not in measurement.errors:
            say(f"{answered.astimezone(NY):%H:%M} ET: {prices.error}")
        measurement.add(asking, prices, answered)
        if answered >= next_report:
            say(f"{answered.astimezone(NY):%H:%M} ET so far: {measurement.report()}")
            next_report = answered + REPORT_EVERY
        sleep(max(0.0, INTERVAL - (now() - asked).total_seconds()))


def _profile_id() -> str:
    profile = os.environ.get("SIGMARAIL_ALPACA_PROFILE_ID", "").strip()
    if not profile and PROFILE_FILE.is_file():
        profile = PROFILE_FILE.read_text(encoding="utf-8").strip()
    if not profile:
        raise CredentialStoreError(f"no Alpaca profile: set SIGMARAIL_ALPACA_PROFILE_ID or write its id to {PROFILE_FILE}")
    return profile


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure how soon a finished minute's bar appears at Alpaca.")
    parser.add_argument("--tickers", nargs="+", default=list(TICKERS), help="tickers to watch; ones that trade every minute")
    parser.add_argument("--source", default="alpaca_iex", help="the minute price source to measure")
    parser.add_argument("--environment", choices=("paper", "live"), default="paper",
                        help="the Alpaca key's environment; used only to read the market calendar")
    args = parser.parse_args(argv)
    today = _utc_now().astimezone(NY).date()
    try:
        credentials = get_studio_alpaca_credentials(_profile_id())
        if not credentials:
            raise CredentialStoreError("no Alpaca credentials are saved for this profile")
        measurement = Measurement()
        source = MinutePriceSource(args.source, Keys(credentials["api_key"], credentials["api_secret"]),
                                   fetch=dated_fetch(measurement.offset))
        sessions = fetch_market_calendar(start_date=today, end_date=today, credentials=credentials,
                                         environment=args.environment)
    except (AlpacaImportError, CredentialStoreError, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")
    if not sessions:
        parser.exit(2, f"error: {today} is not a trading day\n")
    _, session_open, session_close, _ = market_calendar_rows(sessions)[0]
    if _utc_now() >= session_close:
        parser.exit(2, f"error: the {today} session has closed\n")

    print(f"{args.source}, {today}, {session_open.astimezone(NY):%H:%M} to {session_close.astimezone(NY):%H:%M} ET, "
          f"{len(args.tickers)} tickers: {' '.join(args.tickers)}", flush=True)
    try:
        measure(source, args.tickers, session_open, session_close, measurement=measurement,
                say=lambda text: print(text, flush=True))
    except KeyboardInterrupt:
        print("stopped before the close")
    print(measurement.report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
