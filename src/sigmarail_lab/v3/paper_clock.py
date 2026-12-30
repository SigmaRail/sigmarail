"""When a paper session asks for prices and when it closes (ADR 0150 rule 3, ADR 0156, #1579).

Pure Python: the LEAN algorithm calls it on a schedule, and the tests with made-up times. Times
have time zones, and a minute is named by its end.

* :class:`SessionClock` says what one scheduled call does: ask for the minute that just finished,
  end the session's minutes, or settle its orders.
* :class:`PriceOutage` says when the price source has been silent for a ticker long enough to
  alert, once until that ticker is answered for again.
* The rest are the alerts' words, agreed in #1579, and those about a restart in #1580.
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
RESULTS_NOT_SAVED = "results_not_saved"
CLOSE_UNPRICED = "close_unpriced"


class SessionClock:
    """One session, from its open to its close as given (an early close included)."""

    def __init__(self, session_open: datetime, session_close: datetime) -> None:
        self.open, self.close = session_open, session_close
        self.asked: datetime | None = None  # the last minute asked for
        self.ended: datetime | None = None
        self.settled = False
        #: Each ticker's bar of this session that LEAN's price was last set from.
        self.bars: dict[str, Any] = {}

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


def _day(day: date) -> str:
    """A date as Studio writes one: 4 Jun 2025."""
    return f"{day.day} {day:%b %Y}"


def price_source_words(tickers: list[str]) -> str:
    return (f"SigmaRail has had no answer from its live price source for five minutes for: {_named(tickers)}. Until "
            "prices come back, orders and protective stops for these stocks can't fill, and a stop price reached in "
            "the meantime can be missed. SigmaRail keeps asking each minute. Check that the server is online, that "
            "the price provider has no outage, and that the key for market prices still works. If you don't run the "
            "server, tell whoever does.")


def results_not_saved_words(ticker: str, since: datetime) -> str:
    """The first order or fill line the sessions index didn't take (ADR 0161 rule 4); ``since`` is New York's time."""
    return (f"{ticker}: SigmaRail couldn't save an order or fill to this strategy's record, and since "
            f"{since:%H:%M} ET on {_day(since.date())} nothing more of its account is saved. The strategy is still "
            "running: it places orders and takes fills, and its protective stops still work, but none of that is "
            "recorded. Saving starts again only when the deployment is started again, and it then starts from the "
            "account as it was last saved, without the orders and fills since. Check that the server's disk isn't "
            "full and that the deployment's results folder can be written, then start the deployment again. If you "
            "don't run the server, tell whoever does.")


def close_unpriced_words(session: date, reason: str | None, tickers: list[str]) -> str:
    """A session that ended with its close unpriced (ADR 0161 rule 1). ``reason`` is ``splits_unread``,
    ``share_count`` or ``no_bar``, with the held tickers it is about; None when no price ask at or after
    the close was answered in full, and why isn't known here."""
    words = (f"The strategy's account has no closing value for {_day(session)}, so that session is missing from "
             "its record of equity and cash. ")
    named, verb = _named(tickers), "is" if len(tickers) == 1 else "are"
    if reason == "splits_unread":
        words += ("SigmaRail couldn't get that day's list of splits, so it can't tell whether a closing price is for "
                  "shares as they were before a split or after it. ")
        act = "If this happens again, tell whoever runs the server."
    elif reason == "share_count":
        words += (f"{named} {verb} held and {'has' if len(tickers) == 1 else 'have'} a split or stock dividend that "
                  "SigmaRail couldn't apply, so the number of shares held is in doubt. ")
        act = (f"Every later session is missing too while {named} {verb} held. The alert about the split or stock "
               "dividend says what to check.")
    elif reason == "no_bar":
        words += f"{named} {verb} held, and SigmaRail's live price source had no trade in {named} that session. "
        act = (f"If the next session is missing too, check whether {named} {'was' if len(tickers) == 1 else 'were'} "
               "renamed or stopped trading, and tell whoever runs the server.")
    else:
        words += ("SigmaRail had no full set of prices from after the close: the deployment wasn't running then, or "
                  "the live price source didn't answer for every stock held. ")
        act = ("Check that the server was running at the close and that live prices are working. If you don't run the "
               "server, tell whoever does.")
    return (words + "A closing value is recorded only when every stock held has a price from that session and the "
            "number of shares held is known. A session that was missed can't be added later. Orders and protective "
            "stops go on as before. " + act)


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


#: The recorded reason of a session no decision ran for. Studio knows it, and the alerts below, by
#: "wasn't running at 09:00 ET" and "started after 09:00 ET".
#: It is also the reason of a decision that couldn't begin, because its note couldn't be written,
#: such as on a full disk: a restart can't tell that from an engine that wasn't running.
MISSED_DECISION_REASON = ("the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the "
                          "decision, and a missed decision isn't made later")


def missed_decision_words(session: date, *, first_start: bool = False) -> str:
    """``first_start``: a person started the deployment after the decision's time that day."""
    if first_start:
        return (f"The strategy made no decision for {session.isoformat()}. The deployment started after 09:00 ET, when "
                "the decision is made, and a decision missed then isn't made later. No orders were placed. The "
                "strategy makes its first decision before the next session. You don't need to do anything.")
    return (f"The strategy made no decision for {session.isoformat()}. SigmaRail's engine wasn't running at 09:00 ET, "
            "when the decision is made, or couldn't begin the decision, and a decision missed then isn't made later. "
            "No new orders were placed for that session. The cash and positions are kept. Protective stops work again now, but none could sell "
            "while the engine wasn't running. The strategy decides again before the next session. If you didn't stop "
            "it, check whether the server was off, asleep or paused that morning, or its disk was full. If you "
            "don't run the server, tell whoever does.")


#: The recorded reason of a session a stop and sell waited through (ADR 0150 rule 4, #1582). Studio
#: knows it, and the alert below, by "a stop and sell was waiting".
SALE_WAITING_REASON = "a stop and sell was waiting, so the strategy made no decision"


def sale_waiting_words(session: date) -> str:
    return (f"The strategy made no decision for {session.isoformat()}, because a stop and sell was waiting. No new "
            "orders were placed for that session. Another alert says when the stop and sell ends and what it sold. "
            "You don't need to do anything.")


#: The recorded reason of a decision that began and never finished. Studio knows it, and the alert
#: below, by "stopped while the strategy was deciding".
UNFINISHED_DECISION_REASON = ("the engine stopped while the strategy was deciding, and an unfinished decision isn't "
                              "made again")


def unfinished_decision_words(session: date) -> str:
    return (f"The strategy made no decision for {session.isoformat()}. SigmaRail's engine stopped while the strategy "
            "was deciding, and an unfinished decision isn't made again. No new orders were placed for that session. "
            "The cash and positions are kept. Protective stops work again now, but none could sell while the engine "
            "wasn't running. The strategy decides again before the next session. If someone pressed Stop at that "
            "time, you don't need to do anything. If not, tell whoever runs the server, because the next decision may "
            "stop the same way.")


def interrupted_decision_words(session: date) -> str:
    """Studio knows it by "stopped after the strategy decided"."""
    return (f"SigmaRail's engine stopped after the strategy decided for {session.isoformat()}, before that decision "
            "was fully recorded. The decision isn't made again, and some or all of its orders may not have been "
            "placed. An order that was saved is placed again, unless its time has passed or SigmaRail can't place it; "
            "either then has its own alert. "
            "The cash and positions are kept. Protective stops work again now, but none could sell while the engine "
            "wasn't running. The strategy decides again before the next session. If this happens again, tell whoever "
            "runs the server.")


def _shares(quantity: int) -> str:
    return f"{abs(quantity)} share{'' if abs(quantity) == 1 else 's'}"


def expired_while_down_words(ticker: str, quantity: int, filled: int, session: str) -> str:
    """``quantity`` and ``filled`` are below zero for a sale."""
    side, rest = ("sell" if quantity < 0 else "buy"), abs(quantity) - abs(filled)
    return (f"{ticker}: the order to {side} {_shares(quantity)} for {session} expired, because its time passed while "
            f"SigmaRail's engine wasn't running. "
            + (f"It had filled {_shares(filled)} before that; the other {rest} {'wasn' if rest == 1 else 'weren'}'t filled"
               if filled else "None of it was filled")
            + (", so those shares are still held" if quantity < 0 else "")
            + ". It won't be filled later: the strategy's next decision decides whether to place a new one. You don't "
            "need to do anything.")


def not_placed_again_words(ticker: str, quantity: int, session: str) -> str:
    """``quantity`` is below zero for a sale."""
    sale = quantity < 0
    return (f"{ticker}: after a restart, SigmaRail couldn't place the order to {'sell' if sale else 'buy'} "
            f"{_shares(quantity)} for {session} again, so it won't be filled."
            f"{' Those shares are still held.' if sale else ''} The strategy's next decision decides whether to place "
            "a new one. Tell whoever runs the server: this shouldn't happen.")


def stop_not_placed_again_words(ticker: str, sold: int, rest: int) -> str:
    """A protective stop that had ``sold`` in part; Studio knows it by "a protective stop had sold"."""
    return (f"{ticker}: a protective stop had sold {_shares(sold)} before a restart, and SigmaRail couldn't place it "
            f"again for the other {abs(rest)}. SigmaRail places a new stop for what is still held, usually within a "
            "minute, and the new stop can sell in the same session. If it can't be placed either, another alert says "
            "what happened. You don't need to do anything.")


def late_stop_words(ticker: str, quantity: int, stop: float, price: float) -> str:
    return (f"{ticker}: a protective stop sold {_shares(quantity)} late, at ${price:.2f}. Its stop price is "
            f"${stop:.2f}. The market was open while SigmaRail's engine wasn't running, and the first price after it "
            "started again was already at or below the stop, so the shares sold at that price. The stop might "
            "otherwise have sold sooner and at a better price. Count this against the engine being down, not the "
            "strategy. You don't need to do anything.")


__all__ = ["CLOSE_WAIT", "DATA_KEY_ENV", "EXPIRED_WHILE_DOWN", "LAST_FILLS_WAIT", "LATE_STOP",
           "MISSED_DECISION_REASON", "NEVER_FILLED", "NEVER_FILLED_FAILING", "NOT_PLACED_AGAIN", "OUTAGE",
           "PRICE_ASK_DELAY", "PRICE_PASS_EVERY", "PRICE_SOURCE", "PRICE_SOURCE_ENV", "PriceOutage", "SALE_WAITING_REASON",
           "SessionClock", "UNFINISHED_DECISION_REASON", "expired_while_down_words", "interrupted_decision_words", "late_decision_reason",
           "late_decision_words", "late_stop_words", "missed_decision_words", "never_filled_words", "not_placed_again_words",
           "price_source_words", "read_keys", "sale_waiting_words", "stop_not_placed_again_words", "unfinished_decision_words"]
