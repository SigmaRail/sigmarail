"""The engine's side of a paper deployment's saved account (ADR 0150 rule 4, #1580).

:class:`PaperAccount` saves the account after each decision, fill, ended order and protection
step, and each minute, and puts it back at a start. The file is :mod:`sigmarail_lab.v3.account_file`.

A start continues in two steps. ``Initialize`` restores the strategy's state. LEAN then loads the
cash and the holdings the runner gave it, so the rest waits for the first pass under the
protection's lock (:meth:`PaperAccount.resume`): the cash that hasn't settled goes back, each
waiting order is placed again once under its own session and original time, and an order whose
time passed expires with an alert. The protection's own step then puts the stops back.

Nothing is saved until all of that is done, so a start that fails leaves the file as it was and
the next one does it all again, once.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sigmarail_lab.v3 import account_file, paper_clock
from sigmarail_lab.v3.decision import Fill, OrderIntent
from sigmarail_lab.v3.live_protection import client_ids
from sigmarail_lab.v3.minute_fills import PROTECTIVE_STOP
from sigmarail_lab.v3.order_records import has_filled, is_open, last_filled_on, unsaved_results
from sigmarail_lab.v3.paper_actions import CorporateActions

NEW_YORK = ZoneInfo("America/New_York")
USD = "USD"
#: LEAN settles a cash account's sale at this New York time on the next trading day (#1572).
SETTLES_AT = timedelta(hours=6)
CENT = 0.005
#: The record's note on a stop that sold in part and whose cancel a restart stands in for.
CUT_STOP_OVER = "filled in part: a new stop covers the shares still held"


def _utc(value: datetime) -> str:
    return value.replace(tzinfo=timezone.utc).isoformat()


class PaperAccount:
    def __init__(self, algorithm: Any, *, output: Path, deployment: str, run_package: str) -> None:
        self.algorithm = algorithm
        self.output, self.deployment, self.run_package = output, deployment, run_package
        self.saved = account_file.read_account(output, deployment=deployment, run_package=run_package)
        self.resumed = False
        #: The strategy's state as it was last whole, the fills no decision has counted since, and
        #: the ended orders the last decision has already read.
        self.state: dict[str, Any] | None = self.saved["state"] if self.saved else None
        self.fills: list[dict[str, Any]] = []
        self.read: set[int] = set()
        self.protection: str | None = self.saved["protection"] if self.saved else None
        self.last_session: str | None = self.saved["last_session"] if self.saved else None
        #: The splits and dividends applied and still to come; None until a new deployment's first pass.
        self.actions: CorporateActions | None = (
            CorporateActions.from_json(self.saved["corporate_actions"]) if self.saved else None)
        #: Set while several changes must be saved together or not at all.
        self.holding_saves = False
        #: Sales whose proceeds haven't settled, oldest first: amount and settlement time.
        self.proceeds: list[dict[str, Any]] = [dict(p) for p in self.saved["unsettled"]] if self.saved else []
        #: The part of ``proceeds`` LEAN itself doesn't know: we settle it.
        self.ours: list[dict[str, Any]] = []
        #: Until a restart's first protection pass is over: each ticker's stop as the last process
        #: had it, and whether the market was open in between.
        self.putting_back = False
        self.stops: dict[str, dict[str, Any]] = {}
        self.missed_market = False
        #: A deployment's first start: nothing was running before it.
        self.first_start = self.saved is None
        #: The highest number given to a line of the sessions index (ADR 0161). The saved account
        #: reflects every result line up to its own.
        self.results_seq: int = int(self.saved["results_seq"]) if self.saved else 0
        #: The last session whose close was priced: at an ask at or after it, every ticker held had
        #: its price from a bar of that session. The prices this account holds are then that close's.
        #: The numbers of result lines whose write failed. While there is one, nothing is saved.
        self.unwritten: set[int] = set()
        self.close_priced: str | None = self.saved["close_priced"] if self.saved else None

    def tickers(self) -> set[str]:
        """What a restart must subscribe: each ticker held, and each with a saved order."""
        return account_file.held_tickers(self.saved) | {o["symbol"] for o in (self.saved or {}).get("orders", ())}

    # ----- saving --------------------------------------------------------------

    def note_decision(self) -> None:
        """The decision being saved has read every order that is over by now."""
        self.read = {i for i, r in self.algorithm._orders.items() if not is_open(r)}

    def note_state(self, state: dict[str, Any], fills: tuple[Fill, ...]) -> None:
        """The strategy's state, taken together with the fills no decision has counted."""
        self.state = state
        self.fills = [{**asdict(f), "session": f.session.isoformat()} for f in fills]

    def note_sale(self, proceeds: float, at: datetime) -> None:
        """A sale's proceeds, which a cash account can spend from the next trading day."""
        self.proceeds.append({"amount": proceeds, "settles_at": self._settles_at(at.date()).isoformat()})

    def _settles_at(self, day: date) -> datetime:
        following = self.algorithm._trading_day_after(day)
        return datetime(following.year, following.month, following.day) + SETTLES_AT

    def _unsettled(self) -> list[dict[str, Any]]:
        """What LEAN holds as unsettled, by settlement time. LEAN's total is the fact; the newest
        sales account for it, since the oldest settle first."""
        left, out = float(self.algorithm.Portfolio.UnsettledCashBook[USD].Amount), []
        for entry in reversed(self.proceeds):
            if left < CENT:
                break
            amount = min(entry["amount"], left)
            out.append({"amount": amount, "settles_at": entry["settles_at"]})
            left -= amount
        if left >= CENT:  # no sale of ours explains it: the latest any sale so far can settle
            out.append({"amount": left, "settles_at": self._settles_at(self.algorithm._now().date()).isoformat()})
        self.proceeds = sorted(out, key=lambda e: e["settles_at"])
        return self.proceeds

    def _orders(self) -> list[dict[str, Any]]:
        """The orders a restart needs: those still working, those that ended and the strategy
        hasn't read yet, and those behind a fill no decision has counted."""
        filled = {f["order_id"] for f in self.fills}
        # A stop still to be put back stays saved as it was, so another crash loses nothing of it.
        return [r for r in self.stops.values() if not has_filled(r)] + [r for i, r in self.algorithm._orders.items()
                if is_open(r) or i in filled
                or (r["order_type"] != PROTECTIVE_STOP and i not in self.read)]

    def _fill_on_its_way(self) -> bool:
        """Whether a fill was given whose event isn't recorded yet. LEAN's shares and cash may
        have it already, and the strategy's state doesn't: that is no account to save. The fill's
        own event saves next."""
        given = getattr(self.algorithm, "_minutes_tried", None) or {}
        return any(filled is not None and not has_filled(record) and is_open(record)
                   for order_id, (_, filled) in list(given.items())
                   if (record := self.algorithm._orders.get(order_id)) is not None)

    def save(self) -> None:
        """Write the account as it is now. Never before :meth:`resume` has put it all back."""
        if not self.resumed or self.holding_saves or self.state is None or self._fill_on_its_way():
            return
        if self.unwritten:
            return  # ADR 0161 rule 4: nothing is saved over a result line that isn't in the index
        algorithm = self.algorithm
        orders, holdings, prices = self._orders(), [], {}
        waiting = {r["symbol"] for r in orders if is_open(r)}
        for ticker, symbol in sorted(algorithm._symbols.items()):
            holding = algorithm.Portfolio[symbol]
            quantity = int(holding.Quantity)
            price = float(algorithm.Securities[symbol].Price) if quantity or ticker in waiting else 0.0
            if quantity:
                holdings.append({"ticker": ticker, "lean_id": str(symbol.ID), "quantity": quantity,
                                 "average_price": float(holding.AveragePrice), "price": price})
            if price > 0:
                prices[ticker] = price
        account = {
            "deployment": self.deployment, "run_package": self.run_package,
            "saved_at": _utc(algorithm._utc_now()), "last_session": self.last_session,
            "cash": float(algorithm.Portfolio.CashBook[USD].Amount), "unsettled": self._unsettled(),
            "holdings": holdings, "prices": prices, "orders": orders, "fills": self.fills, "state": self.state,
            "protection": self.protection, "corporate_actions": self.actions.to_json(),
            "results_seq": self.results_seq, "close_priced": self.close_priced}
        if not self._fill_on_its_way():  # none was given while this was read
            account_file.write_account(self.output / account_file.ACCOUNT_FILE, account)

    # ----- a start -------------------------------------------------------------

    def resume(self) -> str | None:
        """Put back what LEAN doesn't take from the runner; return the protection's saved state,
        in which nothing is on its way to the broker any more. None for a new deployment."""
        if self.resumed:
            return self.protection
        algorithm, saved = self.algorithm, self.saved
        now = algorithm._now()
        self._void_unsaved(now)
        if saved is None:
            # A new deployment's sessions start with today's, unless today's is over.
            hours = self._session_hours(now.date())
            first = now.date() + timedelta(days=1) if hours is not None and now >= hours[1] else now.date()
            self.last_session = (first - timedelta(days=1)).isoformat()
            self.actions = CorporateActions(through=first - timedelta(days=1))
            self.resumed = True
            algorithm._save_state()
            return None
        self.putting_back = True
        self.missed_market = self._market_was_open(
            datetime.fromisoformat(saved["saved_at"]).astimezone(NEW_YORK).replace(tzinfo=None), now)
        self._restore_unsettled(now)
        for ticker, price in saved["prices"].items():
            algorithm._set_lean_price(algorithm._symbols[ticker], price)
        ids = self._restore_orders(now)
        algorithm._fills_since_decision = [
            Fill(**{**f, "order_id": ids[f["order_id"]], "session": date.fromisoformat(f["session"])})
            for f in saved["fills"]]
        self.protection = self._protection_after_restart(saved)
        self.resumed = True
        algorithm._save_state()
        self.saved = None
        return self.protection

    def _void_unsaved(self, now: datetime) -> None:
        """ADR 0161 rule 5: a result line the last process wrote and the saved account doesn't
        reflect gets one ``void`` line, before this process writes any. Numbering goes on from
        the highest number the index or the account has."""
        unsaved, highest = unsaved_results(self.algorithm._read_paper_index(), self.results_seq)
        for number in unsaved:
            self.algorithm._append_paper_index({"kind": "void", "voids": number, "time": now.isoformat()})
        self.results_seq = highest

    def _restore_unsettled(self, now: datetime) -> None:
        """LEAN starts with the settled cash alone. Sale proceeds due while nothing ran are
        spendable now; the rest is unsettled until its own time."""
        portfolio = self.algorithm.Portfolio
        self.ours = [dict(entry) for entry in self.proceeds]
        for entry in self.ours:
            portfolio.UnsettledCashBook[USD].AddAmount(entry["amount"])
        self.settle(now)
        portfolio.InvalidateTotalPortfolioValue()

    def settle(self, now: datetime) -> None:
        """Move the restored proceeds that are due into the cash the strategy can spend. LEAN
        settles the sales made since the start itself."""
        due = [e for e in self.ours if datetime.fromisoformat(e["settles_at"]) <= now]
        if not due:
            return
        portfolio = self.algorithm.Portfolio
        for entry in due:
            portfolio.UnsettledCashBook[USD].AddAmount(-entry["amount"])
            portfolio.CashBook[USD].AddAmount(entry["amount"])
            self.ours.remove(entry)
        portfolio.InvalidateTotalPortfolioValue()

    def _market_was_open(self, since: datetime, now: datetime) -> bool:
        """Whether any regular session time passed between the last save and this start."""
        day = since.date()
        while day <= now.date():
            hours = self._session_hours(day)
            if hours is not None and max(since, hours[0]) < min(now, hours[1]):
                return True
            day += timedelta(days=1)
        return False

    def _session_hours(self, day: date) -> tuple[datetime, datetime] | None:
        return self.algorithm._regular_hours(day)

    def _time_passed(self, record: dict[str, Any], now: datetime) -> bool:
        """An order for the open needs its session's first price, and an order for the day needs
        its session: each has passed once that time has."""
        session = date.fromisoformat(record["submitted_for"])
        if session != now.date():
            return session < now.date()
        hours = self._session_hours(session)
        if hours is None or now >= hours[1]:
            return True
        return record["order_type"] == "moo" and now >= hours[0] and not has_filled(record)

    def _filled_today(self, record: dict[str, Any], now: datetime) -> bool:
        """Whether a stop that sold in part did so in the session still running: it doesn't sell
        again until the next one (one fill an order, #1579)."""
        hours = self._session_hours(now.date())
        return last_filled_on(record) == now.date().isoformat() and hours is not None and now < hours[1]

    def _restore_orders(self, now: datetime) -> dict[int, int]:
        """Put the saved orders back, in order. Returns each saved id -> its id in this process:
        LEAN's for an order placed again, and one below zero for an order that is over."""
        algorithm, saved = self.algorithm, self.saved["orders"]
        algorithm._invalid_orders = len(saved)  # those below zero are taken
        ids, expired, ended = {}, [], []
        for index, record in enumerate(saved):
            old, over = record["order_id"], index - len(saved)
            working, is_stop = is_open(record), record["order_type"] == PROTECTIVE_STOP
            if working and is_stop and not (has_filled(record) and self._filled_today(record, now)):
                self.stops[record["symbol"]] = {
                    **record, "missed_market": self.missed_market or bool(record.get("missed_market"))}
                if not has_filled(record):
                    continue  # the protection's own step puts it back, for the shares held
                # Its cancel ended with the last process: this is the line that says it is over.
                record = {**record, "status": "canceled", "cancel_requested": True, "events": [
                    *record["events"], self._event("canceled", CUT_STOP_OVER)]}
                ended.append(record)
            elif working and not is_stop and self._time_passed(record, now):
                record = {**record, "status": "canceled", "cancel_requested": True, "expired": True}
                expired.append(record)
            elif working:
                ids[old] = self._place_again(record, over)
                continue
            ids[old] = record["order_id"] = over
            algorithm._orders[over] = record
        for record in ended:
            algorithm._emit_order(record)
        for record in expired:
            self._expire(record, now)
        return ids

    def _send(self, record: dict[str, Any], quantity: int) -> Any:
        algorithm, symbol, tag = self.algorithm, self.algorithm._symbols[record["symbol"]], record["tag"]
        if record["order_type"] == PROTECTIVE_STOP:
            return algorithm.StopMarketOrder(symbol, quantity, record["stop"], True, tag)
        if record["order_type"] == "market":
            return algorithm.MarketOrder(symbol, quantity, True, tag)
        return algorithm._place(symbol, OrderIntent(record["symbol"], quantity, record["order_type"], tag,
                                                    limit=record.get("limit"), stop=record.get("stop")))

    def _place_again(self, record: dict[str, Any], refused_id: int) -> int:
        """The same order for the shares it hasn't filled, under its own session and original
        time. Only the minutes from now on can fill it, and one that filled in part never fills
        again (one fill an order, #1579). Its events wait for the protection's lock, held here."""
        algorithm, ticker, session = self.algorithm, record["symbol"], record["submitted_for"]
        rest = int(record["quantity"]) - int(record["fill_quantity"] or 0)
        ticket = self._send(record, rest)
        order_id = int(ticket.OrderId)
        record = {**record, **algorithm._placed_now("placed_again_at")}
        if order_id <= 0:
            order_id = refused_id
            reason = str(ticket.SubmitRequest.Response.ErrorMessage or "refused")
            record.update(status="rejected", events=[*record["events"], self._event("rejected", reason)])
            # A stop comes here only when it sold in part today; the protection replaces it.
            words = (paper_clock.stop_not_placed_again_words(ticker, int(record["fill_quantity"] or 0), rest)
                     if record["order_type"] == PROTECTIVE_STOP
                     else paper_clock.not_placed_again_words(ticker, rest, session))
            algorithm._alert(paper_clock.NOT_PLACED_AGAIN, words, ticker=ticker, session=session)
        record["order_id"] = order_id
        algorithm._orders[order_id] = record
        if order_id <= 0:
            algorithm._emit_order(record)
        if order_id > 0:
            algorithm._note_sale(order_id)
            if has_filled(record):  # one fill an order: the minute rules read it from here
                at = datetime.fromisoformat(record["placed_again_at"])
                algorithm._minutes_tried = {**(getattr(algorithm, "_minutes_tried", None) or {}), order_id: (at, at)}
        return order_id

    def _event(self, status: str, message: str) -> dict[str, Any]:
        at = self.algorithm._now().isoformat()
        return {"time": at, "processed_at": at, "status": status, "fill_price": 0.0, "fill_quantity": 0, "fee": 0.0,
                "message": message}

    def _expire(self, record: dict[str, Any], now: datetime) -> None:
        algorithm, ticker, session = self.algorithm, record["symbol"], record["submitted_for"]
        record["events"] = [*record["events"], self._event(
            "canceled", f"expired: its time passed while the deployment was down (started again {now:%Y-%m-%d %H:%M} ET)")]
        algorithm._emit_order(record, "expired")
        algorithm._alert(paper_clock.EXPIRED_WHILE_DOWN, paper_clock.expired_while_down_words(
            ticker, record["quantity"], int(record["fill_quantity"] or 0), session), ticker=ticker, session=session)

    @staticmethod
    def _protection_after_restart(saved: dict[str, Any]) -> str | None:
        """The waiting sales. A replace or cancel on its way ended with the process: the paper
        broker is this process. So did a sale marked as being sent, unless its order was saved."""
        if saved["protection"] is None:
            return None
        payload = json.loads(saved["protection"])
        placed = {i for record in saved["orders"] for i in client_ids(record["tag"] or "")}
        payload["changes"] = {}
        payload["held"] = {ticker: [e if e.get("client_id") in placed else {**e, "client_id": None} for e in entries]
                           for ticker, entries in (payload.get("held") or {}).items()}
        return json.dumps(payload, sort_keys=True)

    def stop_again(self, ticker: str) -> dict[str, Any]:
        """What a stop placed for ``ticker`` as the account is put back keeps of the one the last
        process had: its session and original time. ``missed_market``: the market was open while
        no stop worked, so if the first price is through it already, it sells late."""
        if not self.putting_back:
            return {}
        before = self.stops.pop(ticker, None)
        if before is None:
            return {"missed_market": self.missed_market}
        return {"submitted_for": before["submitted_for"], "placed_at": before.get("placed_at"),
                # The same stop, put back: its lines go on under its first one's number.
                **({"order_ref": before["order_ref"]} if "order_ref" in before and not has_filled(before) else {}),
                "missed_market": before["missed_market"], **self.algorithm._placed_now("placed_again_at")}

    def pass_over(self) -> None:
        """A protection pass finished: every stop there is to put back is back."""
        self.putting_back, self.stops = False, {}


__all__ = ["PaperAccount"]
