"""The engine's side of splits and dividends on a paper account (ADR 0150 rules 3 and 8, #1581).

:class:`AccountActions` changes the account; what it has done is :mod:`sigmarail_lab.v3.paper_actions`'
record, saved in the same write as the account, so each split and dividend counts once whatever
stops the engine.

A morning starts with the runner's list of splits (:meth:`AccountActions.morning`). Until it is read
nothing decides and nothing fills. Each split changes the shares, the resting stop, the waiting
sales and the prices the next decision compares with. A session's data file comes that evening:
the next decision that reads it (:meth:`AccountActions.settle_files`) adds its dividends to cash
and checks its splits against those applied. It never applies one.

A ticker whose own split can't be read, or that has a stock dividend or a unit split, doesn't trade
(:mod:`sigmarail_lab.v3.paper_actions`); the other tickers do.
"""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sigmarail_lab.v3 import paper_actions as words
from sigmarail_lab.v3.live_protection import BEFORE_OPEN_DEADLINE
from sigmarail_lab.v3.minute_fills import PROTECTIVE_STOP
from sigmarail_lab.v3.morning_splits import MorningList, read_list
from sigmarail_lab.v3.order_records import is_open
from sigmarail_lab.v3.paper_account import USD, PaperAccount
from sigmarail_lab.v3.paper_actions import CorporateActions, SessionActions, UnreadSplit

#: How far a data file's split ratio may be from the one applied and still be the same split.
SAME_RATIO = 0.01
#: How far a resting stop may be from the strategy's: an order's price is rounded to the cent.
SAME_STOP = 0.01


class AccountActions:
    def __init__(self, algorithm: Any, account: PaperAccount, project: Path) -> None:
        self.algorithm, self.account, self.project = algorithm, account, project
        self._closes: tuple[date | None, dict[str, float]] = (None, {})
        #: An error left the account changed in part: nothing is saved, filled or applied any more.
        self._broken = False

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
        if self._broken:
            return False
        listed = read_list(self.project, today, record.ask_from())
        if listed is not None:
            self._apply(today, listed)
        elif now.time() < time(*BEFORE_OPEN_DEADLINE):
            return False
        else:
            record.unread = today
            self.account.save()
        return True

    def unread(self, session: date) -> bool:
        return self.record is not None and self.record.unread == session

    def _apply(self, today: date, listed: MorningList) -> None:
        """Every split since the last list, each at the first session it is in force. Saved in one write."""
        with self._whole("the morning's splits"):
            alerts = self._take(today, listed)
        self.algorithm._save_state()
        self._write_lines()
        for kind, ticker, day, text in alerts:
            self.algorithm._alert(kind, text, ticker=ticker, session=day.isoformat())

    def _take(self, today: date, listed: MorningList) -> list[tuple[str, str, date, str]]:
        algorithm, record, alerts = self.algorithm, self.record, []
        algorithm._settle_orders(today)  # an earlier session's order ends in the shares it was placed in
        through, unread = record.through, _unread_splits(record, listed)
        # What was taken already is listed again while another ticker's split still can't be read.
        waiting = [s for s in listed.splits
                   if s.ticker not in unread and s.ex_date >= record.first_unapplied(s.ticker)]
        actions = [a for a in listed.unapplied if a.ex_date >= record.first_unapplied(a.ticker)]
        record.unapplied, record.caught_up = {}, set()
        day = min([through, *(item.ex_date - timedelta(days=1) for item in (*waiting, *actions))])
        while (day := algorithm._trading_day_after(day)) <= today:
            due: dict[str, tuple[float, float]] = {}
            for split in (s for s in waiting if s.ex_date <= day):
                new, old = due.get(split.ticker, (1.0, 1.0))
                due[split.ticker] = new * split.new_rate, old * split.old_rate
            waiting = [s for s in waiting if s.ex_date > day]
            for ticker, (new, old) in sorted(due.items()):
                alert = self._split(day, ticker, new, old)
                if alert is not None:
                    alerts.append((words.SPLIT_APPLIED, ticker, day, alert))
            ratios = {t: new / old for t, (new, old) in due.items()}
            if day < today:
                record.caught_up |= set(due)
            held = self._held()
            for action in (a for a in actions if a.ex_date <= day):
                if action.ticker in held and action.ticker not in record.stopped:
                    alerts.append(self._stop_for_action(day, action.ticker, action.action))
                elif day == today:
                    record.unapplied[action.ticker] = action.action
            actions = [a for a in actions if a.ex_date > day]
            if day <= through:
                self._note_late_splits(day, ratios)
            else:
                record.sessions[day] = SessionActions(held, ratios)
        record.unreadable, record.through = unread, today
        return alerts

    def _note_late_splits(self, day: date, ratios: Mapping[str, float]) -> None:
        """A split applied after its session: the sessions since, not settled yet, count it. The
        ticker hasn't traded since, so each held what is held now."""
        held = self._held()
        for session, kept in self.record.sessions.items():
            if session == day:
                kept.splits.update(ratios)
            if session >= day:
                for ticker in kept.held.keys() & ratios.keys():
                    kept.held[ticker] = held.get(ticker, 0)

    def _stop_for_action(self, day: date, ticker: str, action: str) -> tuple[str, str, date, str]:
        """Stop a ticker for the rest of the run, for a stock dividend or unit split; its alert."""
        desk = self._desk()
        self.record.stopped.add(ticker)
        return (words.ACTION_NOT_APPLIED, ticker, day, words.action_not_applied_words(
            ticker, action, day, desk.held(ticker), desk.stop_price(ticker)))

    def check_orders(self, now: datetime) -> None:
        """Once the day's decision has placed its orders: say of each ticker held or ordered that its
        split can't be read, and stop one ordered on the day of an action that isn't applied."""
        today, record = now.date(), self.record
        self._write_lines()  # those of a process that stopped before it could
        if record is None or record.through != today or now.time() < time(*BEFORE_OPEN_DEADLINE):
            return
        desk, alerts = self._desk(), []
        orders: dict[str, list[int]] = {}
        for order in self.algorithm._orders.values():
            if order["order_type"] != PROTECTIVE_STOP and is_open(order):
                orders.setdefault(order["symbol"], []).append(int(order["quantity"]))
        for ticker, unread in record.unreadable.items():
            held = desk.held(ticker)
            if ticker in record.stopped or unread.said == today or not (held or ticker in orders):
                continue
            unread.said = today
            alerts.append((words.SPLIT_UNREADABLE, ticker, today, words.split_unreadable_words(
                ticker, today, unread, held, desk.stop_price(ticker), orders.get(ticker, ()))))
        for ticker, action in record.unapplied.items():
            if ticker in orders and ticker not in record.stopped:
                alerts.append(self._stop_for_action(today, ticker, action))
        if alerts:
            self.account.save()
        for kind, ticker, day, text in alerts:
            self.algorithm._alert(kind, text, ticker=ticker, session=day.isoformat())

    def _split(self, day: date, ticker: str, new: float, old: float) -> str | None:
        """One ticker's split; the alert's words when shares were held."""
        algorithm, desk, factor = self.algorithm, self._desk(), old / new
        before, stop_before, cash = desk.held(ticker), desk.stop_price(ticker), self._cash()
        # The protection moves the resting stop itself: LEAN's copy of it keeps the old shares.
        rescaled = algorithm._rescale_open_orders(ticker, factor, stops=False)
        if before:
            reference = algorithm._apply_lean_split(ticker, day, factor, priced_after=self._priced_since(day, ticker))
        algorithm._note_split(ticker, new / old, rescaled, day.isoformat())
        if not before:
            return None
        after = desk.held(ticker)
        self._record({
            "session": day.isoformat(), "symbol": ticker, "type": "split", "split_factor": factor,
            "reference_price": reference, "quantity_after": after, "cash_after": self._cash()})
        if not after:
            # LEAN pays for the part of a share at its price, and nothing when it has none.
            added = self._cash() - cash if reference > 0 else None
            return words.no_shares_left_words(ticker, day, new, old, before, added)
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
        if record is None or self._broken or not record.trades(ticker, today):
            return False
        if order["order_type"] != PROTECTIVE_STOP or not (
                ticker in record.caught_up or any(ticker in s.splits for s in record.sessions.values())):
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
        # Not judged when it doesn't trade anyway, or when the move is the listed split's.
        if record.through >= today and not record.blocked(ticker) and (known is None or ticker not in known.splits):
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
        read stays to be settled, and so does a ticker whose split can't be."""
        with self._whole("a session's data file"):
            alerts = self._settle(previous)
        self.account.save()
        self._write_lines()
        for kind, ticker, day, text in alerts:
            self.algorithm._alert(kind, text, ticker=ticker, session=day.isoformat())

    def _settle(self, previous: date) -> list[tuple[str, str, date, str]]:
        algorithm, record, alerts = self.algorithm, self.record, []
        for day in sorted(d for d in record.sessions if d <= previous):
            document = algorithm._session_document(day)
            if document is None:
                continue
            as_of, session = day.isoformat(), record.sessions[day]
            listed = document["actions"].get(as_of) or {}
            # Its share count isn't known, so its split can't be compared nor its dividend paid yet.
            waiting = {t for t in session.held.keys() & listed.keys() if day >= record.first_unapplied(t)}
            taken_before = day in record.settled
            for ticker, held in sorted(session.held.items()):
                rows = () if ticker in waiting else listed.get(ticker) or ()
                splits = [row["value"] for row in rows if row["action"] == "split"]
                if splits and ticker not in record.stopped and not _was_applied(splits, session.splits.get(ticker)):
                    record.stopped.add(ticker)
                    alerts.append((words.SPLIT_NOT_APPLIED, ticker, day, words.split_not_applied_words(ticker, day)))
                dividends = [row["value"] for row in rows if row["action"] == "dividend"]
                if None in dividends:
                    alerts.append((words.DIVIDEND_NO_AMOUNT, ticker, day, words.dividend_no_amount_words(ticker, day)))
                for value in dividends:
                    if value is not None:
                        self._pay(day, ticker, held, value)
            if taken_before:
                pass  # only the tickers that waited were left
            elif day < previous:  # the decision takes its own data date's benchmark
                algorithm._take_benchmark(as_of, document["benchmark"].get(as_of))
            else:
                bars = document["bars"].get(as_of) or {}
                priced = {t for t, bar in bars.items() if bar is not None and bar.get("closeunadj") is not None}
                held_now = self._held()
                for ticker in record.note_prices(held_now, priced):
                    alerts.append((words.NO_PRICE, ticker, day, words.no_price_words(
                        ticker, day, held_now[ticker], algorithm._price_without_bar(ticker))))
            record.settle(day, waiting)
        return alerts

    def _pay(self, day: date, ticker: str, held: int, value: float) -> None:
        """A dividend, in cash, for the shares held before the open of the day it took effect."""
        algorithm = self.algorithm
        algorithm.Portfolio.CashBook[USD].AddAmount(held * float(value))
        algorithm.Portfolio.InvalidateTotalPortfolioValue()
        self._record({
            "session": day.isoformat(), "symbol": ticker, "type": "dividend", "distribution": float(value),
            "reference_price": None, "quantity_after": held, "cash_after": self._cash()})

    # ----- the account ---------------------------------------------------------

    @contextmanager
    def _whole(self, what: str) -> Iterator[None]:
        """A change to the account that is saved whole or not at all. An error on the way ends the
        process: the saved account is as it was, and the restart makes the whole change once."""
        self.account.holding_saves = True
        try:
            yield
        except Exception as error:
            self._broken = True
            end_process(f"SigmaRail v3: {what} couldn't be applied in full, so the engine stops and its restart "
                        f"applies all of it ({type(error).__name__}: {error})")
            raise
        self.account.holding_saves = False

    def _record(self, action: dict[str, Any]) -> None:
        """One split or dividend, for the run's report and for the sessions index."""
        self.algorithm._corporate_actions.append(action)
        self.algorithm._count_record_bytes(action)
        # ADR 0161 rule 4: the line's number is taken here and saved with the account; the line
        # itself is written once that save is done.
        self.record.lines.append({"kind": action["type"], "seq": self.algorithm._take_seq(),
                                  **{k: v for k, v in action.items() if k != "type"}})

    def _write_lines(self) -> None:
        """The saved lines, each once: one is in the index already when the engine stopped before
        the account was saved without it."""
        record = self.record
        if record is None or not record.lines or self.account.holding_saves:
            return
        written = self.algorithm._read_paper_index()
        for line in record.lines:
            if line not in written:
                self.algorithm._append_paper_index(line)
        record.lines = []
        self.account.save()

    def _desk(self) -> Any:
        return self.algorithm._live_protection().desk

    def _held(self) -> dict[str, int]:
        desk = self._desk()
        return {ticker: held for ticker in desk.tickers() if (held := desk.held(ticker))}

    def _cash(self) -> float:
        return float(self.algorithm.Portfolio.CashBook[USD].Amount)


def end_process(message: str) -> None:
    """End the engine at once, saving nothing; the runner restarts it. An error raised through LEAN
    isn't enough: some of its callers go on."""
    print(message, file=sys.stderr, flush=True)
    os._exit(1)


def _unread_splits(record: CorporateActions, listed: MorningList) -> dict[str, UnreadSplit]:
    """The tickers whose split the list can't tell, each from the first day it isn't applied."""
    unread: dict[str, UnreadSplit] = {}
    for split in listed.unreadable:
        if split.ex_date is not None and split.ex_date < record.first_unapplied(split.ticker):
            continue  # applied already, while it could be read
        unread.setdefault(split.ticker, UnreadSplit(record.first_unapplied(split.ticker), split.ex_date, split.reason))
    return unread


def _was_applied(values: Iterable[float | None], applied: float | None) -> bool:
    """Whether the data file's splits are the one applied. A split of unknown size is, when any was."""
    if applied is None:
        return False
    known = list(values)
    return None in known or math.isclose(math.prod(known), applied, rel_tol=SAME_RATIO)


__all__ = ["AccountActions"]
