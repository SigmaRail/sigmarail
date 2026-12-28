#!/usr/bin/env python3
"""How soon a finished minute's bar appears at Alpaca (#1577, ADR 0150 order-of-work step 1).

Asks for the latest one-minute bars once a second through one regular session, with the paper
run's own price source, and prints the seconds from each minute's end until its bar was first
returned: median, 95th and 99th percentiles, and the longest. Read-only: it sends no order and
writes no file. It asks about 60 times a minute of the 200 the free plan allows.

    caffeinate -i .venv/bin/python scripts/measure-minute-bars.py

Start it before the open, or during the session for the rest of it. Ctrl-C prints what it has.
The key is the data updater's: the Studio Alpaca profile named by SIGMARAIL_ALPACA_PROFILE_ID or
by the updater's profile file, read from the Keychain. This Mac's clock times the bars, so its
time must be set automatically.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sigmarail.alpaca_bars import (
    NY,
    AlpacaImportError,
    fetch_market_calendar,
    market_calendar_rows,
)
from sigmarail.credentials import CredentialStoreError, get_studio_alpaca_credentials
from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.minute_prices import MinutePriceSource

PROFILE_FILE = Path.home() / "Library/Application Support/sigmarail/alpaca-profile-id"
TICKERS = ("SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "TSLA", "AMD", "JPM", "XOM")
#: Seconds between asks, and how long after the close to wait for the last minute's bar.
INTERVAL = 1.0
AFTER_CLOSE = timedelta(minutes=2)
#: A bar is timed only if the answer before it came within this many seconds. After a longer
#: gap (failed asks, a sleeping Mac) the bar may have been there for some time.
LONGEST_GAP = 5.0
REPORT_EVERY = timedelta(minutes=30)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def percentile(values: Sequence[float], percent: int) -> float:
    """The smallest value that at least ``percent`` percent of the values don't exceed."""
    return sorted(values)[-(-len(values) * percent // 100) - 1]


class Measurement:
    """The seconds each bar took, and what couldn't be timed."""

    def __init__(self) -> None:
        self.seconds: list[float] = []
        self.untimed = 0
        self.unreadable = 0
        self.errors: dict[str, int] = {}
        self._last_answer: datetime | None = None

    def add(self, prices, at: datetime) -> None:
        """One ask's answer, received ``at``."""
        if prices.error:
            self.errors[prices.error] = self.errors.get(prices.error, 0) + 1
            return
        self.unreadable += len(prices.unreadable)
        timed = self._last_answer is not None and (at - self._last_answer).total_seconds() <= LONGEST_GAP
        self._last_answer = at
        for bar in prices.bars.values():
            if timed:
                self.seconds.append((at - bar.end).total_seconds())
            else:
                self.untimed += 1

    def report(self) -> str:
        if self.seconds:
            timing = (f"seconds from a minute's end until its bar appeared: median {percentile(self.seconds, 50):.1f}, "
                      f"95th percentile {percentile(self.seconds, 95):.1f}, "
                      f"99th percentile {percentile(self.seconds, 99):.1f}, longest {max(self.seconds):.1f}")
        else:
            timing = "no bar was timed"
        counts = (f"bars timed: {len(self.seconds)}; not timed, after a gap in the answers: {self.untimed}; "
                  f"unreadable: {self.unreadable}; failed asks: {sum(self.errors.values())}")
        return "\n".join([timing, counts, *(f"  {count} x {error}" for error, count in sorted(self.errors.items()))])


def measure(source: MinutePriceSource, tickers: Sequence[str], session_open: datetime, session_close: datetime, *,
            measurement: Measurement, now: Callable[[], datetime] = _utc_now,
            sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print) -> None:
    """Ask every second from the open until two minutes after the close, adding to ``measurement``."""
    while (wait := (session_open - now()).total_seconds()) > 0:
        sleep(min(wait, 60.0))
    next_report = now() + REPORT_EVERY
    while (asked := now()) < session_close + AFTER_CLOSE:
        prices = source.ask(tickers, session_open=session_open, session_close=session_close)
        answered = now()
        if prices.error and prices.error not in measurement.errors:
            say(f"{answered.astimezone(NY):%H:%M} ET: {prices.error}")
        measurement.add(prices, answered)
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
        source = MinutePriceSource(args.source, Keys(credentials["api_key"], credentials["api_secret"]))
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
    measurement = Measurement()
    try:
        measure(source, args.tickers, session_open, session_close, measurement=measurement,
                say=lambda text: print(text, flush=True))
    except KeyboardInterrupt:
        print("stopped before the close")
    print(measurement.report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
