"""Live stop protection: one reconcile per ticker (ADR 0028 rule 6 as amended 2026-12-10, #899).

**The invariant, after each reconcile.** For each ticker whose position has a stop from the
rules, ``stop quantity = held - working sales``, with ``0 <= working sales <= held``. ``held`` is
the broker's shares; working sales are sell orders sent and not finished, those the broker hasn't
acknowledged yet included (LEAN lists an order as open from its submission).

**Every sale waits for the stop to change.** A trim first replaces the stop's quantity with
``held - working - trim``; a closing sale first cancels it. The sale is held until the broker
confirms the change, then sent for the smaller of its decided quantity and ``held - other
working sales``. A stop's size and price are what the broker last confirmed, kept in its record:
LEAN changes its own copy of an order when an update is asked for.

**One change per ticker in flight,** a replace (Alpaca's PATCH) or a cancel, never
cancel-and-place. The reconcile leaves a ticker with a change or a held sale in flight alone;
otherwise it places a missing stop, or replaces a wrong-sized one, at the rules' price. A restored
stop the market has already passed becomes a market sale (``stop_restored_triggered``).

**Restarts.** Held sales and changes in flight are persisted, with the client order ids (LEAN
tags) of what was sent, saved before sending. Everything else is rebuilt from the broker and the
book. Shares the book can't explain halt the deployment (ADR 0012).

**Threading.** LEAN live runs scheduled events on its real-time thread and ``OnOrderEvent`` on
the broker's thread inside the transaction handler's lock. Events are queued and drained by
whoever holds :attr:`Protection.lock`; an event never waits for the lock.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Protocol

#: ADR 0099 (amended): before the open, a held sale is sent by 09:25 ET or not at all.
BEFORE_OPEN_DEADLINE = (9, 25, 0)
#: ADR 0098 rule 5: at the close, by 15:48:30 ET.
AT_CLOSE_DEADLINE = (15, 48, 30)
#: A placement the broker refused is tried again after this long.
PLACE_RETRY = timedelta(minutes=1)
#: A change with no answer for this long is dropped with an alert; the stop's size is then
#: unknown and is asserted again by a replace (#896 plan: a lost answer must not block a ticker).
CHANGE_TIMEOUT = timedelta(minutes=10)
STOP_TAG = "v3:attach_stop:"


@dataclass(frozen=True)
class OpenOrder:
    """An open order. A protective stop's quantity and price are its confirmed ones."""

    order_id: int
    ticker: str
    quantity: int  # signed, what still rests: a sale is negative
    is_stop: bool
    stop_price: float | None = None
    tag: str = ""
    #: The broker has acknowledged it. LEAN refuses, with no event, to change an order it hasn't.
    acknowledged: bool = True


@dataclass
class Waiting:
    """A decision's sale held for its stop's change. ``trace`` is the decision record's."""

    intent: Any  # OrderIntent
    session: date
    trace: dict[str, Any]
    client_id: str | None = None  # saved before the sale is sent
    stop_filled: bool = False

    def to_json(self) -> dict[str, Any]:
        return {"intent": self.intent.to_dict(), "session": self.session.isoformat(), "trace": self.trace,
                "client_id": self.client_id, "stop_filled": self.stop_filled}


@dataclass
class Change:
    """The one stop change in flight for a ticker: a replace to ``target`` at ``price``, or a
    cancel (``target`` 0)."""

    order_id: int
    tag: str  # the stop's client order id, which survives a restart
    target: int
    price: float | None
    at: datetime
    for_sale: bool = False

    def to_json(self) -> dict[str, Any]:
        return {"tag": self.tag, "target": self.target, "price": self.price, "at": self.at.isoformat(),
                "for_sale": self.for_sale}


class Desk(Protocol):
    """The algorithm and the broker, as protection sees them."""

    def tickers(self) -> Iterable[str]: ...
    def held(self, ticker: str) -> int: ...
    def open_orders(self) -> list[OpenOrder]: ...
    def stop_price(self, ticker: str) -> float | None: ...  # the rules' stop; None: none
    def stop_due(self, ticker: str) -> bool: ...  # the rules' session for the stop has begun
    def unexplained(self, ticker: str, held: int) -> str | None: ...  # ADR 0012
    def new_client_id(self, ticker: str) -> str: ...
    def place_stop(self, ticker: str, quantity: int, price: float, client_id: str) -> int | None: ...
    def replace_stop(self, order_id: int, quantity: int, price: float) -> None: ...
    def cancel(self, order_id: int, reason: str) -> None: ...
    def change_refused(self, order_id: int) -> str | None: ...  # a refusal that raised no event
    def confirmed(self, order_id: int, quantity: int, price: float) -> None: ...  # the stop's new size
    def send_sale(self, waiting: Waiting, quantity: int) -> int | None: ...  # None: refused
    def market_sale(self, ticker: str, quantity: int, client_id: str) -> int | None: ...
    def passed(self, ticker: str, price: float, message: str) -> bool: ...  # the market is through it
    def resolved(self, waiting: Waiting, outcome: str, order_id: int | None = None) -> None: ...
    def note(self, ticker: str, outcome: str, **facts: Any) -> None: ...
    def halt(self, message: str) -> None: ...
    def now(self) -> datetime: ...
    def load(self) -> str | None: ...
    def save(self, payload: str) -> None: ...
    def alert(self, message: str) -> None: ...
    def intent_from(self, data: dict[str, Any]) -> Any: ...


@dataclass
class Protection:
    desk: Desk
    #: The held sales' deadline in their session, (hour, minute, second).
    deadline: tuple[int, int, int] = BEFORE_OPEN_DEADLINE
    held_sales: dict[str, list[Waiting]] = field(default_factory=dict)
    changes: dict[str, Change] = field(default_factory=dict)
    #: Client ids saved before an order is sent and dropped once LEAN has it: one left after a
    #: restart was being sent when the last process stopped.
    placing: dict[str, str] = field(default_factory=dict)
    #: In memory: tickers whose stop placement or change was refused, and when: the next is
    #: asked at the minute's pass after :data:`PLACE_RETRY`.
    refused: dict[str, datetime] = field(default_factory=dict)
    #: Stops this process placed to restore protection: order id -> (ticker, price).
    restoring: dict[int, tuple[str, float]] = field(default_factory=dict)
    #: Tickers asked again at once after a refusal since the last minute's pass.
    reasked: set[str] = field(default_factory=set)
    #: Stops whose size at the broker isn't known (a change that got no answer).
    unsure: set[int] = field(default_factory=set)
    #: Tickers with shares the book can't explain: no stop action for them.
    suspect: dict[str, str] = field(default_factory=dict)
    #: The same, as seen at the last minute's pass: seen again, the deployment halts.
    sightings: dict[str, str] = field(default_factory=dict)
    halted: bool = False
    loaded: bool = False
    lock: Any = field(default_factory=threading.RLock)
    _events: deque = field(default_factory=deque)
    _dirty: set = field(default_factory=set)
    _owner: int | None = None

    # ----- serialised entry points -----------------------------------------------------------

    def run(self, work: Callable[[], Any]) -> Any:
        """Run ``work`` holding the lock (scheduled passes and decisions wait for it), then
        drain what the broker's thread queued meanwhile."""
        with self.lock:
            outer, self._owner = self._owner, threading.get_ident()
            try:
                self._load()
                result = work()
                self._drain()
            finally:
                self._owner = outer
        self._kick()
        return result

    def post(self, handle: Callable[[], str | None]) -> None:
        """An order event: queue it, and handle it now only if the lock is free. ``handle``
        records it and returns the ticker to reconcile."""
        self._events.append(handle)
        self._kick()

    def _kick(self) -> None:
        while self._events or self._dirty:
            if self._owner == threading.get_ident():
                return  # raised inside this thread's own pass (a refusal at submission): drained after it
            if not self.lock.acquire(blocking=False):
                return  # the holder drains it before it lets go, and kicks again after
            try:
                self._owner = threading.get_ident()
                self._load()
                self._drain()
            finally:
                self._owner = None
                self.lock.release()

    def _drain(self) -> None:
        while self._events or self._dirty:
            while self._events:
                ticker = self._events.popleft()()
                if ticker:
                    self._dirty.add(ticker)
            while self._dirty and not self._events:
                self.reconcile(self._dirty.pop())

    # ----- the decision's sales --------------------------------------------------------------

    def guarded(self, ticker: str) -> bool:
        """Whether a sale of ``ticker`` must be held: a stop rests, or a change or held sales
        are in flight."""
        return (ticker in self.held_sales or ticker in self.changes
                or any(o.ticker == ticker and o.is_stop for o in self.desk.open_orders()))

    def hold(self, intent: Any, session: date, trace: dict[str, Any]) -> None:
        waiting = Waiting(intent, session, trace)
        if self._expired(waiting):
            self.desk.resolved(waiting, "after_deadline")  # the stop keeps the position
            return
        self.held_sales.setdefault(intent.symbol, []).append(waiting)
        self._save()

    # ----- the broker's answers --------------------------------------------------------------

    def on_event(self, order_id: int, ticker: str, kind: str, message: str = "", is_stop: bool = False) -> None:
        """``kind``: ``update_confirmed``, ``canceled``, ``filled``, ``partially_filled``,
        ``update_failed``, ``cancel_failed``, ``rejected`` or ``other``. ``is_stop``: the order is
        a protective stop."""
        change = self.changes.get(ticker)
        mine = change is not None and change.order_id == order_id
        if kind in ("canceled", "filled") and (is_stop or mine):
            self.refused.pop(ticker, None)  # a stop that ended is a new fact: protection is restored at once
        if kind in ("filled", "partially_filled") and (is_stop or mine):
            for waiting in self.held_sales.get(ticker, ()):
                waiting.stop_filled = True  # ADR 0028 rule 6: ``stop_filled_first`` if nothing is left
            if ticker in self.held_sales:
                self._save()
        if kind in ("canceled", "filled", "rejected"):
            self.unsure.discard(order_id)
        if mine and kind == "update_confirmed" and change.target > 0:
            self.desk.confirmed(order_id, change.target, float(change.price or 0.0))
            self.unsure.discard(order_id)
            self._end_change(ticker)
        elif mine and kind in ("canceled", "filled"):
            self._end_change(ticker)
        elif mine and kind in ("update_failed", "cancel_failed", "rejected"):
            self._change_refused(ticker, message or kind)
        restore = self.restoring.pop(order_id, None) if kind in ("rejected", "canceled", "filled") else None
        if restore is not None and kind == "rejected":
            self._restore_refused(ticker, restore[1], message)

    def _change_refused(self, ticker: str, message: str) -> None:
        """The broker refused the ticker's change. ADR 0028 rule 6: the held sales aren't sent,
        the stop keeps its size, and the next decision decides again; a stop that filled
        meanwhile instead leaves the sales to be sized again from the new held shares."""
        self._end_change(ticker)
        waiting = self.held_sales.get(ticker)
        if any(w.stop_filled for w in waiting or ()) and ticker not in self.reasked:
            # The stop filled first (ADR 0028 rule 6): the sale is sized again from the new held
            # shares at once, asked once; another refusal waits for the minute's pass.
            self.reasked.add(ticker)
            return
        # Asked again at the next minute's pass, not from the refusal's own event: a broker that
        # refuses every time (a change of its own still pending) is not asked in a loop.
        self.refused[ticker] = self.desk.now()
        if waiting and any(w.stop_filled for w in waiting):
            self.desk.alert(f"{ticker}: the broker refused the stop's change again ({message}); "
                            "asked again at the next minute")
        elif waiting:
            del self.held_sales[ticker]
            self._save()
            for entry in waiting:
                self.desk.resolved(entry, "change_rejected")
            self.desk.alert(f"{ticker}: the broker refused the stop's change ({message}); the held sale isn't sent")
        elif not waiting:
            self.desk.alert(f"{ticker}: the broker refused the stop's change ({message})")

    def _end_change(self, ticker: str) -> None:
        self.changes.pop(ticker, None)
        self._save()

    def _restore_refused(self, ticker: str, price: float, message: str) -> None:
        self.refused[ticker] = self.desk.now()
        if not self.desk.passed(ticker, price, message):
            self.desk.alert(f"{ticker}: the protective stop at {price} was refused ({message}); "
                            "tried again in a minute")
            return
        # The rules' stop has been hit: the position is sold at market.
        held, working = self._position(ticker)
        shares = held - working
        if shares <= 0:
            return
        client_id = self.desk.new_client_id(ticker)
        self.placing[client_id] = ticker
        self._save()
        order_id = self.desk.market_sale(ticker, shares, client_id)
        self._sent(client_id)
        self.desk.note(ticker, "stop_restored_triggered", stop=price, quantity=shares, order_id=order_id)
        if order_id is None:
            self.desk.alert(f"{ticker}: the market sale for its passed stop at {price} was refused")

    # ----- the reconcile ---------------------------------------------------------------------

    def reconcile_all(self, *, minute: bool = False) -> None:
        self._load()
        orders = self.desk.open_orders()
        tickers = set(self.desk.tickers()) | {o.ticker for o in orders} | set(self.held_sales) | set(self.changes)
        if minute:
            now = self.desk.now()
            self.refused = {t: at for t, at in self.refused.items() if now - at < PLACE_RETRY}
            self.reasked.clear()
            for ticker, change in list(self.changes.items()):
                refused = self.desk.change_refused(change.order_id)
                if refused is not None:
                    self._change_refused(ticker, refused)  # LEAN raised no event for it
                elif now - change.at >= CHANGE_TIMEOUT:
                    self.desk.alert(f"{ticker}: no answer to the stop's change in {CHANGE_TIMEOUT}; its size "
                                    "is asserted again")
                    self.unsure.add(change.order_id)
                    self._end_change(ticker)
            self._check_shares(sorted(tickers))
        for ticker in sorted(tickers):
            self.reconcile(ticker)

    def _check_shares(self, tickers: list[str], *, minute: bool = True) -> None:
        """ADR 0012: shares the book can't explain halt the deployment. Seen at two minute
        passes in a row, since a fill can reach the portfolio before its event is handled; seen
        when the process loads, the ticker gets no stop action from then on."""
        for ticker in tickers:
            problem = self.desk.unexplained(ticker, self.desk.held(ticker))
            if problem is None:
                self.suspect.pop(ticker, None)
                self.sightings.pop(ticker, None)
                continue
            self.suspect[ticker] = problem
            seen = minute and self.sightings.get(ticker) == problem
            if minute:
                self.sightings[ticker] = problem
            if self.halted:
                continue
            if seen:
                self.halted = True
                self.desk.halt(problem)
            else:
                self.desk.alert(f"{problem}; no stop is placed or cancelled for it, and the deployment "
                                "halts if it is still so at the next minute (ADR 0012)")

    def _position(self, ticker: str) -> tuple[int, int]:
        orders = [o for o in self.desk.open_orders() if o.ticker == ticker]
        return self.desk.held(ticker), sum(-o.quantity for o in orders if not o.is_stop and o.quantity < 0)

    def reconcile(self, ticker: str) -> None:
        self._load()
        self._expire(ticker)
        if self.halted or ticker in self.suspect or ticker in self.changes:
            return  # unknown shares get no stop action; one change at a time
        held = self.desk.held(ticker)
        orders = [o for o in self.desk.open_orders() if o.ticker == ticker]
        stops = sorted((o for o in orders if o.is_stop), key=lambda o: o.order_id)
        if any(not o.acknowledged for o in stops):
            return  # a placement in flight: changed once the broker has it
        working = sum(-o.quantity for o in orders if not o.is_stop and o.quantity < 0)
        waiting = self.held_sales.get(ticker)
        if waiting:
            need = sum(-int(w.intent.quantity) for w in waiting)
            target = max(held - working - need, 0)
            if stops and not self._at(stops, target):
                if ticker not in self.refused:
                    self._change_toward(ticker, stops, target, None, for_sale=True)
                return
            self._send(ticker, waiting, held, working)
            return
        price = self.desk.stop_price(ticker)
        if price is None:
            return  # no stop from the rules
        desired = held - working
        if desired <= 0:
            if stops and ticker not in self.refused:
                self._change(ticker, stops[0], 0, None, "no shares left unsold")
            return
        if not self.desk.stop_due(ticker):
            return  # the rules' session for it hasn't begun (an entry filled at the close: D+1)
        if ticker in self.refused:
            return  # asked again at the next minute's pass
        if not stops:
            self._place(ticker, desired, price)
            return
        if not self._at(stops, desired, price):
            self._change_toward(ticker, stops, desired, price)

    # ----- pieces -----------------------------------------------------------------------------

    def _at(self, stops: list[OpenOrder], target: int, price: float | None = None) -> bool:
        """Whether one stop rests for ``target`` (none for 0), its size known, at ``price``."""
        if target <= 0:
            return not stops
        if len(stops) != 1:
            return False
        (stop,) = stops
        if stop.order_id in self.unsure or -stop.quantity != target:
            return False
        return price is None or (stop.stop_price is not None and abs(stop.stop_price - price) < 1e-9)

    def _change_toward(self, ticker: str, stops: list[OpenOrder], target: int, price: float | None,
                       for_sale: bool = False) -> None:
        """The next one change toward one stop for ``target`` shares: an extra stop cancelled
        first, then the stop replaced (or cancelled for 0)."""
        if target <= 0 or len(stops) > 1:
            stop = stops[-1]
            self._change(ticker, stop, 0, None, "a sale closes the position (ADR 0028 rule 6)"
                         if target <= 0 else "one protective stop per position", for_sale)
            return
        (stop,) = stops
        self._change(ticker, stop, target, price if price is not None else stop.stop_price, "", for_sale)

    def _change(self, ticker: str, stop: OpenOrder, target: int, price: float | None, reason: str,
                for_sale: bool = False) -> None:
        change = Change(stop.order_id, stop.tag, target, price, self.desk.now(), for_sale)
        self.changes[ticker] = change
        self._save()  # in flight before it is sent
        if target <= 0:
            self.desk.cancel(stop.order_id, reason)
        else:
            self.desk.replace_stop(stop.order_id, target, float(price or 0.0))

    def _place(self, ticker: str, quantity: int, price: float) -> None:
        client_id = self.desk.new_client_id(ticker)
        self.placing[client_id] = ticker
        self._save()  # the client id before the order
        order_id = self.desk.place_stop(ticker, quantity, price, client_id)
        self._sent(client_id)
        if order_id is None:
            self._restore_refused(ticker, price, "refused at submission")
            return
        self.restoring[order_id] = (ticker, price)

    def _sent(self, client_id: str) -> None:
        self.placing.pop(client_id, None)
        self._save()

    def _send(self, ticker: str, waiting: list[Waiting], held: int, working: int) -> None:
        """The stop no longer covers the held sales' shares: each is sent for the smaller of its
        quantity and the held shares not already selling, its client id saved first."""
        for entry in waiting:
            shares = min(-int(entry.intent.quantity), held - working)
            if shares <= 0:
                self._drop(ticker, entry)
                self.desk.resolved(entry, "stop_filled_first" if entry.stop_filled
                                   else "already_selling" if working > 0 else "nothing_held")
                continue
            entry.client_id = self.desk.new_client_id(ticker)
            self._save()  # a restart finds it sent, and never sends it again
            order_id = self.desk.send_sale(entry, shares)
            self._drop(ticker, entry)
            if order_id is None:
                self.desk.resolved(entry, "sale_refused")
                continue
            working += shares
            self.desk.resolved(entry, "sent", order_id)
        self.reconcile(ticker)  # a refused or smaller sale leaves shares the stop must cover

    def _drop(self, ticker: str, entry: Waiting) -> None:
        left = [w for w in self.held_sales.get(ticker, []) if w is not entry]
        if left:
            self.held_sales[ticker] = left
        else:
            self.held_sales.pop(ticker, None)
        self._save()

    def _expired(self, waiting: Waiting) -> bool:
        now = self.desk.now()
        if waiting.session != now.date():
            return True
        return (now.hour, now.minute, now.second) >= self.deadline

    def _expire(self, ticker: str) -> None:
        waiting = self.held_sales.get(ticker)
        if not waiting:
            return
        expired = [w for w in waiting if self._expired(w)]
        for entry in expired:
            self._drop(ticker, entry)
            self.desk.resolved(entry, "cancel_unconfirmed")  # the stop keeps the position

    # ----- persistence: held sales and changes in flight (answered or not) --------------------

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        # ADR 0012 from the first event on: shares an earlier process didn't explain get no stop
        # action here either (the minute's pass halts if they stay so).
        self._check_shares(sorted(set(self.desk.tickers())), minute=False)
        raw = self.desk.load()
        if not raw:
            return
        data = json.loads(raw)
        orders = self.desk.open_orders()
        by_tag = {o.tag: o for o in orders if o.tag}
        for ticker, entries in (data.get("held") or {}).items():
            for e in entries:
                waiting = Waiting(self.desk.intent_from(e["intent"]), date.fromisoformat(e["session"]), e["trace"],
                                  e.get("client_id"), bool(e.get("stop_filled")))
                if waiting.client_id is not None:
                    # Saved as sending when the last process stopped: never sent again.
                    sent = next((o for tag, o in by_tag.items() if waiting.client_id in tag), None)
                    self.desk.resolved(waiting, "sent_before_restart", sent.order_id if sent else None)
                    continue
                self.held_sales.setdefault(ticker, []).append(waiting)
        for ticker, c in (data.get("changes") or {}).items():
            stop = by_tag.get(c["tag"])
            if stop is None:
                continue  # the stop is gone: the change ended
            change = Change(stop.order_id, c["tag"], c["target"], c.get("price"),
                            datetime.fromisoformat(c["at"]), bool(c.get("for_sale")))
            if change.target > 0:
                # A replace is never sent again at its saved size, which shares sold since may have
                # made too large: the stop's size is unknown, and the reconcile asks for today's.
                self.unsure.add(stop.order_id)
                continue
            if not change.for_sale or any(not self._expired(w) for w in self.held_sales.get(ticker, ())):
                # A cancel is asked again by this process, whose LEAN then hears the broker's
                # answer: the same change, so still one in flight.
                self._change(ticker, stop, 0, None, "asked again after a restart", change.for_sale)
            # Otherwise its sale has expired and it isn't asked again: the stop keeps the position,
            # and if the old cancel confirms after all, the reconcile places a stop again.
        for tag in data.get("unanswered") or ():
            stop = by_tag.get(tag)
            if stop is not None:
                self.unsure.add(stop.order_id)  # its size is still to be asserted
        for client_id, ticker in (data.get("placing") or {}).items():
            if not any(client_id in tag for tag in by_tag):
                # Being sent when the last process stopped, and not at the broker: the
                # reconcile protects the ticker from what the broker holds.
                self.desk.alert(f"{ticker}: an order sent as the last process stopped ({client_id}) "
                                "isn't open at the broker")
        self._save()

    def _save(self) -> None:
        payload = {
            "held": {t: [w.to_json() for w in ws] for t, ws in sorted(self.held_sales.items())},
            "changes": {t: c.to_json() for t, c in sorted(self.changes.items())},
            "placing": dict(sorted(self.placing.items())),
            # Changes in flight whose answer never came: their stops' size isn't known, and a
            # restart asserts it too (by tag).
            "unanswered": sorted({o.tag for o in self.desk.open_orders() if o.order_id in self.unsure and o.tag}),
        }
        self.desk.save(json.dumps(payload, sort_keys=True, default=str))


__all__ = ["AT_CLOSE_DEADLINE", "BEFORE_OPEN_DEADLINE", "STOP_TAG", "Change", "Desk", "OpenOrder", "Protection",
           "Waiting"]
