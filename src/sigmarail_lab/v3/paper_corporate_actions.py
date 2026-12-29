"""The engine's side of splits and dividends on a paper account (ADR 0150 rules 3 and 8, #1581).

:class:`AccountActions` changes the account; what it has done is :mod:`sigmarail_lab.v3.paper_actions`'
record, saved in the same write as the account, so each split and dividend counts once whatever
stops the engine.

A morning starts with the runner's list of splits (:meth:`AccountActions.morning`). Until it is read
nothing decides and nothing fills. Each split changes the shares, the resting stop, the waiting
sales and the prices the next decision compares with. A session's data file comes that evening:
the next decision that reads it (:meth:`AccountActions.settle_files`) adds its dividends to cash
and checks its splits against those applied. It never applies one.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from sigmarail_lab.v3 import paper_actions as words
from sigmarail_lab.v3.live_protection import BEFORE_OPEN_DEADLINE
from sigmarail_lab.v3.minute_fills import PROTECTIVE_STOP
from sigmarail_lab.v3.morning_splits import ListedSplit, read_list
from sigmarail_lab.v3.paper_account import USD, PaperAccount
from sigmarail_lab.v3.paper_actions import CorporateActions, SessionActions

#: How far a data file's split ratio may be from the one applied and still be the same split.
SAME_RATIO = 0.01
#: How far a resting stop may be from the strategy's: an order's price is rounded to the cent.
SAME_STOP = 0.01


class AccountActions:
    def __init__(self, algorithm: Any, account: PaperAccount, project: Path) -> None:
        self.algorithm, self.account, self.project = algorithm, account, project
        self._closes: tuple[date | None, dict[str, float]] = (None, {})

    @property
    def record(self) -> CorporateActions | None:
        return self.account.actions

    # ----- the morning's splits ------------------------------------------------

    def settled(self, today: date) -> bool:
        """Whether today's splits are applied, or known to be unreadable for the day."""
        record = self.record
        return record is not None and (record.through >= today or record.unread == today
                                       or self.algorithm._opening_on(today) is None)

    def morning(self, now: datetime) -> bool:
        """Apply the day's list once it is there; whether the day is settled. A list still missing at
        the decision's deadline leaves the day without trading."""
        today, record = now.date(), self.record
        if record is None or self.settled(today):
            return record is not None
        splits = read_list(self.project, today, date.fromordinal(record.through.toordinal() + 1))
        if splits is not None:
            self._apply(today, splits)
        elif now.time() < time(*BEFORE_OPEN_DEADLINE):
            return False
        else:
            record.unread = today
            self.account.save()
        return True

    def unread(self, session: date) -> bool:
        return self.record is not None and self.record.unread == session

    def _apply(self, today: date, splits: Iterable[ListedSplit]) -> None:
        """Every split since the last list, each at the first session it is in force. Saved in one
        write: an error on the way leaves the file as it was, with none of them applied."""
        algorithm, record, alerts = self.algorithm, self.record, []
        self.account.holding_saves = True
        algorithm._settle_orders(today)  # an earlier session's order ends in the shares it was placed in
        waiting, day = list(splits), record.through
        while (day := algorithm._trading_day_after(day)) <= today:
            due: dict[str, tuple[float, float]] = {}
            for split in (s for s in waiting if s.ex_date <= day):
                new, old = due.get(split.ticker, (1.0, 1.0))
                due[split.ticker] = new * split.new_rate, old * split.old_rate
            waiting = [s for s in waiting if s.ex_date > day]
            for ticker, (new, old) in sorted(due.items()):
                alert = self._split(day, ticker, new, old)
                if alert is not None:
                    alerts.append((ticker, day, alert))
            record.sessions[day] = SessionActions(self._held(), {t: new / old for t, (new, old) in due.items()})
        record.through = today
        self.account.holding_saves = False
        algorithm._save_state()
        for ticker, day, text in alerts:
            algorithm._alert(words.SPLIT_APPLIED, text, ticker=ticker, session=day.isoformat())

    def _split(self, day: date, ticker: str, new: float, old: float) -> str | None:
        """One ticker's split; the alert's words when shares were held."""
        algorithm, desk, factor = self.algorithm, self._desk(), old / new
        before, stop_before = desk.held(ticker), desk.stop_price(ticker)
        # The protection moves the resting stop itself: LEAN's copy of it keeps the old shares.
        rescaled = algorithm._rescale_open_orders(ticker, factor, stops=False)
        if before:
            reference = algorithm._apply_lean_split(ticker, day, factor, priced_after=self._priced_since(day, ticker))
        algorithm._note_split(ticker, new / old, rescaled, day.isoformat())
        if not before:
            return None
        after = desk.held(ticker)
        algorithm._corporate_actions.append({
            "session": day.isoformat(), "symbol": ticker, "type": "split", "split_factor": factor,
            "reference_price": reference, "quantity_after": after, "cash_after": self._cash()})
        algorithm._count_record_bytes(algorithm._corporate_actions[-1])
        return words.split_applied_words(ticker, day, new, old, before, after, stop_before, desk.stop_price(ticker))

    def _priced_since(self, day: date, ticker: str) -> bool:
        """Whether LEAN's price is from that session or later, so already in new shares: the engine
        ran through a day whose list it couldn't read."""
        record = self.record
        return (record.far_session is not None and record.far_session >= day
                and ticker in record.opened | record.far)

    # ----- the session ---------------------------------------------------------

    def fills(self, order: Mapping[str, Any], today: date) -> bool:
        """Whether the order may fill today. After a split, a resting stop still at its old price waits
        until the protection has moved it."""
        record, ticker = self.record, order["symbol"]
        if record is None or not record.trades(ticker, today):
            return False
        if order["order_type"] != PROTECTIVE_STOP or not any(ticker in s.splits for s in record.sessions.values()):
            return True
        stop = self._desk().stop_price(ticker)
        return stop is not None and math.isclose(order["stop"], stop, rel_tol=SAME_STOP)

    def judge_open(self, today: date, ticker: str, price: float, *, lean_price: float) -> None:
        """A ticker's first price of the session, before any order can fill on it. Its last close is
        the previous session's data file's; without one, LEAN's price from before this one."""
        record = self.record
        if record.far_session == today and ticker in record.opened | record.far:
            return
        known, last_close = record.sessions.get(today), None
        # Not judged when nothing trades anyway, or when the move is the listed split's.
        if record.through >= today and (known is None or ticker not in known.splits):
            last_close = self._last_closes(today).get(ticker) or lean_price
        if record.judge_open(today, ticker, price, last_close):
            desk = self._desk()
            self.account.save()
            self.algorithm._alert(words.FAR_OPEN, words.far_open_words(
                ticker, today, price, last_close, desk.held(ticker), desk.stop_price(ticker)),
                ticker=ticker, session=today.isoformat())

    def _last_closes(self, today: date) -> dict[str, float]:
        """The closes in the previous session's data file, read once a day."""
        if self._closes[0] != today:
            hours = self.algorithm.Securities[self.algorithm._anchor].Exchange.Hours
            previous = hours.GetPreviousTradingDay(datetime(today.year, today.month, today.day)).date()
            document = self.algorithm._session_document(previous)
            bars = {} if document is None else document["bars"].get(previous.isoformat()) or {}
            self._closes = (today, {t: float(b["closeunadj"]) for t, b in bars.items()
                                    if b is not None and b.get("closeunadj") is not None})
        return self._closes[1]

    # ----- the sessions' data files --------------------------------------------

    def settle_files(self, previous: date) -> None:
        """Take each finished session's data file once, oldest first. A session whose file can't be
        read stays to be settled."""
        algorithm, record, alerts = self.algorithm, self.record, []
        self.account.holding_saves = True
        for day in sorted(d for d in record.sessions if d <= previous):
            document = algorithm._session_document(day)
            if document is None:
                continue
            as_of, session = day.isoformat(), record.sessions[day]
            listed = document["actions"].get(as_of) or {}
            for ticker, held in sorted(session.held.items()):
                rows = listed.get(ticker) or ()
                splits = [row["value"] for row in rows if row["action"] == "split"]
                if splits and not _was_applied(splits, session.splits.get(ticker)):
                    record.stopped.add(ticker)
                    alerts.append((words.SPLIT_NOT_APPLIED, ticker, day, words.split_not_applied_words(ticker, day)))
                for row in rows:
                    if row["action"] == "dividend":
                        self._pay(day, ticker, held, row["value"])
            if day < previous:  # the decision takes its own data date's benchmark
                algorithm._take_benchmark(as_of, document["benchmark"].get(as_of))
            else:
                bars = document["bars"].get(as_of) or {}
                priced = {t for t, bar in bars.items() if bar is not None and bar.get("closeunadj") is not None}
                held_now = self._held()
                for ticker in record.note_prices(held_now, priced):
                    alerts.append((words.NO_PRICE, ticker, day, words.no_price_words(
                        ticker, day, held_now[ticker], algorithm._price_without_bar(ticker))))
            del record.sessions[day]
        self.account.holding_saves = False
        self.account.save()
        for kind, ticker, day, text in alerts:
            algorithm._alert(kind, text, ticker=ticker, session=day.isoformat())

    def _pay(self, day: date, ticker: str, held: int, value: float | None) -> None:
        """A dividend, in cash, for the shares held before the open of the day it took effect."""
        algorithm = self.algorithm
        if value is None:
            algorithm.Log(f"SigmaRail v3: {ticker}: the dividend of {day.isoformat()} has no amount, so none is added")
            return
        algorithm.Portfolio.CashBook[USD].AddAmount(held * float(value))
        algorithm.Portfolio.InvalidateTotalPortfolioValue()
        algorithm._corporate_actions.append({
            "session": day.isoformat(), "symbol": ticker, "type": "dividend", "distribution": float(value),
            "reference_price": None, "quantity_after": held, "cash_after": self._cash()})
        algorithm._count_record_bytes(algorithm._corporate_actions[-1])

    # ----- the account ---------------------------------------------------------

    def _desk(self) -> Any:
        return self.algorithm._live_protection().desk

    def _held(self) -> dict[str, int]:
        desk = self._desk()
        return {ticker: held for ticker in desk.tickers() if (held := desk.held(ticker))}

    def _cash(self) -> float:
        return float(self.algorithm.Portfolio.CashBook[USD].Amount)


def _was_applied(values: Iterable[float | None], applied: float | None) -> bool:
    """Whether the data file's splits are the one applied. A split of unknown size is, when any was."""
    if applied is None:
        return False
    known = list(values)
    return None in known or math.isclose(math.prod(known), applied, rel_tol=SAME_RATIO)


__all__ = ["AccountActions"]
