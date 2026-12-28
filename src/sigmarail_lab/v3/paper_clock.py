"""When a paper session asks for prices and when it closes (ADR 0150 rule 3, ADR 0156, #1579).

Pure Python: the LEAN algorithm calls it on a schedule, and the tests with made-up times. Times
have time zones, and a minute is named by its end.

* :class:`SessionClock` says what one scheduled call does: ask for the minute that just finished,
  end the session's minutes, or settle its orders.
* :class:`PriceOutage` says when the price source has been silent for a ticker long enough to
  alert, once until that ticker is answered for again.
* The rest are the alerts' words, agreed in #1579. Those about a restart are proposed in #1580.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.minute_fills import MINUTE

#: How long after a minute ends it is asked for. The timing run on #1577 sets it.
PRICE_ASK_DELAY = timedelta(seconds=10)
#: How often the schedule calls: often enough that an ask starts soon after its delay.
PRICE_PASS_EVERY = timedelta(seconds=5)
#: How long after the close the session's last bar is waited for.
CLOSE_WAIT = timedelta(minutes=2)
#: How long LEAN, which offers each waiting order about once a second, gets to fill on the last
#: bar before what is unfilled expires.
LAST_FILLS_WAIT = timedelta(seconds=5)
#: How long a ticker goes without an answer before the alert.
OUTAGE = timedelta(minutes=5)
#: How many tickers an alert names.
NAMED_TICKERS = 5

#: The container's settings (the paper runner's ``live/engine.py`` sets them): the price source's
#: name, and the file with the key for market prices.
PRICE_SOURCE_ENV = "SIGMARAIL_PAPER_PRICE_SOURCE"
DATA_KEY_ENV = "SIGMARAIL_ALPACA_CREDENTIALS_FILE"

#: The alerts' kinds.
PRICE_SOURCE = "price_source"
NEVER_FILLED = "never_filled"
NEVER_FILLED_FAILING = "never_filled_failing"
EXPIRED_WHILE_DOWN = "expired_while_down"
NOT_PLACED_AGAIN = "not_placed_again"
LATE_STOP = "late_stop"


class SessionClock:
    """One session, from its open to its close as given (an early close included)."""

    def __init__(self, session_open: datetime, session_close: datetime) -> None:
        self.open, self.close = session_open, session_close
        self.asked: datetime | None = None  # the last minute asked for
        self.ended: datetime | None = None
        self.settled = False

    def due(self, now: datetime) -> str | None:
        """``"ask"`` once a minute, for every minute of the session and until ``CLOSE_WAIT`` after
        it; then ``"end"`` once; then ``"settle"`` until :attr:`settled` is set."""
        if now < self.close + CLOSE_WAIT:
            minute = (now - PRICE_ASK_DELAY).replace(second=0, microsecond=0)
            if minute <= self.open or minute == self.asked:
                return None
            self.asked = minute
            return "ask"
        if self.ended is None:
            self.ended = now
            return "end"
        return "settle" if not self.settled and now - self.ended >= LAST_FILLS_WAIT else None


class PriceOutage:
    """The tickers the price source gives no answer for. A ticker that was answered for but has
    no new bar hasn't traded: that is no outage."""

    def __init__(self) -> None:
        self.session: date | None = None
        self._since: dict[str, datetime] = {}  # the start of the first minute with no answer
        self._alerted: set[str] = set()  # in an outage an alert has named
        self._failing: set[str] = set()  # those, at any ask of this session

    def start(self, session: date) -> None:
        """A new session: the time since the last one's asks isn't time without an answer."""
        self.session, self._failing = session, set()
        self._since = {ticker: at for ticker, at in self._since.items() if ticker in self._alerted}

    def note(self, minute: datetime, asked: Iterable[str], no_answer: Iterable[str]) -> list[str]:
        """One ask's outcome; the tickers to alert about now, if any is newly out for ``OUTAGE``."""
        silent = set(asked) & set(no_answer)
        self._since = {ticker: self._since.get(ticker, minute - MINUTE) for ticker in silent}
        out = {ticker for ticker, since in self._since.items() if minute - since >= OUTAGE}
        new = out - self._alerted
        self._alerted = (self._alerted & silent) | out
        self._failing |= self._alerted
        return sorted(out) if new else []

    def failing(self, ticker: str, session: date) -> bool:
        """Whether an alert covered the ticker during that session."""
        return self.session == session and ticker in self._failing


def read_keys(path: str | Path, document: Mapping[str, Any]) -> tuple[str, str]:
    """The key and its secret from the credentials file's JSON; the error never quotes them."""
    key, secret = document.get("api_key"), document.get("api_secret")
    if not (isinstance(key, str) and key and isinstance(secret, str) and secret):
        raise RuntimeError(f"{path} has no api_key and api_secret, so a paper run has no live prices")
    return key, secret


def _named(tickers: list[str]) -> str:
    more = len(tickers) - NAMED_TICKERS
    return ", ".join(tickers[:NAMED_TICKERS]) + (f" and {more} more" if more > 0 else "")


def price_source_words(tickers: list[str]) -> str:
    return (f"SigmaRail has had no answer from its live price source for five minutes for: {_named(tickers)}. Until "
            "prices come back, orders and protective stops for these stocks can't fill, and a stop price reached in "
            "the meantime can be missed. SigmaRail keeps asking each minute. Check that the server is online, that "
            "the price provider has no outage, and that the key for market prices still works. If you don't run the "
            "server, tell whoever does.")


def never_filled_words(ticker: str, quantity: int, session: str, *, failing: bool) -> str:
    """An order at the open that no price came for all session; ``quantity`` is below zero for a sale."""
    sale = quantity < 0
    return (f"{ticker}: the order to {'sell' if sale else 'buy'} {abs(quantity)} shares at the open on {session} was "
            f"never filled, and it expired at the close{', so the shares are still held' if sale else ''}. SigmaRail "
            f"got no live price for {ticker} during that session"
            f"{', and its price source was failing for at least part of it' if failing else ''}. "
            + ("If a protective stop was cancelled or reduced for this sale, it is placed again for all the shares "
               "and works from the next session. " if sale else "")
            + "The order isn't carried over: the strategy's next decision decides whether to place a new one. "
            + ("Check that live prices are working before the next session; the price source alert says how." if failing
               else "You don't need to do anything."))


def late_decision_reason(started: datetime) -> str:
    """The recorded reason. Studio knows it, and the alert below, by "must start before 09:25 ET"."""
    return f"the decision started at {started:%H:%M} ET, and it must start before 09:25 ET to trade at the open"


def late_decision_words(session: date, started: datetime) -> str:
    return (f"The strategy made no decision for {session.isoformat()}. The decision started at "
            f"{started:%H:%M} ET, and it must start before 09:25 ET to trade at the open. No new orders "
            "were placed, and protective stops already in place were left as they were. If the engine wasn't running "
            "after the open, a stop price reached in that time may have been missed. The strategy decides again "
            "before the next session. Check whether the server was asleep, paused or overloaded that morning. If you "
            "don't run the server, tell whoever does.")


#: The recorded reason of a session no decision ran for. Studio knows it by "must start before 09:25 ET".
MISSED_DECISION_REASON = ("the engine wasn't running at 09:00 ET, and the decision must start before 09:25 ET to trade "
                          "at the open")


def missed_decision_words(session: date, *, first_start: bool = False) -> str:
    """``first_start``: a person started the deployment after the decision's time that day."""
    if first_start:
        return (f"The strategy made no decision for {session.isoformat()}. The deployment started after 09:00 ET, when "
                "the decision starts, and it must start before 09:25 ET to trade at the open. No orders were placed. "
                "The strategy makes its first decision before the next session. You don't need to do anything.")
    return (f"The strategy made no decision for {session.isoformat()}. SigmaRail's engine wasn't running at 09:00 ET, "
            "when the decision starts, and it must start before 09:25 ET to trade at the open. No new orders were "
            "placed for that session. The cash and positions are kept, and protective stops work again now, but "
            "none could sell while the engine wasn't running. The strategy decides again before the next session. "
            "Check whether the server was off, asleep or paused that morning. If you don't run the server, tell "
            "whoever does.")


def expired_while_down_words(ticker: str, quantity: int, filled: int, session: str) -> str:
    """``quantity`` and ``filled`` are below zero for a sale."""
    side, rest = ("sell" if quantity < 0 else "buy"), abs(quantity) - abs(filled)
    return (f"{ticker}: the order to {side} {abs(quantity)} shares for {session} expired, because its time passed while "
            f"SigmaRail's engine wasn't running. "
            + (f"It had filled {abs(filled)} shares before that; the other {rest} weren't filled" if filled
               else "None of it was filled")
            + (", so those shares are still held" if quantity < 0 else "")
            + ". It won't be filled later: the strategy's next decision decides whether to place a new one. You don't "
            "need to do anything about the order.")


def not_placed_again_words(ticker: str, quantity: int, session: str) -> str:
    return (f"{ticker}: after a restart, SigmaRail couldn't place the order to {'sell' if quantity < 0 else 'buy'} "
            f"{abs(quantity)} shares for {session} again, so it won't be filled. The strategy's next decision decides "
            "whether to place a new one. Tell whoever runs the server: this shouldn't happen.")


def late_stop_words(ticker: str, quantity: int, stop: float, price: float) -> str:
    return (f"{ticker}: a protective stop sold {abs(quantity)} shares late, at {price:.2f}. The stop price is "
            f"{stop:.2f}. The price was already at or below it when SigmaRail's engine started again, so the shares "
            "sold at the first price after the restart, not at the stop. Count the difference as a cost of the engine "
            "being down, not of the strategy.")


__all__ = ["CLOSE_WAIT", "DATA_KEY_ENV", "EXPIRED_WHILE_DOWN", "LAST_FILLS_WAIT", "LATE_STOP",
           "MISSED_DECISION_REASON", "NEVER_FILLED", "NEVER_FILLED_FAILING", "NOT_PLACED_AGAIN", "OUTAGE",
           "PRICE_ASK_DELAY", "PRICE_PASS_EVERY", "PRICE_SOURCE", "PRICE_SOURCE_ENV", "PriceOutage", "SessionClock",
           "expired_while_down_words", "late_decision_reason", "late_decision_words", "late_stop_words",
           "missed_decision_words", "never_filled_words", "not_placed_again_words", "price_source_words", "read_keys"]
