"""Splits and dividends on a paper account (ADR 0150 rules 3 and 8, #1581): what has been applied, what
is still to come, and the alerts' words, agreed in #1581.

Two sources name a split: the morning's list (:mod:`sigmarail_lab.v3.morning_splits`), before the
open, and the session's data file, that evening. Only the list changes the account. The file's
splits are checked against what was applied, so one split is never applied twice. Dividends come
only from the file, and count for the shares held before the open of the day they took effect.

A ticker whose own split can't be read doesn't trade until a later morning's list has it readable
or no longer has it. A ticker held or ordered when it has a stock dividend or a unit split, which a
paper run doesn't apply, never trades again in the run.

:class:`CorporateActions` is saved with the account, in the same file and the same write, so a
restart finds shares, cash and this record in step. Pure Python: nothing here imports LEAN.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any

from sigmarail_lab.v3.morning_splits import BAD_FIGURES

#: A ticker that opens outside these shares of its last close, with no split listed, doesn't trade
#: that day (ADR 0150 rule 3).
FAR_BELOW, FAR_ABOVE = Decimal("0.60"), Decimal("1.70")

#: The alerts' kinds.
SPLITS_UNREAD = "splits_unread"
FAR_OPEN = "far_open"
SPLIT_APPLIED = "split_applied"
SPLIT_NOT_APPLIED = "split_not_applied"
NO_PRICE = "no_price"
LATE_DIVIDEND = "late_dividend"
LATE_SPLIT = "late_split"
SPLIT_UNREADABLE = "split_unreadable"
ACTION_NOT_APPLIED = "action_not_applied"
DIVIDEND_NO_AMOUNT = "dividend_no_amount"

#: The recorded reason of a session whose list couldn't be read.
SPLITS_UNREAD_REASON = "that morning's list of stock splits couldn't be read"


@dataclass
class SessionActions:
    """One session: the shares held before its open, after its splits, and the splits applied then."""

    held: dict[str, int] = field(default_factory=dict)
    splits: dict[str, float] = field(default_factory=dict)


@dataclass
class UnreadSplit:
    """A ticker whose split can't be read. None of its splits from ``since`` on has been applied."""

    since: date
    ex_date: date | None
    reason: str
    #: The last session an alert named it.
    said: date | None = None


@dataclass
class CorporateActions:
    """The account's record. ``through`` is the last day whose splits are applied; the list of a later
    session covers every day after it."""

    through: date
    #: The sessions whose data file hasn't been compared yet, oldest first. One that is in ``settled``
    #: too keeps only the tickers whose split couldn't be read.
    sessions: dict[date, SessionActions] = field(default_factory=dict)
    #: The tickers held before the open of each session already compared.
    settled: dict[date, list[str]] = field(default_factory=dict)
    #: The tickers that don't trade again: their data file listed a split that wasn't applied, or
    #: they had a stock dividend or unit split while held or ordered.
    stopped: set[str] = field(default_factory=set)
    #: The tickers that don't trade until a later list has their split readable or no longer has it.
    unreadable: dict[str, UnreadSplit] = field(default_factory=dict)
    #: The last list's tickers with a stock dividend or unit split that day, held by nobody then: they
    #: don't trade that day, and one ordered is stopped.
    unapplied: dict[str, str] = field(default_factory=dict)
    #: The tickers whose split the last list applied after its own session.
    caught_up: set[str] = field(default_factory=set)
    #: The lines of the sessions index saved with the account and perhaps not written there yet.
    lines: list[dict[str, Any]] = field(default_factory=list)
    #: The tickers that don't trade in ``far_session`` because of their open, and those whose open was fine.
    far_session: date | None = None
    far: set[str] = field(default_factory=set)
    opened: set[str] = field(default_factory=set)
    #: The held tickers an alert named because their data file has no price.
    unpriced: set[str] = field(default_factory=set)
    #: The last session with no readable list.
    unread: date | None = None

    def ask_from(self) -> date:
        """The first day the next list must cover."""
        return min([self.through + timedelta(days=1), *(u.since for u in self.unreadable.values())])

    def first_unapplied(self, ticker: str) -> date:
        """The first day whose splits of the ticker aren't applied."""
        unread = self.unreadable.get(ticker)
        return self.through + timedelta(days=1) if unread is None else unread.since

    def judge_open(self, session: date, ticker: str, price: float, last_close: float | None) -> bool:
        """Note the ticker's first price of the session; True when that newly stops it for the day. A
        ticker with no last close can't be judged, so it isn't."""
        if self.far_session != session:
            self.far_session, self.far, self.opened = session, set(), set()
        if ticker in self.opened or ticker in self.far:
            return False
        if last_close and last_close > 0 and is_far(price, last_close):
            self.far.add(ticker)
            return True
        self.opened.add(ticker)
        return False

    def trades(self, ticker: str, session: date) -> bool:
        """Whether an order of the ticker may fill in that session."""
        return (self.through >= session and not self.blocked(ticker)
                and not (self.far_session == session and ticker in self.far))

    def blocked(self, ticker: str) -> bool:
        """Whether what the list or a data file says of the ticker keeps it from trading."""
        return ticker in self.stopped or ticker in self.unreadable or ticker in self.unapplied

    def note_prices(self, held: Iterable[str], priced: Iterable[str]) -> list[str]:
        """The held tickers with no price in a data file that haven't been named yet. One whose price
        came back is forgotten, so a later gap is named again."""
        missing = set(held) - set(priced)
        new = sorted(missing - self.unpriced)
        self.unpriced = missing
        return new

    def settle(self, session: date, waiting: Collection[str] = ()) -> None:
        """The session's data file has been compared, so it never is again, but for the tickers in
        ``waiting``."""
        held = self.sessions.pop(session).held
        if held:
            self.settled.setdefault(session, sorted(held))
        if waiting:
            self.sessions[session] = SessionActions({t: held[t] for t in sorted(waiting)})

    def held_on(self) -> dict[str, list[str]]:
        """``{session: the tickers held before its open}``."""
        held = {**{d: sorted(s.held) for d, s in self.sessions.items()}, **self.settled}
        return {d.isoformat(): tickers for d, tickers in sorted(held.items()) if tickers}

    def to_json(self) -> dict[str, Any]:
        return {"through": self.through.isoformat(),
                "sessions": {d.isoformat(): {"held": s.held, "splits": s.splits} for d, s in self.sessions.items()},
                "settled": {d.isoformat(): tickers for d, tickers in self.settled.items()},
                "stopped": sorted(self.stopped), "far_session": _iso(self.far_session), "far": sorted(self.far),
                "opened": sorted(self.opened), "unpriced": sorted(self.unpriced), "unread": _iso(self.unread),
                "unreadable": {t: {"since": u.since.isoformat(), "ex_date": _iso(u.ex_date), "reason": u.reason,
                                   "said": _iso(u.said)} for t, u in sorted(self.unreadable.items())},
                "unapplied": self.unapplied, "caught_up": sorted(self.caught_up), "lines": self.lines}

    @classmethod
    def from_json(cls, saved: Mapping[str, Any]) -> CorporateActions:
        return cls(
            through=date.fromisoformat(saved["through"]),
            sessions={date.fromisoformat(d): SessionActions(
                {t: int(q) for t, q in s["held"].items()}, {t: float(r) for t, r in s["splits"].items()})
                for d, s in sorted(saved["sessions"].items())},
            settled={date.fromisoformat(d): list(tickers) for d, tickers in sorted(saved["settled"].items())},
            stopped=set(saved["stopped"]), far_session=_date(saved["far_session"]), far=set(saved["far"]),
            opened=set(saved["opened"]), unpriced=set(saved["unpriced"]), unread=_date(saved["unread"]),
            unreadable={t: UnreadSplit(date.fromisoformat(u["since"]), _date(u["ex_date"]), u["reason"], _date(u["said"]))
                        for t, u in saved["unreadable"].items()},
            unapplied=dict(saved["unapplied"]), caught_up=set(saved["caught_up"]), lines=list(saved["lines"]))


def _iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def _date(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


def _share_of(price: float, last_close: float) -> Decimal:
    return Decimal(str(price)) / Decimal(str(last_close))


def is_far(price: float, last_close: float) -> bool:
    return not FAR_BELOW <= _share_of(price, last_close) <= FAR_ABOVE


def _percent(price: float, last_close: float) -> str:
    """To one decimal, away from the limit, so 59.96% never reads as 60.0%."""
    share = _share_of(price, last_close)
    return str((share * 100).quantize(Decimal("0.1"), ROUND_FLOOR if share < 1 else ROUND_CEILING))


def _shares(quantity: int) -> str:
    return f"{quantity} share{'' if quantity == 1 else 's'}"


def splits_unread_words(session: date) -> str:
    return (f"Nothing trades for this strategy on {session.isoformat()}. SigmaRail couldn't read that morning's list of "
            "stock splits, and without it a split can't be told from a real change in price. No order fills that day, "
            "and no protective stop sells, even if its price is reached. The cash and positions are kept. SigmaRail "
            "asks again before the next session, for every day it still needs. If this happens again, tell whoever "
            "runs the server.")


def far_open_words(ticker: str, session: date, price: float, last_close: float, held: int, stop: float | None) -> str:
    words = (f"{ticker} doesn't trade on {session.isoformat()}. It opened at ${price:.2f}, which is "
             f"{_percent(price, last_close)}% of its last close of ${last_close:.2f}, and no split is listed for it. "
             "SigmaRail doesn't trade a stock that day if it opens below 60% or above 170% of its last close with no "
             "split listed, because the stock may have split. ")
    if not held:
        return words + "You don't need to do anything."
    words += f"The strategy still holds {_shares(held)}. "
    if stop is not None:
        words += (f"Its protective stop at ${stop:.2f} doesn't act that day: it won't sell, even if the price is "
                  "below it. ")
    return words + (f"Check whether {ticker} split. If it did, tell whoever runs the server before the next session, "
                    "because the strategy's share count and any stop don't include the split. If it didn't, you don't "
                    "need to do anything.")


def split_applied_words(ticker: str, session: date, new_rate: float, old_rate: float, before: int, after: int,
                        stop_before: float | None, stop_after: float | None) -> str:
    words = (f"{ticker}: a {new_rate:g}-for-{old_rate:g} split took effect on {session.isoformat()}. The strategy now "
             f"holds {_shares(after)} instead of {before}. ")
    if stop_before is not None and stop_after is not None:
        words += f"Its protective stop is now ${stop_after:.2f} instead of ${stop_before:.2f}. "
    return words + "This isn't a trade: nothing was bought or sold. You don't need to do anything."


def split_not_applied_words(ticker: str, session: date) -> str:
    return (f"{ticker}: the data file for {session.isoformat()} lists a split that hasn't been applied to this "
            f"strategy's account, so its share count may be wrong. SigmaRail has stopped trading {ticker} for the rest "
            "of this run. No order in it fills, and any protective stop no longer sells, even if its price is reached. "
            "Tell whoever runs the server.")


def no_shares_left_words(ticker: str, session: date, new_rate: float, old_rate: float, before: int,
                         cash: float | None) -> str:
    """``cash`` is what the split added; None when it isn't known, for want of a price."""
    added = (f"${cash:.2f} was added to its cash instead." if cash is not None else
             f"No cash was added, because SigmaRail has no price for {ticker}.")
    return (f"{ticker}: a {new_rate:g}-for-{old_rate:g} split took effect on {session.isoformat()}. The strategy's "
            f"{_shares(before)} came to less than one new share, so it now holds none. {added} This isn't a trade: no "
            "order was placed. You don't need to do anything.")


def split_unreadable_words(ticker: str, session: date, unread: UnreadSplit, held: int, stop: float | None,
                           orders: Iterable[int]) -> str:
    """``orders``: the shares of each order waiting in the ticker, below zero for a sale."""
    if unread.ex_date is None:  # which of a split or a stock dividend it is isn't known either
        reason, counted = "A split or stock dividend is listed for it with a date that can't be read", "it"
    else:
        on, counted = f"on {unread.ex_date.isoformat()}", "the split"
        reason = (f"The split listed for it {on} has figures that can't be read" if unread.reason == BAD_FIGURES else
                  f"Two different splits are listed for it {on}")
    words = (f"{ticker} doesn't trade on {session.isoformat()}. {reason}, so SigmaRail can't apply it. Other stocks "
             "aren't affected. ")
    if held:
        words += f"The strategy still holds {_shares(held)}, and that count doesn't include {counted}. "
        if stop is not None:
            words += (f"Its protective stop at ${stop:.2f} doesn't act that day: it won't sell, even if its price is "
                      "reached. ")
    for quantity in orders:
        words += f"Its order to {'buy' if quantity > 0 else 'sell'} {_shares(abs(quantity))} doesn't fill that day. "
    return words + ("Tell whoever runs the server before the next session." if held else
                    "You don't need to do anything.")


def action_not_applied_words(ticker: str, action: str, session: date, held: int, stop: float | None) -> str:
    words = f"{ticker}: a {action} is listed for {session.isoformat()}. A paper run doesn't apply one, so "
    stopped = f"SigmaRail has stopped trading {ticker} for the rest of this run. "
    if not held:
        return (words + stopped + "The strategy holds none of it, and its order doesn't fill. You don't need to do "
                "anything.")
    words += f"the strategy's count of {_shares(held)} may be wrong. {stopped}No order in it fills. "
    if stop is not None:
        words += f"Its protective stop at ${stop:.2f} no longer sells, even if its price is reached. "
    return words + f"The shares stay in the account. To trade {ticker} again, start a new paper run."


def dividend_no_amount_words(ticker: str, session: date) -> str:
    return (f"{ticker}: a dividend is listed for {session.isoformat()}, but its amount isn't known. No cash is added "
            "for it. If the amount arrives later, another alert says so, but it isn't added to this run's cash. You "
            "don't need to do anything now.")


def late_dividend_words(ticker: str, session: str) -> str:
    return (f"{ticker}: a dividend for {session} arrived after that day's data file was written. The file isn't "
            "changed, so the dividend isn't added to this strategy's cash. Using the corrected data means starting a "
            "new paper run.")


def late_split_words(ticker: str, session: str) -> str:
    return (f"{ticker}: a split for {session} arrived after that day's data file was written. The file isn't "
            "changed. Using the corrected data means starting a new paper run.")


def no_price_words(ticker: str, session: date, held: int, last_close: float) -> str:
    return (f"{ticker}: there is no price for {session.isoformat()}, and the strategy holds {_shares(held)}. SigmaRail "
            f"values them at the last close it has, ${last_close:.2f}, so the account's value may be out of date. "
            f"Check whether {ticker} was renamed or stopped trading. If it was, tell whoever runs the server.")


__all__ = ["ACTION_NOT_APPLIED", "DIVIDEND_NO_AMOUNT", "FAR_OPEN", "LATE_DIVIDEND", "LATE_SPLIT", "NO_PRICE",
           "SPLITS_UNREAD", "SPLITS_UNREAD_REASON", "SPLIT_APPLIED", "SPLIT_NOT_APPLIED", "SPLIT_UNREADABLE",
           "CorporateActions", "SessionActions", "UnreadSplit", "action_not_applied_words", "dividend_no_amount_words",
           "far_open_words", "is_far", "late_dividend_words", "late_split_words", "no_price_words",
           "no_shares_left_words", "split_applied_words", "split_not_applied_words", "split_unreadable_words",
           "splits_unread_words"]
